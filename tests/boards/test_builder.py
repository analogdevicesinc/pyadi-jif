"""Building, pinning, overriding and checking presets."""

import dataclasses
import math
import warnings
from fractions import Fraction

import numpy as np
import pytest

import adijif
from adijif import boards
from adijif.boards import registry, roles
from adijif.boards.reference import chip_kind, gaps, iter_values, stale
from adijif.boards.types import (
    DEVICE_CLOCKS,
    LINK_CLOCKS,
    ClockNode,
    ConverterSlot,
    Deviation,
    PllNode,
    Val,
)
from adijif.fpgas.xilinx import xilinx

from ..common import skip_solver
from . import synthetic

SOLVER = "CPLEX"


@pytest.fixture(autouse=True)
def _solver():
    skip_solver(SOLVER)


def _daq2_with(carrier="zcu102", design=None, reference=None):
    """daq2 with a changed design or reference, outside the registry."""
    preset = boards.get_preset("daq2", carrier)
    spec, entry = preset.board, preset.entry
    if design is not None:
        variant = dataclasses.replace(preset.design, **design)
        spec = dataclasses.replace(spec, carriers={carrier: (variant,)})
    if reference is not None:
        changed = dataclasses.replace(entry.reference, **reference)
        entry = dataclasses.replace(entry, reference=changed)
    return registry.make_preset(spec, carrier, "default", entry, "daq")


# --- what build() returns ---------------------------------------------


def test_build_returns_a_plain_system():
    system = boards.build("daq2", "zcu102")
    assert type(system) is adijif.system
    board = system.board
    assert board.preset == boards.get_preset("daq2", "zcu102")
    assert board.pin == "reference"
    assert list(board.links) == ["rx", "tx"]
    assert board.links["rx"].link is system.converter[0]
    assert board.links["tx"].link is system.converter[1]
    assert board.links["rx"].prefix == "AD9680"
    assert "AD9680_sysref" in board.clocks
    # A system as any other: it solves with the public method
    config = system.solve()
    assert config["clock"]["output_clocks"]["AD9680_sysref"]["divider"] == 128


def test_build_applies_the_design():
    system = boards.build("daq2", "zcu102", pin="topology")
    adc, dac = system.converter
    assert (adc.M, adc.L, adc.F, adc.S, adc.Np) == (2, 4, 1, 1, 16)
    assert (adc.K, adc.N, adc.CS, adc.HD) == (32, 14, 2, 1)
    assert (dac.M, dac.L, dac.F, dac.S, dac.Np) == (2, 4, 1, 1, 16)
    assert (dac.K, dac.N, dac.HD) == (32, 16, 1)
    assert adc.sample_clock == 1e9 and dac.sample_clock == 1e9
    assert system.vcxo == 125e6
    assert type(system.clock).__name__ == "ad9523_1"
    assert system.fpga.transceiver_type == "GTHE4"


def test_pin_levels_differ_in_what_is_fixed():
    pinned = boards.build("daq2", "zcu102", pin="reference")
    free = boards.build("daq2", "zcu102", pin="topology")
    assert pinned.fpga.qpll_clkout_rate == 2
    assert pinned.clock.m1 == 3 and pinned.clock.n2 == 24
    assert free.clock.n2 != 24
    assert pinned.fpga.out_clk_select and not isinstance(
        free.fpga.out_clk_select, dict
    )


def test_the_wiring_of_the_board_holds_at_both_pin_levels():
    # On daq2 the link clock is the output clock of the transceiver, so
    # the transceiver reference need not be the link clock. That is how
    # the board is wired, not a choice of the release: it is a deviation
    # of the design and holds at both pin levels.
    for carrier in ("zcu102", "zc706"):
        design = boards.get_preset("daq2", carrier).design
        (deviation,) = design.deviations
        assert deviation.key == "fpga.ref_clock_constraint"
        assert "daq2_bd.tcl:162,190" in deviation.reason
        for pin in ("reference", "topology"):
            system = boards.build("daq2", carrier, pin=pin)
            assert system.fpga.ref_clock_constraint == "Unconstrained", pin
    # A board without the deviation keeps the rule of the FPGA model
    default = adijif.system("ad9680", "ad9523_1", "xilinx", 125e6)
    system = boards.build_preset(synthetic.bench_mxfe(reference=True))
    assert system.fpga.ref_clock_constraint == (
        default.fpga.ref_clock_constraint
    )
    assert system.fpga.ref_clock_constraint != "Unconstrained"


def test_a_free_solve_can_be_brought_to_the_shipped_clocks():
    # The two pin levels solve the same board: a free build takes the
    # pins of the release one by one, here as overrides and rate
    # constraints, and arrives at the reference
    overrides = {
        "rx.xcvr_pll": "XCVR_CPLL",
        "tx.xcvr_pll": "XCVR_QPLL",
        "rx.out_clk": "XCVR_PROGDIV_CLK",
        "tx.out_clk": "XCVR_PROGDIV_CLK",
        "fpga.qpll_clkout_rate": 2,
        "clock.m1": 3,
        "clock.n2": 24,
        "clock.r2": 1,
        "clock.use_vcxo_double": False,
    }
    system = boards.build("daq2", "zcu102", pin="topology", overrides=overrides)
    clocks = system.board.clocks
    for role, rate in (
        ("rx.fpga-ref", 500e6),
        ("tx.fpga-ref", 500e6),
        ("rx.sysref", 7812500.0),
        ("tx.sysref", 7812500.0),
    ):
        clocks.constrain(roles.clock_key(role, system), equal_to=rate)
    report = boards.check(system, system.solve())
    assert {row.verdict for row in report.rows} == {
        "match",
        "design",
        "reported",
        "rule",
    }


def test_the_solver_is_checked_when_the_system_is_built():
    # Every carrier is a Xilinx one, whose transceiver model is solved
    # with CPLEX only
    for solver in ("gekko", "cplex", None):
        with pytest.raises(ValueError, match="Choices: CPLEX") as info:
            boards.build("daq2", "zcu102", solver=solver)
        assert repr(solver) in str(info.value)
    with pytest.raises(ValueError, match="Choices: CPLEX"):
        boards.solve("daq2", "zc706", pin="topology", solver="gekko")
    with pytest.raises(ValueError, match="Choices: CPLEX"):
        boards.solve_upstream(synthetic.bench_mxfe(), solver="gekko")


def test_a_preset_is_what_is_built():
    for call in (boards.build_preset, boards.solve_preset):
        with pytest.raises(TypeError, match="takes a Preset") as info:
            call(None)
        assert "get_preset" in str(info.value)
        with pytest.raises(TypeError, match="takes a Preset, not str"):
            call("daq2")


def test_reference_of_a_preset_that_is_no_entry():
    # Not blocked: it is ready and can be built. It has no reference
    # because no release ships it.
    preset = synthetic.bench_mxfe()
    assert preset.status == "ready" and preset.entry is None
    spec = preset.board
    boards.register(spec)
    try:
        with pytest.raises(ValueError) as info:
            boards.reference(spec.name, "zcu102")
        text = str(info.value)
        assert "is not an entry of kuiper_2026_r1" in text
        assert "blocked" not in text
        assert not isinstance(info.value, boards.BoardNotBuildable)
    finally:
        registry._reset()


def test_unknown_pin_lists_the_choices():
    with pytest.raises(ValueError, match="Choices: reference, topology"):
        boards.build("daq2", "zcu102", pin="strict")


def test_solve_returns_the_solution_with_its_report():
    solution = boards.solve("daq2", "zc706")
    assert type(solution.system) is adijif.system
    assert solution.config["fpga_AD9680"]["type"] == "qpll"
    assert solution.upstream == {}
    row = solution.report.row("outputs.ADC_SYSREF.rx.sysref.rate_hz")
    assert (row.expected, row.actual, row.source, row.verdict) == (
        7812500.0,
        7812500.0,
        "dt",
        "match",
    )
    assert solution.report.row("clock.vco").verdict == "reported"
    again = boards.check(solution.system, solution.config)
    assert again == solution.report


def test_check_needs_a_built_system():
    system = adijif.system("ad9680", "ad9523_1", "xilinx", 125e6)
    with pytest.raises(ValueError, match="adijif.boards.build"):
        boards.check(system, {})


# --- the reference is enforced ------------------------------------------


def test_mismatch_on_an_asserted_value_raises():
    reference = boards.reference("daq2", "zcu102")
    clock = dict(reference.clock)
    clock["n2"] = dataclasses.replace(clock["n2"], value=25)
    preset = _daq2_with(reference={"clock": clock})
    with pytest.raises(boards.ReferenceMismatch) as info:
        boards.solve_preset(preset)
    error = info.value
    assert error.name == "daq2/zcu102/default"
    assert [row.path for row in error.rows] == ["clock.n2"]
    row = error.rows[0]
    assert (row.expected, row.actual, row.source) == (25, 24, "runtime")
    for text in ("clock.n2", "25", "24", "runtime"):
        assert text in str(error)
    assert error.report.row("clock.m1").verdict == "match"


def test_mismatch_on_a_derived_value_is_only_reported():
    reference = boards.reference("daq2", "zcu102")
    clock = dict(reference.clock)
    clock["vco"] = Val(2.95e9, "derived")
    preset = _daq2_with(reference={"clock": clock})
    solution = boards.solve_preset(preset)
    row = solution.report.row("clock.vco")
    assert (row.verdict, row.actual) == ("reported", 3e9)


def test_a_wrong_framing_value_raises_at_either_pin():
    reference = boards.reference("daq2", "zcu102")
    links = list(reference.links)
    jesd = dict(links[1].jesd)
    jesd["K"] = dataclasses.replace(jesd["K"], value=16)
    links[1] = dataclasses.replace(links[1], jesd=jesd)
    preset = _daq2_with(reference={"links": tuple(links)})
    for pin in ("reference", "topology"):
        with pytest.raises(boards.ReferenceMismatch) as info:
            boards.solve_preset(preset, pin=pin)
        assert [row.path for row in info.value.rows] == ["tx.jesd.K"]


def test_a_free_solve_may_choose_another_clock_tree():
    solution = boards.solve("daq2", "zcu102", pin="topology")
    verdicts = {row.path: row.verdict for row in solution.report.rows}
    assert solution.report.ok
    assert "differs" in verdicts.values()
    assert verdicts["rx.lane_rate_hz"] == "match"
    assert verdicts["rx.jesd.K"] == "design"


def test_reference_pins_the_asserted_output_rates():
    # 31.25 MHz, the LMFC itself, is a legal SYSREF too. When the reference
    # says so, the pinned solve has to come out there.
    reference = boards.reference("daq2", "zcu102")
    outputs = []
    for output in reference.outputs:
        if output.label in ("ADC_SYSREF", "DAC_SYSREF"):
            output = dataclasses.replace(
                output,
                rate_hz=Val(31250000.0, "dt", cite="test"),
                divider=Val(32, "dt", cite="test"),
            )
        outputs.append(output)
    preset = _daq2_with(reference={"outputs": tuple(outputs)})
    solution = boards.solve_preset(preset)
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["AD9680_sysref"] == {"rate": 31250000.0, "divider": 32}
    assert clocks["AD9144_sysref"] == {"rate": 31250000.0, "divider": 32}


# --- overrides ------------------------------------------------------------


def test_override_keys_are_a_closed_set():
    for key in ("vcxo_hz", "rx.rate", "orx.sample_rate", "clock", "pll.x.n"):
        with pytest.raises(ValueError) as info:
            boards.build("daq2", "zcu102", pin="topology", overrides={key: 1})
        assert key in str(info.value)
    with pytest.raises(ValueError, match="Forms: vcxo, <link>.sample_rate"):
        boards.build("daq2", "zcu102", overrides={"nope": 1})
    with pytest.raises(ValueError, match="unknown name 'Q'"):
        boards.build("daq2", "zcu102", overrides={"rx.jesd": {"Q": 1}})
    assert "<link>.xcvr_pll" in boards.OVERRIDE_KEYS


@pytest.mark.parametrize(
    "overrides",
    [
        {"vcxo": 100e6},
        {"rx.sample_rate": 500e6},
        {"rx.jesd": {"L": 2}},
        {"tx.xcvr_pll": "XCVR_CPLL"},
        {"tx.xcvr_pll_dividers": {"m": 2, "n": 40}},
        {"tx.xcvr_pll_dividers": {"n": 40}},
        {"tx.xcvr_pll_dividers": {"n1": 5}},
        {"tx.xcvr_pll_dividers": None},
        {"rx.out_clk": "XCVR_REFCLK"},
        {"clock.m1": 4},
        {"fpga.qpll_clkout_rate": 1},
    ],
)
def test_override_that_contradicts_a_pin_raises(overrides):
    with pytest.raises(ValueError, match="contradicts the pin") as info:
        boards.build("daq2", "zcu102", pin="reference", overrides=overrides)
    assert "pin='topology'" in str(info.value)


def test_override_that_repeats_a_pin_is_accepted():
    overrides = {
        "vcxo": 125e6,
        "rx.sample_rate": 1e9,
        "rx.jesd": {"L": 4, "M": 2},
        "tx.xcvr_pll": "XCVR_QPLL0",
        "tx.xcvr_pll_dividers": {"n": 20},
        "clock.m1": 3,
    }
    system = boards.build("daq2", "zcu102", overrides=overrides)
    assert system.board.overrides == overrides
    assert boards.check(system, system.solve()).ok


