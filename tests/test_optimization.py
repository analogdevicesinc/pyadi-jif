"""Tests for the cohesive lexicographic optimization framework."""

import pytest

import adijif
from adijif.optimization import Objective, apply_objectives, collect_objectives

from .common import skip_solver


@pytest.fixture
def basic_system():
    """A solvable AD9680 system used as a host for objective tests."""
    sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zc706")
    sys.converter.sample_clock = 1e9 / 2
    sys.converter.datapath_decimation = 1
    sys.converter.L = 4
    sys.converter.M = 2
    sys.converter.N = 14
    sys.converter.Np = 16
    sys.converter.K = 32
    sys.converter.F = 1
    sys.converter.HD = 1
    return sys


def test_objective_default_metadata():
    obj = Objective(expr=42)
    assert obj.sense == "min"
    assert obj.tier == 0
    assert obj.weight == 1.0
    assert obj.name is None
    assert obj.component is None


def test_objective_rejects_invalid_sense():
    with pytest.raises(ValueError, match="sense must be 'min' or 'max'"):
        Objective(expr=1, sense="lower")


def test_apply_objectives_noop_when_empty():
    # Should not raise even with a None model when there's nothing to apply.
    apply_objectives(model=None, solver="CPLEX", objectives=[])


def test_apply_objectives_gekko_multi_tier_raises():
    objs = [
        Objective(expr=1, tier=0),
        Objective(expr=2, tier=1),
    ]
    with pytest.raises(NotImplementedError, match="solver='CPLEX'"):
        apply_objectives(model=None, solver="gekko", objectives=objs)


def test_collect_and_apply_default_objectives(basic_system):
    """Default built-in objectives are collected from clock and FPGA."""
    sys = basic_system
    sys.initialize()
    objs = collect_objectives(sys)
    names = {o.name for o in objs}
    # HMC7044 registers r2_min by default; FPGA may register additional
    # objectives depending on configuration.
    assert "hmc7044.r2_min" in names
    components = {o.component for o in objs}
    assert "hmc7044" in components


def test_disable_objective_suppresses_default(basic_system):
    sys = basic_system
    sys.clock.disable_objective("hmc7044.r2_min")
    sys.initialize()
    objs = collect_objectives(sys)
    names = {o.name for o in objs}
    assert "hmc7044.r2_min" not in names


def test_user_add_objective_appears_with_user_component(basic_system):
    sys = basic_system
    sys.add_objective(0, sense="min", tier=5, name="user.dummy")
    sys.initialize()
    objs = sys.list_objectives()
    user_objs = [o for o in objs if o.name == "user.dummy"]
    assert len(user_objs) == 1
    assert user_objs[0].component == "user"
    assert user_objs[0].tier == 5


def test_user_objective_survives_initialize_reset(basic_system):
    """initialize() resets per-component _objectives; user list must not be."""
    sys = basic_system
    sys.add_objective(0, name="user.persistent")
    assert any(o.name == "user.persistent" for o in sys._user_objectives)
    sys.initialize()
    # The component _objectives lists were reset and repopulated, but
    # _user_objectives is preserved.
    assert any(o.name == "user.persistent" for o in sys._user_objectives)
    assert any(o.name == "user.persistent" for o in collect_objectives(sys))


def test_full_solve_with_default_objectives(basic_system):
    """The system solves end-to-end through the new framework."""
    skip_solver("CPLEX")
    cfg = basic_system.solve()
    assert "clock" in cfg
    assert "fpga_AD9680" in cfg


def test_bundle_clock_as_user_objective(basic_system):
    """ClocksBundle entries can be used directly as add_objective() exprs."""
    skip_solver("CPLEX")
    sys = basic_system
    clocks = sys.initialize()
    assert "AD9680_fpga_ref_clk" in clocks

    sys.add_objective(
        clocks["AD9680_fpga_ref_clk"],
        sense="min",
        tier=0,
        name="user.min_fpga_ref",
    )

    user_objs = [
        o for o in sys.list_objectives() if o.name == "user.min_fpga_ref"
    ]
    assert len(user_objs) == 1
    assert user_objs[0].component == "user"
    assert user_objs[0].tier == 0

    cfg = sys.do_solve()
    assert "fpga_AD9680" in cfg
    fpga_ref_rate = cfg["clock"]["output_clocks"]["zc706_AD9680_ref_clk"][
        "rate"
    ]
    assert fpga_ref_rate > 0


