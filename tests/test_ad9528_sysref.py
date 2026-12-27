"""SYSREF of the AD9528 in a system.

The part makes SYSREF with a generator that divides the VCXO, doubled if the
doubler is on and divided by R1, by 2 * K. There is one K of 1 to 65535 for
every output, and it is no channel divider. The Linux driver sets the part up
this way (drivers/iio/frequency/ad9528.c:1077,1397-1405), so a system does.
"""

import copy
import math

import pytest

import adijif
from adijif.jif_dt import JifDtContract
from adijif.solvers import integer_var
from adijif.sys.verification import check_clock_chip_outputs

from .common import skip_solver

DAQ3_LMFC = 100e6 / 3 * 37 / 32  # 1233.33 MSPS, F = 1, K = 32
DAQ3_SYSREF = 100e6 / 96  # 1041666.67 Hz = LMFC / 37 = 100 MHz / 3 / 2 / 16


def adrv9009(**clock):
    """ADRV9009 with its two default links, LMFC 3.84 MHz each."""
    system = adijif.system(
        "adrv9009", "ad9528", "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for name, value in clock.items():
        setattr(system.clock, name, value)
    return system


def sysrefs(config):
    """SYSREF outputs of a configuration."""
    outputs = config["clock"]["output_clocks"]
    return {name: out for name, out in outputs.items() if "sysref" in name}


def alone(vcxo=122.88e6, solver="CPLEX", **settings):
    """An AD9528 without a system, with its model set up."""
    clock = adijif.ad9528(solver=solver)
    for name, value in settings.items():
        setattr(clock, name, value)
    clock.setup_constraints(vcxo)
    return clock


# -- the generator in a system --------------------------------------------


def test_the_generator_makes_sysref_of_every_link():
    # 122.88 MHz / 2 / K = 3.84 MHz / n, with K = 16 * n
    skip_solver("CPLEX")
    config = adrv9009().solve()
    clock = config["clock"]
    k = clock["k"]
    assert k % 16 == 0
    assert clock["sysref"] == 61.44e6 / k
    assert sysrefs(config) == {
        name: {
            "rate": 61.44e6 / k,
            "divider": None,
            "k_divider": k,
            "source": "sysref_generator",
        }
        for name in ("adc_sysref", "dac_sysref")
    }
    # K is not among the channel dividers, which pair with the other clocks
    channels = [
        out["divider"]
        for name, out in clock["output_clocks"].items()
        if "sysref" not in name
    ]
    assert clock["out_dividers"] == channels


@pytest.mark.parametrize("rate, k", [(3.84e6, 16), (1.92e6, 32), (480e3, 128)])
def test_a_rate_set_on_the_clock_chip_is_the_sysref_of_a_system(rate, k):
    skip_solver("CPLEX")
    system = adrv9009(sysref=rate)
    assert system.clock.sysref == rate
    config = system.solve()
    assert (config["clock"]["k"], config["clock"]["sysref"]) == (k, rate)
    assert {out["rate"] for out in sysrefs(config).values()} == {rate}
    assert system.clock.sysref == rate


def test_a_rate_that_is_no_fraction_of_the_lmfc_has_no_solution():
    # 7.68 MHz is twice the LMFC of 3.84 MHz
    skip_solver("CPLEX")
    with pytest.raises(Exception, match="No solution"):
        adrv9009(sysref=7.68e6).solve()


def test_a_rate_changed_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = adrv9009(sysref=3.84e6)
    assert system.solve()["clock"]["k"] == 16
    system.clock.sysref = 1.92e6
    assert system.clock.sysref == 1.92e6
    assert system.solve()["clock"]["k"] == 32
    system.clock.k = 64
    system.clock.sysref = None
    assert system.solve()["clock"]["sysref"] == 960e3


def test_the_doubler_is_in_front_of_the_generator():
    # 2 * 122.88 MHz / 2 / 64 = 1.92 MHz, as on the ADRV9025 boards
    skip_solver("CPLEX")
    system = adrv9009(use_vcxo_double=True, r1=1, sysref=1.92e6)
    clock = system.solve()["clock"]
    assert (clock["vcxo"], clock["k"], clock["sysref"]) == (
        122.88e6,
        64,
        1.92e6,
    )


def test_sysref_of_a_pll_leaves_the_generator_alone():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "ad9528", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)
    clock = system.solve()["clock"]
    assert "k" not in clock and "sysref" not in clock
    assert not any("sysref" in name for name in clock["output_clocks"])


