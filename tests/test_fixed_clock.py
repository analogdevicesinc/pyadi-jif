"""A board without a clock chip: ``fixed_clock``.

Every output has a rate that is given, and there is nothing to solve in it.
"""

import copy
import json

import pytest

import adijif
from adijif import agent_api
from adijif.sys.verification import SolutionVerificationError
from adijif.utils import find_extreme_rate

from .common import skip_solver

RATES = {
    "AD9680_ref_clk": 1e9,
    # The LMFC over 4
    "AD9680_sysref": 7_812_500,
    "zcu102_AD9680_ref_clk": 250e6,
    "zcu102_AD9680_device_clk": 250e6,
}


def build(rates=RATES, vcxo=None, solver="CPLEX", **changed):
    """AD9680, M2 L4 F1 S1 K32 at 1 GSPS.

    Lane rate 10 Gbps, link clock and device clock 250 MHz, LMFC 31.25 MHz.
    """
    skip_solver(solver)
    system = adijif.system(
        "ad9680", "fixed_clock", "xilinx", vcxo, solver=solver
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.set_quick_configuration_mode(str(0x88))
    system.clock.rates = {**rates, **changed} if changed else rates
    return system


def without(name):
    return {key: rate for key, rate in RATES.items() if key != name}


# -- the rates --------------------------------------------------------------


def test_every_clock_has_the_rate_it_was_given():
    config = build().solve()
    assert config["clock"] == {
        "output_clocks": {
            name: {"rate": rate, "divider": None}
            for name, rate in RATES.items()
        }
    }
    assert config["jesd_AD9680"]["bit_clock"] == 10e9
    fpga = config["fpga_AD9680"]
    # 250 MHz in, 40 bits of 10 Gbps per cycle
    assert 250e6 * fpga["n"] / fpga["m"] / fpga["d"] in (10e9, 5e9)


@pytest.mark.parametrize("name", RATES)
def test_a_clock_without_a_rate_is_named(name):
    system = build(without(name))
    with pytest.raises(ValueError, match=f"no rate for {name}: nothing"):
        system.solve()
    system.clock.rates = RATES
    assert system.solve()


@pytest.mark.parametrize(
    "rate", [0, -1e9, float("nan"), None, True, "1e9", [1e9, 2e9]]
)
def test_a_rate_is_one_positive_number(rate):
    clock = adijif.fixed_clock()
    with pytest.raises(ValueError, match=r"rates\['x'\] takes one rate"):
        clock.rates = {"x": rate}
    if rate is not None:
        with pytest.raises(ValueError, match="rates takes one rate"):
            clock.rates = rate
    with pytest.raises(ValueError, match="is no name"):
        clock.rates = {1: 1e9}
    assert clock.rates == {}


def test_the_rates_belong_to_the_clock():
    given = dict(RATES)
    first, second = adijif.fixed_clock(), adijif.fixed_clock()
    first.rates = given
    given.clear()
    assert first.rates == RATES
    second.rates["x"] = 1e9
    assert first.rates == RATES
    assert adijif.fixed_clock().rates == {}


def test_a_rate_can_be_changed_in_the_dict():
    system = build()
    system.solve()
    model = system.model
    system.clock.rates["AD9680_sysref"] = 3.90625e6
    outputs = system.solve()["clock"]["output_clocks"]
    assert system.model is not model
    assert outputs["AD9680_sysref"]["rate"] == 3.90625e6
    # The converter samples at 1 GHz
    system.clock.rates["AD9680_ref_clk"] = 500e6
    with pytest.raises(Exception, match="AD9680_ref_clk|No solution"):
        system.solve()
    del system.clock.rates["AD9680_ref_clk"]
    with pytest.raises(ValueError, match="no rate for AD9680_ref_clk"):
        system.solve()


@pytest.mark.parametrize("rate", [0, -1e9, None, True, "1e9", [1e9, 2e9]])
def test_a_rate_changed_in_the_dict_is_checked(rate):
    system = build()
    system.solve()
    system.clock.rates["AD9680_ref_clk"] = rate
    with pytest.raises(
        ValueError, match=r"rates\['AD9680_ref_clk'\] takes one rate"
    ):
        system.solve()


def test_one_source_for_everything():
    # ADRV9009 TX at 245.76 MSPS, two samples per cycle of the device clock
    skip_solver("CPLEX")
    system = adijif.system("adrv9009_tx", "fixed_clock", "xilinx", None)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 245.76e6
    system.converter.set_quick_configuration_mode("7", "jesd204b")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.sysref_source = "fabric"
    system.clock.rates = 122.88e6
    outputs = system.solve()["clock"]["output_clocks"]
    assert set(outputs) == {
        "ADRV9009_TX_ref_clk",
        "zcu102_ADRV9009_TX_ref_clk",
        "zcu102_ADRV9009_TX_device_clk",
    }
    assert {output["rate"] for output in outputs.values()} == {122.88e6}
    system.converter.sysref_source = "clock"
    with pytest.raises(ValueError, match="ADRV9009_TX_sysref has a rate"):
        system.solve()


# -- the oscillator ---------------------------------------------------------


def test_the_oscillator_is_reported_and_clocks_nothing_by_itself():
    config = build(vcxo=100e6).solve()
    assert config["clock"]["vcxo"] == 100e6
    system = build(without("AD9680_ref_clk"), vcxo=1e9)
    with pytest.raises(ValueError, match="no rate for AD9680_ref_clk"):
        system.solve()


@pytest.mark.parametrize(
    "vcxo",
    [
        adijif.types.range(100_000_000, 200_000_000, 1_000_000, "vcxo"),
        adijif.types.arb_source("vcxo"),
        -1,
    ],
)
def test_the_solver_cannot_choose_the_oscillator(vcxo):
    with pytest.raises(ValueError, match="vcxo of a fixed_clock takes one"):
        build(vcxo=vcxo).solve()


def test_a_clock_chip_needs_its_vcxo():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "hmc7044", "xilinx", None)
    system.fpga.setup_by_dev_kit_name("zcu102")
    with pytest.raises(ValueError, match="HMC7044 needs the rate of its VCXO"):
        system.solve()