def test_bundle_clock_multi_tier_objectives(basic_system):
    """Two bundle expressions feed a multi-tier lex objective end-to-end."""
    skip_solver("CPLEX")
    sys = basic_system
    clocks = sys.initialize()

    sys.add_objective(
        clocks["AD9680_fpga_ref_clk"],
        sense="min",
        tier=0,
        name="user.min_fpga_ref",
    )
    sys.add_objective(
        clocks["AD9680_sysref"],
        sense="min",
        tier=1,
        name="user.min_sysref",
    )

    cfg = sys.do_solve()
    rates = cfg["clock"]["output_clocks"]
    assert rates["zc706_AD9680_ref_clk"]["rate"] > 0
    assert rates["AD9680_sysref"]["rate"] > 0


def test_bundle_clock_constrain_and_optimize_same_handle(basic_system):
    """A single bundle clock can be both constrained and used as an objective."""
    skip_solver("CPLEX")
    sys = basic_system
    clocks = sys.initialize()

    # Hard constraint narrows the valid range.
    clocks.constrain("AD9680_fpga_ref_clk", range=(100e6, 200e6))
    # Soft preference picks the smallest within that range.
    sys.add_objective(
        clocks["AD9680_fpga_ref_clk"],
        sense="min",
        tier=0,
        name="user.min_fpga_ref",
    )

    cfg = sys.do_solve()
    fpga_ref_rate = cfg["clock"]["output_clocks"]["zc706_AD9680_ref_clk"][
        "rate"
    ]
    assert 100e6 <= fpga_ref_rate <= 200e6


# -- objectives and a model that is built again ---------------------------
#
# An objective added after initialize() is an expression of that model. The
# system used to hand it to every later model as well, where its variables
# are strangers: the next solve died in an AssertionError of the FPGA
# get_config, and so did every solve after it.


def _vco(system):
    clock = system.clock.config
    return clock["vcxod"] * clock["n2"] / clock["r2"]


def _fresh(**fpga_settings):
    sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zc706")
    for name, value in fpga_settings.items():
        setattr(sys.fpga, name, value)
    sys.converter.sample_clock = 1e9 / 2
    sys.converter.datapath_decimation = 1
    sys.converter.L = 4
    sys.converter.M = 2
    sys.converter.N = 14
    sys.converter.Np = 16
    sys.converter.K = 32
    sys.converter.F = 1
    sys.converter.HD = 1
    return sys


def _user_warnings(caught):
    return [str(w.message) for w in caught if w.category is UserWarning]


def test_objective_on_a_clock_chip_variable_and_a_changed_fpga_setting(
    basic_system,
):
    skip_solver("CPLEX")
    sys = basic_system
    sys.initialize()
    sys.add_objective(_vco(sys), sense="max", tier=0, name="user.vco_max")
    sys.do_solve()

    sys.fpga.out_clk_select = "XCVR_REFCLK"
    with pytest.warns(UserWarning) as caught:
        cfg = sys.solve()

    (message,) = _user_warnings(caught)
    assert "out_clk_select" in message
    assert "user.vco_max" in message
    assert "initialize()" in message
    assert cfg == _fresh(out_clk_select="XCVR_REFCLK").solve()
    assert sys._user_objectives == []
    assert all(o.component != "user" for o in sys.list_objectives())