def test_a_drawing_has_the_sysref_outputs():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "ad9528", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 500e6
    config = system.solve()
    assert "AD9680_sysref" in system.clock.draw()
    assert "SYSREF" in system.draw(config).upper()


def test_the_export_takes_k_for_no_channel_divider():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "ad9528", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 500e6
    config = system.solve()
    contract = JifDtContract.from_system_solution(system, config)
    dividers = {item.role: item.divider for item in contract.clock_requirements}
    rates = {item.role: item.rate_hz for item in contract.clock_requirements}
    assert dividers.pop("converter-sysref") is None
    assert rates["converter-sysref"] == config["clock"]["sysref"]
    assert all(isinstance(value, int) for value in dividers.values())


# -- a rate that is no whole number of hertz ------------------------------


@pytest.mark.parametrize(
    "settings",
    [
        {"m1": 3, "n2": 37, "r1": 3},
        {},
        {"sysref": DAQ3_SYSREF},
        {"sysref": 1041666.67},
        {"sysref": 1041666},
    ],
)
def test_the_fractional_rate_of_daq3(settings):
    # VCXO 100 MHz: R1 3, M1 3, N2 37 give VCO 3700 MHz, and K 16 gives
    # LMFC / 37. The other divisors of the LMFC need a K that is a multiple.
    skip_solver("CPLEX")
    clock = alone(100e6, k=[*range(1, 17)], **settings)
    channel = clock.request_clock_constraint("ADC_CLK")
    clock._add_equation([channel == 3.7e9 / 3])
    for link in ("rx", "tx"):
        n = integer_var(1, 64, name=f"n_{link}")
        sysref = clock.request_sysref_constraint(f"{link}_sysref")
        clock._require_sysref(sysref, DAQ3_LMFC / n)
    clock.solve()
    config = clock.get_config()
    assert (config["r1"], config["m1"], config["n2"]) == (3, 3, 37)
    assert config["k"] == 16
    assert config["sysref"] == pytest.approx(DAQ3_SYSREF, rel=1e-14)
    rates = {
        config["output_clocks"][f"{x}_sysref"]["rate"] for x in ("rx", "tx")
    }
    assert rates == {config["sysref"]}


