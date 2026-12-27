"""SYSREF that a counter in the FPGA makes.

``sysref_source`` ``"fabric"`` of a link. The counter is the ad_sysref_gen of
the ADI HDL designs: it runs on the device clock of the link and its period
is ``fpga.sysref_period`` cycles. SYSREF has to divide the LMFC, which is
sample rate / (S * K).
"""

import copy
import re
from types import SimpleNamespace

import pytest

import adijif
from adijif.sys.verification import SolutionVerificationError, check_fpga_sysref
from adijif.utils import find_extreme_rate

from .common import skip_solver


def ad9680(source="fabric", period=None, solver="CPLEX"):
    """AD9680, M2 L4 F1 S1 K32 at 1 GSPS.

    LMFC 1 GHz / 32 = 31.25 MHz. The device clock has 4 samples per cycle,
    250 MHz, and a multiframe 8 cycles.
    """
    skip_solver(solver)
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver=solver)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.sysref_source = source
    if period is not None:
        system.fpga.sysref_period = period
    return system


def adrv9009(**sources):
    """ADRV9009 at 122.88 MSPS with M4 F8 on RX, 245.76 MSPS on TX."""
    skip_solver("CPLEX")
    system = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for link, source in sources.items():
        getattr(system.converter, link).sysref_source = source
    return system


def outputs(config):
    return config["clock"]["output_clocks"]


# -- the setting ------------------------------------------------------------


@pytest.mark.parametrize("period", [0, -2, 3, 127, 514, 128.0, True, "128"])
def test_a_period_the_counter_cannot_have(period):
    # ad_sysref_gen.v: half a period less one in 8 bits
    system = ad9680()
    with pytest.raises(ValueError, match="even number from 2 to 512"):
        system.fpga.sysref_period = period
    with pytest.raises(ValueError, match="even number from 2 to 512"):
        system.fpga.sysref_period = {system.converter: period}
    assert system.fpga.sysref_period == 128


@pytest.mark.parametrize("period", [33, 1024, 0])
def test_a_period_changed_in_the_dict_is_checked_as_well(period):
    # 1024 cycles are 128 multiframes, and beyond the counter
    system = ad9680()
    system.fpga.sysref_period = {system.converter: 64}
    assert system.solve()["fpga_AD9680"]["sysref_rate"] == 250e6 / 64
    system.fpga.sysref_period[system.converter] = period
    with pytest.raises(ValueError, match="even number from 2 to 512"):
        system.solve()
    system.fpga.sysref_period[system.converter] = 96
    assert system.solve()["fpga_AD9680"]["sysref_rate"] == 250e6 / 96


# -- one link ---------------------------------------------------------------


def test_the_clock_chip_makes_no_sysref():
    config = ad9680().solve()
    assert set(outputs(config)) == {
        "AD9680_ref_clk",
        "zcu102_AD9680_ref_clk",
        "zcu102_AD9680_device_clk",
    }
    fpga = config["fpga_AD9680"]
    # 250 MHz / 128, which is the LMFC over 16
    assert fpga["sysref_rate"] == 250e6 / 128 == 31.25e6 / 16
    assert (fpga["sysref_source"], fpga["sysref_period"]) == ("fabric", 128)


@pytest.mark.parametrize("source", ["clock", "none"])
def test_no_other_link_reports_it(source):
    config = ad9680(source, period=6).solve()
    assert not [key for key in config["fpga_AD9680"] if "sysref" in key]


def test_the_period_is_that_of_the_design():
    config = ad9680(period=320).solve()
    assert config["fpga_AD9680"]["sysref_rate"] == 781_250


def test_a_device_clock_made_in_the_fpga_runs_the_counter():
    system = ad9680()
    system.fpga.device_clock_source = "link_clock"
    config = system.solve()
    assert set(outputs(config)) == {"AD9680_ref_clk", "zcu102_AD9680_ref_clk"}
    fpga = config["fpga_AD9680"]
    assert (fpga["device_clock_rate"], fpga["sysref_rate"]) == (
        250e6,
        250e6 / 128,
    )


def test_a_period_that_is_no_whole_number_of_multiframes():
    system = ad9680(period=100)
    with pytest.raises(ValueError) as error:
        system.solve()
    text = str(error.value)
    assert "100 cycles of the device clock are 12.5 multiframes of 8" in text
    assert "A multiple of 8 up to 512 does" in text
    system.fpga.sysref_period = 104
    # 250 MHz / 104
    rate = system.solve()["fpga_AD9680"]["sysref_rate"]
    assert rate == pytest.approx(31.25e6 / 13)


