"""An FPGA setting changed after a solve rebuilds the model.

solve() keeps the solver model of the first call. The FPGA settings are
read while that model is built, so a setting changed afterwards used to
be ignored without notice: the next solve returned the old answer, a dict
keyed by a foreign converter raised nothing, and a changed
``ref_clock_constraint`` ended in a SolutionVerificationError blaming the
solver. The system now compares a signature of the FPGA settings on every
solve and rebuilds the model when it differs. An unchanged FPGA keeps its
model, and with it the constraints that live with the model.
"""

import copy

import pytest

import adijif

from .common import skip_solver


def _ad9680(kit="zcu102", sample_clock=1e9, unconstrained=False):
    """AD9680 (M=2, L=4, 204B) on one link; 10 Gbps at 1 GSPS."""
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    if unconstrained:
        system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.sample_clock = sample_clock
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    return system


def _adrv9009(kit="zcu102"):
    """ADRV9009 with two links: adc at 9.8304 Gbps, dac at 4.9152 Gbps."""
    system = adijif.system(
        "adrv9009", "hmc7044", "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    for path, lanes in ((system.converter.adc, 2), (system.converter.dac, 4)):
        mode = adijif.utils.get_jesd_mode_from_params(
            path, M=4, L=lanes, S=1, Np=16
        )
        path.set_quick_configuration_mode(
            mode[0]["mode"], mode[0]["jesd_class"]
        )
        path.sample_clock = 245.76e6
    system.converter.adc.decimation = 8
    system.converter.dac.interpolation = 8
    return system


def _fpga(cfg):
    return cfg["fpga_AD9680"]


def _rates(cfg):
    return {k: v["rate"] for k, v in cfg["clock"]["output_clocks"].items()}


# -- a pin changed after a solve takes effect ------------------------------


@pytest.mark.parametrize(
    "pin, value, expected",
    [
        ("force_qpll", True, "XCVR_QPLL0"),
        ("force_qpll1", True, "XCVR_QPLL1"),
        ("sys_clk_select", "XCVR_QPLL1", "XCVR_QPLL1"),
        ("sys_clk_select", ["XCVR_QPLL0", "XCVR_QPLL1"], "XCVR_QPLL0"),
    ],
)
def test_pll_pin_set_after_a_solve_is_applied(pin, value, expected):
    # Unpinned this link is on the CPLL
    skip_solver("CPLEX")
    system = _ad9680()
    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_CPLL"

    setattr(system.fpga, pin, value)

    assert _fpga(system.solve())["sys_clk_select"] == expected


@pytest.mark.parametrize(
    "pin, value", [("force_cpll", True), ("disable_qpll1", True)]
)
def test_pin_away_from_qpll1_set_after_a_solve_is_applied(pin, value):
    # 8.5 Gbps: the unpinned solve picks QPLL1, QPLL0 cannot lock
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6, unconstrained=True)
    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_QPLL1"

    setattr(system.fpga, pin, value)

    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_CPLL"


def test_per_link_pin_set_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = _adrv9009()
    first = system.solve()
    assert first["fpga_dac"]["sys_clk_select"] != "XCVR_CPLL"

    system.fpga.sys_clk_select = {system.converter.dac: "XCVR_CPLL"}
    cfg = system.solve()

    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"


def test_per_link_dict_changed_in_place_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.force_cpll = {system.converter.adc: False}
    first = system.solve()
    assert first["fpga_dac"]["sys_clk_select"] != "XCVR_CPLL"

    system.fpga.force_cpll[system.converter.dac] = True
    cfg = system.solve()

    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"


