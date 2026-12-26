"""Clock pins: conflicts, persistence across model resets, strict keys."""

import pytest

import adijif


def _daq2(clock_chip="ad9523_1", solver=None):
    sys = adijif.system("ad9680", clock_chip, "xilinx", 125e6, solver=solver)
    sys.fpga.setup_by_dev_kit_name("zc706")
    sys.converter.sample_clock = 1e9
    sys.converter.decimation = 1
    sys.converter.L = 4
    sys.converter.M = 2
    sys.converter.N = 14
    sys.converter.Np = 16
    sys.converter.K = 32
    sys.converter.F = 1
    return sys


def _rates(cfg):
    return {k: v["rate"] for k, v in cfg["clock"]["output_clocks"].items()}


# -- conflicting equalities ------------------------------------------------


def test_second_different_equality_raises():
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)

    with pytest.raises(ValueError, match="already constrained") as excinfo:
        clocks.constrain("AD9680_sysref", equal_to=1.953125e6)

    message = str(excinfo.value)
    assert "AD9680_sysref" in message
    assert "7812500.0" in message
    assert "1953125.0" in message
    assert "replace=True" in message
    # The first pin is untouched
    assert _rates(sys.do_solve())["AD9680_sysref"] == 7.8125e6


def test_repeating_the_same_equality_is_harmless():
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
    clocks.constrain("AD9680_sysref", equal_to=7812500)

    assert len(sys._clock_constraints) == 1
    assert _rates(sys.do_solve())["AD9680_sysref"] == 7.8125e6


def test_repeating_any_constraint_does_not_stack_copies():
    """A preset or a solve callback may run more than once."""
    sys = _daq2()

    def pins(clocks):
        clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
        clocks.constrain("AD9680_fpga_ref_clk", range=(200e6, 300e6))
        clocks.constrain("AD9680_ref_clk", choices=[1e9, 500e6])
        clocks.constrain(
            "AD9680_fpga_device_clk", equal_to="AD9680_fpga_ref_clk"
        )

    first = sys.solve(constrain=pins)
    constraints = len(sys.model.get_all_expressions())
    second = sys.solve(constrain=pins)

    assert len(sys._clock_constraints) == 5
    assert len(sys.model.get_all_expressions()) == constraints
    assert _rates(first) == _rates(second)

    sys._model_reset()
    third = sys.solve(constrain=pins)
    assert len(sys._clock_constraints) == 5
    assert _rates(first) == _rates(third)


def test_rate_from_solve_becomes_persistent_when_the_bundle_repeats_it():
    sys = _daq2()
    clocks = sys.initialize({"AD9680_sysref": 7.8125e6})
    assert [c.persistent for c in sys._clock_constraints] == [False]

    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)

    assert [c.persistent for c in sys._clock_constraints] == [True]


def test_replace_swaps_the_earlier_equality():
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
    clocks.constrain("AD9680_sysref", equal_to=1.953125e6, replace=True)

    assert _rates(sys.do_solve())["AD9680_sysref"] == 1.953125e6


def test_replace_with_gekko_drops_the_earlier_equation():
    """The Xilinx model needs CPLEX, so drive the bundle on its own."""
    from types import SimpleNamespace

    from gekko import GEKKO

    from adijif.sys.clocks_bundle import ClocksBundle

    model = GEKKO(remote=False)
    owner = SimpleNamespace(
        solver="gekko",
        model=model,
        clock=adijif.hmc7044(model, solver="gekko"),
        _clock_constraints=[],
    )
    clocks = ClocksBundle({"a_clk": model.Var(lb=1e6, ub=1e9)}, owner=owner)

    clocks.constrain("a_clk", equal_to=7.8125e6)
    assert len(model._equations) == 1
    first = model._equations[0]
    with pytest.raises(ValueError, match="already constrained"):
        clocks.constrain("a_clk", equal_to=1.953125e6)
    clocks.constrain("a_clk", equal_to=1.953125e6, replace=True)

    assert len(model._equations) == 1
    assert model._equations[0] is not first
    assert [c.value for c in owner._clock_constraints] == [1.953125e6]


def test_second_different_value_through_solve_raises():
    sys = _daq2()
    sys.solve({"AD9680_sysref": 7.8125e6})

    with pytest.raises(ValueError, match="already constrained"):
        sys.solve({"AD9680_sysref": 1.953125e6})


def test_failed_constrain_adds_nothing():
    sys = _daq2()
    clocks = sys.initialize()

    with pytest.raises(ValueError, match="non-empty"):
        clocks.constrain("AD9680_sysref", equal_to=7.8125e6, choices=[])

    assert sys._clock_constraints == []


def test_clear_clock_constraints_removes_pins_from_the_model():
    sys = _daq2()
    clocks = sys.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
    sys.clear_clock_constraints()

    assert sys._clock_constraints == []
    assert _rates(sys.do_solve())["AD9680_sysref"] == 31.25e6
    # and a different pin is no longer a conflict
    clocks.constrain("AD9680_sysref", equal_to=1.953125e6)


# -- persistence -------------------------------------------------------------


def test_bundle_constraints_survive_a_model_reset():
    sys = _daq2()
    assert _rates(sys.solve())["AD9680_sysref"] == 31.25e6

    clocks = sys.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
    clocks.constrain("AD9680_fpga_ref_clk", range=(200e6, 300e6))
    sys._model_reset()

    rates = _rates(sys.solve())
    assert rates["AD9680_sysref"] == 7.8125e6
    assert sys.initialize() is not clocks
    # still one record each, bound to the new model
    assert len(sys._clock_constraints) == 3