def test_solves_after_the_objective_was_dropped_are_quiet(
    basic_system, recwarn
):
    skip_solver("CPLEX")
    sys = basic_system
    sys.initialize()
    sys.add_objective(_vco(sys), sense="max", name="user.vco_max")
    sys.fpga.out_clk_select = "XCVR_REFCLK"
    with pytest.warns(UserWarning, match="user.vco_max"):
        first = sys.solve()
    recwarn.clear()

    assert sys.solve() == first
    sys.fpga.force_qpll = True
    assert sys.solve()["fpga_AD9680"]["sys_clk_select"] == "XCVR_QPLL0"
    assert _user_warnings(recwarn) == []


def test_objective_on_a_bundle_clock_and_a_changed_fpga_setting(basic_system):
    skip_solver("CPLEX")
    sys = basic_system
    clocks = sys.initialize()
    sys.add_objective(clocks["AD9680_sysref"], name="user.min_sysref")
    sys.add_objective(clocks["AD9680_fpga_ref_clk"], tier=1)
    sys.do_solve()

    sys.fpga.force_qpll = True
    with pytest.warns(UserWarning) as caught:
        cfg = sys.solve()

    (message,) = _user_warnings(caught)
    assert "force_qpll" in message
    assert "2 objective" in message
    assert "user.min_sysref" in message
    assert cfg == _fresh(force_qpll=True).solve()


def test_objective_and_a_pin_error_that_is_corrected(basic_system):
    # FULL rate does not exist on the GTXE2 of the zc706
    skip_solver("CPLEX")
    sys = basic_system
    sys.initialize()
    sys.add_objective(_vco(sys), sense="min", name="user.vco_min")
    first = sys.do_solve()

    sys.fpga.qpll_clkout_rate = 1
    with pytest.warns(UserWarning, match="user.vco_min"):
        with pytest.raises(ValueError, match="qpll_clkout_rate"):
            sys.solve()

    sys.fpga.qpll_clkout_rate = None
    assert sys.solve() == first


def test_objective_added_before_the_model_is_built_stays(basic_system, recwarn):
    # A constant, or a variable the caller made: nothing of one model
    skip_solver("CPLEX")
    sys = basic_system
    sys.add_objective(0, tier=5, name="user.before")
    sys.solve()

    sys.fpga.force_qpll = True
    sys.solve()
    sys._model_reset()
    sys.solve()

    assert [o.name for o in sys._user_objectives] == ["user.before"]
    assert "user.before" in [o.name for o in sys.list_objectives()]
    assert _user_warnings(recwarn) == []


def test_reset_that_was_asked_for_drops_model_objectives_quietly(
    basic_system, recwarn
):
    # As for the clock constraints: a reset starts from none
    skip_solver("CPLEX")
    sys = basic_system
    sys.add_objective(0, tier=5, name="user.before")
    sys.initialize()
    sys.add_objective(_vco(sys), sense="max", name="user.vco_max")

    sys._model_reset()

    assert [o.name for o in sys._user_objectives] == ["user.before"]
    assert _user_warnings(recwarn) == []
    assert sys.solve() == _fresh().solve()


def test_added_pll_reports_the_objective_it_drops(basic_system):
    sys = basic_system
    sys.initialize()
    sys.add_objective(_vco(sys), sense="max", name="user.vco_max")

    with pytest.warns(UserWarning, match="PLL.*user.vco_max"):
        sys.add_pll_sysref("adf4030", 125e6, sys.converter, sys.fpga)

    assert sys._user_objectives == []


def test_list_expr_creates_one_objective_per_item():
    class FakeComponent:
        _disabled_objectives: set = set()
        _objectives: list = []

    comp = FakeComponent()
    comp._objectives = []
    adijif.common.core._add_objective(
        comp, [10, 20, 30], sense="min", tier=2, name="fake.batch"
    )
    assert len(comp._objectives) == 3
    assert [o.expr for o in comp._objectives] == [10, 20, 30]
    assert all(o.tier == 2 for o in comp._objectives)
    assert [o.name for o in comp._objectives] == [
        "fake.batch[0]",
        "fake.batch[1]",
        "fake.batch[2]",
    ]


