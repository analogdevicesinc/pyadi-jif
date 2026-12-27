"""A converter that runs on a clock from outside: ``external_clock``.

It takes the place of an inline PLL, has one rate that is given, and
nothing to solve.
"""

import json

import pytest

import adijif
from adijif import agent_api
from adijif.sys.verification import SolutionVerificationError

from .common import skip_solver

CLOCK = "AD9680_ref_clk_from_ext_pll"
SECTION = "clock_ext_pll_external_clock"


def build(rate=1e9, solver="CPLEX", part="ad9680"):
    """AD9680 at 1 GSPS on a clock from outside, HMC7044 for the rest."""
    skip_solver(solver)
    system = adijif.system(part, "hmc7044", "xilinx", 125e6, solver=solver)
    system.fpga.setup_by_dev_kit_name("zc706")
    if part == "ad9680":
        system.converter.sample_clock = 1e9
        system.converter.decimation = 1
        system.converter.set_quick_configuration_mode(str(0x88))
        system.converter.K = 32
    system.add_pll_inline("external_clock", rate, system.converter)
    return system


def test_the_converter_runs_on_the_clock_and_the_chip_makes_the_rest():
    config = build().solve()
    assert config[SECTION] == {
        "output_clocks": {CLOCK: {"rate": 1_000_000_000, "divider": None}}
    }
    outputs = config["clock"]["output_clocks"]
    # No output of the clock chip for the converter, and no reference for a
    # PLL that is none
    assert set(outputs) == {
        "AD9680_sysref",
        "zc706_AD9680_ref_clk",
        "zc706_AD9680_device_clk",
    }
    # 1 GSPS * M 2 * Np 16 * 10/8 / L 4 = 10 Gbps, link clock 250 MHz
    assert outputs["zc706_AD9680_device_clk"]["rate"] == 250e6