def test_persisted_equality_still_conflicts_after_reset():
    sys = _daq2()
    sys.initialize().constrain("AD9680_sysref", equal_to=7.8125e6)
    sys._model_reset()

    with pytest.raises(ValueError, match="already constrained"):
        sys.initialize().constrain("AD9680_sysref", equal_to=1.953125e6)


def test_equality_between_clocks_survives_a_model_reset():
    sys = _daq2()
    sys.initialize().constrain(
        "AD9680_fpga_ref_clk", equal_to="AD9680_fpga_device_clk"
    )
    sys._model_reset()

    rates = _rates(sys.solve())
    assert rates["zc706_AD9680_ref_clk"] == rates["zc706_AD9680_device_clk"]
    assert len(sys._clock_constraints) == 1


def test_constraints_passed_to_solve_keep_their_per_model_lifetime():
    """The dict argument is a per-solve input, as before: a reset drops it."""
    sys = _daq2()
    assert (
        _rates(sys.solve({"AD9680_sysref": 7.8125e6}))["AD9680_sysref"]
        == 7.8125e6
    )

    sys._model_reset()

    assert sys._clock_constraints == []
    assert (
        _rates(sys.solve({"AD9680_sysref": 1.953125e6}))["AD9680_sysref"]
        == 1.953125e6
    )


def test_persisted_constraint_on_a_clock_that_is_gone_is_reported():
    sys = _daq2("hmc7044")
    sys.initialize().constrain("AD9680_ref_clk", equal_to=1e9)
    sys.add_pll_inline("adf4382", sys.clock, sys.converter)

    with pytest.raises(KeyError, match="AD9680_ref_clk") as excinfo:
        sys.initialize()
    assert "clear_clock_constraints" in str(excinfo.value)


# -- names -------------------------------------------------------------------


def test_bundle_accepts_solution_names():
    sys = _daq2()
    clocks = sys.initialize()

    assert clocks.solution_name("AD9680_fpga_ref_clk") == "zc706_AD9680_ref_clk"
    assert clocks.solution_name("AD9680_sysref") == "AD9680_sysref"
    assert clocks.solution_name("zc706_AD9680_ref_clk") == (
        "zc706_AD9680_ref_clk"
    )

    clocks.constrain("zc706_AD9680_ref_clk", range=(200e6, 300e6))
    assert {c.name for c in sys._clock_constraints} == {"AD9680_fpga_ref_clk"}


def test_unknown_key_only_prints_by_default(capsys):
    sys = _daq2()
    assert sys.strict_clock_constraints is False

    cfg = sys.solve({"not_a_clock": 1e6, "zc706_AD9680_ref_clk": 250e6})

    printed = capsys.readouterr().out
    assert "Input constraint not_a_clock not used" in printed
    assert "Input constraint zc706_AD9680_ref_clk not used" in printed
    assert sys._clock_constraints == []
    assert _rates(cfg)["AD9680_sysref"] == 31.25e6


def test_strict_unknown_key_raises_and_lists_valid_keys():
    sys = _daq2()
    sys.strict_clock_constraints = True

    with pytest.raises(KeyError, match="not_a_clock") as excinfo:
        sys.solve({"not_a_clock": 1e6})

    message = str(excinfo.value)
    for name in [
        "AD9680_ref_clk",
        "AD9680_sysref",
        "AD9680_fpga_ref_clk",
        "AD9680_fpga_device_clk",
        "zc706_AD9680_ref_clk",
        "zc706_AD9680_device_clk",
    ]:
        assert name in message


def test_strict_bad_value_raises():
    sys = _daq2()
    sys.strict_clock_constraints = True

    with pytest.raises(ValueError, match="AD9680_sysref"):
        sys.solve({"AD9680_sysref": {"divider": 4}})
    with pytest.raises(ValueError, match="AD9680_sysref"):
        sys.solve({"AD9680_sysref": "7.8125e6"})


def test_strict_accepts_a_previous_solution():
    sys = _daq2()
    first = sys.solve(
        constrain=lambda c: c.constrain("AD9680_sysref", equal_to=7.8125e6)
    )
    sys.clear_clock_constraints()
    sys._model_reset()
    sys.strict_clock_constraints = True

    second = sys.solve(first["clock"]["output_clocks"])

    assert _rates(second) == _rates(first)
    assert {c.name for c in sys._clock_constraints} == {
        "AD9680_ref_clk",
        "AD9680_sysref",
        "AD9680_fpga_ref_clk",
        "AD9680_fpga_device_clk",
    }


def test_strict_previous_solution_ad9081_zcu102_names():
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
    sys.strict_clock_constraints = True

    clocks = sys.initialize()
    assert clocks.solution_name("adc_fpga_ref_clk") == "zcu102_adc_ref_clk"
    assert clocks.solution_name("dac_fpga_device_clk") == (
        "zcu102_dac_device_clk"
    )

    cfg = sys.solve({"zcu102_adc_ref_clk": 250e6, "dac_fpga_ref_clk": 250e6})
    assert {c.name for c in sys._clock_constraints} == {
        "adc_fpga_ref_clk",
        "dac_fpga_ref_clk",
    }
    assert _rates(cfg)["zcu102_adc_ref_clk"] == 250e6