# -- objectives added to an initialized system ----------------------------
#
# The objective of the model was made once, at the end of initialize(). One
# added after it, the way the documentation shows, was listed and never
# reached the solver.


def _ad9528(**clock_settings):
    """AD9680 at 1 GSPS: LMFC 31.25 MHz, SYSREF is LMFC / n, n up to 1024."""
    sys = adijif.system("ad9680", "ad9528", "xilinx", 125e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zc706")
    sys.converter.sample_clock = 1e9
    for name, value in clock_settings.items():
        setattr(sys.clock, name, value)
    return sys


def _sysref(config):
    return config["clock"]["output_clocks"]["AD9680_sysref"]["rate"]


HIGHEST, LOWEST = 31.25e6, 31.25e6 / 1024


@pytest.mark.parametrize("call", ["do_solve", "solve"])
def test_an_objective_added_after_initialize_reaches_the_solver(call):
    skip_solver("CPLEX")
    found = {}
    for sense in ("min", "max"):
        sys = _ad9528()
        clocks = sys.initialize()
        sys.add_objective(clocks["AD9680_sysref"], sense=sense, tier=0)
        found[sense] = _sysref(getattr(sys, call)())
        # Again on the same model
        assert _sysref(sys.do_solve()) == found[sense]
    assert found == {"min": LOWEST, "max": HIGHEST}


def test_an_objective_of_a_constrain_callback_reaches_the_solver():
    skip_solver("CPLEX")
    sys = _ad9528()

    def prefer(clocks):
        sys.add_objective(clocks["AD9680_sysref"], sense="min")

    assert _sysref(sys.solve(constrain=prefer)) == LOWEST


def test_an_objective_added_after_a_solve_counts_from_the_next_on():
    skip_solver("CPLEX")
    sys = _ad9528()
    first = sys.solve()
    assert _sysref(first) == HIGHEST
    model = sys.model
    clocks = sys.initialize()
    sys.add_objective(clocks["AD9680_sysref"], sense="min", tier=1)
    assert _sysref(sys.do_solve()) == LOWEST
    # One ahead of it, on the same model once more
    sys.add_objective(clocks["AD9680_sysref"], sense="max", tier=0)
    assert _sysref(sys.do_solve()) == HIGHEST
    assert sys.model is model


@pytest.mark.parametrize("chip", ["hmc7044", "ad9523_1"])
def test_min_and_max_of_one_clock_on_the_other_clock_chips(chip):
    skip_solver("CPLEX")
    found = {}
    for sense in ("min", "max"):
        sys = adijif.system("ad9680", chip, "xilinx", 125e6, solver="CPLEX")
        sys.fpga.setup_by_dev_kit_name("zc706")
        sys.converter.sample_clock = 5e8
        clocks = sys.initialize()
        sys.add_objective(clocks["AD9680_sysref"], sense=sense, tier=0)
        found[sense] = _sysref(sys.do_solve())
    assert found["min"] < found["max"]


@pytest.mark.parametrize("tier", [0, 99, 100, 101, 10**6])
def test_the_highest_sysref_comes_after_an_objective_of_any_tier(tier):
    skip_solver("CPLEX")
    sys = _ad9528()
    clocks = sys.initialize()
    sys.add_objective(clocks["AD9680_sysref"], sense="min", tier=tier)
    assert _sysref(sys.do_solve()) == LOWEST


def test_what_another_objective_leaves_open_is_still_the_highest_sysref():
    skip_solver("CPLEX")
    sys = _ad9528()
    sys.initialize()
    sys.add_objective(sys.clock.config["n2"], sense="max", tier=500)
    assert _sysref(sys.do_solve()) == HIGHEST


@pytest.mark.parametrize(
    "clock, weight, rate",
    [
        # Summed with the N2 of the built-in tier 1. The reference is 500 MHz
        # at most, and N2 = 8 with R1 = 1 the smallest N2 that makes it.
        # SYSREF is then the LMFC, 125 MHz / 2 / 2
        ("AD9680_fpga_ref_clk", 1.0, 31.25e6),
        # N2 - 2.5 * N2: the highest N2 is 56, which needs R1 = 7. Of
        # 125 MHz / 7 / 2 / K the highest that divides the LMFC has K = 2
        ("n2", 2.5, 125e6 / 7 / 4),
    ],
)
def test_a_sum_that_is_no_whole_number_leaves_the_highest_sysref(
    clock, weight, rate
):
    # The solver ends when a criterion is within its tolerance and calls the
    # solution optimal, with a SYSREF of some 40 kHz in both cases
    skip_solver("CPLEX")
    sys = _ad9528()
    sys.fpga.ref_clock_constraint = "Unconstrained"
    clocks = sys.initialize()
    expr = clocks[clock] if clock in clocks else sys.clock.config[clock]
    sys.add_objective(expr, sense="max", tier=1, weight=weight)
    expressions = [id(expr) for expr, _ in sys.model.get_all_expressions()]
    assert _sysref(sys.do_solve()) == pytest.approx(rate)
    assert _sysref(sys.do_solve()) == pytest.approx(rate)
    # The model of the user has nothing in it but the new objective
    after = [id(expr) for expr, _ in sys.model.get_all_expressions()]
    assert after[: len(expressions) - 1] == expressions[:-1]
    assert len(after) == len(expressions)


def _leaves_a_gap(sys):
    """Add an objective in front that keeps a gap, so SYSREF is settled."""
    sys.fpga.ref_clock_constraint = "Unconstrained"
    clocks = sys.initialize()
    sys.add_objective(clocks["AD9680_fpga_ref_clk"], sense="max", tier=1)


def test_the_second_solve_keeps_the_parameters_of_the_model(monkeypatch):
    skip_solver("CPLEX")
    sys = _ad9528()
    _leaves_a_gap(sys)
    sys.model.set_parameters(TimeLimit=60)
    limits, solve = [], type(sys.model).solve

    def note(model, **settings):
        limits.append(model.parameters.TimeLimit)
        return solve(model, **settings)

    monkeypatch.setattr(type(sys.model), "solve", note)
    assert _sysref(sys.do_solve()) == HIGHEST
    assert limits == [60, 60]
    assert sys.model.parameters.TimeLimit == 60


def test_a_second_solve_that_ends_worse_is_not_taken(monkeypatch):
    # A limit can stop the second solve at any solution
    skip_solver("CPLEX")
    sys = _ad9528()
    _leaves_a_gap(sys)
    results, solve = [], type(sys.model).solve

    def worse(model, **settings):
        if results:
            config = sys.clock.config
            model.remove(model.get_objective())
            model.maximize(config["r1"] * config["k"])
        results.append(solve(model, **settings))
        return results[-1]

    monkeypatch.setattr(type(sys.model), "solve", worse)
    sys.do_solve()
    first, second = (r.get_objective_values()[-1] for r in results)
    assert second > first
    assert sys._solution is results[0]


def test_a_large_weight_does_not_loosen_the_dividers():
    # 1e5 times a rate, plus N2: a slack relative to the sum is above one
    # step of N2. The smallest N2 with that reference is 6, with R1 = 1
    skip_solver("CPLEX")
    sys = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    for link in sys._links():
        link.sample_clock = 122.88e6
    clocks = sys.initialize()
    sys.add_objective(
        clocks["adc_fpga_ref_clk"], sense="max", tier=1, weight=1e5
    )
    clock = sys.do_solve()["clock"]
    assert (clock["r1"], clock["n2"]) == (1, 6)


def test_a_pll_in_front_is_settled_to_the_highest_sysref():
    # The built-in objective of an ADF4382 is no whole number either
    skip_solver("CPLEX")
    sys = _ad9528()
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.add_pll_inline("adf4382", sys.vcxo, sys.converter)
    assert _sysref(sys.solve()) == HIGHEST


def test_a_system_without_own_objectives_is_solved_once(monkeypatch):
    # The smallest N2 is exact. Only SYSREF, which is last, keeps a gap, and
    # a second solve would pick other transceiver PLLs for the same SYSREF
    skip_solver("CPLEX")
    sys = adijif.system("ad9371", "ad9528", "xilinx", 122.88e6)
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    solved, solve = [], type(sys.model).solve

    def count(model, **settings):
        solved.append(model)
        return solve(model, **settings)

    monkeypatch.setattr(type(sys.model), "solve", count)
    sys.solve()
    assert solved == [sys.model]
    assert any(sys._solution.get_objective_gaps())


def test_a_solution_stays_when_the_last_objectives_find_none():
    # 122.88 MHz / 7 * 56 / 2 is 491.52 MHz up to the last bit of a float.
    # The solver finds that once and not again with N2 held to 56
    skip_solver("CPLEX")
    sys = adijif.system("ad9680", "ad9528", "xilinx", 122.88e6)
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.converter.sample_clock = 491.52e6
    sys.initialize()
    sys.add_objective(sys.clock.config["n2"], sense="max", weight=2.5)
    assert sys.do_solve()["clock"]["n2"] == 56


def test_an_objective_disabled_after_initialize_is_out_of_the_model():
    skip_solver("CPLEX")
    sys = _ad9528()
    clocks = sys.initialize()
    text = sys.model.get_cpo_string()
    sys.clock.disable_objective("ad9528.sysref_max")
    clocks.constrain("AD9680_sysref", max=20e6)
    assert _sysref(sys.do_solve()) <= 20e6
    assert "Lex" in text and "Lex" not in sys.model.get_cpo_string()


def test_a_model_without_new_objectives_is_left_alone():
    # The order of a model decides between solutions of equal worth
    skip_solver("CPLEX")
    sys = _ad9528()
    clocks = sys.initialize()
    clocks.constrain("AD9680_fpga_ref_clk", range=(100e6, 300e6))
    before = [id(expr) for expr, _ in sys.model.get_all_expressions()]
    first = sys.do_solve()
    assert sys.do_solve() == first
    after = [id(expr) for expr, _ in sys.model.get_all_expressions()]
    assert after == before


def test_an_objective_on_a_clock_with_a_given_rate():
    # A number: nothing to choose, and no error either
    skip_solver("CPLEX")
    sys = adijif.system("ad9680", "fixed_clock", "xilinx", None)
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.converter.sample_clock = 1e9
    sys.converter.set_quick_configuration_mode("136")
    sys.clock.rates = {
        "AD9680_ref_clk": 1e9,
        "AD9680_sysref": 7.8125e6,
        "zcu102_AD9680_ref_clk": 250e6,
        "zcu102_AD9680_device_clk": 250e6,
    }
    clocks = sys.initialize()
    sys.add_objective(clocks["AD9680_sysref"], sense="max")
    assert _sysref(sys.do_solve()) == 7.8125e6


def test_gekko_takes_an_objective_after_a_solve():
    # The FPGA models have no GEKKO form, so the system has a model of its
    # own here: x between 1 and 4
    skip_solver("gekko")
    sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="gekko")
    x = sys.model.Var(value=2, lb=1, ub=4)
    sys._initialized = True
    sys.add_objective(x, sense="min")
    sys._solve_gekko()
    assert x.value[0] == pytest.approx(1)
    sys._solve_gekko()
    assert x.value[0] == pytest.approx(1)
    sys.add_objective(x, sense="max", weight=3.0)
    sys._solve_gekko()
    assert x.value[0] == pytest.approx(4)
    assert len(sys.model._objectives) == 1


def test_gekko_refuses_a_second_tier_in_words():
    skip_solver("gekko")
    sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="gekko")
    x = sys.model.Var(value=2, lb=1, ub=4)
    sys._initialized = True
    sys.add_objective(x, sense="min")
    sys._solve_gekko()
    sys.add_objective(x, sense="max", tier=1)
    for _ in range(2):
        with pytest.raises(NotImplementedError, match=r"tiers=\[0, 1\]"):
            sys._solve_gekko()
