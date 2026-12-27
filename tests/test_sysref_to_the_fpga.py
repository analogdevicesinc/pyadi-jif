"""An output with SYSREF for the FPGA: ``fpga.request_sysref``.

The AD9680 runs M2 L4 F1 S1 K32 at 1 GSPS: LMFC 1 GHz / 32 = 31.25 MHz. The
ADRV9009 has M4 F8 S1 K32 at 122.88 MSPS on RX, LMFC 3.84 MHz, and S1 K32 at
245.76 MSPS on TX, LMFC 7.68 MHz.
"""

import copy
import math

import pytest

import adijif
from adijif.jif_dt import JifDtContract
from adijif.sys.verification import check_clock_chip_outputs, check_fpga_sysref

from .common import skip_solver


def ad9680(clock="hmc7044", request=True, vcxo=125e6):
    skip_solver("CPLEX")
    system = adijif.system("ad9680", clock, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.set_quick_configuration_mode(str(0x88))
    system.fpga.request_sysref = request
    return system


def adrv9009(clock="ad9528", request=True):
    skip_solver("CPLEX")
    system = adijif.system(
        "adrv9009", clock, "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.request_sysref = request
    return system


def sysrefs(section):
    """Rates of the SYSREF outputs of the clock chip or a PLL."""
    return {
        name: output["rate"]
        for name, output in section["output_clocks"].items()
        if name.endswith("_sysref")
    }


PLL = "clock_ext_pll_sysref_adf4030"

# -- the clock chip makes it ------------------------------------------------


def test_the_fpga_gets_no_sysref_by_default():
    system = ad9680(request=False)
    assert adijif.xilinx().request_sysref is False
    assert sysrefs(system.solve()["clock"]).keys() == {"AD9680_sysref"}
    assert "fpga_sysref" not in system.initialize()


@pytest.mark.parametrize(
    "clock", ["hmc7044", "ad9523_1", "ad9528", "ltc6952", "ltc6953", "ad9516"]
)
def test_the_fpga_gets_the_sysref_of_the_link(clock):
    system = ad9680(
        clock, vcxo=2e9 if clock in ("ltc6953", "ad9516") else 125e6
    )
    config = system.solve({"fpga_sysref": 31.25e6 / 4})
    assert sysrefs(config["clock"]) == {
        "AD9680_sysref": 7.8125e6,
        "zcu102_sysref": 7.8125e6,
    }


def test_the_ad9528_makes_it_with_the_one_k():
    # The generator divides VCXO / R1 by 2 * K. 3.84 MHz is the highest rate
    # that divides both LMFCs: 122.88 MHz / (2 * 16).
    config = adrv9009().solve()["clock"]
    assert sysrefs(config) == {
        "adc_sysref": 3.84e6,
        "dac_sysref": 3.84e6,
        "zcu102_sysref": 3.84e6,
    }
    assert config["r1"] * config["k"] == 16
    output = config["output_clocks"]["zcu102_sysref"]
    assert output["source"] == "sysref_generator"
    assert output["k_divider"] == config["k"]


def test_the_ad9528_makes_it_with_a_channel_divider():
    system = adrv9009()
    system.clock.sysref_from = "channel_divider"
    system.clock.sysref = 3.84e6
    config = system.solve()
    assert set(sysrefs(config["clock"]).values()) == {3.84e6}
    config["clock"]["output_clocks"]["zcu102_sysref"]["rate"] = 1.92e6
    found = check_clock_chip_outputs(system, config)
    assert {v.clock for v in found} == {"zcu102_sysref"}
    assert any("clock.sysref asks" in v.rule for v in found)


def test_all_links_then_have_one_rate():
    # Without it each link has a rate of its own
    rates = {"adc_sysref": 1.92e6, "dac_sysref": 3.84e6}
    system = adrv9009("hmc7044", request=False)
    assert sysrefs(system.solve(rates)["clock"]) == rates
    system = adrv9009("hmc7044")
    with pytest.raises(Exception, match="No solution found"):
        system.solve(rates)
    system = adrv9009("hmc7044")
    config = system.solve({"adc_sysref": 1.92e6})
    assert set(sysrefs(config["clock"]).values()) == {1.92e6}


def test_two_converters_and_a_link_without_sysref():
    skip_solver("CPLEX")
    system = adijif.system(["ad9680", "ad9144"], "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.request_sysref = True
    for converter in system.converter:
        converter.sample_clock = 1e9
    # AD9680 LMFC 31.25 MHz; the AD9144 has the LMFC of its own mode
    rates = sysrefs(system.solve()["clock"])
    assert rates.keys() == {"AD9680_sysref", "AD9144_sysref", "zcu102_sysref"}
    assert len(set(rates.values())) == 1
    system.converter[1].sysref_source = "none"
    config = system.solve({"AD9680_sysref": 31.25e6})
    assert sysrefs(config["clock"]) == {
        "AD9680_sysref": 31.25e6,
        "zcu102_sysref": 31.25e6,
    }


def test_given_rates():
    system = ad9680("fixed_clock", vcxo=None)
    rates = {
        "AD9680_ref_clk": 1e9,
        "AD9680_sysref": 7.8125e6,
        "zcu102_AD9680_ref_clk": 250e6,
        "zcu102_AD9680_device_clk": 250e6,
    }
    system.clock.rates = rates
    with pytest.raises(ValueError, match="no rate for zcu102_sysref"):
        system.solve()
    system.clock.rates = {**rates, "zcu102_sysref": 3.90625e6}
    with pytest.raises(
        ValueError, match="zcu102_sysref has a rate of 3906250 Hz.*7812500"
    ):
        system.solve()
    system.clock.rates = {**rates, "zcu102_sysref": 7.8125e6}
    assert sysrefs(system.solve()["clock"])["zcu102_sysref"] == 7.8125e6


# -- a SYSREF PLL makes it --------------------------------------------------


def test_a_pll_for_the_converter_and_the_fpga():
    system = ad9680(request=False)
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)
    # As it always was: the solution lists the output of the converter
    config = system.solve()
    assert sysrefs(config[PLL]).keys() == {"AD9680_sysref"}
    system.fpga.request_sysref = True
    system.plls_sysref[0].o = 80
    config = system.solve()
    assert sysrefs(config[PLL]) == {
        "AD9680_sysref": 31.25e6,
        "zcu102_sysref": 31.25e6,
    }
    assert sysrefs(config["clock"]) == {}
    # The LMFC itself is the only LMFC / n^2 with a VCO of 2.375 to 2.625 GHz
    assert config[PLL]["vco"] == 31.25e6 * 80 == 125e6 * 20


@pytest.mark.parametrize("request_sysref", [False, True])
def test_a_pll_for_the_fpga_alone(request_sysref):
    # This ended in "set_requested_clocks must be called before get_config"
    system = ad9680(request=request_sysref)
    system.add_pll_sysref("adf4030", 125e6, None, system.fpga)
    system.plls_sysref[0].o = 320
    config = system.solve()
    # LMFC / 2^2, for a VCO of 2.375 to 2.625 GHz
    assert sysrefs(config["clock"]) == {"AD9680_sysref": 7.8125e6}
    assert sysrefs(config[PLL]) == {"zcu102_sysref": 7.8125e6}
    assert config[PLL]["vco"] == 7.8125e6 * 320 == 125e6 * 20


def test_a_pll_added_before_the_board_is_chosen():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
    system.add_pll_sysref("adf4030", 125e6, fpga=system.fpga)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    assert list(sysrefs(system.solve()[PLL])) == ["zcu102_sysref"]


def test_a_pll_for_the_converter_alone_leaves_the_fpga_to_the_clock_chip():
    system = adrv9009()
    system.add_pll_sysref("adf4030", 122.88e6, system.converter)
    config = system.solve({"adc_sysref": 1.92e6})
    assert sysrefs(config["clock"]) == {"zcu102_sysref": 1.92e6}
    assert sysrefs(config[PLL]) == {"adc_sysref": 1.92e6, "dac_sysref": 1.92e6}


def test_two_plls_for_the_fpga_are_refused():
    system = ad9680()
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)
    system.add_pll_sysref("adf4030", 125e6, None, system.fpga)
    with pytest.raises(ValueError, match="attached to several SYSREF PLLs"):
        system.solve()


# -- what is refused --------------------------------------------------------


@pytest.mark.parametrize("source", ["none", "fabric"])
@pytest.mark.parametrize("pll", [False, True])
def test_no_link_has_a_rate_for_it(source, pll):
    system = ad9680(request=not pll)
    if pll:
        system.add_pll_sysref("adf4030", 125e6, None, system.fpga)
    system.converter.sysref_source = source
    who = "The SYSREF PLL adf4030 makes only" if pll else "fpga.request_sysref"
    with pytest.raises(ValueError) as info:
        system.solve()
    assert who in str(info.value)
    assert f"sysref_source is '{source}' for AD9680" in str(info.value)


def test_not_without_the_fpga():
    system = ad9680()
    system.enable_fpga_clocks = False
    with pytest.raises(ValueError, match="enable_fpga_clocks is off"):
        system.solve()


# -- a change after a solve -------------------------------------------------


def test_a_change_rebuilds_the_model():
    system = ad9680(request=False)
    before = system.solve()
    system.fpga.request_sysref = True
    assert "zcu102_sysref" in system.solve()["clock"]["output_clocks"]
    system.fpga.request_sysref = False
    assert system.solve()["clock"] == before["clock"]
    system.initialize()
    system.fpga.request_sysref = True
    with pytest.raises(RuntimeError, match="request_sysref"):
        system.do_solve()


def test_the_name_in_a_solution_is_taken_for_a_constraint():
    system = ad9680()
    system.strict_clock_constraints = True
    config = system.solve({"zcu102_sysref": 7.8125e6})
    assert sysrefs(config["clock"])["AD9680_sysref"] == 7.8125e6


# -- the checks after a solve -----------------------------------------------


def test_the_checks_know_the_output():
    system = ad9680()
    config = system.solve({"AD9680_sysref": 7.8125e6})
    assert check_fpga_sysref(system, config) == []
    wrong = copy.deepcopy(config)
    wrong["clock"]["output_clocks"]["zcu102_sysref"]["rate"] = 15.625e6
    (found,) = check_fpga_sysref(system, wrong)
    assert (found.clock, found.expected) == ("zcu102_sysref", 7.8125e6)
    assert "has the rate of AD9680_sysref" in found.rule
    # A rate that the LMFC of 31.25 MHz is no multiple of: 2 is nearest
    wrong["clock"]["output_clocks"]["zcu102_sysref"]["rate"] = 12.5e6
    _, found = check_fpga_sysref(system, wrong)
    assert found.expected == 31.25e6 / 2
    assert "divides the multiframe clock of AD9680" in found.rule
    del wrong["clock"]["output_clocks"]["zcu102_sysref"]
    (found,) = check_fpga_sysref(system, wrong)
    assert math.isnan(found.actual)


# -- what reads a solution --------------------------------------------------


@pytest.mark.parametrize("pll", [False, True])
def test_the_drawing_has_it_at_the_link_layer(pll):
    system = ad9680()
    if pll:
        system.add_pll_sysref("adf4030", 125e6, None, system.fpga)
    config = system.solve()
    # The node of the output is gone: what it goes to takes its place
    assert "zcu102_sysref" not in system.draw(config)


def test_the_contract_does_not_call_it_a_sysref_of_the_converter():
    system = ad9680()
    config = system.solve({"AD9680_sysref": 7.8125e6})
    contract = JifDtContract.from_system_solution(system, config)
    found = {need.id: need for need in contract.clock_requirements}
    assert len(found) == len(contract.clock_requirements) == 5
    assert found["ad9680.sysref"].role == "converter-sysref"
    need = found["ad9680.fpga-sysref"]
    assert (need.role, need.sink) == ("other", "zcu102")
    assert need.rate_hz == 7_812_500