@pytest.mark.parametrize(
    "setting, first, wrong, right",
    [
        ("sys_clk_select", "XCVR_QPLL0", "XCVR_QPLL9", "XCVR_QPLL1"),
        ("qpll_clkout_rate", 2, 7, None),
        ("xcvr_pll_dividers", {"n": 40}, {"q": 40}, {"n": 80, "m": 2}),
        ("device_clock_source", "external", "clock", "fabric"),
        ("device_clock_source", "fabric", ["external", "fabric"], "external"),
        ("link_clock_source", "out_clk", "outclk", "device_clock"),
        ("sysref_period", 128, 1024, 256),
        ("out_clk_select", "XCVR_REFCLK", "REFCLK", "XCVR_PROGDIV_CLK"),
        # One good name in the list is no reason to pass over the other
        (
            "out_clk_select",
            "XCVR_REFCLK",
            ["XCVR_REFCLK", "REFCLK"],
            ["XCVR_REFCLK"],
        ),
    ],
)
def test_entry_of_a_per_link_dict_changed_in_place_is_checked(
    setting, first, wrong, right
):
    # A setter checks each entry. The dict it keeps is handed out, and an
    # entry changed in it has to be as good
    skip_solver("CPLEX")
    system = _ad9680(unconstrained=True)
    system.converter.sysref_source = "fabric"
    setattr(system.fpga, setting, {system.converter: first})
    system.solve()

    getattr(system.fpga, setting)[system.converter] = wrong
    with pytest.raises(Exception, match="Invalid"):
        system.solve()
    getattr(system.fpga, setting)[system.converter] = right
    assert system.solve()


def test_qpll_clkout_rate_set_after_a_solve_is_applied():
    # A GTY at 10 Gbps: HALF with D = 1 unpinned, FULL needs D = 2
    skip_solver("CPLEX")
    system = _ad9680("vcu118")
    system.fpga.force_qpll = True
    first = _fpga(system.solve())
    assert (first["clkout_rate"], first["d"]) == (2, 1)

    system.fpga.qpll_clkout_rate = 1
    second = _fpga(system.solve())

    assert (second["clkout_rate"], second["d"]) == (1, 2)


def test_out_clk_select_set_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = _ad9680()
    assert _fpga(system.solve())["out_clk_select"] == "XCVR_REFCLK"

    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"

    assert _fpga(system.solve())["out_clk_select"] == "XCVR_PROGDIV_CLK"


def test_ref_clock_constraint_changed_after_a_solve_gives_the_new_rule():
    # Used to raise SolutionVerificationError: the model still held
    # reference == link clock while the check read the new setting
    skip_solver("CPLEX")
    system = _ad9680()
    first = system.solve()
    assert _rates(first)["zcu102_AD9680_ref_clk"] == 10e9 / 40

    system.fpga.ref_clock_constraint = "CORE_CLOCK_DIV2"
    second = system.solve()

    assert _rates(second)["zcu102_AD9680_ref_clk"] == 10e9 / 80
    assert _fpga(second)["out_clk_select"] != "XCVR_REFCLK"


def test_reference_clock_limit_changed_after_a_solve_is_applied():
    # With the reference free of the link clock the solve picks 250 MHz
    skip_solver("CPLEX")
    system = _ad9680(unconstrained=True)
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    assert _rates(system.solve())["zcu102_AD9680_ref_clk"] == 250e6

    system.fpga.ref_clock_max = 130e6

    assert _rates(system.solve())["zcu102_AD9680_ref_clk"] <= 130e6


def test_lane_count_limit_changed_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()

    system.fpga.max_serdes_lanes = 2

    with pytest.raises(Exception, match="Max SERDES lanes exceeded"):
        system.solve()


def test_dev_kit_changed_after_a_solve_is_applied():
    # Used to end in KeyError 'zc706_AD9680_ref_clk'
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()

    system.fpga.setup_by_dev_kit_name("zc706")
    cfg = system.solve()

    assert "zc706_AD9680_ref_clk" in _rates(cfg)
    assert "zcu102_AD9680_ref_clk" not in _rates(cfg)
    assert system.fpga._transceiver_models["AD9680"].transceiver_type == "GTXE2"


def test_pin_undone_after_a_solve_is_undone_in_the_model():
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.force_qpll1 = True
    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_QPLL1"

    system.fpga.force_qpll1 = False

    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_CPLL"


# -- a pin that is wrong is found on the next solve --------------------------


def test_foreign_converter_key_set_after_a_solve_raises():
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()

    system.fpga.force_cpll = {adijif.ad9680(): True}

    with pytest.raises(ValueError, match="force_cpll.*another converter"):
        system.solve()


def test_pin_the_transceiver_lacks_set_after_a_solve_raises():
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()

    system.fpga.qpll_clkout_rate = 1

    with pytest.raises(ValueError, match="qpll_clkout_rate 1.*GTHE4"):
        system.solve()

    system.fpga.qpll_clkout_rate = None
    assert _fpga(system.solve())["sys_clk_select"] == "XCVR_CPLL"