def test_the_cycles_of_a_multiframe_behind_a_gearbox():
    # ADRV9009 RX, M4 L1 F8 K32: 256 octets, eight per cycle
    system = adrv9009(adc="fabric")
    rx = system.converter.adc
    (mode,) = [
        mode
        for mode, row in rx.quick_configuration_modes["jesd204b"].items()
        if (row["M"], row["L"], row["F"], row["S"], row["Np"])
        == (4, 1, 8, 1, 16)
    ]
    rx.set_quick_configuration_mode(mode, "jesd204b")
    system.fpga.sysref_period = 16
    with pytest.raises(ValueError, match="0.5 multiframes of 32 cycles"):
        system.solve()


def test_a_search_for_the_sample_rate_checks_the_period():
    # The sample clock is a variable there, the framing is not
    skip_solver("CPLEX")
    fpga, adc = adijif.xilinx(), adijif.ad9680()
    fpga.setup_by_dev_kit_name("zc706")
    adc.sysref_source = "fabric"

    def search():
        clock = adijif.hmc7044()
        return find_extreme_rate(
            adc, fpga=fpga, clock=clock, vcxo=125e6, mode="136"
        )

    best = search()
    # 4 samples per cycle of the device clock
    rate = best["fpga_config"]["fpga_AD9680"]["sysref_rate"]
    assert rate == pytest.approx(best["sample_clock"] / 4 / 128)
    fpga.sysref_period = 12
    with pytest.raises(ValueError, match="1.5 multiframes of 8 cycles"):
        search()


def test_a_search_over_the_modes_skips_those_the_period_does_not_fit():
    # 8 cycles are one multiframe of the modes with 32 octets (F 1, K 32),
    # and half of one with 64. Mode 136 is M2 L4 F1 S1 K32, and the QPLL of
    # the zc706 ends at 10.3125 Gbps: 1.03125 GSPS, 4 samples per cycle
    skip_solver("CPLEX")
    fpga, adc = adijif.xilinx(), adijif.ad9680()
    fpga.setup_by_dev_kit_name("zc706")
    fpga.ref_clock_constraint = "Unconstrained"
    fpga.sysref_period = 8
    adc.sysref_source = "fabric"

    def search(**kwargs):
        return find_extreme_rate(
            adc, fpga=fpga, clock=adijif.hmc7044(), vcxo=125e6, **kwargs
        )

    best = search()
    assert best["bit_clock"] == search(mode="136")["bit_clock"] == 10.3125e9
    assert best["F"] * best["K"] == 32
    rate = best["fpga_config"]["fpga_AD9680"]["sysref_rate"]
    assert rate == best["sample_clock"] / (best["S"] * best["K"])


def test_a_search_no_mode_of_which_takes_the_period():
    # A multiframe is 8 cycles or more. The error says which mode it is
    # about, because the length of a multiframe depends on it
    skip_solver("CPLEX")
    fpga, adc = adijif.xilinx(), adijif.ad9680()
    fpga.setup_by_dev_kit_name("zc706")
    fpga.sysref_period = 2
    adc.sysref_source = "fabric"
    with pytest.raises(
        ValueError,
        match=r"No JESD mode of AD9680.*mode '\d+' \(jesd204b\).*sysref_period",
    ):
        find_extreme_rate(adc, fpga=fpga, clock=adijif.hmc7044(), vcxo=125e6)


def test_a_search_with_one_mode_gives_the_error_as_it_is():
    skip_solver("CPLEX")
    fpga, adc = adijif.xilinx(), adijif.ad9680()
    fpga.setup_by_dev_kit_name("zc706")
    fpga.sysref_period = 2
    adc.sysref_source = "fabric"
    with pytest.raises(ValueError, match="^sysref_period of AD9680"):
        find_extreme_rate(
            adc, fpga=fpga, clock=adijif.hmc7044(), vcxo=125e6, mode="136"
        )


def test_no_period_reaches_a_long_multiframe():
    # A multiframe of 1023 samples has 1023 / 4 cycles, so an even number
    # of cycles that is whole multiframes is a multiple of 2046
    system = ad9680()
    with pytest.raises(ValueError, match="No period up to 512 does"):
        system.fpga._check_sysref_period(
            SimpleNamespace(
                **{"M": 2, "L": 4, "S": 1, "Np": 16, "K": 1023},
                jesd_class="jesd204b",
                instances=1,
                name="x",
            )
        )


# -- parts with several links -----------------------------------------------


def test_one_link_of_a_transceiver():
    system = adrv9009(adc="fabric")
    config = system.solve()
    assert [name for name in outputs(config) if "sysref" in name] == [
        "dac_sysref"
    ]
    fpga = config["fpga_adc"]
    device = outputs(config)["zcu102_adc_device_clk"]["rate"]
    assert fpga["sysref_rate"] == device / 128
    lmfc = config["jesd_adc"]["multiframe_clock"]
    assert (lmfc / fpga["sysref_rate"]) % 1 == 0
    assert "sysref_rate" not in config["fpga_dac"]