def test_a_rate_no_clock_chip_makes():
    # 12 GHz into an AD9081 with its PLL off: 250 MSPS * 48 and * 16
    skip_solver("CPLEX")
    system = adijif.system("ad9081", "hmc7044", "xilinx", 100e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter
    part.clocking_option = "direct"
    part.adc.set_quick_configuration_mode("10.0", "jesd204c")
    part.dac.set_quick_configuration_mode("9", "jesd204c")
    part.adc.sample_clock = part.dac.sample_clock = 250e6
    part.adc.datapath.cddc_decimations = [4] * 4
    part.adc.datapath.fddc_decimations = [4] * 8
    part.adc.datapath.fddc_enabled = [True] * 8
    part.dac.datapath.cduc_interpolation = 12
    part.dac.datapath.fduc_interpolation = 4
    part.dac.datapath.fduc_enabled = [True] * 8
    system.add_pll_inline("external_clock", 12e9, part)
    config = system.solve()
    clock = config[SECTION]["output_clocks"]["AD9081_ref_clk_from_ext_pll"]
    assert clock["rate"] == 12e9
    assert config["converter"]["clocking_option"] == "direct"
    assert "AD9081_ref_clk" not in config["clock"]["output_clocks"]

    # The on-chip PLL takes a rate as well: 12 GHz from 500 MHz
    part.clocking_option = "integrated_pll"
    system._model_reset()
    system.plls[0].rate = 500e6
    pll = system.solve()["converter"]["pll_config"]
    assert 500e6 * pll["m_vco"] * pll["n_vco"] / (pll["r"] * pll["d"]) == 12e9


def test_a_rate_the_converter_does_not_need_is_named():
    with pytest.raises(ValueError) as error:
        build(rate=983.04e6).solve()
    message = str(error.value)
    assert CLOCK in message
    assert "983040000" in message
    assert "1000000000" in message


def test_the_noise_of_the_arithmetic_is_no_other_rate():
    system = build(rate=1e9 / 3 * (1 + 1e-15))
    system.converter.sample_clock = 1e9 / 3
    system.fpga.ref_clock_constraint = "Unconstrained"
    config = system.solve()
    assert config[SECTION]["output_clocks"][CLOCK]["rate"] == pytest.approx(
        1e9 / 3
    )


def test_a_changed_rate_is_solved_for():
    system = build()
    system.solve()
    system.plls[0].rate = 500e6
    with pytest.raises(RuntimeError, match="external_clock.rate of AD9680"):
        system.do_solve()
    with pytest.raises(ValueError, match="500000000 Hz"):
        system.solve()
    system.converter.sample_clock = 500e6
    config = system.solve()
    assert config[SECTION]["output_clocks"][CLOCK]["rate"] == 500e6


@pytest.mark.parametrize(
    "rate", [0, -1e9, float("nan"), float("inf"), None, True, "1e9"]
)
def test_a_rate_is_one_positive_number(rate):
    system = build()
    with pytest.raises(ValueError, match="one rate in hertz"):
        system.plls[0].rate = rate
    with pytest.raises(ValueError, match="one rate in hertz"):
        system.add_pll_inline("external_clock", rate, system.converter)
    assert len(system.plls) == 1


def test_it_has_no_reference_and_nothing_to_choose():
    system = build()
    for reference in (system.clock, adijif.types.range(1, 2, 1, "clock")):
        with pytest.raises(ValueError, match="comes from outside"):
            system.add_pll_inline("external_clock", reference, system.converter)
    assert len(system.plls) == 1


def test_it_makes_no_sysref():
    system = build()
    with pytest.raises(ValueError, match="makes no SYSREF"):
        system.add_pll_sysref("external_clock", 1e6, system.converter)
    assert system.plls_sysref == []


def test_constraints_on_a_clock_whose_rate_is_given():
    system = build()
    clocks = system.initialize()
    clocks.constrain(CLOCK, range=(0.9e9, 1.1e9), persistent=True)
    clocks.constrain(CLOCK, equal_to=1e9)
    clocks.constrain(CLOCK, choices=[1e9, 2e9])
    for wrong in (
        {"min": 1.1e9},
        {"max": 0.9e9},
        {"choices": [2e9]},
        {"equal_to": 2e9, "replace": True},
    ):
        with pytest.raises(ValueError, match="no solver changes"):
            clocks.constrain(CLOCK, **wrong)
    system.do_solve()
    # The multiframe clock is 7.8125 MHz
    clocks.constrain("AD9680_sysref", min=1e9)
    with pytest.raises(Exception, match=f"No solution found.*{CLOCK}"):
        system.do_solve()
    system.clear_clock_constraints()
    system.do_solve()
    system._model_reset()
    system.solve()


def test_the_check_after_the_solve_holds_the_clock_to_its_rate():
    system = build()
    config = system.solve()
    config[SECTION]["output_clocks"][CLOCK]["rate"] = 2e9
    with pytest.raises(SolutionVerificationError, match="rate is given"):
        system.verify_solution(config)


def test_two_converters_have_a_clock_each():
    skip_solver("CPLEX")
    system = adijif.system(["ad9680", "ad9144"], "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zc706")
    adc, dac = system.converter
    adc.sample_clock = 1e9
    adc.decimation = 1
    adc.set_quick_configuration_mode(str(0x88))
    dac.clocking_option = "direct"
    dac.sample_clock = 1e9
    dac.interpolation = 1
    dac.set_quick_configuration_mode("4")
    system.add_pll_inline("external_clock", 1e9, adc)
    system.add_pll_inline("external_clock", 1e9, dac)
    config = system.solve()
    assert set(config[SECTION]["output_clocks"]) == {
        "AD9680_ref_clk_from_ext_pll",
        "AD9144_ref_clk_from_ext_pll",
    }
    system.plls[0].rate = 2e9
    with pytest.raises(RuntimeError, match="rate of AD9680"):
        system.do_solve()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_a_system_with_the_clock_is_drawn(theme):
    system = build()
    diagram = system.draw(system.solve(), theme=theme)
    assert diagram


def test_an_ad9144_on_the_clock_is_drawn():
    skip_solver("CPLEX")
    system = adijif.system("ad9144", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zc706")
    system.converter.clocking_option = "direct"
    system.converter.sample_clock = 1e9
    system.converter.interpolation = 1
    system.converter.set_quick_configuration_mode("4")
    system.add_pll_inline("external_clock", 1e9, system.converter)
    assert system.draw(system.solve())


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
def test_the_clock_alone(solver):
    skip_solver(solver)
    clock = adijif.external_clock(solver=solver)
    assert clock.rate is None
    clock.set_requested_clocks(1e9, 1e9)
    clock.solve()
    assert clock.get_config()["output_clocks"]["rf_out"]["rate"] == 1e9
    assert clock.draw()
    with pytest.raises(ValueError, match="needs 2000000000"):
        clock.set_requested_clocks(1e9, 2e9)


def test_gekko_compares_a_given_rate_without_an_equation():
    # A GEKKO equation needs a variable, and a rate of a converter that is
    # clocked directly is a number
    skip_solver("gekko")
    link = adijif.ad9680(solver="gekko")
    link.sample_clock = 1e9
    link.decimation = 1
    clock = adijif.external_clock(link.model, solver="gekko")
    clock.setup_constraints(1e9)
    rate = clock.request_clock_constraint(CLOCK)
    before = len(link.model._equations)
    link._connect_rates(rate, link.get_required_clocks()[0], CLOCK)
    link._add_equation([rate <= 2e9])
    assert len(link.model._equations) == before
    with pytest.raises(ValueError, match="contradict"):
        link._add_equation([rate <= 1e6])
    variable = link.model.Var(integer=True, lb=1, ub=8, value=1)
    link._connect_rates(rate, variable * 250e6, CLOCK)
    assert len(link.model._equations) == before + 1


def test_the_contract_has_the_clock():
    system = build()
    contract = system.export_config(
        format="adi.jif-dt", solution=system.solve()
    )
    (clock,) = [
        clock
        for clock in contract.clock_requirements
        if clock.role == "converter-device"
    ]
    assert (clock.id, clock.rate_hz) == ("ad9680.device-clock", 1_000_000_000)
    assert (clock.source, clock.divider) == ("external_clock", None)
    assert len(contract.clock_requirements) == 4


def test_the_name_is_no_part_of_the_lists():
    from adijif.plls import supported_parts

    assert "external_clock" not in supported_parts
    assert agent_api.list_components("pll") == {
        "components": ["ADF4030", "ADF4371", "ADF4382"],
        "sources": ["EXTERNAL_CLOCK"],
    }
    assert set(agent_api.list_components("converter")) == {"components"}
    info = agent_api.get_component_info("pll", "EXTERNAL_CLOCK")
    assert "rate" in info["properties"]


def test_an_agent_gives_the_rate_with_the_clock():
    skip_solver("CPLEX")
    entry = {"type": "inline", "name": "EXTERNAL_CLOCK", "rate": 1e9}
    config = {
        "conv": "AD9680",
        "clk": "HMC7044",
        "fpga": "XILINX",
        "vcxo": {"type": "fixed", "value": 125e6},
        "converter_properties": {"sample_clock": 1e9, "decimation": 1},
        "fpga_properties": {
            "transceiver_type": "GTHE4",
            "fpga_family": "Zynq",
            "fpga_package": "FF",
            "speed_grade": -2,
            "ref_clock_min": 60e6,
            "ref_clock_max": 820e6,
            "max_serdes_lanes": 8,
        },
        "pll_configurations": [entry],
    }
    result = agent_api.solve_system(json.dumps(config))
    assert result.get("status") == "solved", result
    outputs = result["solution"][SECTION]["output_clocks"]
    assert outputs[CLOCK]["rate"] == 1e9
    del entry["rate"]
    result = agent_api.solve_system(json.dumps(config))
    assert "requires a 'rate'" in result["error"]
    entry.update(name="ADF4371", rate=1e9)
    result = agent_api.solve_system(json.dumps(config))
    assert "'rate' is for a clock from outside" in result["error"]