# -- rates the parts do not need --------------------------------------------


@pytest.mark.parametrize(
    "name, rate, words",
    [
        ("AD9680_ref_clk", 2e9, "AD9680_ref_clk has a rate of 2000000000 Hz"),
        # 31.25 MHz / 5 MHz = 6.25
        ("AD9680_sysref", 5e6, "AD9680_sysref has a rate of 5000000 Hz"),
        ("AD9680_sysref", 62.5e6, "AD9680_sysref has a rate of 62500000 Hz"),
        # 31.25 MHz / 1025
        ("AD9680_sysref", 31.25e6 / 1025, "a whole number up to 1024"),
        ("zcu102_AD9680_ref_clk", 125e6, "ref_clock_constraint CORE_CLOCK"),
        ("zcu102_AD9680_ref_clk", 900e6, "a GTHE4 takes 60000000"),
        ("zcu102_AD9680_device_clk", 125e6, "device clock of AD9680 has a"),
    ],
)
def test_a_rate_a_part_does_not_need_is_named(name, rate, words):
    with pytest.raises(ValueError, match=words):
        build(**{name: rate}).solve()


def test_what_only_the_solver_finds_out_lists_the_rates():
    # No PLL of the GTH makes 10 Gbps of 333 MHz
    system = build(zcu102_AD9680_ref_clk=333e6)
    system.fpga.ref_clock_constraint = "Unconstrained"
    with pytest.raises(Exception, match="No solution found") as error:
        system.solve()
    assert "zcu102_AD9680_ref_clk 333000000 Hz" in str(error.value)


def test_the_last_bits_of_a_rate_do_not_count():
    # One third of a rate, written with another last bit
    up = 1 + 2**-52
    rate = 2.5e9 / 3
    system = build(
        {
            "AD9680_ref_clk": rate * up,
            "AD9680_sysref": rate / 32 / 4 * up,
            "zcu102_AD9680_ref_clk": rate / 4 * up,
            "zcu102_AD9680_device_clk": rate / 4 * up,
        }
    )
    system.converter.sample_clock = rate
    config = system.solve()
    assert config["jesd_AD9680"]["bit_clock"] == pytest.approx(25e9 / 3)
    system = build(zc706_AD9680_ref_clk=250e6 * up, vcxo=None)
    system.fpga.setup_by_dev_kit_name("zc706")
    system.clock.rates = {
        "AD9680_ref_clk": 1e9,
        "AD9680_sysref": 7_812_500,
        "zc706_AD9680_ref_clk": 250e6 * up,
        "zc706_AD9680_device_clk": 250e6,
    }
    assert system.solve()