def test_initialize_also_sees_a_changed_setting():
    system = _ad9680()
    clocks = system.initialize()

    system.fpga.force_qpll = True

    assert system.initialize() is not clocks
    assert system.fpga._transceiver_models["AD9680"].force_qpll is True


# -- an unchanged FPGA keeps its model ---------------------------------------


def test_unchanged_fpga_keeps_the_model():
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()
    model, clocks = system.model, system._last_clocks

    system.solve()
    system.solve()

    assert system.model is model
    assert system._last_clocks is clocks


@pytest.mark.parametrize("kit", ["zc706", "zcu102", "vcu118", "vck190"])
def test_unchanged_fpga_keeps_the_model_on_every_kit(kit):
    # The build must not write to a setting the signature reads
    skip_solver("CPLEX")
    system = _adrv9009(kit)
    system.solve()
    model = system.model

    system.solve()

    assert system.model is model


def test_unchanged_fpga_keeps_constraints_that_live_with_the_model():
    skip_solver("CPLEX")
    system = _ad9680()
    assert (
        _rates(system.solve({"AD9680_sysref": 7.8125e6}))["AD9680_sysref"]
        == 7.8125e6
    )
    system._last_clocks.constrain("AD9680_ref_clk", min=1e9)
    records = list(system._clock_constraints)

    assert _rates(system.solve())["AD9680_sysref"] == 7.8125e6
    assert system._clock_constraints == records


def test_setting_assigned_its_own_value_keeps_the_model():
    skip_solver("CPLEX")
    system = _adrv9009()
    adc, dac = system.converter.adc, system.converter.dac
    system.fpga.sys_clk_select = {adc: ["XCVR_QPLL0", "XCVR_QPLL1"]}
    system.fpga.force_cpll = {dac: True, adc: False}
    system.fpga.out_clk_select = {adc: "XCVR_REFCLK", dac: "XCVR_REFCLK"}
    system.solve()
    model = system.model

    # Equal values in new objects, the dicts in another order
    system.fpga.sys_clk_select = {adc: ["XCVR_QPLL0", "XCVR_QPLL1"]}
    system.fpga.force_cpll = {adc: False, dac: True}
    system.fpga.out_clk_select = {dac: "XCVR_REFCLK", adc: "XCVR_REFCLK"}
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.out_clk_select = {dac: "XCVR_REFCLK", adc: "XCVR_REFCLK"}
    system.solve()

    assert system.model is model


@pytest.mark.parametrize(
    "setting, first, second",
    [
        (
            "out_clk_select",
            ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"],
            ["XCVR_PROGDIV_CLK", "XCVR_REFCLK"],
        ),
        ("out_clk_select", "XCVR_REFCLK", ["XCVR_REFCLK"]),
        ("sys_clk_select", "XCVR_QPLL1", ["XCVR_QPLL1"]),
        ("force_cpll", "per-link False", False),
        ("force_qpll", "per-link True", True),
    ],
)
def test_setting_given_in_another_form_keeps_the_model(setting, first, second):
    # The build makes the same model from both, so there is nothing to
    # build again
    skip_solver("CPLEX")
    system = _ad9680()
    if isinstance(first, str) and first.startswith("per-link"):
        first = {system.converter: second}
    setattr(system.fpga, setting, first)
    system.solve({"AD9680_sysref": 7.8125e6})
    model, records = system.model, list(system._clock_constraints)

    setattr(system.fpga, setting, second)
    cfg = system.solve()

    assert system.model is model
    assert system._clock_constraints == records
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6


def test_deep_copy_of_a_solved_system_keeps_its_model():
    # The copy has other converter objects at other addresses
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.force_cpll = {
        system.converter.adc: False,
        system.converter.dac: True,
    }
    system.solve()

    clone = copy.deepcopy(system)
    model = clone.model
    cfg = clone.solve()

    assert clone.model is model
    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"


def test_unpinned_entry_for_a_foreign_converter_is_still_refused():
    # {converter: False} pins nothing, but only for a link of the system
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()

    system.fpga.force_cpll = {adijif.ad9680(): False}

    with pytest.raises(ValueError, match="force_cpll.*another converter"):
        system.solve()


# -- the clock constraints follow the system to the new model ---------------