def test_override_applies_under_topology():
    overrides = {"tx.xcvr_pll": "XCVR_CPLL", "clock.m1": 3}
    solution = boards.solve(
        "daq2", "zcu102", pin="topology", overrides=overrides
    )
    assert solution.config["fpga_AD9144"]["type"] == "cpll"
    assert solution.config["clock"]["m1"] == 3
    assert solution.report.row("tx.xcvr_pll").verdict == "differs"


def test_the_on_chip_dividers_of_a_design_are_pins():
    # The variant runs at 12 GSPS / 2 with D = 1. With 125 MSPS the DAC clock
    # is 36 times that, 4.5 GHz, and the VCO starts at 5.8 GHz: D is 2
    name = ("ad9081_fmca_ebz", "zc706", "np12")
    pinned = boards.build(*name)
    assert {"converters.mxfe.r = 1", "converters.mxfe.d = 1"} <= set(
        pinned.board.pins
    )
    assert (pinned.converter.r, pinned.converter.d) == (1, 1)
    rates = {"rx.sample_rate": 125e6, "tx.sample_rate": 125e6}
    free = boards.solve(*name, pin="topology", overrides=rates)
    assert free.config["converter"]["pll_config"]["d"] == 2
    assert free.config["converter"]["clocking_option"] == "integrated_pll"
    # The ADC clock divider of a part without a DAC is no such pin
    part = boards.build("ad9209_fmca_ebz", "vck190", pin="topology").converter
    assert part.l == 3 and part.r != 1


@pytest.mark.parametrize(
    "name, pin, given",
    [
        (("ad9081_fmca_ebz", "vck190"), "reference", {"pll_config.r"}),
        (("ad9081_fmca_ebz", "vck190"), "topology", set()),
        (
            ("ad9081_fmca_ebz", "zc706", "np12"),
            "reference",
            {"pll_config.r", "pll_config.d"},
        ),
        (("ad9209_fmca_ebz", "vck190"), "reference", {"l", "pll_config.r"}),
        (("ad9209_fmca_ebz", "vck190"), "topology", {"l"}),
    ],
)
def test_the_report_tells_given_converter_dividers(name, pin, given):
    report = boards.solve(*name, pin=pin).report
    start = "converters.mxfe."
    found = {
        row.path.removeprefix(start): row.verdict
        for row in report.rows
        if row.path.startswith(start)
    }
    assert {key for key, how in found.items() if how == "design"} == given
    # What follows from them is worked out
    if pin == "reference":
        assert found["pll_config.n_vco"] == "match"


def _dividers(config, name):
    keys = ("m", "n", "n1", "n2")
    link = config[f"fpga_{name}"]
    return {key: link[key] for key in keys if key in link}


def test_the_dividers_of_a_design_are_pinned():
    # 500 MHz makes 10 GHz with 20 / 1, 40 / 2, 60 / 3 and 80 / 4, and
    # 5 GHz with 5 * 2 / 1 and three other sets
    design = boards.get_preset("daq2", "zcu102").design
    given = {"rx": {"m": 2, "n1": 4, "n2": 5}, "tx": {"m": 3, "n": 60}}
    assert set(given) == {link.name for link in design.links}
    entry = boards.get_preset("daq2", "zcu102").entry
    reference = dataclasses.replace(
        entry.reference,
        links=tuple(
            dataclasses.replace(
                link,
                fpga={
                    key: Val(value, "runtime", cite="x:1")
                    for key, value in given[link.name].items()
                },
            )
            for link in entry.reference.links
        ),
    )
    preset = dataclasses.replace(
        boards.get_preset("daq2", "zcu102"),
        design=dataclasses.replace(
            design,
            links=tuple(
                dataclasses.replace(link, xcvr_pll_dividers=given[link.name])
                for link in design.links
            ),
        ),
        entry=dataclasses.replace(entry, reference=reference),
    )
    solution = boards.solve_preset(preset)
    assert _dividers(solution.config, "AD9680") == given["rx"]
    assert _dividers(solution.config, "AD9144") == given["tx"]
    # The solve had no other set to return
    assert solution.report.row("tx.fpga.n").verdict == "design"
    assert solution.report.row("rx.fpga.n1").verdict == "design"
    pins = solution.system.board.pins
    assert "tx.xcvr_pll_dividers = {'m': 3, 'n': 60}" in pins

    # They are a choice, not the wiring: a free solve does not have them
    system = boards.build_preset(preset, pin="topology")
    assert system.fpga.xcvr_pll_dividers is None
    assert not system.board.pins
    report = boards.check(system, system.solve())
    assert report.row("tx.fpga.n").verdict in ("match", "differs")


def test_a_given_divider_that_the_reference_does_not_have_is_a_mismatch():
    preset = boards.get_preset("daq2", "zcu102")
    rx, tx = preset.design.links
    design = dataclasses.replace(
        preset.design,
        links=(rx, dataclasses.replace(tx, xcvr_pll_dividers={"n": 40})),
    )
    preset = dataclasses.replace(preset, design=design)
    system = boards.build_preset(preset)
    report = boards.check(system, system.solve())
    verdicts = {
        name: report.row(f"tx.fpga.{name}").verdict for name in ("m", "n")
    }
    # M follows from N: the solver found it
    assert verdicts == {"m": "mismatch", "n": "mismatch"}
    assert report.row("rx.fpga.m").verdict == "design"


def test_the_dividers_can_be_overridden():
    solution = boards.solve(
        "daq2",
        "zcu102",
        pin="topology",
        overrides={
            "tx.xcvr_pll": "XCVR_QPLL",
            "tx.xcvr_pll_dividers": {"m": 4},
            "rx.xcvr_pll_dividers": None,
        },
    )
    assert _dividers(solution.config, "AD9144")["m"] == 4
    assert solution.report.row("tx.fpga.m").verdict == "differs"
    for value, text in (
        (40, "takes a dict of dividers by name"),
        ({"d": 1}, "tx.xcvr_pll_dividers.*Invalid divider 'd'"),
    ):
        with pytest.raises(ValueError, match=text):
            boards.build(
                "daq2",
                "zcu102",
                pin="topology",
                overrides={"tx.xcvr_pll_dividers": value},
            )
    with pytest.raises(ValueError, match="Use <link>.xcvr_pll_dividers"):
        boards.build(
            "daq2",
            "zcu102",
            pin="topology",
            overrides={"fpga.xcvr_pll_dividers": None},
        )


def test_override_of_rate_and_framing_under_topology():
    overrides = {
        "rx.sample_rate": 500e6,
        "rx.jesd": {"L": 2, "M": 2, "F": 2, "HD": 0},
    }
    system = boards.build("daq2", "zcu102", pin="topology", overrides=overrides)
    adc = system.converter[0]
    assert adc.sample_clock == 500e6
    assert (adc.L, adc.F) == (2, 2)


def test_solve_with_a_rate_and_framing_override_returns_a_solution():
    # The reference describes the shipped rate and framing. A row whose
    # input an override replaced is not a failure of the solve.
    overrides = {
        "rx.sample_rate": 500e6,
        "rx.jesd": {"L": 2, "F": 2, "HD": 0},
    }
    solution = boards.solve(
        "daq2", "zcu102", pin="topology", overrides=overrides
    )
    report = solution.report
    assert report.ok
    assert solution.config["jesd_AD9680"]["L"] == 2
    row = report.row("rx.jesd.L")
    assert (row.expected, row.actual, row.verdict) == (4, 2, "overridden")
    assert report.row("rx.jesd.F").verdict == "overridden"
    # HD of this link is derived in the reference: shown, never compared
    assert report.row("rx.jesd.HD").verdict == "reported"
    row = report.row("rx.sample_rate_hz")
    assert (row.actual, row.verdict) == (500e6, "overridden")
    # What the override left alone is still held to the reference
    assert report.row("rx.jesd.M").verdict == "match"
    assert report.row("rx.jesd.K").verdict == "design"
    assert report.row("rx.lane_rate_hz").verdict == "match"
    assert report.row("tx.sample_rate_hz").verdict == "match"
    assert report.row("tx.jesd.L").verdict == "match"
    # An override that states the shipped value changes nothing
    same = boards.solve(
        "daq2", "zcu102", pin="topology", overrides={"rx.jesd": {"L": 4}}
    )
    assert same.report.row("rx.jesd.L").verdict == "match"
    solution = boards.solve(
        "daq2", "zcu102", pin="topology", overrides={"vcxo": 100e6}
    )
    assert solution.report.row("clock.vcxo").verdict == "overridden"