# -- the rest of the system -------------------------------------------------


def test_clocks_nobody_asks_for_need_no_rate():
    system = build(
        {"AD9680_ref_clk": 1e9, "zcu102_AD9680_ref_clk": 250e6, "spare": 1e6}
    )
    system.converter.sysref_source = "fabric"
    system.fpga.device_clock_source = "link_clock"
    config = system.solve()
    assert set(config["clock"]["output_clocks"]) == {
        "AD9680_ref_clk",
        "zcu102_AD9680_ref_clk",
    }
    assert config["fpga_AD9680"]["sysref_rate"] == 250e6 / 128


def test_a_pll_on_one_of_the_clocks():
    # The ADF4371 makes 1 GHz of 125 MHz
    system = build({**without("AD9680_ref_clk"), "adf4371_ref_clk": 125e6})
    system.add_pll_inline("adf4371", system.clock, system.converter)
    config = system.solve()
    assert config["clock"]["output_clocks"]["adf4371_ref_clk"]["rate"] == 125e6
    made = config["clock_ext_pll_adf4371"]["output_clocks"]
    assert made["AD9680_ref_clk_from_ext_pll"]["rate"] == 1e9


def test_a_sysref_pll_makes_what_the_source_does_not():
    system = build(without("AD9680_sysref"))
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)
    config = system.solve()
    made = config["clock_ext_pll_sysref_adf4030"]["output_clocks"]
    ratio = 31.25e6 / made["AD9680_sysref"]["rate"]
    assert ratio == pytest.approx(round(ratio), rel=1e-6)


def test_a_search_for_the_highest_rate_on_given_clocks():
    # The clocks leave one rate. The clock object itself is not touched
    skip_solver("CPLEX")
    fpga, clock = adijif.xilinx(), adijif.fixed_clock()
    fpga.setup_by_dev_kit_name("zc706")
    rates = {
        name.replace("zcu102", "zc706"): rate for name, rate in RATES.items()
    }
    clock.rates = rates

    def search():
        return find_extreme_rate(
            adijif.ad9680(), fpga=fpga, clock=clock, mode="136"
        )

    best = search()
    assert (best["sample_clock"], best["bit_clock"]) == (1e9, 10e9)
    assert clock.rates == rates
    clock.rates = {"AD9680_ref_clk": 1e9, "AD9680_sysref": 7_812_500}
    with pytest.raises(ValueError, match="no rate for zc706_AD9680_ref_clk"):
        search()
    with pytest.raises(ValueError, match="vcxo is required"):
        find_extreme_rate(adijif.ad9680(), fpga=fpga, clock=adijif.hmc7044())