def test_changed_fpga_setting_keeps_the_clock_constraints():
    # The rebuild is the system's own doing, so what was asked of the
    # clocks still holds; only a reset that was asked for drops it
    skip_solver("CPLEX")
    system = _ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6, persistent=True)
    clocks.constrain("AD9680_ref_clk", min=1e9)
    system.solve()
    records = list(system._clock_constraints)

    system.fpga.force_qpll = True
    cfg = system.solve()

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL0"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6
    assert system._clock_constraints == records
    assert [record.persistent for record in records] == [True, False]
    # Each one is in the new model
    expressions = system.model.get_all_expressions()
    for record in records:
        assert len(record.applied) == 1
        assert any(record.applied[0] is expr for expr, _ in expressions)

    system._model_reset()
    assert system._clock_constraints == records[:1]


def test_constraint_added_before_the_first_solve_survives_a_changed_setting():
    # initialize(), a constraint, a pin, solve(): the solve used to
    # return a sysref of 31.25 MHz without a word
    skip_solver("CPLEX")
    system = _ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)

    system.fpga.force_qpll = True
    cfg = system.solve()

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL0"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6
    assert [
        (record.name, record.kind, record.value)
        for record in system._clock_constraints
    ] == [("AD9680_sysref", "equal_to", 7.8125e6)]


def test_rate_passed_to_solve_survives_a_changed_setting():
    skip_solver("CPLEX")
    system = _ad9680()
    assert (
        _rates(system.solve({"AD9680_sysref": 7.8125e6}))["AD9680_sysref"]
        == 7.8125e6
    )

    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    cfg = system.solve()

    assert _fpga(cfg)["out_clk_select"] == "XCVR_PROGDIV_CLK"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6
    assert len(system._clock_constraints) == 1
    # As on a model that was kept, another rate for the clock is refused
    with pytest.raises(ValueError, match="already constrained"):
        system.solve({"AD9680_sysref": 1.953125e6})


def test_constraints_survive_a_pin_error_and_its_correction():
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve({"AD9680_sysref": 7.8125e6})
    system._last_clocks.constrain("AD9680_ref_clk", min=1e9)

    system.fpga.qpll_clkout_rate = 1
    with pytest.raises(ValueError, match="qpll_clkout_rate 1.*GTHE4"):
        system.solve()
    assert [record.kind for record in system._clock_constraints] == [
        "equal_to",
        "min",
    ]
    assert all(not record.applied for record in system._clock_constraints)

    system.fpga.qpll_clkout_rate = None
    assert _rates(system.solve())["AD9680_sysref"] == 7.8125e6
    assert all(record.applied for record in system._clock_constraints)


def test_constraint_callback_runs_on_the_rebuilt_model():
    skip_solver("CPLEX")
    system = _ad9680()

    def pin(clocks):
        clocks.constrain("AD9680_sysref", equal_to=7.8125e6)

    system.solve(constrain=pin)
    system.fpga.force_qpll = True
    cfg = system.solve(constrain=pin)

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL0"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6
    assert len(system._clock_constraints) == 1


def test_constraint_on_a_solver_expression_is_reported_when_it_is_lost():
    # Its value is made of variables of the model that is discarded
    skip_solver("CPLEX")
    system = _ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
    clocks.constrain("AD9680_sysref", max=clocks["AD9680_ref_clk"])
    system.solve()

    system.fpga.force_qpll = True
    with pytest.warns(UserWarning) as caught:
        cfg = system.solve()

    message = "\n".join(str(warning.message) for warning in caught)
    assert "force_qpll" in message
    assert "max on 'AD9680_sysref'" in message
    assert "equal_to" not in message
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6
    assert [record.kind for record in system._clock_constraints] == ["equal_to"]


def test_changed_setting_with_plain_constraints_warns_of_nothing(recwarn):
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve({"AD9680_sysref": 7.8125e6})

    system.fpga.force_qpll = True
    system.solve()

    assert [str(w.message) for w in recwarn if w.category is UserWarning] == []


def test_bundle_from_before_a_changed_setting_refuses_constraints():
    # It holds the clocks of the model that was discarded; a constraint
    # through it used to end in an AssertionError out of the next solve
    skip_solver("CPLEX")
    system = _ad9680()
    clocks = system.initialize()
    system.fpga.force_qpll = True
    system.solve()

    with pytest.raises(RuntimeError, match=r"initialize\(\)"):
        clocks.constrain("AD9680_sysref", equal_to=7.8125e6)

    assert system._clock_constraints == []
    system.initialize().constrain("AD9680_sysref", equal_to=7.8125e6)
    cfg = system.solve()
    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL0"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6


