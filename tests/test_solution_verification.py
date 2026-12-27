"""Post-solve verification: a returned solution must obey the clock rules.

IBM CP Optimizer can report a solution for a model that holds two different
equalities on the same float expression. In pyadi-jif this happens when a
clock is pinned on top of a built-in rule, for example the default
``ref_clock_constraint = "CORE_CLOCK"`` (FPGA reference == lane rate / 40)
plus a pin of the same reference to another rate. Engine-level reproduction
with docplex 2.32.264, kept here for reference::

    expr = 100000000 / r2 * n2 / od        # r2, n2, od integer variables
    model.add(expr == 250e6)
    model.add(expr == 500e6)               # solve: "Feasible", expr = 500e6
    # the same two lines in the other order: "Infeasible"
"""

import copy

import pytest

import adijif
from adijif.sys.verification import (
    DEFAULT_CHECKS,
    check_clock_chip_outputs,
    check_converter_clock_tree,
    check_fpga_device_clock,
    check_fpga_link_size,
    check_fpga_pll_dividers,
    check_fpga_pll_rates,
    check_fpga_reference_rule,
    check_fpga_shared_quads,
    check_fpga_sysref,
    check_given_rates,
    check_user_clock_constraints,
)

from .common import skip_solver


def _daq2(clock_chip="ad9523_1", kit="zc706"):
    sys = adijif.system("ad9680", clock_chip, "xilinx", 125e6)
    sys.fpga.setup_by_dev_kit_name(kit)
    sys.converter.sample_clock = 1e9
    sys.converter.decimation = 1
    sys.converter.L = 4
    sys.converter.M = 2
    sys.converter.N = 14
    sys.converter.Np = 16
    sys.converter.K = 32
    sys.converter.F = 1
    return sys