def test_a_period_per_link():
    system = adrv9009(adc="fabric", dac="fabric")
    system.fpga.sysref_period = {system.converter.dac: 256}
    config = system.solve()
    assert config["fpga_adc"]["sysref_period"] == 128
    assert config["fpga_dac"]["sysref_period"] == 256
    # The generator of the AD9528 has nothing to make
    assert "k" not in config["clock"]


def test_a_period_for_no_link_of_the_system():
    system = ad9680()
    system.fpga.sysref_period = {adijif.ad9144(): 128}
    with pytest.raises(ValueError, match="sysref_period"):
        system.solve()


# -- a part with one SYSREF for all of its links ----------------------------


def ad9371(period=None, **sources):
    """AD9371 with one SYSREF input for RX, observation RX and TX.

    All three run at 122.88 MSPS with S1 K32, an LMFC of 3.84 MHz. A frame
    has F 4, 2 and 2 octets a lane, and a cycle of the device clock 4: that
    clock is 122.88, 61.44 and 61.44 MHz, and a multiframe 32, 16 and 16
    cycles.
    """
    skip_solver("CPLEX")
    system = adijif.system("ad9371", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for link, source in sources.items():
        getattr(system.converter, link).sysref_source = source
    if period is not None:
        system.fpga.sysref_period = {
            getattr(system.converter, link): cycles
            for link, cycles in period.items()
        }
    return system


ALL_FABRIC = {"adc": "fabric", "obs": "fabric", "dac": "fabric"}


def test_one_sysref_comes_from_one_place():
    system = ad9371(adc="fabric")
    with pytest.raises(
        ValueError,
        match="AD9371 has one SYSREF.*'fabric' for adc and 'clock' for obs, "
        "dac",
    ):
        system.solve()


def test_one_sysref_has_one_rate():
    system = ad9371(**ALL_FABRIC)
    with pytest.raises(ValueError, match="AD9371 has one SYSREF") as error:
        system.solve()
    assert "adc 960 kHz" in str(error.value)
    assert "dac 480 kHz" in str(error.value)
    assert "480 kHz with adc 256, obs 128, dac 128" in str(error.value)


def test_one_sysref_with_the_period_of_each_link():
    system = ad9371({"adc": 256}, **ALL_FABRIC)
    config = system.solve()
    for link in ALL_FABRIC:
        assert config[f"fpga_{link}"]["sysref_rate"] == 480e3
    # Links that take no SYSREF are not asked for the rate
    for period, sources in (
        (None, {"adc": "fabric", "obs": "none", "dac": "none"}),
        (None, {"adc": "none", "obs": "fabric", "dac": "fabric"}),
    ):
        assert ad9371(period, **sources).solve()


def test_no_period_gives_the_links_one_sysref(monkeypatch):
    # A counter that ends before the 32 cycles of a multiframe of adc
    system = ad9371(**ALL_FABRIC)
    monkeypatch.setattr(type(system.fpga), "_sysref_period_max", 30)
    system.fpga.sysref_period = 2
    with pytest.raises(ValueError, match="No sysref_period up to 30"):
        system.solve()


def adrv9042(periods, **frames):
    """ADRV9042 with K per link, S1 at 61.44 MSPS, SYSREF from the FPGA."""
    skip_solver("CPLEX")
    system = adijif.system("adrv9042", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter
    part.reference_clock = 122.88e6
    for name, k in frames.items():
        link = getattr(part, name)
        link.set_quick_configuration_mode("M4L2Np16S1", "jesd204b")
        link.sample_clock, link.K = 61_440_000, k
        link.sysref_source = "fabric"
    system.fpga.sysref_period = {
        getattr(part, name): cycles for name, cycles in periods.items()
    }
    return system


@pytest.mark.parametrize(
    "framer, deframer, count",
    # The clock of the counter, LMFC * cycles, is 61.44 MHz for both, and
    # 61439999.99999999 where K leaves a remainder
    [(28, 20, 140), (20, 28, 140), (28, 12, 84), (32, 20, 160)],
)
def test_the_periods_of_links_whose_multiframe_clock_is_rounded(
    framer, deframer, count
):
    system = adrv9042(
        {"framer0": 2 * count, "deframer0": count},
        framer0=framer,
        deframer0=deframer,
    )
    with pytest.raises(ValueError, match="has one SYSREF") as error:
        system.solve()
    text = str(error.value)
    assert "No sysref_period" not in text
    found = re.search(r"with framer0 (\d+), deframer0 (\d+)$", text)
    periods = [int(cycles) for cycles in found.groups()]
    # The highest rate that is not above the slower counter
    assert periods == [2 * count, 2 * count]

    part = system.converter
    system.fpga.sysref_period = {
        part.framer0: periods[0],
        part.deframer0: periods[1],
    }
    config = system.solve()
    for name in ("framer0", "deframer0"):
        rate = config[f"fpga_{name}"]["sysref_rate"]
        lmfc = config[f"jesd_{name}"]["multiframe_clock"]
        assert lmfc / rate == pytest.approx(round(lmfc / rate), rel=1e-9)


def test_the_check_of_one_sysref_after_the_solve():
    system = ad9371({"adc": 256}, **ALL_FABRIC)
    config = system.solve()
    assert check_fpga_sysref(system, config) == []
    system.fpga.sysref_period = 128
    config["fpga_adc"]["sysref_rate"] = 960e3
    violations = check_fpga_sysref(system, config)
    assert [str(violation) for violation in violations] == [
        f"SYSREF of {link}: expected == 960000.0 Hz, got 480000.0 Hz "
        "(AD9371 has one SYSREF: that of adc)"
        for link in ("obs", "dac")
    ]

    system = ad9371()
    config = system.solve()
    assert check_fpga_sysref(system, config) == []
    outputs(config)["obs_sysref"]["rate"] /= 2
    (violation,) = check_fpga_sysref(system, config)
    assert violation.clock == "SYSREF of obs"


# -- what cannot make it ----------------------------------------------------


def test_the_fpga_has_to_be_in_the_solve():
    system = ad9680()
    system.enable_fpga_clocks = False
    with pytest.raises(ValueError, match="enable_fpga_clocks is off"):
        system.solve()


def test_an_fpga_class_without_sysref(monkeypatch):
    system = ad9680()
    monkeypatch.setattr(type(system.fpga), "makes_sysref", False)
    with pytest.raises(ValueError, match="'fabric' for AD9680.*makes none"):
        system.solve()


def test_a_sysref_pll_with_nothing_to_make():
    system = adrv9009(adc="fabric", dac="none")
    system.add_pll_sysref("adf4030", 122.88e6, system.converter, system.fpga)
    with pytest.raises(ValueError, match="'fabric' for adc and 'none' for dac"):
        system.solve()


# -- after a solve ----------------------------------------------------------


def test_a_changed_period_or_source_builds_the_model_again():
    system = ad9680()
    system.solve()
    model = system.model
    system.fpga.sysref_period = 256
    with pytest.raises(RuntimeError, match="sysref_period"):
        system.do_solve()
    config = system.solve()
    assert system.model is not model
    assert config["fpga_AD9680"]["sysref_rate"] == 250e6 / 256
    system.converter.sysref_source = "clock"
    config = system.solve()
    assert "AD9680_sysref" in outputs(config)
    assert "sysref_rate" not in config["fpga_AD9680"]


def test_the_check_after_the_solve():
    system = ad9680()
    config = system.solve()
    assert check_fpga_sysref(system, config) == []
    wrong = copy.deepcopy(config)
    wrong["fpga_AD9680"]["sysref_rate"] = 2e6
    first, second = check_fpga_sysref(system, wrong)
    assert (first.expected, first.actual) == (250e6 / 128, 2e6)
    # The nearest divisor of the LMFC: 31.25 MHz / 16
    assert second.expected == 31.25e6 / 16
    del wrong["fpga_AD9680"]["sysref_rate"]
    (missing,) = check_fpga_sysref(system, wrong)
    assert (missing.expected, missing.actual) == (250e6 / 128, 0)
    with pytest.raises(SolutionVerificationError, match="SYSREF of AD9680"):
        system.verify_solution(wrong)


# -- consumers --------------------------------------------------------------


@pytest.mark.parametrize("device_clock", ["external", "link_clock", "fabric"])
def test_the_drawing_shows_where_sysref_comes_from(device_clock):
    system = ad9680()
    system.fpga.device_clock_source = device_clock
    config = system.solve()
    drawing = system.draw(config)
    assert "SYSREF-Generator" in drawing
    system.converter.sysref_source = "clock"
    assert "SYSREF-Generator" not in system.draw(system.solve())


def test_the_contract_has_it_with_the_link():
    system = ad9680()
    solution = system.solve()
    contract = system.export_config(format="adi.jif-dt", solution=solution)
    assert not [
        clock
        for clock in contract.clock_requirements
        if clock.role == "converter-sysref"
    ]
    (link,) = contract.jesd_links
    assert link.fpga_config["sysref_rate"] == 250e6 / 128