# -- do_solve() does not solve a model built from other settings -----------


def test_do_solve_after_a_changed_setting_names_the_setting():
    # Used to raise SolutionVerificationError, which blamed the solver and
    # two contradicting constraints: the model held the old rule while the
    # check read the new setting
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()
    model, clocks = system.model, system._last_clocks

    system.fpga.ref_clock_constraint = "CORE_CLOCK_DIV2"
    with pytest.raises(RuntimeError, match="ref_clock_constraint") as excinfo:
        system.do_solve()

    message = str(excinfo.value)
    assert "initialize()" in message
    assert "solve()" in message
    assert "sys_clk_select" not in message
    # Nothing was thrown away, and solve() is the way out
    assert system.model is model
    assert system._last_clocks is clocks
    assert _rates(system.solve())["zcu102_AD9680_ref_clk"] == 10e9 / 80


def test_do_solve_does_not_ignore_a_pin_set_after_initialize():
    # Used to return the unpinned CPLL solution without a word
    skip_solver("CPLEX")
    system = _ad9680()
    system.initialize()

    system.fpga.sys_clk_select = "XCVR_QPLL1"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    with pytest.raises(RuntimeError) as excinfo:
        system.do_solve()

    assert "out_clk_select, sys_clk_select" in str(excinfo.value)
    system.initialize()
    cfg = _fpga(system.do_solve())
    assert cfg["sys_clk_select"] == "XCVR_QPLL1"
    assert cfg["out_clk_select"] == "XCVR_PROGDIV_CLK"


def test_do_solve_keeps_the_constraints_of_the_two_phase_flow():
    # The refusal costs nothing that initialize() does not give back
    skip_solver("CPLEX")
    system = _ad9680()
    system.initialize().constrain("AD9680_sysref", equal_to=7.8125e6)

    system.fpga.force_qpll = True
    with pytest.raises(RuntimeError, match="force_qpll"):
        system.do_solve()
    system.initialize()
    cfg = system.do_solve()

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL0"
    assert _rates(cfg)["AD9680_sysref"] == 7.8125e6


def test_do_solve_with_the_setting_as_the_model_was_built_solves():
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.out_clk_select = "XCVR_REFCLK"
    system.initialize()

    system.fpga.force_qpll = True
    system.fpga.force_qpll = False
    system.fpga.out_clk_select = ["XCVR_REFCLK"]

    assert _fpga(system.do_solve())["sys_clk_select"] == "XCVR_CPLL"


# -- the signature -----------------------------------------------------------