def test_a_part_with_two_links():
    skip_solver("CPLEX")
    system = adijif.system("adrv9009", "fixed_clock", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    # Both links: 122.88 MSPS, F 4, K 32, LMFC 3.84 MHz
    lmfc = {
        name: getattr(system.converter, name).multiframe_clock
        for name in ("adc", "dac")
    }
    reference = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    reference.fpga.setup_by_dev_kit_name("zcu102")
    reference.fpga.ref_clock_constraint = "Unconstrained"
    clocks = reference.solve()["clock"]["output_clocks"]
    # What a clock chip makes for the same parts, given as it is
    system.clock.rates = {
        name: output["rate"] for name, output in clocks.items()
    }
    found = system.solve()["clock"]["output_clocks"]
    assert set(found) == set(clocks)
    for name, rate in lmfc.items():
        ratio = rate / found[f"{name}_sysref"]["rate"]
        assert ratio == pytest.approx(round(ratio))


def test_constraints_on_a_clock_that_is_given():
    system = build()
    assert system.solve({"AD9680_ref_clk": 1e9})
    with pytest.raises(ValueError, match="no solver changes"):
        build().solve({"AD9680_fpga_ref_clk": 125e6})


def test_gekko_needs_no_solver_for_the_clocks():
    # A system on GEKKO has no Xilinx FPGA, whatever clocks it
    with pytest.raises(Exception, match="Gekko solver not supported"):
        build(solver="gekko").solve()
    clock = adijif.fixed_clock(solver="gekko")
    clock.rates = {"a": 1e9, "b": 100e6}
    clock.set_requested_clocks(None, [1e9, 100e6], ["a", "b"])
    clock.solve()
    assert clock.get_config()["output_clocks"]["b"]["rate"] == 100e6


# -- after a solve ----------------------------------------------------------


def test_a_changed_rate_is_compared_again():
    system = build()
    system.solve()
    model = system.model
    assert system.solve() and system.model is model
    system.clock.rates = {**RATES, "AD9680_sysref": 15.625e6}
    with pytest.raises(RuntimeError, match="rates"):
        system.do_solve()
    config = system.solve()
    assert system.model is not model
    assert config["clock"]["output_clocks"]["AD9680_sysref"]["rate"] == 15.625e6


def test_the_checks_after_the_solve_hold_the_rates():
    system = build()
    config = system.solve()
    system.verify_solution(config)
    wrong = copy.deepcopy(config)
    wrong["clock"]["output_clocks"]["AD9680_ref_clk"]["rate"] = 2e9
    wrong["clock"]["output_clocks"]["AD9680_sysref"]["rate"] = 7e6
    with pytest.raises(SolutionVerificationError) as error:
        system.verify_solution(wrong)
    assert "the rate is given" in str(error.value)
    assert "SYSREF divides the multiframe clock" in str(error.value)


# -- on its own and in lists ------------------------------------------------


def test_the_source_alone():
    clock = adijif.fixed_clock()
    with pytest.raises(Exception, match="set_requested_clocks"):
        clock.get_config()
    with pytest.raises(Exception, match="No solution to draw"):
        clock.draw()
    clock.rates = {"a": 100e6}
    with pytest.raises(ValueError, match="needs 125000000"):
        clock.set_requested_clocks(None, [125e6], ["a"])
    with pytest.raises(Exception, match="not the same size"):
        clock.set_requested_clocks(None, [125e6], [])
    clock.set_requested_clocks(50e6, [100e6], ["a"])
    clock.solve()
    assert clock.get_config() == {
        "vcxo": 50e6,
        "output_clocks": {"a": {"rate": 100e6, "divider": None}},
    }
    assert "FIXED_CLOCK" in clock.draw()
    for search in (clock.find_dividers, clock.list_available_references):
        with pytest.raises(ValueError, match="no dividers"):
            search()


@pytest.mark.parametrize("vcxo", [None, 100e6])
def test_a_system_is_drawn_and_exported(vcxo):
    system = build(vcxo=vcxo)
    solution = system.solve()
    assert "FIXED_CLOCK" in system.draw(solution)
    contract = system.export_config(format="adi.jif-dt", solution=solution)
    found = {
        clock.id: (clock.rate_hz, clock.divider, clock.source)
        for clock in contract.clock_requirements
    }
    assert found == {
        "ad9680.device-clock": (1_000_000_000, None, "fixed_clock"),
        "ad9680.sysref": (7_812_500, None, "fixed_clock"),
        "ad9680.fpga-ref": (250_000_000, None, "fixed_clock"),
        "ad9680.fpga-link": (250_000_000, None, "fixed_clock"),
    }


def test_the_name_is_no_part_of_the_lists():
    from adijif.clocks import supported_parts

    assert "fixed_clock" not in supported_parts
    found = agent_api.list_components("clock")
    assert "FIXED_CLOCK" not in found["components"]
    assert found["sources"] == ["FIXED_CLOCK"]


def test_an_agent_gives_the_rates():
    skip_solver("CPLEX")
    config = {
        "conv": "AD9680",
        "clk": "FIXED_CLOCK",
        "fpga": "XILINX",
        "converter_properties": {"sample_clock": 1e9, "decimation": 1},
        "clock_properties": {
            "rates": {
                name.replace("zcu102", "Xilinx-FPGA"): rate
                for name, rate in RATES.items()
            }
        },
        "fpga_properties": {
            "transceiver_type": "GTHE4",
            "fpga_family": "Zynq",
            "fpga_package": "FF",
            "speed_grade": -2,
            "ref_clock_min": 60e6,
            "ref_clock_max": 820e6,
            "max_serdes_lanes": 8,
        },
    }
    result = agent_api.solve_system(json.dumps(config))
    assert result.get("status") == "solved", result
    clock = result["solution"]["clock"]
    assert clock["output_clocks"]["AD9680_ref_clk"]["rate"] == 1e9
    assert "vcxo" not in clock
    # The default VCXO is one of a clock chip
    config.update(clk="HMC7044", vcxo=None, clock_properties={})
    result = agent_api.solve_system(json.dumps(config))
    assert "needs the rate of its VCXO" in result["error"]