def test_a_framing_row_that_differs_without_an_override_still_fails():
    # Only the rows an override names are excused
    solution = boards.solve(
        "daq2", "zcu102", pin="topology", overrides={"rx.jesd": {"HD": 1}}
    )
    reference = solution.system.board.preset.reference
    rx = reference.links[0]
    jesd = dict(rx.jesd)
    jesd["L"] = Val(8, "dt", cite="x")
    jesd["HD"] = Val(0, "dt", cite="x")
    wrong = dataclasses.replace(
        reference,
        links=(dataclasses.replace(rx, jesd=jesd), reference.links[1]),
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert [row.path for row in report.mismatches] == ["rx.jesd.L"]
    assert report.row("rx.jesd.HD").verdict == "overridden"


@pytest.mark.parametrize(
    "pin, overrides, text",
    [
        # The transceiver choice of a link has its own key, which is
        # checked against the pin of the link
        (
            "reference",
            {"fpga.sys_clk_select": "XCVR_QPLL1"},
            "Use <link>.xcvr_pll",
        ),
        ("topology", {"fpga.out_clk_select": "XCVR_REFCLK"}, "<link>.out_clk"),
        # A datapath setting of the design is a pin
        (
            "reference",
            {"rx.datapath.decimation": 2},
            "contradicts the pin rx.datapath.decimation=1",
        ),
        (
            "reference",
            {"rx.datapath.nco_mode": 1},
            "is not a setting of the design",
        ),
        # Framing and rate are not datapath attributes
        ("topology", {"rx.datapath.K": 16}, "Use rx.jesd"),
        ("topology", {"rx.datapath.L": 2}, "Use rx.jesd"),
        ("topology", {"rx.datapath.sample_clock": 1e9}, "Use rx.sample_rate"),
        # Not settings at all
        ("topology", {"clock.solve": 5}, "'solve' is a method"),
        ("topology", {"fpga.name": 1}, "'name' is not a setting"),
        ("topology", {"clock.model": 1}, "'model' is not a setting"),
        ("topology", {"fpga.solver": "x"}, "'solver' is not a setting"),
        ("topology", {"vcxo": "125e6"}, "vcxo takes a rate in hertz"),
        ("topology", {"rx.sample_rate": None}, "takes a rate in hertz"),
        # A deviation is wiring, so under pin="reference" it is a pin too
        (
            "reference",
            {"fpga.ref_clock_constraint": "CORE_CLOCK"},
            "contradicts the pin fpga.ref_clock_constraint='Unconstrained'",
        ),
        # A JESD value the design leaves to the mode table is pinned to
        # what the table gives
        (
            "reference",
            {"tx.jesd": {"CS": 1}},
            "contradicts the pin tx.jesd.CS=0",
        ),
    ],
)
def test_overrides_are_a_closed_and_strict_set(pin, overrides, text):
    with pytest.raises(ValueError, match=text):
        boards.build("daq2", "zcu102", pin=pin, overrides=overrides)


def test_overrides_that_agree_with_what_is_in_effect_are_accepted():
    overrides = {
        "tx.jesd": {"CS": 0},
        "rx.datapath.decimation": 1,
        "fpga.ref_clock_constraint": "Unconstrained",
    }
    system = boards.build("daq2", "zcu102", overrides=overrides)
    assert boards.check(system, system.solve()).ok
    # and under topology a datapath setting can change
    system = boards.build(
        "daq2",
        "zcu102",
        pin="topology",
        overrides={"fpga.ref_clock_constraint": "CORE_CLOCK"},
    )
    assert system.fpga.ref_clock_constraint == "CORE_CLOCK"


def test_overrides_have_to_be_a_mapping():
    with pytest.raises(TypeError, match="overrides takes a mapping"):
        boards.build("daq2", "zcu102", overrides=[("vcxo", 125e6)])


def test_override_of_an_attribute_the_model_lacks():
    with pytest.raises(ValueError, match="no public attribute 'm9'"):
        boards.build(
            "daq2", "zcu102", pin="topology", overrides={"clock.m9": 1}
        )
    with pytest.raises(ValueError, match="no public attribute '_m1'"):
        boards.build(
            "daq2", "zcu102", pin="topology", overrides={"clock._m1": 1}
        )


def _refused(overrides, preset=None, pin="topology"):
    """Message of the ValueError a build with the overrides raises."""
    preset = preset or boards.get_preset("daq2", "zcu102")
    with pytest.raises(ValueError) as info:
        boards.build_preset(preset, pin=pin, overrides=overrides)
    return str(info.value)


@pytest.mark.parametrize(
    "value", ["False", "FALSE", "no", "", 0, 1, None, [False], {"a": False}]
)
@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_a_switch_takes_a_boolean_only(pin, value):
    # "False" is a true value in Python: it would switch the setting on
    message = _refused({"fpga.disable_qpll1": value}, pin=pin)
    assert "fpga.disable_qpll1" in message
    assert "takes true or false" in message
    assert repr(value) in message


@pytest.mark.parametrize("value", [False, True, np.bool_(True)])
def test_a_switch_takes_both_booleans(value):
    system = boards.build(
        "daq2",
        "zcu102",
        pin="topology",
        overrides={"fpga.disable_qpll1": value, "clock.use_vcxo_double": False},
    )
    assert system.fpga.disable_qpll1 == value
    assert system.clock.use_vcxo_double is False


def test_a_list_of_switches_takes_a_list_of_booleans():
    preset = synthetic.bench_mxfe()
    key = "rx.datapath.cddc_enabled"
    for value in (["no"] * 4, [0, 0, 0, 0], False):
        message = _refused({key: value}, preset)
        assert key in message
        assert "takes a list of true or false" in message
    system = boards.build_preset(
        preset, pin="topology", overrides={key: [True] * 4}
    )
    link = system.board.links["rx"].link
    assert link.datapath.cddc_enabled == [True] * 4


@pytest.mark.parametrize(
    "key",
    [
        "fpga.ref_clock_max",
        "clock.vco_min",
        "clock.m1",
        "rx.datapath.decimation",
    ],
)
@pytest.mark.parametrize("value", ["x", "3", None, True, {"a": 1}])
def test_a_numeric_setting_takes_numbers_only(key, value):
    message = _refused({key: value})
    assert key in message
    assert "takes a number" in message
    assert repr(value) in message


def test_a_list_of_numbers_is_for_a_setting_with_choices():
    # A divider can be left to the solver within a list, a limit cannot
    system = boards.build(
        "daq2", "zcu102", pin="topology", overrides={"clock.m1": [3, 4]}
    )
    assert system.clock.m1 == [3, 4]
    assert "clock.m1" in _refused({"clock.m1": [3, "4"]})
    message = _refused({"fpga.ref_clock_max": [500e6]})
    assert "fpga.ref_clock_max" in message
    assert "takes a number, not [500000000.0]" in message


@pytest.mark.parametrize("value", [5, True, None])
def test_a_named_choice_takes_text(value):
    message = _refused({"fpga.transceiver_type": value})
    assert "fpga.transceiver_type" in message
    assert "takes text" in message


@pytest.mark.parametrize(
    "value, text",
    [
        ({"K": "x"}, "rx.jesd.K takes a number, not 'x'"),
        ({"K": None}, "rx.jesd.K takes a number, not None"),
        ({"M": [2]}, "rx.jesd.M takes a number, not [2]"),
        ({"HD": True}, "rx.jesd.HD takes a number, not True"),
        ({"jesd_class": [1]}, "rx.jesd.jesd_class takes text, not [1]"),
    ],
)
@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_jesd_overrides_take_numbers(pin, value, text):
    assert text in _refused({"rx.jesd": value}, pin=pin)


def test_a_jesd_value_can_be_left_to_the_mode_table():
    # HD is 1 on the four lanes of the board and 0 in this mode
    overrides = {
        "rx.sample_rate": 500e6,
        "rx.jesd": {"L": 2, "F": 2, "HD": None},
    }
    system = boards.build("daq2", "zcu102", pin="topology", overrides=overrides)
    adc = system.converter[0]
    assert (adc.L, adc.HD) == (2, 0)


@pytest.mark.parametrize(
    "overrides, key",
    [
        ({"vcxo": math.nan}, "vcxo"),
        ({"vcxo": math.inf}, "vcxo"),
        ({"rx.sample_rate": math.nan}, "rx.sample_rate"),
        ({"fpga.ref_clock_max": math.inf}, "fpga.ref_clock_max"),
        ({"clock.vco_min": -math.inf}, "clock.vco_min"),
        ({"clock.m1": [3, math.nan]}, "clock.m1"),
        ({"rx.jesd": {"K": math.nan}}, "rx.jesd"),
        ({"fpga.qpll_clkout_rate": [{"a": math.inf}]}, "qpll_clkout_rate"),
    ],
)
@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_overrides_are_finite(pin, overrides, key):
    message = _refused(overrides, pin=pin)
    assert key in message
    assert "is not finite" in message


@pytest.mark.parametrize(
    "overrides, texts",
    [
        ({"clock.m1": 99}, ["clock.m1=99", "[3, 4, 5]"]),
        ({"fpga.max_lane_rate": 5}, ["fpga.max_lane_rate=5"]),
        (
            {"fpga.ref_clock_constraint": "nope"},
            ["fpga.ref_clock_constraint='nope'", "Unconstrained"],
        ),
        (
            {"rx.datapath.decimation": 3},
            ["rx.datapath.decimation=3", "Choices: 1, 2, 4, 8, 16"],
        ),
        ({"rx.jesd": {"CS": 9}}, ["rx.jesd.CS=9", "Choices: 0, 1, 2, 3"]),
        ({"rx.jesd": {"K": 16}}, ["rx.jesd={'K': 16}", "Invalid K value"]),
        ({"rx.xcvr_pll": "nope"}, ["rx.xcvr_pll", "XCVR_CPLL"]),
        (
            {"rx.out_clk": "nope", "tx.out_clk": "XCVR_REFCLK"},
            ["rx.out_clk='nope'", "XCVR_PROGDIV_CLK"],
        ),
    ],
)
def test_a_value_the_model_refuses_is_named(overrides, texts):
    message = _refused(overrides)
    for text in texts:
        assert text in message


def test_only_a_refusal_of_the_model_is_a_value_error(monkeypatch):
    # A failure of another kind while wiring is a bug and stays visible
    def fail(self):
        raise KeyError("wiring")

    monkeypatch.setattr(adijif.system, "initialize", fail)
    with pytest.raises(KeyError, match="wiring"):
        boards.build("daq2", "zcu102")


def test_out_clk_for_one_link_only_is_refused():
    with pytest.raises(ValueError, match="for every link or for none"):
        boards.build(
            "daq2",
            "zcu102",
            pin="topology",
            overrides={"rx.out_clk": "XCVR_REFCLK"},
        )


# --- design features ------------------------------------------------------


def test_blocked_preset_is_not_built():
    # An invented board, so that no family that is entered changes this
    preset = synthetic.PRESETS["bench_new_part"]
    assert preset.status == "blocked"
    for call in (boards.build_preset, boards.solve_preset):
        with pytest.raises(boards.BoardNotBuildable) as info:
            call(preset)
        assert info.value.name == "bench_new_part/zcu102/default"
        assert info.value.blockers == preset.blockers
        assert "adijif has no converter model 'AD0000'" in str(info.value)
    assert issubclass(boards.BoardNotBuildable, NotImplementedError)


def test_configure_hook_and_deviations():
    calls = []

    def configure(system, preset):
        calls.append((type(system).__name__, preset.name))
        system.converter[0].K = 24

    deviation = Deviation("clock.m1", 5, "test")
    preset = _daq2_with(
        design={"configure": configure, "deviations": (deviation,)}
    )
    system = boards.build_preset(preset, pin="topology")
    assert calls == [("system", "daq2/zcu102/default")]
    assert system.converter[0].K == 24
    assert system.clock.m1 == 5
    bad = _daq2_with(design={"deviations": (Deviation("vcxo", 1, "no"),)})
    with pytest.raises(ValueError, match="not clock.<attr>"):
        boards.build_preset(bad, pin="topology")


def _mxfe_with_hd(value, reference=None, **link):
    """The AD9081 bench with another HD on the RX link than its mode has."""
    spec = synthetic.BENCH_MXFE
    (variant,) = spec.carriers["zcu102"]
    rx, tx = variant.links
    variant = dataclasses.replace(
        variant,
        links=(dataclasses.replace(rx, **{"HD": None, **link}), tx),
        deviations=(Deviation("rx.jesd.HD", value, "test"),),
    )
    spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    if reference is None:
        rx, tx = synthetic.BENCH_MXFE_REFERENCE.links
        hd = Val(value, "dt", cite="synthetic.dts:1")
        rx = dataclasses.replace(rx, jesd={**rx.jesd, "HD": hd})
        reference = dataclasses.replace(
            synthetic.BENCH_MXFE_REFERENCE, links=(rx, tx)
        )
    return synthetic.preset(spec, "zcu102", reference=reference)


def test_a_release_can_set_another_hd_than_the_mode_table():
    preset = _mxfe_with_hd(1)
    assert preset.status == "ready"
    solution = boards.solve_preset(preset)
    assert solution.config["jesd_adc"]["HD"] == 1
    assert solution.config["jesd_adc"]["jesd_mode"] == "10.0"
    # The mode table does not confirm it, and the report does not say so
    row = solution.report.row("rx.jesd.HD")
    assert (row.expected, row.actual, row.verdict) == (1, 1, "design")
    assert solution.report.row("tx.jesd.HD").verdict == "match"
    # A release that sets the other value is not reproduced
    report = boards.check(
        solution.system,
        solution.config,
        reference=synthetic.BENCH_MXFE_REFERENCE,
    )
    assert [row.path for row in report.mismatches] == ["rx.jesd.HD"]


def _mxfe_with_limit(value, key="rx.bit_clock_min"):
    """The AD9081 bench, both links JESD204B, with a lower limit."""
    spec = synthetic.BENCH_MXFE
    (variant,) = spec.carriers["zcu102"]
    variant = dataclasses.replace(
        variant, deviations=(Deviation(key, value, "test"),)
    )
    spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    return synthetic.preset(
        spec, "zcu102", reference=synthetic.BENCH_MXFE_REFERENCE
    )


def test_a_release_can_run_a_link_below_the_data_sheet():
    # The model starts JESD204B at 1.5 Gbps
    system = boards.build_preset(_mxfe_with_limit(1.2e9))
    link = system.converter.adc
    assert link.jesd_class == "jesd204b"
    assert link.bit_clock_min == 1.2e9
    assert link.bit_clock_min_available["jesd204c"] == 6e9
    # Neither the other link nor another system has it
    assert system.converter.dac.bit_clock_min == 1.5e9
    other = boards.build_preset(synthetic.PRESETS["bench_mxfe"])
    assert other.converter.adc.bit_clock_min == 1.5e9


def test_a_lower_limit_belongs_to_the_class_of_the_design():
    class_c = {"jesd_class": "jesd204c", "K": 64}
    system = boards.build_preset(
        _mxfe_with_limit(1.2e9),
        pin="topology",
        overrides={"rx.jesd": class_c, "tx.jesd": class_c},
    )
    link = system.converter.adc
    assert link.bit_clock_min_available == {
        "jesd204b": 1.5e9,
        "jesd204c": 6e9,
    }


@pytest.mark.parametrize(
    "key, value, message",
    [
        ("rx.bit_clock_min", 1.5e9, "is no deviation: .* takes 1500000000"),
        ("rx.bit_clock_min", 0, "above 0"),
        ("aux.bit_clock_min", 1.2e9, "names no link. Links: rx, tx"),
    ],
)
def test_a_lower_limit_that_says_nothing_is_refused(key, value, message):
    with pytest.raises(ValueError, match=message):
        boards.build_preset(_mxfe_with_limit(value, key))


def test_an_hd_deviation_belongs_to_the_framing_of_the_design():
    preset = _mxfe_with_hd(1)

    def hd(pin, value):
        system = boards.build_preset(
            preset, pin=pin, overrides={"rx.jesd": value}
        )
        return system.board.links["rx"].link.HD

    # It is wiring, so it holds at both levels
    assert boards.build_preset(preset, pin="topology").converter.adc.HD == 1
    assert hd("reference", {"HD": 1}) == 1
    with pytest.raises(ValueError, match="contradicts the pin rx.jesd.HD=1"):
        hd("reference", {"HD": 0})
    # Another framing, or HD itself, puts the mode table back in charge
    assert hd("topology", {"HD": 0}) == 0
    assert hd("topology", {"HD": None}) == 0
    assert hd("topology", {"M": 4, "L": 4, "F": 2, "HD": None}) == 0
    assert hd("topology", {"M": 4, "L": 4, "F": 2}) == 0
    assert hd("topology", {"M": 8, "L": 4}) == 1
    # The value of the release can be stated, and N and CS are no framing
    assert hd("topology", {"HD": 1}) == 1
    assert hd("topology", {"CS": None}) == 1
    assert hd("topology", {"N": 12}) == 1


@pytest.mark.parametrize(
    "value, message",
    [
        ({"N": None}, "that of AD9081_RX has none. Give a number"),
        ({"L": 2, "F": 6, "Np": 12}, "An override of Np has to state N"),
        ({"jesd_class": "jesd204c"}, "leaves .*K=32.* as in the design"),
        (
            {"M": 6, "L": 6, "F": 4, "S": 2},
            "modes 15.11, 15.0 of AD9081_RX .* cannot choose",
        ),
    ],
)
def test_a_framing_override_that_cannot_be_applied(value, message):
    preset = boards.from_kuiper(ZCU102 + "m8_l4")
    with pytest.raises(ValueError, match=message):
        boards.build_preset(
            preset, pin="topology", overrides={"rx.jesd": value}
        )


def test_none_can_restate_what_the_design_leaves_to_the_mode_table():
    preset = boards.from_kuiper("zynqmp-zcu102-rev10-fmcdaq2")
    system = boards.build_preset(preset, overrides={"tx.jesd": {"CS": None}})
    assert system.board.links["tx"].link.CS == 0
    # With a deviation None asks for the mode table, and that is no pin
    with pytest.raises(ValueError, match="contradicts the pin"):
        boards.build_preset(
            _mxfe_with_hd(1), overrides={"rx.jesd": {"HD": None}}
        )


@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_restating_the_framing_does_not_hide_another_hd(pin):
    preset = boards.from_kuiper(ZCU102 + "m8_l4")
    system = boards.build_preset(
        preset, pin=pin, overrides={"rx.jesd": {"M": 8}}
    )
    system.converter.adc.HD = 1
    row = boards.check(system, system.solve()).row("rx.jesd.HD")
    assert (row.expected, row.actual, row.verdict) == (0, 1, "mismatch")


ZCU102 = "zynqmp-zcu102-rev10-ad9081/"
FULL_BAND = {
    "tx.jesd": {"M": 4, "L": 8, "F": 1},
    "tx.sample_rate": 1e9,
    "tx.datapath.cduc_interpolation": 12,
    "tx.datapath.fduc_interpolation": 1,
}


@pytest.mark.parametrize(
    "boot_dir, overrides, value, verdict",
    [
        # The release has 1 where the table has 0 for both framings
        (
            "204b_txmode9_rxmode4",
            {"tx.jesd": {"L": 8, "F": 2}},
            0,
            "overridden",
        ),
        ("204b_txmode9_rxmode4", {"tx.jesd": {"CS": None}}, 1, "design"),
        ("m4_l8", {"tx.jesd": {"HD": 0}}, 0, "design"),
        # The design states 0, the mode with one octet per frame has 1
        ("m8_l4", FULL_BAND, 1, "overridden"),
    ],
)
def test_hd_follows_the_framing_of_an_override(
    boot_dir, overrides, value, verdict
):
    preset = boards.from_kuiper(ZCU102 + boot_dir)
    solution = boards.solve_preset(preset, pin="topology", overrides=overrides)
    assert solution.config["jesd_dac"]["HD"] == value
    row = solution.report.row("tx.jesd.HD")
    assert (row.actual, row.verdict) == (value, verdict)


@pytest.mark.parametrize(
    "deviation, link, message",
    [
        (Deviation("rx.jesd.HD", 0, "x"), {}, "is what mode 10.0 has"),
        (Deviation("rx.jesd.HD", 1, "x"), {"HD": 0}, "leave HD out"),
        (Deviation("rx.jesd.K", 16, "x"), {}, "is not <link>.jesd.HD"),
        (Deviation("obs.jesd.HD", 1, "x"), {}, "Links: rx, tx"),
    ],
)
def test_an_hd_deviation_that_is_none_is_refused(deviation, link, message):
    preset = _mxfe_with_hd(1, **link)
    variant = dataclasses.replace(preset.design, deviations=(deviation,))
    with pytest.raises(ValueError, match=message):
        boards.build_preset(dataclasses.replace(preset, design=variant))


def test_capability_a_design_requires():
    preset = _daq2_with(
        design={"requires": ("adijif.system:system.no_such_method",)}
    )
    assert preset.status == "blocked"
    assert any("no_such_method" in text for text in preset.blockers)
    preset = _daq2_with(design={"requires": ("adijif.system:system.solve",)})
    assert preset.status == "ready"


def test_a_subclass_0_link_asks_for_no_sysref():
    # The other link keeps its own
    design = boards.get_preset("daq2", "zcu102").design
    links = (dataclasses.replace(design.links[0], subclass=0), design.links[1])
    system = boards.build_preset(
        _daq2_with(design={"links": links}), pin="topology"
    )
    adc, dac = system.converter
    assert (adc.sysref_source, dac.sysref_source) == ("none", "clock")
    assert "AD9680_sysref" not in system.board.clocks
    assert "AD9144_sysref" in system.board.clocks
    # The role is valid and the model has no clock for it
    for role in ("rx.sysref", "adc.sysref"):
        with pytest.raises(roles.RoleNotModelled, match="subclass 0"):
            roles.clock_key(role, system)
    assert roles.clock_key("tx.sysref", system) == "AD9144_sysref"
    assert "rx.sysref" not in roles.model_roles(system)


def test_provisional_carrier_warns():
    preset = dataclasses.replace(
        boards.get_preset("daq2", "zcu102"), provisional=True
    )
    with pytest.warns(UserWarning, match="provisional"):
        boards.build_preset(preset)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        boards.build("daq2", "zcu102")


# --- roles ----------------------------------------------------------------


def test_roles_resolve_to_bundle_keys():
    system = boards.build("daq2", "zcu102")
    assert roles.clock_key("adc.device-clock", system) == "AD9680_ref_clk"
    assert roles.clock_key("rx.sysref", system) == "AD9680_sysref"
    assert roles.clock_key("tx.fpga-ref", system) == "AD9144_fpga_ref_clk"
    assert roles.clock_key("tx.fpga-link", system) == "AD9144_fpga_device_clk"
    assert set(roles.model_roles(system)) == {
        "adc.device-clock",
        "dac.device-clock",
        "rx.sysref",
        "rx.fpga-ref",
        "rx.fpga-link",
        "tx.sysref",
        "tx.fpga-ref",
        "tx.fpga-link",
    }
    with pytest.raises(roles.RoleNotModelled):
        roles.clock_key("rx.fpga-sysref", system)
    with pytest.raises(ValueError, match="Choices: rx, tx"):
        roles.clock_key("orx.sysref", system)
    with pytest.raises(ValueError, match="kind one of"):
        roles.clock_key("rx.clock", system)
    with pytest.raises(ValueError, match="names no PLL"):
        roles.clock_key("lo.ref", system)


def test_link_object_of_a_part():
    # The object that carries the JESD settings of a link, found through
    # the public list of a part's links
    mxfe = adijif.ad9081()
    assert mxfe.nested_links == ["adc", "dac"]
    assert adijif.ad9371().nested_links == ["adc", "obs", "dac"]
    assert adijif.ad9680().nested_links == []
    # The class says the same without an object, where it can
    assert adijif.ad9081.link_parts() == ["adc", "dac"]
    assert adijif.ad9371.link_parts() == ["adc", "obs", "dac"]
    assert adijif.adrv9009.link_parts() == ["adc", "dac"]
    assert adijif.ad9680.link_parts() == []
    # The parts of an ADRV9042 depend on the object
    assert adijif.adrv9042.link_parts() is None
    assert adijif.adrv9042().nested_links
    assert roles.link_object(mxfe, "dac") is mxfe.dac
    adc = adijif.ad9680()
    assert roles.link_object(adc, "") is adc
    with pytest.raises(ValueError, match="Set path to one of: adc, dac"):
        roles.link_object(mxfe, "")
    with pytest.raises(ValueError, match="Choices: adc, dac"):
        roles.link_object(mxfe, "orx")
    with pytest.raises(ValueError, match="Choices: none"):
        roles.link_object(adc, "adc")


def test_transceiver_pll_names():
    for name in ("XCVR_QPLL", "xcvr_qpll0", "QPLL", "qpll0"):
        assert roles.normalize_xcvr_pll(name) == "XCVR_QPLL0"
    assert roles.normalize_xcvr_pll("XCVR_CPLL") == "XCVR_CPLL"
    assert roles.normalize_xcvr_pll("qpll1") == "XCVR_QPLL1"
    # The two PLLs of a Versal transceiver, as a solve reports them
    assert roles.normalize_xcvr_pll("XCVR_LCPLL") == "XCVR_LCPLL"
    assert roles.normalize_xcvr_pll("lcpll") == "XCVR_LCPLL"
    assert roles.normalize_xcvr_pll("XCVR_RPLL") == "XCVR_RPLL"
    with pytest.raises(ValueError, match="Choices") as info:
        roles.normalize_xcvr_pll("XCVR_ZPLL")
    assert "XCVR_LCPLL" in str(info.value)


def test_a_pll_the_transceiver_does_not_have_blocks_the_preset():
    # The preset says so instead of failing in the build
    assert synthetic.bench_versal("XCVR_LCPLL").status == "ready"
    preset = synthetic.bench_versal("XCVR_CPLL")
    assert preset.status == "blocked"
    assert preset.blockers == tuple(
        f"link {link!r} pins the transceiver PLL XCVR_CPLL, which the GTYE5"
        " transceivers of vck190 do not have (sys_clk_select takes:"
        " XCVR_LCPLL, XCVR_RPLL)"
        for link in ("rx", "tx")
    )
    with pytest.raises(boards.BoardNotBuildable, match="XCVR_CPLL"):
        boards.build_preset(preset)
    # The same for a PLL of a Versal part, and for QPLL1 of a 7 series one
    (variant,) = synthetic.BENCH_MXFE.carriers["zcu102"]
    rx, tx = variant.links
    for carrier, pll, takes in (
        ("zcu102", "XCVR_LCPLL", "XCVR_CPLL, XCVR_QPLL0, XCVR_QPLL1"),
        ("zc706", "XCVR_QPLL1", "XCVR_CPLL, XCVR_QPLL0"),
    ):
        links = (
            dataclasses.replace(rx, xcvr_pll=pll),
            dataclasses.replace(tx, xcvr_pll=None),
        )
        changed = dataclasses.replace(variant, links=links)
        preset = synthetic.preset(
            dataclasses.replace(
                synthetic.BENCH_MXFE, carriers={carrier: (changed,)}
            ),
            carrier,
        )
        (blocker,) = preset.blockers
        assert pll in blocker
        assert f"(sys_clk_select takes: {takes})" in blocker
    # A name that is no transceiver PLL at all
    preset = synthetic.bench_versal("ATX")
    assert any("Unknown transceiver PLL 'ATX'" in t for t in preset.blockers)
    assert boards.get_preset("daq2", "zcu102").blockers == ()


# --- a converter that holds its links in parts, shared outputs, and an
# --- upstream clock chip: the invented boards of tests/boards/synthetic.py

_BENCH = synthetic.BENCH_MXFE
_bench = synthetic.bench_mxfe


def test_nested_converter_free_solve_with_shared_outputs():
    preset = _bench()
    assert preset.status == "ready"
    solution = boards.solve_preset(preset, pin="topology")
    system = solution.system
    assert system.board.links["rx"].link is system.converter.adc
    assert system.board.links["tx"].prefix == "dac"
    adc = system.converter.adc
    assert list(adc.datapath.cddc_decimations) == [4, 4, 4, 4]
    assert solution.config["jesd_adc"]["jesd_mode"] == "10.0"
    assert solution.config["jesd_dac"]["jesd_mode"] == "9"
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["adc_sysref"] == clocks["dac_sysref"]
    assert clocks["zcu102_adc_ref_clk"] == clocks["zcu102_dac_ref_clk"]
    # No reference: nothing to compare
    assert solution.report.rows == () and solution.report.ok


def test_a_shared_output_follows_the_role_it_is_shared_with():
    # Left alone, the solver gives both SYSREF roles the same rate with
    # or without the constraint. With one role held away from that rate
    # the other has to follow, and only the constraint makes it.
    def dac_sysref(preset):
        system = boards.build_preset(preset, pin="topology")
        key = roles.clock_key("rx.sysref", system)
        system.board.clocks.constrain(key, equal_to=3906250.0)
        clocks = system.solve()["clock"]["output_clocks"]
        assert clocks["adc_sysref"]["rate"] == 3906250.0
        return clocks["dac_sysref"]["rate"]

    assert dac_sysref(_bench()) == 3906250.0
    spec = _BENCH
    (variant,) = spec.carriers["zcu102"]
    apart = dataclasses.replace(
        spec,
        carriers={"zcu102": (dataclasses.replace(variant, shared=()),)},
    )
    assert dac_sysref(synthetic.preset(apart, "zcu102")) != 3906250.0


def test_a_declared_blocker_stops_the_build_of_a_complete_design():
    # The design is whole and the parts have models; what stops the build
    # is the sentence the entry states
    ready = _bench(reference=True)
    assert ready.status == "ready" and ready.design is not None
    declared = dataclasses.replace(
        ready.entry, blockers=("the bench is not wired yet",)
    )
    preset = registry.make_preset(_BENCH, "zcu102", "default", declared)
    assert preset.design is not None
    assert preset.blockers == ("the bench is not wired yet",)
    assert preset.status == "blocked"
    with pytest.raises(boards.BoardNotBuildable) as info:
        boards.build_preset(preset)
    assert info.value.blockers == ("the bench is not wired yet",)
    with pytest.raises(boards.BoardNotBuildable):
        boards.solve_preset(preset, pin="topology")


def test_nested_converter_pinned_to_a_reference():
    solution = boards.solve_preset(_bench(reference=True), pin="reference")
    report = solution.report
    assert report.ok
    assert {row.verdict for row in report.rows} == {
        "match",
        "design",
        "reported",
    }
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["AD9081_ref_clk"] == {"rate": 500e6, "divider": 6}
    assert clocks["adc_sysref"] == {"rate": 1953125.0, "divider": 1536}
    assert clocks["dac_sysref"] == {"rate": 1953125.0, "divider": 1536}
    assert clocks["zcu102_adc_ref_clk"] == {"rate": 250e6, "divider": 12}
    assert solution.config["fpga_adc"]["sys_clk_select"] == "XCVR_QPLL0"
    assert solution.config["fpga_dac"]["sys_clk_select"] == "XCVR_QPLL1"
    assert solution.config["fpga_dac"]["out_clk_select"] == "XCVR_REFCLK"
    assert report.row("outputs.SYSREF.tx.sysref.rate_hz").actual == 1953125.0
    assert report.row("rx.jesd.M").actual == 8
    assert report.row("rx.jesd.N").actual == 16
    assert report.row("clock.vco").actual == 3e9


def test_upstream_clock_chips_are_solved_on_their_own():
    solution = boards.solve_preset(_bench(), pin="topology")
    assert set(solution.upstream) == {"ext"}
    outputs = solution.upstream["ext"]["output_clocks"]
    assert outputs["som_ref"]["rate"] == 122.88e6
    assert outputs["aux"]["rate"] == 30.72e6
    node = ClockNode("ext", "hmc7044", outputs={"som_ref": 122.88e6})
    bad = dataclasses.replace(_BENCH, upstream=(node,))
    preset = registry.make_preset(bad, "zcu102", "default")
    with pytest.raises(ValueError, match="'ext' states outputs and needs"):
        boards.solve_preset(preset, pin="topology")


def test_an_upstream_chip_is_compared_with_its_reference():
    # The outputs of a chip that is solved on its own are found by their
    # label, and its values in its own configuration
    solution = boards.solve_preset(_bench(reference=True), pin="reference")
    report = solution.report
    assert report.row("upstream.ext.vco").actual == 2949.12e6
    assert report.row("upstream.ext.vco").verdict == "match"
    row = report.row("outputs.som_ref.divider")
    assert (row.expected, row.actual, row.verdict) == (24, 24, "match")
    assert report.row("outputs.aux.rate_hz").actual == 30.72e6
    # check() solves the chips itself when it is not handed them
    again = boards.check(solution.system, solution.config)
    assert again.rows == report.rows
    # A value the release does not ship is a mismatch, also for this chip
    reference = synthetic.BENCH_MXFE_REFERENCE
    wrong = dataclasses.replace(
        reference,
        upstream={"ext": {"vco": Val(2457.6e6, "dt", cite="x")}},
        outputs=tuple(
            dataclasses.replace(o, divider=Val(20, "dt", cite="x"))
            if o.label == "som_ref"
            else o
            for o in reference.outputs
        ),
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert {row.path for row in report.mismatches} == {
        "upstream.ext.vco",
        "outputs.som_ref.divider",
    }


def test_upstream_chips_that_are_not_solved():
    # A second chip set up like the clock chip, and a chip adijif has no
    # model for that is only named
    twin = ClockNode("twin", "hmc7044", vcxo_hz=100e6, mirrors_clock=True)
    named = ClockNode("osc", "no_such_part", vcxo_hz=100e6)
    spec = dataclasses.replace(_BENCH, upstream=(twin, named))
    base = synthetic.BENCH_MXFE_REFERENCE

    def out(label, channel, roles, rate, divider, chip, **more):
        return synthetic.RefOut(
            label,
            channel,
            roles,
            Val(rate, "dt", cite="x"),
            Val(divider, "dt", cite="x"),
            parent="vco",
            chip=chip,
            **more,
        )

    reference = dataclasses.replace(
        base,
        outputs=(
            *(o for o in base.outputs if not o.chip),
            # The twin makes the link clock of the receive side. Its
            # channel 2 is not channel 2 of the clock chip.
            out("CORE_CLK", 2, ("rx.fpga-link",), 250e6, 12, "twin"),
            out("SPARE", 3, (), 100e6, 30, "twin", enabled=False),
            out("OSC_OUT", None, (), 100e6, 1, "osc"),
        ),
        not_modelled={
            "upstream.osc": "adijif has no model of the oscillator",
            "outputs.OSC_OUT": "adijif has no model of the oscillator",
        },
        upstream={
            "twin": {"vco": Val(3e9, "dt", cite="x")},
            "osc": {"vco": Val(100e6, "dt", cite="x")},
        },
        model_only=("tx.fpga-link",),
        board_only=("SPARE", "OSC_OUT"),
    )
    preset = synthetic.preset(spec, "zcu102", reference=reference)
    assert preset.status == "partial" and preset.blockers == ()
    solution = boards.solve_preset(preset, pin="reference")
    assert solution.upstream == {}
    report = solution.report
    # Compared with the solved clock chip
    row = report.row("upstream.twin.vco")
    assert (row.actual, row.verdict) == (3e9, "match")
    row = report.row("outputs.CORE_CLK.rx.fpga-link.divider")
    assert (row.actual, row.verdict) == (12, "match")
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["zcu102_adc_device_clk"] == {"rate": 250e6, "divider": 12}
    # Recorded and shown, with nothing to compare it with
    row = report.row("upstream.osc.vco")
    assert (row.actual, row.verdict) == (None, "not_modelled")
    assert report.row("outputs.SPARE").verdict == "match"
    # No clock of the model, and it still follows from the solved VCO
    row = report.row("outputs.SPARE.rate_hz")
    assert (row.actual, row.verdict) == (100e6, "rule")
    # A mirror has to be the part of the clock chip
    other = dataclasses.replace(twin, part="ad9528")
    spec = dataclasses.replace(_BENCH, upstream=(other,))
    preset = synthetic.preset(spec, "zcu102")
    assert any("mirrors" in text for text in preset.blockers)
    with pytest.raises(ValueError, match="takes no outputs"):
        dataclasses.replace(twin, outputs={"a": 1e6})


def test_an_output_names_a_chip_of_the_preset():
    preset = _bench(reference=True)
    assert [chip_kind(preset, c) for c in ("", "ext", "mxfe", "fpga")] == [
        "clock",
        "solved",
        "converter",
        "fpga",
    ]
    with pytest.raises(ValueError, match="no chip 'hmc'. Choices: .*ext"):
        chip_kind(preset, "hmc")
    with pytest.raises(ValueError, match="divider 12.0 is not an integer"):
        synthetic.RefOut("A", 1, (), Val(1e6, "dt"), Val(12.0, "dt"))
    with pytest.raises(ValueError, match="is disabled and cannot serve"):
        synthetic.RefOut("A", 1, ("rx.sysref",), Val(1e6, "dt"), enabled=False)


def test_converter_and_transceiver_values_of_a_reference():
    solution = boards.solve_preset(_bench(reference=True), pin="reference")
    report = solution.report
    assert report.ok
    # Of the slot: found in the converter's section, by a dotted key
    row = report.row("converters.mxfe.clocking_option")
    assert (row.actual, row.verdict) == ("integrated_pll", "match")
    row = report.row("converters.mxfe.pll_config.m_vco")
    assert (row.actual, row.verdict) == (8, "match")
    # The slot gives R, and nothing chose it
    row = report.row("converters.mxfe.pll_config.r")
    assert (row.actual, row.verdict) == (1, "design")
    row = report.row("converters.mxfe.pll_config.serdes_pll_div")
    assert (row.actual, row.verdict) == (1, "reported")
    # Of a link: its JESD section first, then its datapath
    assert report.row("rx.converter.converter_clock").actual == 4e9
    assert report.row("tx.converter.converter_clock").verdict == "match"
    row = report.row("rx.converter.cddc.decimations")
    assert (list(row.actual), row.verdict) == ([4, 4, 4, 4], "match")
    # Of the transceiver of a link
    row = report.row("rx.fpga.vco")
    assert (row.actual, row.source, row.verdict) == (10e9, "hdl", "match")
    assert report.row("tx.fpga.d").verdict == "reported"

    reference = synthetic.BENCH_MXFE_REFERENCE
    rx = dataclasses.replace(
        reference.links[0],
        converter={
            "converter_clock": Val(6e9, "dt", cite="x"),
            "cddc.decimations": Val([4, 4, 2, 2], "dt", cite="x"),
            "no.such.key": Val(1, "dt", cite="x"),
        },
        fpga={"vco": Val(8e9, "hdl", cite="x")},
    )
    wrong = dataclasses.replace(
        reference,
        links=(rx, reference.links[1]),
        converters={"mxfe": {"clocking_option": Val("direct", "dt", cite="x")}},
    )
    for pin, verdict in (("reference", "mismatch"), ("topology", "differs")):
        system = boards.build_preset(_bench(reference=True), pin=pin)
        report = boards.check(system, system.solve(), reference=wrong)
        found = {r.path: r.actual for r in report.rows if r.verdict == verdict}
        # A free solve may differ in the clock tree as well
        assert set(found) >= {
            "converters.mxfe.clocking_option",
            "rx.converter.converter_clock",
            "rx.converter.cddc.decimations",
            "rx.converter.no.such.key",
            "rx.fpga.vco",
        }, pin
        if pin == "reference":
            assert len(found) == 5
        assert found["rx.converter.no.such.key"] is None


def test_values_of_a_single_link_converter():
    # A part with one link has its values in converter_<NAME>
    reference = boards.from_kuiper("zynqmp-zcu102-rev10-fmcdaq2").reference
    rx = dataclasses.replace(
        reference.links[0],
        converter={"decimation": Val(1, "dt", cite="x")},
        fpga={"progdiv": Val(40, "derived")},
        fpga_jesd={"L": Val(4, "hdl", cite="x")},
    )
    more = dataclasses.replace(
        reference,
        links=(rx, *reference.links[1:]),
        converters={"adc": {"clocking_option": Val("direct", "hdl", cite="x")}},
    )
    solution = boards.solve("daq2", "zcu102")
    report = boards.check(solution.system, solution.config, reference=more)
    assert report.ok
    assert report.row("rx.converter.decimation").verdict == "match"
    assert report.row("converters.adc.clocking_option").verdict == "match"
    assert report.row("rx.fpga.progdiv").actual == 40
    row = report.row("rx.fpga_jesd.L")
    assert (row.expected, row.actual, row.verdict) == (4, 4, "match")
    paths = [path for path, _ in iter_values(more)]
    for path in (
        "rx.converter.decimation",
        "rx.fpga.progdiv",
        "rx.fpga_jesd.L",
        "converters.adc.clocking_option",
    ):
        assert path in paths


def test_the_fpga_link_over_two_chips_is_compared():
    # Each ADRV9009 has M 2 L 2 per direction, the FPGA link M 4 L 4
    preset = synthetic.PRESETS["bench_trx_pair"]
    assert (preset.status, gaps(preset)) == ("ready", {})
    solution = boards.solve_preset(preset, pin="reference")
    assert solution.system.converter.instances == 2
    report = solution.report
    assert report.ok
    for name in ("rx", "tx"):
        for key in ("M", "L"):
            row = report.row(f"{name}.jesd.{key}")
            assert (row.actual, row.verdict) == (2, "match")
            row = report.row(f"{name}.fpga_jesd.{key}")
            assert (row.actual, row.verdict) == (4, "match")

    # What the solution says is compared, not what the slot asks for
    config = dict(solution.config)
    config["fpga_adc"] = {
        **config["fpga_adc"],
        "jesd": {"instances": 3, "M": 6, "L": 6},
    }
    row = boards.check(solution.system, config).row("rx.fpga_jesd.L")
    assert (row.expected, row.actual, row.verdict) == (4, 6, "mismatch")


def test_a_reference_has_to_state_the_fpga_link_of_several_chips():
    preset = synthetic.PRESETS["bench_trx_pair"]
    reference = preset.reference
    links = tuple(
        dataclasses.replace(link, fpga_jesd={}) for link in reference.links
    )
    entry = dataclasses.replace(
        preset.entry, reference=dataclasses.replace(reference, links=links)
    )
    preset = registry.make_preset(preset.board, "zc706", "default", entry)
    assert preset.status == "partial"
    assert set(gaps(preset)) == {
        f"{name}.fpga_jesd.{key}" for name in ("rx", "tx") for key in ("M", "L")
    }


def test_e_of_a_204c_link_is_compared():
    solution = boards.solve_preset(synthetic.bench_pll(), pin="reference")
    row = solution.report.row("rx.jesd.E")
    assert (row.expected, row.actual, row.verdict) == (1, 1, "rule")
    assert solution.report.row("rx.converter.converter_clock").actual == 8e9


def test_a_disabled_output_is_not_pinned():
    # The release programs the channel and leaves it off, at a rate the
    # running SYSREF does not have
    reference = synthetic.BENCH_MXFE_REFERENCE
    off = synthetic.RefOut(
        "SYSREF_SPARE",
        5,
        (),
        Val(3e9 / 2048, "dt", cite="x"),
        Val(2048, "dt", cite="x"),
        parent="vco",
        enabled=False,
    )
    reference = dataclasses.replace(
        reference,
        outputs=(*reference.outputs, off),
        board_only=("SYSREF_SPARE",),
    )
    preset = synthetic.preset(_BENCH, "zcu102", reference=reference)
    solution = boards.solve_preset(preset, pin="reference")
    assert solution.report.ok
    assert solution.report.row("outputs.SYSREF_SPARE").verdict == "match"
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["adc_sysref"]["divider"] == 1536


def test_link_errors_name_the_choices():
    variant = _BENCH.carriers["zcu102"][0]
    rx = variant.links[0]
    for change, error, text in (
        ({"path": ""}, ValueError, "Set path to one of: adc, dac"),
        ({"slot": "trx"}, ValueError, "Choices: mxfe"),
        # A part the model does not hold is something adijif lacks: the
        # preset is blocked on it
        ({"path": "orx"}, boards.BoardNotBuildable, "parts: adc, dac"),
    ):
        links = (dataclasses.replace(rx, **change), variant.links[1])
        spec = dataclasses.replace(
            _BENCH,
            carriers={"zcu102": (dataclasses.replace(variant, links=links),)},
        )
        preset = registry.make_preset(spec, "zcu102", "default")
        with pytest.raises(error, match=text):
            boards.build_preset(preset, pin="topology")


# --- PLL nodes ----------------------------------------------------------


def test_pll_nodes_are_wired_and_pinned():
    solution = boards.solve_preset(synthetic.bench_pll(), pin="reference")
    system, config = solution.system, solution.config
    board = system.board
    assert list(board.plls) == ["devpll", "syspll"]
    assert board.plls["devpll"] is system.plls[0]
    assert board.plls["syspll"] is system.plls_sysref[0]
    # The clock chip makes the reference and the BSYNC input of the SYSREF
    # PLL, so both are clocks of the model and have a role
    assert roles.clock_key("syspll.ref", system) == "adf4030_ref_clk"
    assert roles.clock_key("syspll.bsync", system) == "adf4030_bsync_reference"
    assert set(roles.model_roles(system)) == {
        "adc.device-clock",
        "rx.sysref",
        "rx.fpga-ref",
        "rx.fpga-link",
        "syspll.ref",
        "syspll.bsync",
    }
    # The inline PLL runs from the oscillator: a rate, not a clock
    with pytest.raises(ValueError, match="'devpll.ref' has no clock"):
        roles.clock_key("devpll.ref", system)
    report = solution.report
    assert {row.verdict for row in report.rows if row.path != "rx.jesd.E"} == {
        "match",
        "design",
        "reported",
    }
    clocks = config["clock"]["output_clocks"]
    assert clocks["adf4030_ref_clk"] == {"rate": 125e6, "divider": 20}
    assert clocks["adf4030_bsync_reference"]["divider"] == 640
    inline = config["clock_ext_pll_adf4382"]
    assert inline["d"] == 1 and inline["vco"] == 16e9
    sysref = config["clock_ext_pll_sysref_adf4030"]
    assert (sysref["r"], sysref["n"], sysref["o"]) == (8, 160, 640)
    assert report.row("pll.syspll.n").actual == 160
    assert report.row("pll.devpll.vco").verdict == "reported"
    path = "outputs.SYSPLL_BSYNC.syspll.bsync.rate_hz"
    assert report.row(path).actual == 3906250.0
    path = "outputs.ADC_SYSREF.rx.sysref.rate_hz"
    assert report.row(path).actual == 3906250.0
    assert report.row("outputs.ADC_CLK.adc.device-clock.rate_hz").actual == 8e9


def test_pll_attributes_are_pins_and_overrides():
    preset = synthetic.bench_pll()
    with pytest.raises(ValueError, match="contradicts the pin pll.syspll.n"):
        boards.build_preset(preset, overrides={"pll.syspll.n": 80})
    with pytest.raises(ValueError, match="Choices: devpll, syspll"):
        boards.build_preset(preset, overrides={"pll.adf4030.n": 80})
    # Free: the pins of the variant are not applied, an override is
    free = boards.build_preset(preset, pin="topology")
    assert free.board.plls["syspll"].n != 160
    system = boards.build_preset(
        preset, pin="topology", overrides={"pll.syspll.r": 4, "pll.devpll.d": 2}
    )
    assert system.board.plls["syspll"].r == 4
    assert system.board.plls["devpll"].d == 2
    config = system.solve()
    assert config["clock_ext_pll_sysref_adf4030"]["r"] == 4
    assert config["clock_ext_pll_adf4382"]["d"] == 2


def test_a_pll_reference_can_be_a_rate_the_oscillator_or_the_clock_chip():
    def refs(**node):
        nodes = (
            synthetic.BENCH_PLL.plls[0],
            dataclasses.replace(synthetic.BENCH_PLL.plls[1], **node),
        )
        preset = synthetic.bench_pll(reference=False, plls=nodes, pll_attrs={})
        system = boards.build_preset(preset, pin="topology")
        return system, system.plls_sysref[0]

    system, pll = refs()
    assert system.plls[0]._ref == 125e6
    assert pll._ref is system.clock and pll._bsync_reference is system.clock
    system, pll = refs(ref=100e6, bsync_ref="vcxo")
    assert (pll._ref, pll._bsync_reference) == (100e6, 125e6)
    assert "adf4030_ref_clk" not in system.board.clocks
    system, pll = refs(ref="vcxo", bsync_ref=None)
    assert pll._ref == 125e6
    with pytest.raises(ValueError, match="Give a rate, 'vcxo' or 'clock'"):
        refs(ref="hmc7044")


@pytest.mark.parametrize(
    "index, change, text",
    [
        (0, {"drives": ()}, "'devpll' is inline and drives exactly one slot"),
        (0, {"drives": ("adc", "fpga")}, "drives exactly one slot"),
        (0, {"drives": ("fpga",)}, "drives exactly one slot"),
        (0, {"drives": ("dac",)}, "unknown slot 'dac'"),
        (1, {"drives": ()}, "'syspll' makes SYSREF and drives one slot"),
        (1, {"part": "adf4382"}, "both are the part adf4382"),
        (1, {"name": "devpll"}, "Two PLL nodes are named 'devpll'"),
    ],
)
def test_pll_nodes_the_builder_refuses(index, change, text):
    nodes = list(synthetic.BENCH_PLL.plls)
    nodes[index] = dataclasses.replace(nodes[index], **change)
    preset = synthetic.bench_pll(
        reference=False, plls=tuple(nodes), pll_attrs={}
    )
    assert preset.status == "ready"
    with pytest.raises(ValueError, match=text):
        boards.build_preset(preset, pin="topology")


def test_pll_nodes_of_a_variant_replace_those_of_the_board():
    # One variant of a board runs without the external PLLs, another with
    # a part adijif has no model for: each preset has its own nodes
    without = synthetic.bench_pll(
        reference=False,
        plls=(),
        pll_attrs={},
        converters=(ConverterSlot("adc", "ad9084_rx"),),
    )
    assert without.plls == () and without.status == "ready"
    system = boards.build_preset(without, pin="topology")
    assert system.plls == [] and system.plls_sysref == []
    assert system.board.plls == {}
    assert "AD9084_RX_ref_clk" in system.board.clocks
    missing = PllNode("ext", "no_such_pll", "inline", 12e9, drives=("adc",))
    blocked = synthetic.bench_pll(
        reference=False, plls=(missing,), pll_attrs={}
    )
    assert blocked.status == "blocked"
    assert any("'no_such_pll'" in text for text in blocked.blockers)
    board = synthetic.bench_pll(reference=False)
    assert [node.name for node in board.plls] == ["devpll", "syspll"]
    assert board.status == "ready"


def test_a_design_without_a_rate_into_the_clock_chip_is_blocked():
    # The release states no such rate for a board clocked from outside.
    # The preset says what is missing instead of failing in the build.
    spec = dataclasses.replace(
        synthetic.BENCH_FIXED, clock=ClockNode("ext", "hmc7044")
    )
    preset = synthetic.preset(spec, "zcu102")
    assert preset.status == "blocked"
    assert any("vcxo_hz" in text for text in preset.blockers)
    with pytest.raises(boards.BoardNotBuildable, match="vcxo_hz"):
        boards.build_preset(preset)
    (variant,) = spec.carriers["zcu102"]
    variant = dataclasses.replace(variant, vcxo_hz=125e6)
    spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    assert synthetic.preset(spec, "zcu102").blockers == ()


# --- a board without a clock chip ------------------------------------------


def _fixed(outputs, **variant):
    """bench_fixed with other rates of its source, and no reference."""
    spec = synthetic.BENCH_FIXED
    (made,) = spec.carriers["zcu102"]
    return synthetic.preset(
        dataclasses.replace(
            spec,
            clock=dataclasses.replace(spec.clock, outputs=outputs),
            carriers={"zcu102": (dataclasses.replace(made, **variant),)},
        ),
        "zcu102",
    )


FIXED_RATES = dict(synthetic.BENCH_FIXED.clock.outputs)


def test_the_rates_of_a_fixed_source_are_design():
    # They go in and come back, so they prove nothing about the solver
    solution = boards.solve_preset(synthetic.PRESETS["bench_fixed"])
    report = solution.report
    assert not report.mismatches
    for path, rate in (
        ("outputs.ADC_CLK.adc.device-clock.rate_hz", 1e9),
        ("outputs.FPGA_REFCLK.rx.fpga-ref.rate_hz", 250e6),
    ):
        row = report.row(path)
        assert (row.actual, row.verdict) == (rate, "design")
    # The lane rate is worked out, and so is SYSREF of the FPGA
    assert report.row("rx.lane_rate_hz").verdict == "match"
    row = report.row("outputs.sysref_gen.rx.sysref.rate_hz")
    assert (row.actual, row.verdict) == (781250.0, "match")


def test_a_fixed_source_without_a_rate_blocks():
    (blocker,) = _fixed({"adc.device-clock": 1e9}).blockers
    assert "fixed clock 'ext' states no rate for" in blocker
    assert "rx.fpga-ref" in blocker and "rx.fpga-link" in blocker
    assert "adc.device-clock" not in blocker and "rx.sysref" not in blocker


def test_a_rate_nobody_asks_a_fixed_source_for_blocks():
    # The FPGA makes SYSREF, and there is no slot "dac"
    (blocker,) = _fixed(
        {**FIXED_RATES, "rx.sysref": 781250, "dac.device-clock": 1e9}
    ).blockers
    assert "rate for rx.sysref, dac.device-clock, which" in blocker


def test_the_clocks_of_a_fixed_source_have_the_names_of_the_model():
    # SYSREF too, a PLL for the converter, and a reference for it
    (link,) = synthetic.BENCH_FIXED.carriers["zcu102"][0].links
    pll = PllNode("pll", "adf4371", "inline", ref="clock", drives=("adc",))
    preset = _fixed(
        {
            "rx.fpga-ref": 250e6,
            "rx.fpga-link": 250e6,
            "rx.sysref": 7_812_500,
            "pll.ref": 125e6,
        },
        links=(dataclasses.replace(link, sysref_period=None),),
        plls=(pll,),
    )
    assert preset.blockers == ()
    system = boards.build_preset(preset)
    clocks = system.board.clocks
    asked = roles.clocks_asked(preset)
    assert set(asked) == set(preset.board.clock.outputs)
    assert {
        clocks.solution_name(roles.clock_key(role, system)) for role in asked
    } == set(system.clock.rates)
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["adf4371_ref_clk"]["rate"] == 125e6
    assert outputs["AD9680_sysref"]["rate"] == 7_812_500


def test_a_rate_of_a_fixed_source_can_be_overridden():
    preset = synthetic.PRESETS["bench_fixed"]
    rates = boards.build_preset(preset).clock.rates
    rates["zcu102_AD9680_ref_clk"] = 125e6
    # The reference of the release says 250 MHz
    with pytest.raises(ValueError, match="125000000"):
        boards.build_preset(preset, overrides={"clock.rates": rates})
    system = boards.build_preset(
        preset,
        pin="topology",
        overrides={
            "clock.rates": rates,
            "fpga.ref_clock_constraint": "Unconstrained",
        },
    )
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["zcu102_AD9680_ref_clk"]["rate"] == 125e6
    with pytest.raises(ValueError, match="takes one rate"):
        boards.build_preset(preset, overrides={"clock.rates": {"a": -1}})


def test_a_board_with_a_converter_clock_from_outside_is_exported():
    # A PLL that is a part has settings the contract has no place for
    source = PllNode("gen", "external_clock", "inline", 1e9, drives=("adc",))
    rates = {"rx.fpga-ref": 250e6, "rx.fpga-link": 250e6}
    system = boards.build_preset(_fixed(rates, plls=(source,)))
    contract = system.export_config(
        format="adi.jif-dt", solution=system.solve()
    )
    assert {
        clock.id: (clock.rate_hz, clock.source)
        for clock in contract.clock_requirements
    } == {
        "ad9680.device-clock": (1_000_000_000, "external_clock"),
        "ad9680.fpga-ref": (250_000_000, "fixed_clock"),
        "ad9680.fpga-link": (250_000_000, "fixed_clock"),
    }
    pll = PllNode("pll", "adf4371", "inline", ref=125e6, drives=("adc",))
    system = boards.build_preset(_fixed(rates, plls=(pll,)))
    with pytest.raises(ValueError, match=r"has a PLL .* pll \(adf4371\)"):
        system.export_config(format="adi.jif-dt", solution=system.solve())


def test_the_rate_of_an_oscillator_is_repeated_and_not_confirmed():
    spec = synthetic.BENCH_FIXED
    clock = dataclasses.replace(spec.clock, vcxo_hz=250e6)
    reference = dataclasses.replace(
        synthetic.BENCH_FIXED_REFERENCE,
        clock={"vcxo": Val(250e6, "dt", cite="synthetic.dts:1")},
    )
    preset = synthetic.preset(
        dataclasses.replace(spec, clock=clock), "zcu102", reference=reference
    )
    solution = boards.solve_preset(preset)
    row = solution.report.row("clock.vcxo")
    assert (row.actual, row.verdict) == (250e6, "design")
    # A clock chip has a PLL that has to lock to it
    solution = boards.solve("daq2", "zcu102")
    assert solution.report.row("clock.vcxo").verdict == "match"


def test_a_pll_on_an_oscillator_needs_its_rate():
    pll = PllNode("pll", "adf4371", "inline", ref="vcxo", drives=("adc",))
    rates = {"rx.fpga-ref": 250e6, "rx.fpga-link": 250e6}
    (blocker,) = _fixed(rates, plls=(pll,)).blockers
    assert "PLL pll runs on the oscillator" in blocker
    system = boards.build_preset(_fixed(rates, plls=(pll,), vcxo_hz=125e6))
    config = system.solve()
    assert config["clock"]["vcxo"] == 125e6
    made = config["clock_ext_pll_adf4371"]["output_clocks"]
    assert made["AD9680_ref_clk_from_ext_pll"]["rate"] == 1e9


def test_an_ad9528_board_states_its_dividers():
    preset = synthetic.PRESETS["bench_trx"]
    assert preset.status == "ready"
    solution = boards.solve_preset(preset, pin="reference")
    report = solution.report
    assert {row.verdict for row in report.rows} == {
        "match",
        "design",
        "reported",
        "rule",
    }
    # The channel dividers divide the M1 output, which the model reports
    row = report.row("clock.m1_out")
    assert (row.actual, row.verdict) == (737.28e6, "match")
    row = report.row("outputs.DEV_CLK.trx.device-clock.divider")
    assert (row.actual, row.verdict) == (3, "match")
    # K is the one the solver found, and SYSREF has no channel divider
    row = report.row("outputs.DEV_SYSREF.rx.sysref.rate_hz")
    assert (row.actual, row.verdict) == (7.68e6, "match")
    row = report.row("outputs.DEV_SYSREF.rx.sysref.divider")
    assert (row.expected, row.actual, row.verdict) == (8, 8, "match")
    # An output the model has no clock for shares the generator
    row = report.row("outputs.FMC_SYSREF.divider")
    assert (row.expected, row.actual, row.verdict) == (8, 8, "rule")


def test_the_generator_reaches_the_sysref_of_the_adrv9371_trees():
    # 122.88 MHz / 2 / 1024, which no channel divider gives
    preset = synthetic.PRESETS["bench_trx_60khz"]
    assert preset.status == "ready"
    assert not preset.reference.waived and not preset.reference.not_modelled
    solution = boards.solve_preset(preset, pin="reference")
    clock = solution.config["clock"]
    assert (clock["k"], clock["sysref"]) == (1024, 60e3)
    for role in ("rx.sysref", "tx.sysref"):
        for name in ("rate_hz", "divider"):
            row = solution.report.row(f"outputs.DEV_SYSREF.{role}.{name}")
            assert row.verdict == "match"


@pytest.mark.parametrize("key", ["k", "k_divider"])
def test_a_wrong_k_in_the_solution_is_a_mismatch(key):
    # The reference is compared with what the solver returned, not with the
    # rule it was typed from
    preset = synthetic.PRESETS["bench_trx"]
    solution = boards.solve_preset(preset, pin="reference")
    clock = solution.config["clock"]
    where = clock if key == "k" else clock["output_clocks"]["adc_sysref"]
    where[key] = 16
    report = boards.check(solution.system, solution.config)
    wrong = {row.path for row in report.mismatches}
    if key == "k":
        assert "outputs.FMC_SYSREF.divider" in wrong
    else:
        assert wrong == {"outputs.DEV_SYSREF.rx.sysref.divider"}


def test_a_solve_without_the_generator_is_a_mismatch():
    # The rate is there, K is not: 737.28 MHz / 96
    preset = synthetic.PRESETS["bench_trx"]
    system = boards.build_preset(preset, pin="reference")
    system.clock.sysref_from = "channel_divider"
    report = boards.check(system, system.solve())
    row = report.row("outputs.DEV_SYSREF.rx.sysref.rate_hz")
    assert (row.actual, row.verdict) == (7.68e6, "match")
    row = report.row("outputs.DEV_SYSREF.rx.sysref.divider")
    assert (row.actual, row.verdict) == (None, "mismatch")


@pytest.mark.parametrize("rate, k", [(60e3, 1024), (7.68e6, 8)])
def test_an_override_can_ask_for_a_sysref_rate(rate, k):
    preset = synthetic.PRESETS["bench_trx"]
    system = boards.build_preset(
        preset, pin="topology", overrides={"clock.sysref": rate}
    )
    clock = system.solve()["clock"]
    assert (clock["k"], clock["sysref"]) == (k, rate)


# --- subclass 0: the clock chip can make a SYSREF nobody asked the model for


_BOARD_SYSREF = [
    f"outputs.{label}.{name}"
    for label in ("DEV_SYSREF", "FMC_SYSREF")
    for name in ("rate_hz", "divider")
]


def test_sysref_of_a_subclass_0_board_is_compared_with_the_driver_rule():
    # LMFC 7.68 MHz, halved to 0.96 MHz by the limit; 61.44 MHz / 64
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    assert (preset.status, gaps(preset)) == ("ready", {})
    solution = boards.solve_preset(preset, pin="reference")
    clock = solution.config["clock"]
    assert "k" not in clock and "sysref" not in clock
    assert not any("sysref" in name for name in clock["output_clocks"])
    for path, value in zip(_BOARD_SYSREF, [960e3, 64] * 2, strict=True):
        row = solution.report.row(path)
        assert (row.actual, row.verdict) == (value, "rule"), path


@pytest.mark.parametrize(
    "sysref, wrong", [((960e3, 128), "divider"), ((480e3, 64), "rate_hz")]
)
def test_a_wrong_sysref_of_a_subclass_0_board_is_a_mismatch(sysref, wrong):
    preset = synthetic.bench_trx_subclass0(sysref)
    system = boards.build_preset(preset, pin="reference")
    report = boards.check(system, system.solve())
    assert {row.path for row in report.mismatches} == {
        path for path in _BOARD_SYSREF if path.endswith(wrong)
    }


def test_k_of_a_subclass_0_board_follows_the_solved_reference():
    # With R1 at 2 the generator divides 30.72 MHz, and K halves
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    solution = boards.solve_preset(preset, pin="reference")
    solution.config["clock"]["r1"] = 2
    report = boards.check(solution.system, solution.config)
    row = report.row("outputs.FMC_SYSREF.divider")
    assert (row.actual, row.verdict) == (32, "mismatch")


@pytest.mark.parametrize(
    "settings, vcxo, rate, k",
    [
        # 20.48 MHz has 2.56 MHz in common with the LMFC of 7.68 MHz, and
        # the limit of 1 MHz halves it twice
        ({}, 40.96e6, 640e3, 32),
        ({"r1": 3}, None, 640e3, 32),
        # 12.288 MHz has 1.536 MHz in common, halved once
        ({"r1": 5}, None, 768e3, 16),
        # 122.88 MHz: the rate of the design, with twice its K
        ({"use_vcxo_double": True}, None, 960e3, 128),
        # Past R1, 61.44 MHz as in the design
        ({"r1": 3, "sysref_external": True}, None, 960e3, 64),
    ],
)
def test_the_driver_rule_follows_the_solved_clock_chip(settings, vcxo, rate, k):
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    system = boards.build_preset(
        preset, pin="topology", overrides={"vcxo": vcxo} if vcxo else {}
    )
    for name, value in settings.items():
        setattr(system.clock, name, value)
    report = boards.check(system, system.solve())
    for path, value in zip(_BOARD_SYSREF, [rate, k] * 2, strict=True):
        assert report.row(path).actual == value, path


def test_the_driver_rule_follows_an_override_of_the_sample_rate():
    # LMFC 204.8 MHz / 32 = 6.4 MHz has 1.28 MHz in common with 61.44 MHz,
    # which is halved once
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    solution = boards.solve_preset(
        preset,
        pin="topology",
        overrides={"rx.sample_rate": 204.8e6, "tx.sample_rate": 204.8e6},
    )
    row = solution.report.row("outputs.FMC_SYSREF.rate_hz")
    assert (row.actual, row.verdict) == (640e3, "differs")


def test_the_driver_rule_follows_an_override_of_the_framing():
    # One lane of four octets keeps the LMFC at 102.4 MHz / 32 = 3.2 MHz. It
    # has 640 kHz in common with 61.44 MHz, and K is 122.88 MHz / 2 / 640 kHz.
    # The mode table of the part has F as a float.
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    overrides = {}
    for link in ("rx", "tx"):
        overrides[f"{link}.sample_rate"] = 102.4e6
        overrides[f"{link}.jesd"] = {"L": 1, "F": 4}
    solution = boards.solve_preset(preset, pin="topology", overrides=overrides)
    rate = solution.report.row("outputs.FMC_SYSREF.rate_hz")
    assert (rate.actual, rate.verdict) == (640e3, "differs")
    divider = solution.report.row("outputs.FMC_SYSREF.divider")
    assert (divider.actual, divider.verdict) == (96, "differs")


def test_without_a_rule_the_sysref_of_a_subclass_0_board_is_a_gap():
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    design = dataclasses.replace(preset.design, sysref=None)
    assert set(_BOARD_SYSREF) <= set(
        gaps(dataclasses.replace(preset, design=design))
    )


def test_what_the_model_asks_for_depends_on_the_subclass():
    preset = synthetic.PRESETS["bench_trx_subclass0"]
    for role in ("rx.sysref", "tx.sysref", "trx.sysref", "rx.fpga-sysref"):
        assert not roles.is_modelled(role, preset), role
    for role in ("trx.device-clock", "rx.fpga-ref"):
        assert roles.is_modelled(role, preset), role
    preset = synthetic.PRESETS["bench_trx"]
    assert roles.is_modelled("rx.sysref", preset)
    assert not roles.is_modelled("rx.fpga-sysref", preset)


# --- SYSREF the FPGA makes -------------------------------------------------


def _sysref_of_the_fpga(rate=781250.0, period=320, designed=320):
    """bench_fixed on a clock chip with a VCXO: AD9680 at 1 GSPS.

    The device clock is 250 MHz and the LMFC 31.25 MHz, so 320 cycles are
    40 multiframes.
    """
    spec, reference = synthetic.BENCH_FIXED, synthetic.BENCH_FIXED_REFERENCE
    (variant,) = spec.carriers["zcu102"]
    link = dataclasses.replace(variant.links[0], sysref_period=designed)
    variant = dataclasses.replace(variant, links=(link,), vcxo_hz=125e6)
    *others, sysref = reference.outputs
    sysref = dataclasses.replace(
        sysref,
        roles=("rx.sysref", "rx.fpga-sysref"),
        rate_hz=synthetic.val(rate, "hdl"),
        divider=synthetic.val(period, "hdl"),
    )
    return synthetic.preset(
        dataclasses.replace(
            spec,
            clock=ClockNode("ext", "hmc7044"),
            carriers={"zcu102": (variant,)},
        ),
        "zcu102",
        reference=dataclasses.replace(reference, outputs=(*others, sysref)),
    )


def test_a_sysref_made_in_the_fpga_is_compared():
    preset = _sysref_of_the_fpga()
    assert preset.blockers == ()
    for role in ("rx.sysref", "adc.sysref", "rx.fpga-sysref"):
        assert not roles.is_modelled(role, preset), role
    system = boards.build_preset(preset)
    assert "AD9680_sysref" not in system.board.clocks
    with pytest.raises(roles.RoleNotModelled, match="the FPGA makes"):
        roles.clock_key("rx.sysref", system)
    assert "rx.sysref" not in roles.model_roles(system)
    report = boards.check(system, system.solve())
    base = "outputs.sysref_gen"
    for role in ("rx.sysref", "rx.fpga-sysref"):
        row = report.row(f"{base}.{role}.rate_hz")
        assert (row.actual, row.verdict) == (781250.0, "match")
        row = report.row(f"{base}.{role}.divider")
        assert (row.actual, row.verdict) == (320, "design")
    row = report.row(f"{base}.parent")
    assert (row.actual, row.verdict) == (250e6, "rule")
    row = report.row("rx.jesd.subclass")
    assert (row.actual, row.verdict) == (1, "design")


def test_a_sysref_of_the_fpga_with_another_period_is_a_mismatch():
    preset = _sysref_of_the_fpga(designed=128)
    system = boards.build_preset(preset)
    report = boards.check(system, system.solve())
    assert {row.path for row in report.mismatches} == {
        f"outputs.sysref_gen.{role}.{name}"
        for role in ("rx.sysref", "rx.fpga-sysref")
        for name in ("rate_hz", "divider")
    }


def test_a_sysref_of_the_fpga_the_design_does_not_state_blocks():
    (blocker,) = _sysref_of_the_fpga(designed=None).blockers
    assert "'sysref_gen' (rx.sysref) comes from the FPGA" in blocker
    assert "sysref_period" in blocker


def test_a_subclass_0_link_has_no_sysref_period():
    (link,) = synthetic.BENCH_FIXED.carriers["zcu102"][0].links
    with pytest.raises(ValueError, match="'rx' is subclass 0"):
        dataclasses.replace(link, subclass=0)


# --- device clocks the FPGA makes ------------------------------------------


def test_a_device_clock_made_in_the_fpga_is_compared():
    preset = synthetic.PRESETS["bench_trx_inside"]
    assert preset.status == "ready"
    assert not roles.is_modelled("rx.fpga-link", preset)
    assert roles.is_modelled("tx.fpga-link", preset)
    system = boards.build_preset(preset)
    assert "adc_fpga_device_clk" not in system.board.clocks
    with pytest.raises(roles.RoleNotModelled, match="made in the FPGA"):
        roles.clock_key("rx.fpga-link", system)
    assert "rx.fpga-link" not in roles.model_roles(system)
    solution = boards.solve_preset(preset)
    row = solution.report.row("outputs.rx_out_clk.rx.fpga-link.rate_hz")
    assert (row.actual, row.verdict) == (122.88e6, "match")
    assert solution.report.row("model_only").verdict == "match"


def test_a_device_clock_of_another_rate_is_a_mismatch():
    preset = synthetic.bench_trx_inside(61.44e6)
    with pytest.raises(boards.ReferenceMismatch, match="rx_out_clk"):
        boards.solve_preset(preset)


def test_a_device_clock_of_the_clock_chip_has_no_clock_in_the_model():
    # The link takes it from the transceivers, and the reference says that
    # an output of the clock chip is it
    (*outputs, made) = synthetic.bench_trx_inside().reference.outputs
    outputs = [
        dataclasses.replace(output, roles=(*output.roles, "rx.fpga-link"))
        if output.label == "FMC_CLK"
        else output
        for output in outputs
    ]
    preset = synthetic.bench_trx_inside(outputs=tuple(outputs))
    with pytest.raises(boards.ReferenceMismatch, match="no model clock"):
        boards.solve_preset(preset)


def test_how_a_device_clock_is_made_has_nothing_to_be_compared_with():
    def fields(source):
        (*outputs, made) = synthetic.bench_trx_inside().reference.outputs
        made = dataclasses.replace(
            made,
            divider=Val(2, source, cite=synthetic.CITE),
            parent=Val(245.76e6, source, cite=synthetic.CITE),
        )
        return {"outputs": (*outputs, made)}

    preset = synthetic.bench_trx_inside(**fields("derived"))
    assert preset.status == "ready"
    assert (
        boards.solve_preset(preset)
        .report.row("outputs.rx_out_clk.divider")
        .verdict
        == "reported"
    )
    asserted = synthetic.bench_trx_inside(**fields("hdl"))
    assert set(gaps(asserted)) == {
        "outputs.rx_out_clk.divider",
        "outputs.rx_out_clk.parent",
    }


def test_clock_generators_leave_the_transceiver_reference_free():
    preset = synthetic.PRESETS["bench_trx_clkgen"]
    assert preset.status == "ready"
    system = boards.build_preset(preset)
    adc, dac = system.converter.adc, system.converter.dac
    assert system.fpga.device_clock_source == {adc: ["fabric"], dac: ["fabric"]}
    assert system.fpga.link_clock_source is None
    assert not any("device_clk" in name for name in system.board.clocks)
    solution = boards.solve_preset(preset)
    report = solution.report
    for name in ("rx", "tx"):
        row = report.row(f"outputs.axi_{name}_clkgen.{name}.fpga-link.rate_hz")
        assert (row.actual, row.verdict) == (122.88e6, "match")
        # The output clock of the transceivers is unused: any other select
        # solves to the same clocks, so the solve confirms none
        row = report.row(f"{name}.out_clk")
        assert (row.actual, row.verdict) == ("XCVR_REFCLK", "design")
    with pytest.raises(boards.ReferenceMismatch, match="axi_rx_clkgen"):
        boards.solve_preset(synthetic.bench_trx_clkgen(61.44e6))


def test_a_select_whose_output_clock_runs_the_link_is_confirmed():
    # Its transceivers make the link clock with their PROGDIV divider
    report = boards.solve("daq2", "zcu102").report
    for name in ("rx", "tx"):
        assert report.row(f"{name}.out_clk").verdict == "match"


def test_a_board_whose_link_clock_is_the_output_clock_has_no_such_freedom():
    preset = synthetic.bench_trx_clkgen(link_clock="out_clk")
    system = boards.build_preset(preset)
    adc, dac = system.converter.adc, system.converter.dac
    assert system.fpga.link_clock_source == {adc: "out_clk", dac: "out_clk"}
    with pytest.raises(Exception, match="no solution|breaks"):
        boards.solve_preset(preset)


@pytest.mark.parametrize(
    "name",
    [
        *("fmcomms8", "adrv9009", "adrv9025"),
        *("adrv9371x", "ad9695_fmc", "ad9083_evb"),
    ],
)
def test_where_the_links_of_the_boards_get_their_clocks(name):
    # fmcomms8_bd.tcl:207,219,259 and ad9695_fmc_bd.tcl:114-115 give
    # ad_xcvrcon the clocks of the clock chip, adrv9009_bd.tcl:263 and
    # adrv9371x_bd.tcl:237-238,244-245,254-255 those of clock generators, all
    # as the link clock. adrv9026_bd.tcl:317,326,338 gives it a device clock
    # only. The link clock ad9083_evb_bd.tcl:112-114 gives it is the output
    # clock of the transceivers.
    variant = {"adrv9025": "nls", "adrv9371x": "adrv9371"}.get(name, "default")
    design = boards.get_preset(name, "zcu102", variant).design
    found = {
        link.name: (link.device_clock, link.link_clock) for link in design.links
    }
    expected = {
        "fmcomms8": dict.fromkeys(
            ("rx", "orx", "tx"), ("external", "device_clock")
        ),
        "adrv9009": dict.fromkeys(("rx", "orx", "tx"), ("fabric", None)),
        "adrv9371x": dict.fromkeys(("rx", "orx", "tx"), ("fabric", None)),
        "ad9695_fmc": {"rx": ("external", "device_clock")},
        "ad9083_evb": {"rx": ("external", None)},
        "adrv9025": {
            "rx": ("fabric", "out_clk"),
            "orx": ("external", "out_clk"),
            "tx": ("external", "out_clk"),
        },
    }
    assert found == expected[name]


def test_an_unknown_link_clock_is_refused_with_the_choices():
    link = boards.get_preset("daq2", "zcu102").design.links[0]
    with pytest.raises(ValueError, match="'fabric'. Choices: out_clk"):
        dataclasses.replace(link, link_clock="fabric")
    assert LINK_CLOCKS == tuple(xilinx._link_clock_source_options)


def test_an_unknown_device_clock_is_refused_with_the_choices():
    link = boards.get_preset("daq2", "zcu102").design.links[0]
    with pytest.raises(ValueError, match="'mmcm'. Choices: external"):
        dataclasses.replace(link, device_clock="mmcm")
    assert DEVICE_CLOCKS == tuple(xilinx._device_clock_source_options)


# --- rates: a device tree states a rate in whole hertz ----------------------


def _daq2_with_rx_reference(rate):
    """daq2 on zcu102 with the RX transceiver reference at 1 GHz / 3."""
    preset = boards.get_preset("daq2", "zcu102")
    reference = preset.reference
    outputs = tuple(
        dataclasses.replace(
            output,
            rate_hz=dataclasses.replace(output.rate_hz, value=rate),
            divider=dataclasses.replace(output.divider, value=3),
        )
        if output.label == "ADC_CLK_FMC"
        else output
        for output in reference.outputs
    )
    # The transceiver PLL dividers of the entry are those for 500 MHz
    rx, tx = reference.links
    links = (dataclasses.replace(rx, fpga={}), tx)
    rx, tx = preset.design.links
    design = dataclasses.replace(
        preset.design,
        links=(dataclasses.replace(rx, xcvr_pll_dividers=None), tx),
    )
    entry = dataclasses.replace(
        preset.entry,
        reference=dataclasses.replace(reference, outputs=outputs, links=links),
    )
    return dataclasses.replace(preset, design=design, entry=entry)


@pytest.mark.parametrize(
    "rate", [Fraction(10**9, 3), 1e9 / 3, 333333333.33, 333333333.0]
)
def test_a_rate_pin_has_the_tolerance_of_the_comparison(rate):
    # 333333333 Hz is how a device tree writes 1 GHz / 3. The pin accepts
    # what the comparison accepts.
    solution = boards.solve_preset(_daq2_with_rx_reference(rate))
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["zcu102_AD9680_ref_clk"]["divider"] == 3
    row = solution.report.row("outputs.ADC_CLK_FMC.rx.fpga-ref.rate_hz")
    assert row.verdict == "match"


def test_a_pinned_solve_without_a_solution_names_the_pins():
    # 400 MHz is no divider of the 1 GHz the AD9523-1 distributes
    preset = _daq2_with_rx_reference(400e6)
    with pytest.raises(boards.PinnedSolveFailed) as info:
        boards.solve_preset(preset)
    text = str(info.value)
    assert "daq2/zcu102/default has no solution under pin='reference'" in text
    assert "outputs.ADC_CLK_FMC: rx.fpga-ref at 400000000 Hz" in text
    assert "rx.xcvr_pll = XCVR_CPLL" in text
    assert "clock.n2 = 24" in text
    assert "pin='topology'" in text
    assert info.value.pins == info.value.system.board.pins
    # The system is there to look at
    system = boards.build_preset(preset)
    assert any(
        "ADC_SYSREF: rx.sysref at 7812500 Hz" in p for p in system.board.pins
    )
    free = boards.build_preset(preset, pin="topology")
    assert free.board.pins == ()


def test_a_waived_rate_is_not_pinned():
    # A waiver says that the model makes another rate. Pinned to the rate
    # of the board the solve would have no solution.
    preset = synthetic.PRESETS["bench_trx_channels"]
    assert preset.status == "partial"
    solution = boards.solve_preset(preset, pin="reference")
    for role in ("rx.sysref", "tx.sysref"):
        row = solution.report.row(f"outputs.DEV_SYSREF.{role}.rate_hz")
        assert (row.expected, row.verdict) == (60e3, "waived")
        assert row.actual != row.expected
    assert stale(solution.report, preset.reference) == ()
    pins = solution.system.board.pins
    assert not any("SYSREF" in pin for pin in pins)
    assert any("DEV_CLK: trx.device-clock" in pin for pin in pins)
    with pytest.raises(boards.PinnedSolveFailed):
        boards.solve_preset(synthetic.bench_trx_channels())


@pytest.mark.parametrize(
    "declared, pinned",
    [
        ({"waived": "outputs.DEV_SYSREF.rx.sysref.rate_hz"}, {"tx.sysref"}),
        ({"waived": "outputs.DEV_SYSREF.divider"}, {"rx.sysref", "tx.sysref"}),
        ({"not_modelled": "outputs.DEV_SYSREF"}, set()),
        ({"not_modelled": "outputs.DEV_SYSREF.rate_hz"}, set()),
        ({"not_modelled": "outputs.DEV_SYSREF.tx.sysref"}, {"rx.sysref"}),
        ({"not_modelled": "outputs.DEV"}, {"rx.sysref", "tx.sysref"}),
    ],
)
def test_a_pin_follows_the_paths_of_the_report(declared, pinned):
    ((field, path),) = declared.items()
    reference = dataclasses.replace(
        synthetic.BENCH_TRX_REFERENCE, **{field: {path: "a reason to read"}}
    )
    preset = synthetic.preset(synthetic.BENCH_TRX, "zc706", reference=reference)
    system = boards.build_preset(preset)
    found = {
        role
        for role in ("rx.sysref", "tx.sysref")
        if any(f"DEV_SYSREF: {role} at" in pin for pin in system.board.pins)
    }
    assert found == pinned


def test_counts_and_dividers_are_compared_exactly():
    # Whatever the type of the expected value: 128.0 is not 129
    solution = boards.solve("daq2", "zcu102")
    reference = solution.system.board.preset.reference
    rx = reference.links[0]
    jesd = dict(rx.jesd)
    jesd["K"] = Val(33.0, "dt", cite="x")
    wrong = dataclasses.replace(
        reference,
        links=(dataclasses.replace(rx, jesd=jesd), reference.links[1]),
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert [row.path for row in report.mismatches] == ["rx.jesd.K"]
    # and a rate within a hertz is the rate
    near = dataclasses.replace(
        reference,
        links=(
            dataclasses.replace(
                rx, sample_rate_hz=Val(1e9 + 0.9, "dt", cite="x")
            ),
            reference.links[1],
        ),
    )
    assert boards.check(solution.system, solution.config, reference=near).ok
    # An integer where a rate belongs is still a rate
    whole = dataclasses.replace(
        reference,
        links=(
            dataclasses.replace(
                rx, lane_rate_hz=Val(10**10 + 1, "hdl", cite="x")
            ),
            reference.links[1],
        ),
    )
    assert boards.check(solution.system, solution.config, reference=whole).ok