# Every setting the model build reads, with a value other than the one a
# zcu102 has
TRACKED_SETTINGS = [
    ("name", "other"),
    ("transceiver_type", "GTYE4"),
    ("fpga_family", "Virtex"),
    ("fpga_package", "FL"),
    ("speed_grade", -1),
    ("ref_clock_min", 70000000),
    ("ref_clock_max", 700000000),
    ("max_serdes_lanes", 4),
    ("_out_clk_selections", ["XCVR_REFCLK"]),
    ("ref_clock_constraint", "Unconstrained"),
    ("out_clk_select", "XCVR_REFCLK"),
    ("out_clk_select", ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"]),
    ("sys_clk_select", "XCVR_CPLL"),
    ("sys_clk_select", ["XCVR_CPLL", "XCVR_QPLL0"]),
    ("force_cpll", True),
    ("force_qpll", True),
    ("force_qpll1", True),
    ("force_lcpll", True),
    ("force_rpll", True),
    ("disable_qpll1", True),
    ("qpll_clkout_rate", 2),
    ("qpll_clkout_rate", [1, 2]),
    ("xcvr_pll_dividers", {adijif.ad9680(): {"m": 1}}),
    ("xcvr_pll_fractional_n", True),
    ("shared_quads", [[adijif.ad9680(), adijif.ad9144()]]),
    ("requires_separate_link_layer_out_clock", True),
    ("device_clock_source", "link_clock"),
    ("device_clock_source", ["external", "link_clock"]),
    ("link_clock_source", "device_clock"),
    ("sysref_period", 256),
    ("device_clock_and_ref_clock_relation", "ref_clock_eq_device_clock"),
    ("request_device_clock", True),
    ("request_sysref", True),
    ("force_single_quad_tile", True),
]


@pytest.mark.parametrize("setting, value", TRACKED_SETTINGS)
def test_signature_changes_with_every_setting_the_build_reads(setting, value):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    before = fpga._configuration_signature()

    setattr(fpga, setting, value)

    assert fpga._configuration_signature() != before


def test_every_setting_of_the_signature_has_a_value_to_test_it_with():
    # A name taken out of _model_settings has to fail the test above
    assert {setting for setting, _ in TRACKED_SETTINGS} == set(
        adijif.xilinx._model_settings
    )


@pytest.mark.parametrize(
    "setting, value",
    [
        ("force_cpll", True),
        ("force_qpll", True),
        ("force_qpll1", True),
        ("force_lcpll", True),
        ("force_rpll", True),
        ("disable_qpll1", True),
        ("sys_clk_select", "XCVR_CPLL"),
        ("qpll_clkout_rate", 2),
        ("out_clk_select", "XCVR_REFCLK"),
        ("device_clock_source", "link_clock"),
        ("link_clock_source", "device_clock"),
        ("sysref_period", 256),
        ("requires_separate_link_layer_out_clock", True),
    ],
)
def test_signature_of_a_dict_keyed_by_converters_is_stable(setting, value):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = adijif.ad9680(), adijif.ad9144()
    unset = fpga._configuration_signature()

    setattr(fpga, setting, {adc: value, dac: value})
    signature = fpga._configuration_signature()

    assert signature != unset
    assert fpga._configuration_signature() == signature
    hash(signature)
    setattr(fpga, setting, {dac: value, adc: value})
    assert fpga._configuration_signature() == signature
    # Another converter object of the same part is another link
    setattr(fpga, setting, {adijif.ad9680(): value, dac: value})
    assert fpga._configuration_signature() != signature
    setattr(fpga, setting, {adc: value})
    assert fpga._configuration_signature() != signature


def test_signature_is_the_same_for_two_fpgas_set_up_alike():
    first, second = adijif.xilinx(), adijif.xilinx()
    for fpga in (first, second):
        fpga.setup_by_dev_kit_name("vcu118")
        fpga.sys_clk_select = ["XCVR_QPLL0", "XCVR_QPLL1"]

    assert first._configuration_signature() == second._configuration_signature()


def test_signature_follows_the_dev_kit():
    fpga = adijif.xilinx()
    signatures = set()
    for kit in adijif.xilinx._available_dev_kit_names:
        fpga.setup_by_dev_kit_name(kit)
        signatures.add(fpga._configuration_signature())

    assert len(signatures) == len(adijif.xilinx._available_dev_kit_names)


def test_signature_of_a_dict_survives_a_deep_copy():
    # The entries used to be ordered by the address of their key, which a
    # copy changes; with two keys that fails on about every second copy
    for _ in range(24):
        fpga = adijif.xilinx()
        fpga.setup_by_dev_kit_name("zcu102")
        adc, dac = adijif.ad9680(), adijif.ad9144()
        fpga.force_cpll = {adc: False, dac: True}
        fpga.out_clk_select = {adc: "XCVR_REFCLK", dac: "XCVR_PROGDIV_CLK"}
        links = [adc, dac]
        stored = (
            fpga._configuration_signature(),
            fpga._configuration_signature(links),
        )

        fpga, links, stored = copy.deepcopy((fpga, links, stored))

        assert fpga._configuration_signature() == stored[0]
        assert fpga._configuration_signature(links) == stored[1]


SAME_SELECTION = [
    ("out_clk_select", "XCVR_REFCLK", ["XCVR_REFCLK"]),
    ("out_clk_select", "XCVR_REFCLK", ("XCVR_REFCLK",)),
    (
        "out_clk_select",
        ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"],
        ["XCVR_PROGDIV_CLK", "XCVR_REFCLK"],
    ),
    ("sys_clk_select", "XCVR_CPLL", ["XCVR_CPLL"]),
    ("sys_clk_select", "XCVR_QPLL", ["XCVR_QPLL0"]),
    (
        "sys_clk_select",
        ["XCVR_CPLL", "XCVR_QPLL1"],
        ["XCVR_QPLL1", "XCVR_CPLL"],
    ),
    ("qpll_clkout_rate", 2, [2]),
    ("qpll_clkout_rate", [1, 2], [2, 1]),
    ("device_clock_source", "link_clock", ["link_clock"]),
    (
        "device_clock_source",
        ["external", "link_clock"],
        ["link_clock", "external"],
    ),
]


@pytest.mark.parametrize("setting, first, second", SAME_SELECTION)
def test_signature_reads_a_selection_as_the_build_does(setting, first, second):
    # One name is a selection of one, and the order of a list says nothing
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("vcu118")
    adc, dac = adijif.ad9680(), adijif.ad9144()

    setattr(fpga, setting, first)
    plain = fpga._configuration_signature()
    with_links = fpga._configuration_signature([adc, dac])
    setattr(fpga, setting, second)

    assert fpga._configuration_signature() == plain
    assert fpga._configuration_signature([adc, dac]) == with_links
    setattr(fpga, setting, {adc: first, dac: second})
    per_link = fpga._configuration_signature([adc, dac])
    setattr(fpga, setting, {dac: first, adc: second})
    assert fpga._configuration_signature([adc, dac]) == per_link


@pytest.mark.parametrize(
    "setting, first, second",
    [
        # The build looks at the number of names in the list
        ("out_clk_select", ["XCVR_PROGDIV_CLK"], ["XCVR_PROGDIV_CLK"] * 2),
        ("device_clock_source", ["link_clock"], ["link_clock"] * 2),
        # The solution gives a position in this list
        (
            "_out_clk_selections",
            ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"],
            ["XCVR_PROGDIV_CLK", "XCVR_REFCLK"],
        ),
        ("sys_clk_select", None, ["XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"]),
    ],
)
def test_signature_keeps_apart_what_the_build_keeps_apart(
    setting, first, second
):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("vcu118")
    links = [adijif.ad9680()]

    setattr(fpga, setting, first)
    before = (
        fpga._configuration_signature(),
        fpga._configuration_signature(links),
    )
    setattr(fpga, setting, second)

    assert fpga._configuration_signature() != before[0]
    assert fpga._configuration_signature(links) != before[1]


@pytest.mark.parametrize(
    "setting, pin, unset",
    [
        ("force_cpll", True, False),
        ("force_qpll", True, False),
        ("force_qpll1", True, False),
        ("disable_qpll1", True, False),
        ("sys_clk_select", "XCVR_CPLL", None),
        ("qpll_clkout_rate", 2, None),
        ("xcvr_pll_fractional_n", True, False),
        ("device_clock_source", "link_clock", "external"),
        ("link_clock_source", "device_clock", None),
        ("sysref_period", 256, 128),
    ],
)
def test_signature_of_a_per_link_setting_is_what_each_link_gets(
    setting, pin, unset
):
    # With the links of the system known, a dict is read as the build
    # reads it: link by link, a link left out getting the unset value
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = adijif.ad9680(), adijif.ad9144()
    links = [adc, dac]

    def signature(value):
        setattr(fpga, setting, value)
        return fpga._configuration_signature(links)

    assert signature(unset) == signature({}) == signature({adc: unset})
    assert signature(pin) == signature({adc: pin, dac: pin})
    assert signature({adc: pin}) == signature({adc: pin, dac: unset})
    assert signature({adc: pin}) != signature(pin)
    assert signature({adc: pin}) != signature({dac: pin})
    assert signature({adc: pin}) != signature(unset)
    # A key that is no link makes the build raise, whatever its value
    assert signature({adijif.ad9680(): unset}) != signature(unset)
    assert signature({adc: pin, adijif.ad9680(): pin}) != signature({adc: pin})


def test_signature_of_out_clk_select_is_what_each_link_gets():
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = adijif.ad9680(), adijif.ad9144()
    links = [adc, dac]

    def signature(value):
        fpga.out_clk_select = value
        return fpga._configuration_signature(links)

    one = "XCVR_REFCLK"
    assert signature(one) == signature({adc: one, dac: [one]})
    # Its dict has to name every link: the build raises for this one
    assert signature({adc: one}) != signature(one)
    assert signature({adc: one}) != signature({adc: one, dac: one})