def daq3(monkeypatch):
    """The links and the clock tree of daq3: 1233.33 MSPS, 12.33 Gbps.

    The AD9680 model offers LMFC / n^2 and the AD9152 model LMFC / n up to
    n = 20, and the board runs at LMFC / 37. Both offer every n here.
    """
    system = adijif.system(
        ["ad9680", "ad9152"], "ad9528", "xilinx", 100e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    for index, part in enumerate(system.converter):
        part.sample_clock = 3.7e9 / 3
        ratio = "interpolation" if index else "decimation"
        setattr(part, ratio, 1)
        (mode, *_) = adijif.utils.get_jesd_mode_from_params(
            part, M=2, L=4, S=1, Np=16
        )
        part.set_quick_configuration_mode(mode["mode"], mode["jesd_class"])
        assert part.multiframe_clock == pytest.approx(DAQ3_LMFC, rel=1e-14)

        def clocks(part=part, plain=part.get_required_clocks, index=index):
            n = integer_var(1, 256, name=f"n_{index}")
            return [plain()[0], part.multiframe_clock / n]

        monkeypatch.setattr(part, "get_required_clocks", clocks)
    return system


@pytest.mark.parametrize("rate", [None, 1041666.67])
def test_the_whole_system_of_daq3_solves(monkeypatch, rate):
    skip_solver("CPLEX")
    system = daq3(monkeypatch)
    system.clock.sysref = rate
    config = system.solve()
    clock = config["clock"]
    assert (clock["r1"], clock["m1"], clock["n2"]) == (3, 3, 37)
    # K 16 or a multiple: 16.67 MHz and 38.54 MHz have LMFC / 37 in common
    assert clock["k"] % 16 == 0
    if rate is not None:
        assert clock["k"] == 16
        assert clock["sysref"] == pytest.approx(DAQ3_SYSREF, rel=1e-14)


def test_daq3_with_the_limits_of_its_converter_models_needs_channels():
    # No LMFC / n^2 with n below 20 is 16.67 MHz / K
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "ad9528", "xilinx", 100e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 3.7e9 / 3
    with pytest.raises(Exception, match="No solution"):
        system.solve()
    system.clock.sysref_from = "channel_divider"
    outputs = system.solve()["clock"]["output_clocks"]
    ratio = system.converter.multiframe_clock / outputs["AD9680_sysref"]["rate"]
    assert ratio == pytest.approx(round(ratio))


@pytest.mark.parametrize("off", [0, 1e-15, -1e-15, 2.7e-12, -2.7e-12])
def test_the_last_bits_of_a_multiframe_clock_do_not_matter(off):
    # 1233333333.33 / 32 is 2.7e-12 of itself away from the exact rate
    skip_solver("CPLEX")
    clock = alone(100e6, r1=3)
    n = integer_var(1, 64, name="n")
    sysref = clock.request_sysref_constraint("sysref")
    clock._require_sysref(sysref, DAQ3_LMFC * (1 + off) / n)
    clock.solve()
    assert clock.get_config()["k"] == 16


def test_a_rate_next_to_the_multiframe_clock_does_not_count():
    # One hertz off the LMFC: no whole K and n, and no K that is close
    skip_solver("CPLEX")
    clock = alone(100e6, r1=3)
    n = integer_var(1, 64, name="n")
    sysref = clock.request_sysref_constraint("sysref")
    clock._require_sysref(sysref, (DAQ3_LMFC + 1) / n)
    with pytest.raises(Exception, match="Solution Not Found"):
        clock.solve()


def test_one_k_for_links_of_different_rates():
    # 7.68 MHz and 5.12 MHz have 2.56 MHz in common: K = 24. Two generators
    # could have K = 8 and K = 12.
    skip_solver("CPLEX")
    clock = alone(122.88e6, k=[*range(1, 25)])
    for link, lmfc in (("rx", 7.68e6), ("tx", 5.12e6)):
        n = integer_var(1, 16, name=f"n_{link}")
        clock._require_sysref(
            clock.request_sysref_constraint(f"{link}_sysref"), lmfc / n
        )
    clock.solve()
    config = clock.get_config()
    assert (config["k"], config["sysref"]) == (24, 2.56e6)


# -- the input of the generator and the calibration of the VCO ------------


@pytest.mark.parametrize("doubler", [False, True])
def test_the_vcxo_input_has_no_doubler(doubler):
    # The doubler is at the PLL2 reference (data sheet, PLL2 Input 2x
    # Frequency Multiplier); SYSREF generator: "the signal originating at
    # the VCXO_IN and VCXO_IN pins". 61.44 MHz / 2 / 8 = 3.84 MHz
    skip_solver("CPLEX")
    clock = adijif.ad9528(solver="CPLEX")
    clock.use_vcxo_double, clock.sysref_external = doubler, True
    clock.sysref = 3.84e6
    clock.set_requested_clocks(61.44e6, [245.76e6], ["ADC"])
    clock.solve()
    config = clock.get_config()
    assert (config["vcxo"], config["k"]) == (61.44e6, 8)
    assert config["sysref"] == 3.84e6


def test_the_check_knows_the_input_of_the_generator():
    # R1 has no part in it either: 122.88 MHz / 2 / 16 = 3.84 MHz
    skip_solver("CPLEX")
    system = adrv9009(
        use_vcxo_double=True, sysref_external=True, r1=2, sysref=3.84e6
    )
    config = system.solve()
    assert config["clock"]["k"] == 16
    config["clock"]["k"] = 32
    for output in sysrefs(config).values():
        output["k_divider"] = 32
    assert len(check_clock_chip_outputs(system, config)) == 3


@pytest.mark.parametrize(
    "m1, n2, works",
    [
        (3, 6, False),  # 18: A 2 with B 4
        (3, 9, False),  # 27: A 3 with B 6
        (4, 4, True),
        (4, 5, True),
        (3, 7, True),
        (5, 5, True),
        (3, 85, True),  # 255: A 3 with B 63
    ],
)
def test_the_vco_has_to_be_calibrated(m1, n2, works):
    # Table 49 of the data sheet; ad9528_pll2_valid_calib_div in ad9528.c
    # returns false for 18, 19, 23 and 27
    skip_solver("CPLEX")
    clock = adijif.ad9528(solver="CPLEX")
    clock.m1, clock.n2, clock.r1 = m1, n2, 1
    m1_out = 3.6e9 / m1
    clock.set_requested_clocks(m1_out / n2, [m1_out / 8], ["ADC"])
    if works:
        clock.solve()
        config = clock.get_config()
        assert 4 * config["b"] + config["a"] == m1 * n2
        return
    with pytest.raises(Exception, match="Solution Not Found"):
        clock.solve()


# -- SYSREF from channel dividers -----------------------------------------


def test_channel_dividers_can_make_sysref_as_before():
    skip_solver("CPLEX")
    system = adrv9009(sysref_from="channel_divider")
    config = system.solve()
    clock = config["clock"]
    assert "k" not in clock and "sysref" not in clock
    for out in sysrefs(config).values():
        assert set(out) == {"rate", "divider"}
        assert out["rate"] * out["divider"] == clock["m1_out"]
        assert 3.84e6 % out["rate"] == 0
    assert len(clock["out_dividers"]) == len(clock["output_clocks"])


def test_a_rate_set_on_the_clock_chip_holds_for_channel_dividers():
    skip_solver("CPLEX")
    system = adrv9009(sysref_from="channel_divider", sysref=3.84e6)
    system.clock.d = [*range(1, 257)]
    config = system.solve()
    assert {out["rate"] for out in sysrefs(config).values()} == {3.84e6}


def test_the_source_of_sysref_can_change_after_a_solve():
    skip_solver("CPLEX")
    system = adrv9009()
    assert "k" in system.solve()["clock"]
    system.clock.sysref_from = "channel_divider"
    assert "k" not in system.solve()["clock"]
    system.clock.sysref_from = "generator"
    assert "k" in system.solve()["clock"]


@pytest.mark.parametrize(
    "value", ["channel", "GENERATOR", None, 1, ["generator"]]
)
def test_an_unknown_source_is_refused(value):
    clock = adijif.ad9528()
    with pytest.raises(ValueError, match="'generator', 'channel_divider'"):
        clock.sysref_from = value
    assert clock.sysref_from == "generator"


# -- the setting itself ---------------------------------------------------


def test_sysref_can_be_read_at_any_time():
    clock = adijif.ad9528()
    assert clock.sysref is None
    clock.sysref = 1041666.67
    assert clock.sysref == 1041666.67
    clock.sysref = 7.68e6
    assert clock.sysref == 7680000 and isinstance(clock.sysref, int)
    clock.sysref = None
    assert clock.sysref is None


@pytest.mark.parametrize(
    "value", [0, -1, True, "7.68e6", [1e6], math.nan, math.inf]
)
def test_sysref_takes_a_rate(value):
    clock = adijif.ad9528()
    with pytest.raises(ValueError, match="rate in hertz"):
        clock.sysref = value


def test_fixed_dividers_are_held_against_the_rate():
    # R1 = 1 and K = 8 leave nothing to solve: 7.68 MHz
    skip_solver("CPLEX")
    clock = adijif.ad9528()
    clock.r1, clock.k, clock.sysref = 1, 8, 7.68e6
    clock.set_requested_clocks(122.88e6, [245.76e6], ["ADC"])
    clock.solve()
    assert clock.get_config()["sysref"] == 7.68e6
    clock = adijif.ad9528()
    clock.r1, clock.k, clock.sysref = 1, 8, 3.84e6
    with pytest.raises(ValueError, match="fixed to a SYSREF of 7680000.0 Hz"):
        clock.set_requested_clocks(122.88e6, [245.76e6], ["ADC"])


def test_without_a_system_a_rate_is_that_of_the_generator():
    skip_solver("CPLEX")
    clock = adijif.ad9528()
    clock.sysref_from = "channel_divider"
    clock.sysref = 7.68e6
    with pytest.raises(ValueError, match="one of the output clocks"):
        clock.set_requested_clocks(122.88e6, [245.76e6], ["ADC"])


def test_gekko_solves_the_generator():
    # Systems with a Xilinx FPGA have no GEKKO model; the chip has
    skip_solver("gekko")
    clock = alone(122.88e6, "gekko", n2=10, k=[*range(500, 600)])
    clock._add_equation([clock.request_clock_constraint("ADC") == 245.76e6])
    clock._require_sysref(clock.request_sysref_constraint("sysref"), 120e3)
    clock.solve()
    config = clock.get_config()
    assert (config["k"], config["sysref"]) == (512, 120e3)
    assert config["output_clocks"]["sysref"]["k_divider"] == 512


# -- the checks after a solve ---------------------------------------------


@pytest.fixture(scope="module")
def solved():
    """System with SYSREF 3.84 MHz, K 16, and its configuration."""
    skip_solver("CPLEX")
    system = adrv9009(sysref=3.84e6)
    return system, system.solve()


def tampered(solved, change):
    """Violations after a change to a copy of the solution."""
    system, config = solved
    assert check_clock_chip_outputs(system, config) == []
    config = copy.deepcopy(config)
    change(config["clock"])
    return check_clock_chip_outputs(system, config)


def test_a_wrong_rate_is_found(solved):
    def change(clock):
        clock["output_clocks"]["adc_sysref"]["rate"] = 1.92e6

    (violation,) = tampered(solved, change)
    assert violation.clock == "adc_sysref"
    assert (violation.expected, violation.actual) == (3.84e6, 1.92e6)


@pytest.mark.parametrize("k", [None, 15.5, 0, 65536, "16"])
def test_a_k_the_chip_cannot_hold_is_found(solved, k):
    def change(clock):
        clock["output_clocks"]["dac_sysref"]["k_divider"] = k

    (violation,) = tampered(solved, change)
    assert violation.clock == "dac_sysref"
    assert "no whole number of 1 to 65535" in str(violation)


def test_two_k_dividers_are_found(solved):
    # 1.92 MHz behind K = 32 is right in itself; the chip has one K
    def change(clock):
        clock["output_clocks"]["adc_sysref"].update(rate=1.92e6, k_divider=32)

    (violation,) = tampered(solved, change)
    assert violation.clock == "adc_sysref"
    assert "the one K divider of the chip is 16" in str(violation)


def test_another_k_of_the_chip_is_found(solved):
    def change(clock):
        clock["k"] = 32

    found = {violation.clock for violation in tampered(solved, change)}
    assert found == {"sysref", "adc_sysref", "dac_sysref"}


def test_a_missing_k_is_found(solved):
    assert tampered(solved, lambda clock: clock.pop("k"))


def test_a_sysref_off_the_multiframe_clock_is_found(solved):
    # K = 15 everywhere: 4.096 MHz, no fraction of 3.84 MHz and not asked for
    def change(clock):
        clock["k"], clock["sysref"] = 15, 4.096e6
        for name in ("adc_sysref", "dac_sysref"):
            clock["output_clocks"][name].update(rate=4.096e6, k_divider=15)

    rules = [str(violation) for violation in tampered(solved, change)]
    assert len(rules) == 3
    assert sum("multiframe clock of 3840000" in rule for rule in rules) == 2
    assert sum("clock.sysref asks for" in rule for rule in rules) == 1


def test_a_channel_sysref_with_another_rate_is_found():
    skip_solver("CPLEX")
    system = adrv9009(sysref_from="channel_divider", sysref=3.84e6)
    config = system.solve()
    m1_out = config["clock"]["m1_out"]
    divider = round(m1_out / 1.92e6)
    config["clock"]["output_clocks"]["adc_sysref"] = {
        "rate": m1_out / divider,
        "divider": divider,
    }
    (violation,) = check_clock_chip_outputs(system, config)
    assert violation.clock == "adc_sysref"
    assert "clock.sysref asks for this rate" in str(violation)


@pytest.mark.parametrize("chip", ["ad9528", "hmc7044", "ad9523_1"])
def test_a_channel_sysref_off_the_multiframe_clock_is_found(chip):
    # One divider further than the solver said: the rate is that of the
    # divider, and the LMFC of 31.25 MHz is no multiple of it
    skip_solver("CPLEX")
    system = adijif.system("ad9680", chip, "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    if chip == "ad9528":
        system.clock.sysref_from = "channel_divider"
    config = system.solve()
    assert check_clock_chip_outputs(system, config) == []
    output = config["clock"]["output_clocks"]["AD9680_sysref"]
    divider = output["divider"]
    output["rate"] *= divider / (divider + 1)
    output["divider"] += 1
    (violation,) = check_clock_chip_outputs(system, config)
    assert violation.clock == "AD9680_sysref"
    assert "SYSREF divides the multiframe clock of 31250000" in str(violation)


def test_a_channel_divider_has_eight_bits():
    # ad9528.c:160, AD9528_CLK_DIST_DIV(x) is ((x) - 1) & 0xFF
    clk = adijif.ad9528(solver="CPLEX")
    assert clk.d == clk.d_available == [*range(1, 257)]
    clk.d = 256
    with pytest.raises(Exception, match="257 invalid for d"):
        clk.d = 257


@pytest.mark.parametrize("divider, solves", [(256, True), (257, False)])
def test_an_output_takes_no_divider_above_256(divider, solves):
    # 122.88 MHz * 10 = 1228.8 MHz is what the channels divide
    skip_solver("CPLEX")
    clk = adijif.ad9528(solver="CPLEX")
    clk.m1, clk.n2, clk.r1 = 3, 10, 1
    clk.set_requested_clocks(122.88e6, [1228.8e6 / divider], ["REF"])
    if not solves:
        with pytest.raises(Exception, match="Solution Not Found"):
            clk.solve()
        return
    clk.solve()
    assert clk.get_config()["output_clocks"]["REF"]["divider"] == divider