def _ad9081_zcu102():
    sys = adijif.system("ad9081", "hmc7044", "xilinx", 100e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.converter.clocking_option = "integrated_pll"
    sys.converter.adc.sample_clock = 4000000000 // (4 * 4)
    sys.converter.dac.sample_clock = 12000000000 // (8 * 6)
    sys.converter.adc.datapath.cddc_decimations = [4, 4, 4, 4]
    sys.converter.dac.datapath.cduc_interpolation = 8
    sys.converter.adc.datapath.fddc_decimations = [4] * 8
    sys.converter.adc.datapath.fddc_enabled = [True] * 8
    sys.converter.dac.datapath.fduc_interpolation = 6
    sys.converter.dac.datapath.fduc_enabled = [True] * 8
    sys.converter.dac.set_quick_configuration_mode("9", "jesd204b")
    sys.converter.adc.set_quick_configuration_mode("10.0", "jesd204b")
    return sys


def _assert_no_bogus_solution(sys):
    """A pin that contradicts a built-in rule must never come back solved.

    The engine may either report the model infeasible or return a solution
    that breaks one of the equalities. Only the second case needs the
    verification pass, and it must name the clock and both rates.
    """
    with pytest.raises(Exception) as excinfo:  # noqa: B017, PT011
        sys.do_solve()
    if isinstance(excinfo.value, adijif.SolutionVerificationError):
        return excinfo.value
    assert "No solution found" in str(excinfo.value)
    return None


def test_default_checks_cover_pins_chip_arithmetic_and_fpga_rule():
    assert DEFAULT_CHECKS == [
        check_user_clock_constraints,
        check_given_rates,
        check_clock_chip_outputs,
        check_converter_clock_tree,
        check_fpga_reference_rule,
        check_fpga_device_clock,
        check_fpga_sysref,
        check_fpga_link_size,
        check_fpga_pll_dividers,
        check_fpga_pll_rates,
        check_fpga_shared_quads,
    ]
    sys = _daq2()
    assert sys.solution_checks == DEFAULT_CHECKS
    assert sys.solution_checks is not DEFAULT_CHECKS


def test_ad9081_zcu102_pin_against_core_clock_is_not_returned():
    """Notes recipe: lane rate 10 Gbps, so CORE_CLOCK asks for 250 MHz."""
    skip_solver("CPLEX")
    sys = _ad9081_zcu102()
    assert sys.fpga.ref_clock_constraint == "CORE_CLOCK"
    clocks = sys.initialize()
    clocks.constrain("adc_fpga_ref_clk", equal_to=500e6)
    clocks.constrain("dac_fpga_ref_clk", equal_to=500e6)

    err = _assert_no_bogus_solution(sys)

    if err is not None:
        message = str(err)
        assert "zcu102_adc_ref_clk" in message
        assert "zcu102_dac_ref_clk" in message
        assert "250000000.0" in message
        assert "500000000.0" in message
        assert {v.clock for v in err.violations} == {
            "zcu102_adc_ref_clk",
            "zcu102_dac_ref_clk",
        }


@pytest.mark.parametrize("clock_chip", ["ad9523_1", "hmc7044"])
def test_ad9680_pin_against_core_clock_is_not_returned(clock_chip):
    skip_solver("CPLEX")
    sys = _daq2(clock_chip)
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", equal_to=500e6)

    err = _assert_no_bogus_solution(sys)

    if err is not None:
        assert "zc706_AD9680_ref_clk" in str(err)
        for violation in err.violations:
            assert violation.expected == 250e6
            assert violation.actual == 500e6


def test_pin_that_agrees_with_core_clock_solves():
    skip_solver("CPLEX")
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", equal_to=250e6)

    cfg = sys.do_solve()

    out = cfg["clock"]["output_clocks"]
    assert out["zc706_AD9680_ref_clk"]["rate"] == 250e6


def test_unconstrained_reference_can_be_pinned_off_the_link_clock():
    """The documented way to use a reference that is not lane rate / 40."""
    skip_solver("CPLEX")
    sys = _daq2("hmc7044", "zcu102")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", equal_to=500e6)

    cfg = sys.do_solve()

    out = cfg["clock"]["output_clocks"]
    assert out["zcu102_AD9680_ref_clk"]["rate"] == 500e6
    assert cfg["fpga_AD9680"]["out_clk_select"] == "XCVR_PROGDIV_CLK"


def test_user_equality_is_checked_against_the_returned_rate():
    skip_solver("CPLEX")
    sys = _daq2()
    cfg = sys.solve(
        constrain=lambda c: c.constrain("AD9680_sysref", equal_to=7.8125e6)
    )
    assert cfg["clock"]["output_clocks"]["AD9680_sysref"]["rate"] == 7.8125e6
    sys.verify_solution(cfg)

    bad = copy.deepcopy(cfg)
    bad["clock"]["output_clocks"]["AD9680_sysref"]["rate"] = 15.625e6
    with pytest.raises(adijif.SolutionVerificationError) as excinfo:
        sys.verify_solution(bad)

    (violation,) = [
        v for v in excinfo.value.violations if v.rule == "user clock constraint"
    ]
    assert violation.clock == "AD9680_sysref"
    assert violation.expected == 7.8125e6
    assert violation.actual == 15.625e6
    assert (
        "AD9680_sysref: expected == 7812500.0 Hz, got 15625000.0 Hz "
        "(user clock constraint)"
    ) in str(excinfo.value)


def test_constraints_passed_to_solve_are_checked():
    skip_solver("CPLEX")
    sys = _daq2()
    cfg = sys.solve({"AD9680_sysref": {"rate": 7.8125e6}})

    bad = copy.deepcopy(cfg)
    bad["clock"]["output_clocks"]["AD9680_sysref"]["rate"] = 15.625e6
    violations = check_user_clock_constraints(sys, bad)

    assert [v.clock for v in violations] == ["AD9680_sysref"]


def test_user_bounds_and_choices_are_checked():
    skip_solver("CPLEX")
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", range=(200e6, 300e6))
    clocks.constrain("AD9680_sysref", choices=[7.8125e6, 1.953125e6])
    cfg = sys.do_solve()
    assert check_user_clock_constraints(sys, cfg) == []

    bad = copy.deepcopy(cfg)
    out = bad["clock"]["output_clocks"]
    out["zc706_AD9680_ref_clk"]["rate"] = 500e6
    out["AD9680_sysref"]["rate"] = 31.25e6
    violations = check_user_clock_constraints(sys, bad)

    assert {(v.clock, v.relation) for v in violations} == {
        ("AD9680_fpga_ref_clk (zc706_AD9680_ref_clk)", "<="),
        ("AD9680_sysref", "in"),
    }


def test_equality_between_two_clocks_is_checked():
    skip_solver("CPLEX")
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", equal_to="AD9680_fpga_device_clk")
    cfg = sys.do_solve()
    assert check_user_clock_constraints(sys, cfg) == []

    bad = copy.deepcopy(cfg)
    bad["clock"]["output_clocks"]["zc706_AD9680_device_clk"]["rate"] = 125e6
    violations = check_user_clock_constraints(sys, bad)

    assert len(violations) == 1
    assert violations[0].expected == 125e6
    assert violations[0].actual == 250e6


def test_one_hertz_tolerance():
    skip_solver("CPLEX")
    sys = _daq2()
    cfg = sys.solve({"AD9680_sysref": 7.8125e6})
    out = cfg["clock"]["output_clocks"]["AD9680_sysref"]

    out["rate"] = 7.8125e6 + 1
    assert check_user_clock_constraints(sys, cfg) == []
    out["rate"] = 7.8125e6 + 1.5
    assert len(check_user_clock_constraints(sys, cfg)) == 1


def test_pins_on_clocks_from_external_plls_are_checked():
    """The converter clock and SYSREF here come from PLLs, not the chip."""
    skip_solver("CPLEX")
    vcxo = 125e6
    sys = adijif.system("ad9084_rx", "hmc7044", "xilinx", vcxo, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("vcu118")
    sys.converter.sample_clock = int(20e9) / 8
    sys.converter.datapath.cddc_decimations = [4] * 4
    sys.converter.datapath.fddc_decimations = [2] * 8
    sys.converter.datapath.fddc_enabled = [True] * 8
    sys.converter.clocking_option = "direct"
    sys.add_pll_inline("adf4382", vcxo, sys.converter)
    sys.add_pll_sysref("adf4030", vcxo, sys.converter, sys.fpga)
    sys.clock.disable_objective("hmc7044.r2_min")

    clocks = sys.initialize()
    clocks.constrain("AD9084_RX_ref_clk_from_ext_pll", equal_to=20e9)
    # LEMC of mode 47, F = 1 and S = 1: 2.5 GSPS / K = 2.5 GHz / 256
    clocks.constrain("AD9084_RX_sysref", equal_to=9.765625e6)
    cfg = sys.do_solve()
    assert check_user_clock_constraints(sys, cfg) == []

    pll = cfg["clock_ext_pll_adf4382"]["output_clocks"]
    pll["AD9084_RX_ref_clk_from_ext_pll"]["rate"] += 5
    sysref = cfg["clock_ext_pll_sysref_adf4030"]["output_clocks"]
    sysref["AD9084_RX_sysref"]["rate"] += 5

    assert [v.clock for v in check_user_clock_constraints(sys, cfg)] == [
        "AD9084_RX_ref_clk_from_ext_pll",
        "AD9084_RX_sysref",
    ]


@pytest.mark.parametrize(
    "clock_chip", ["ad9523_1", "ad9528", "hmc7044", "ltc6952"]
)
def test_clock_chip_arithmetic_is_checked(clock_chip):
    skip_solver("CPLEX")
    sys = _daq2(clock_chip)
    cfg = sys.solve()
    assert check_clock_chip_outputs(sys, cfg) == []

    bad = copy.deepcopy(cfg)
    out = bad["clock"]["output_clocks"]["AD9680_sysref"]
    good_rate = out["rate"]
    # SYSREF of the AD9528 comes from its generator, which has a K divider
    key = "k_divider" if clock_chip == "ad9528" else "divider"
    out[key] = out[key] * 2
    with pytest.raises(adijif.SolutionVerificationError) as excinfo:
        sys.verify_solution(bad)

    (violation,) = excinfo.value.violations
    assert violation.clock == "AD9680_sysref"
    assert violation.expected == good_rate / 2
    assert violation.actual == good_rate


def test_sysref_of_a_pll_is_checked_against_the_multiframe_clock():
    # LMFC 31.25 MHz, and the ADF4030 makes it from 2.375 GHz
    skip_solver("CPLEX")
    sys = _daq2("hmc7044")
    sys.add_pll_sysref("adf4030", sys.clock, sys.converter, sys.fpga)
    cfg = sys.solve()
    assert check_clock_chip_outputs(sys, cfg) == []

    bad = copy.deepcopy(cfg)
    out = bad["clock_ext_pll_sysref_adf4030"]["output_clocks"]["AD9680_sysref"]
    out["rate"] = out["rate"] * 76 / 77
    with pytest.raises(adijif.SolutionVerificationError) as excinfo:
        sys.verify_solution(bad)
    (violation,) = excinfo.value.violations
    assert violation.clock == "AD9680_sysref"
    assert "divides the multiframe clock" in violation.rule


def _unequal_multiframes(rx, tx, clock="hmc7044"):
    """AD9081 whose DAC has half the multiframe clock of its ADC."""
    sys = adijif.system("ad9081", clock, "xilinx", 100e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("vcu118")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    part = sys.converter
    part.clocking_option = "integrated_pll"
    part.adc.sample_clock = part.dac.sample_clock = 500e6
    part.adc.datapath.cddc_decimations = [4] * 4
    part.adc.datapath.fddc_decimations = [2] * 8
    part.dac.datapath.cduc_interpolation = 12
    part.dac.datapath.fduc_interpolation = 2
    part.adc.set_quick_configuration_mode(rx, "jesd204b")
    part.dac.set_quick_configuration_mode(tx, "jesd204b")
    return sys


@pytest.mark.parametrize("rx, tx", [("13.0", "12"), ("19.0", "18")])
def test_a_sysref_pll_has_a_rate_for_every_link_of_a_part(rx, tx):
    # The PLL took a fraction of the first multiframe clock, which was the
    # double of the second one
    skip_solver("CPLEX")
    sys = _unequal_multiframes(rx, tx)
    sys.add_pll_sysref("adf4030", sys.clock, sys.converter, sys.fpga)
    slow, fast = sorted(link.multiframe_clock for link in sys._links())
    assert fast == 2 * slow
    cfg = sys.solve()
    outputs = cfg["clock_ext_pll_sysref_adf4030"]["output_clocks"]
    (rate,) = {out["rate"] for out in outputs.values()}
    assert slow / rate == pytest.approx(round(slow / rate), rel=1e-9)
    assert round(slow / rate) >= 1


def test_fpga_reference_rule_follows_reported_out_clk_select():
    skip_solver("CPLEX")
    sys = _daq2()
    cfg = sys.solve()
    assert cfg["fpga_AD9680"]["out_clk_select"] == "XCVR_REFCLK"
    assert check_fpga_reference_rule(sys, cfg) == []

    # XCVR_REFCLK_DIV2 needs twice the link clock, CORE_CLOCK the link clock
    div2 = copy.deepcopy(cfg)
    div2["fpga_AD9680"]["out_clk_select"] = "XCVR_REFCLK_DIV2"
    violations = check_fpga_reference_rule(sys, div2)
    assert [(v.expected, v.actual) for v in violations] == [(500e6, 250e6)]
    assert "XCVR_REFCLK_DIV2" in violations[0].rule

    # PROGDIV has no reference relation of its own
    progdiv = copy.deepcopy(cfg)
    progdiv["fpga_AD9680"]["out_clk_select"] = "XCVR_PROGDIV_CLK"
    assert check_fpga_reference_rule(sys, progdiv) == []

    # ... but CORE_CLOCK still holds the reference at the link clock
    progdiv["clock"]["output_clocks"]["zc706_AD9680_ref_clk"]["rate"] = 125e6
    violations = check_fpga_reference_rule(sys, progdiv)
    assert [(v.expected, v.actual) for v in violations] == [(250e6, 125e6)]
    assert "CORE_CLOCK" in violations[0].rule

    sys.fpga.ref_clock_constraint = "Unconstrained"
    assert check_fpga_reference_rule(sys, progdiv) == []


def test_checks_are_a_list_callers_can_extend_or_empty():
    skip_solver("CPLEX")
    sys = _daq2()
    seen = []

    def my_check(system, config):
        seen.append(config)
        return []

    sys.solution_checks.append(my_check)
    cfg = sys.solve()
    assert seen == [cfg]

    # No checks: the engine's answer is returned as it is
    sys = _daq2()
    sys.solution_checks = []
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", equal_to=500e6)
    try:
        sys.do_solve()
    except adijif.SolutionVerificationError:
        pytest.fail("verification ran with an empty check list")
    except Exception as err:  # noqa: BLE001
        assert "No solution found" in str(err)
