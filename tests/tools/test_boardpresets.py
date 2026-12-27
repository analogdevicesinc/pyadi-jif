"""Streamlit testing for the Board Presets page.

Presets are picked by their status and never by name, because a blocked
one becomes ready when its family is entered.
"""

import dataclasses
import pathlib
import sys
from fractions import Fraction

import pytest
from streamlit.testing.v1 import AppTest

from adijif import boards
from adijif.boards import registry
from adijif.boards.types import ReferenceReport, ReportRow
from adijif.tools.explorer.src.pages.helpers.boards import (
    draw_solution,
    escape_markdown,
    path_reasons,
    report_table,
    undeclared_gaps,
    verdict_summary,
)

from tests.boards import synthetic
from tests.common import skip_solver

app_path = (
    pathlib.Path(__file__).parent.parent.parent
    / "adijif"
    / "tools"
    / "explorer"
)
app_file_path = app_path / "main.py"

sys.path.append(str(app_path))

_APP_TIMEOUT = 60
_PRESETS = boards.list_presets()


def _open(preset=None) -> AppTest:
    """Open the page, on a preset when one is given."""
    at = AppTest.from_file(app_file_path, default_timeout=_APP_TIMEOUT).run()
    at.sidebar.radio(key="nav_page").set_value("Board Presets").run()
    if preset is not None:
        board, carrier = preset.board.name, preset.carrier
        at.selectbox(key="boards_board_select").set_value(board).run()
        key = f"boards_carrier_select_{board}"
        at.selectbox(key=key).set_value(carrier).run()
        key = f"boards_variant_select_{board}_{carrier}"
        at.selectbox(key=key).set_value(preset.variant).run()
    assert not at.exception
    return at


def _subheaders(at: AppTest) -> list:
    return [item.value for item in at.subheader]


def _text(at: AppTest) -> str:
    return "\n".join(item.value for item in at.markdown)


def _blocked():
    """A blocked preset: a registered one, or an invented one."""
    for preset in _PRESETS:
        if preset.blockers:
            return preset
    return None


def _buildable():
    return next(preset for preset in _PRESETS if not preset.blockers)


def _show(monkeypatch, *presets) -> None:
    """Make presets of one board outside the registry those of the page."""
    monkeypatch.setattr(boards, "list_presets", lambda: list(presets))
    monkeypatch.setattr(boards, "get_board", lambda name: presets[0].board)


def test_page_opens_on_a_preset_that_builds() -> None:
    skip_solver("CPLEX")
    at = _open()
    assert at.title[0].value == "Board Presets"
    assert "Blockers" not in _subheaders(at)
    first = _buildable()
    assert at.selectbox(key="boards_board_select").value == first.board.name


def test_page_opens_past_a_blocked_carrier_and_variant(monkeypatch) -> None:
    ready = synthetic.bench_mxfe(reference=True)

    def blocked(carrier, variant):
        return dataclasses.replace(
            ready,
            carrier=carrier,
            variant=variant,
            status="blocked",
            blockers=("made up",),
        )

    _show(
        monkeypatch,
        blocked("vcu118", "a"),
        blocked(ready.carrier, "a"),
        ready,
        blocked(ready.carrier, "z"),
    )

    def solved(preset):
        raise boards.ReferenceMismatch(preset.name, ReferenceReport())

    monkeypatch.setattr(boards, "solve_preset", solved)
    at = _open()
    board, carrier = ready.board.name, ready.carrier
    selected = at.selectbox(key=f"boards_carrier_select_{board}")
    assert selected.value == carrier
    selected = at.selectbox(key=f"boards_variant_select_{board}_{carrier}")
    assert selected.value == ready.variant
    assert "Blockers" not in _subheaders(at)


def test_selectors_offer_every_preset() -> None:
    preset = _blocked() or _buildable()
    if not preset.blockers:
        skip_solver("CPLEX")
    at = _open(preset)
    board, carrier = preset.board.name, preset.carrier
    options = at.selectbox(key="boards_board_select").options
    names = {p.board.name for p in _PRESETS}
    assert len(options) == len(names)
    options = at.selectbox(key=f"boards_carrier_select_{board}").options
    assert len(options) == len(
        {p.carrier for p in _PRESETS if p.board.name == board}
    )
    key = f"boards_variant_select_{board}_{carrier}"
    assert at.selectbox(key=key).options == [
        p.variant
        for p in _PRESETS
        if (p.board.name, p.carrier) == (board, carrier)
    ]


def test_buildable_preset_shows_reference_and_solution() -> None:
    skip_solver("CPLEX")
    preset = _buildable()
    at = _open(preset)
    assert not at.error
    assert "Blockers" not in _subheaders(at)
    assert "Diagram" in _subheaders(at)
    assert preset.entry.boot_dir in _text(at)

    report = boards.solve_preset(preset).report
    table = at.dataframe[0].value
    assert list(table["Value"]) == [row.path for row in report.rows]
    assert list(table["Verdict"]) == [row.verdict for row in report.rows]
    assert "mismatch" not in set(table["Verdict"])


def test_the_note_of_a_board_is_shown() -> None:
    skip_solver("CPLEX")
    at = _open(boards.from_kuiper("zynqmp-zcu102-rev10-ad9154-fmc-ebz"))
    assert "1.3 V" in _text(at)
    assert "9.65 Gbps" in _text(at)


def test_blocked_preset_shows_its_blockers(monkeypatch) -> None:
    preset = _blocked()
    if preset is None:
        preset = synthetic.preset(synthetic.BENCH_NEW_PART, "zcu102")
        _show(monkeypatch, preset)
    at = _open(preset)
    assert "Blockers" in _subheaders(at)
    assert "Diagram" not in _subheaders(at)
    assert not at.dataframe
    text = _text(at)
    for blocker in preset.blockers:
        assert escape_markdown(blocker) in text


def test_mismatch_is_shown_in_the_table(monkeypatch) -> None:
    preset = _buildable()
    link = preset.reference.links[0].name
    row = ReportRow(f"{link}.lane_rate_hz", 10e9, 5e9, "dt", "mismatch")

    def fail(preset):
        raise boards.ReferenceMismatch(preset.name, ReferenceReport((row,)))

    monkeypatch.setattr(boards, "solve_preset", fail)
    at = _open(preset)
    assert "do not reproduce the reference: 1" in at.error[0].value
    table = at.dataframe[0].value
    assert table["Reference"][0] == "10000 MHz"
    assert table["Solved"][0] == "5000 MHz"
    assert table["Verdict"][0] == "mismatch"


def test_failed_solve_is_a_message(monkeypatch) -> None:
    def fail(preset):
        raise Exception("No solution found")

    monkeypatch.setattr(boards, "solve_preset", fail)
    at = _open(_buildable())
    assert "No solution found" in at.error[0].value
    assert not at.dataframe


def test_preset_the_drawing_code_cannot_draw(monkeypatch) -> None:
    skip_solver("CPLEX")
    preset = synthetic.bench_mxfe(reference=True)
    solution = boards.solve_preset(preset)

    def fail(config, theme):
        raise TypeError("unsupported")

    monkeypatch.setattr(solution.system, "draw", fail)
    _show(monkeypatch, preset)
    monkeypatch.setattr(boards, "solve_preset", lambda preset: solution)
    at = _open(preset)
    assert at.dataframe
    assert any("No diagram for this preset" in i.value for i in at.info)


@pytest.mark.drawing
def test_preset_the_drawing_code_can_draw(monkeypatch) -> None:
    """One converter part draws; without a release there is no table."""
    skip_solver("CPLEX")
    spec = boards.get_board("daq2")
    variant = spec.carriers["zcu102"][0]
    variant = dataclasses.replace(variant, links=variant.links[:1])
    spec = dataclasses.replace(
        spec,
        name="adc_only",
        converters=spec.converters[:1],
        carriers={"zcu102": (variant,)},
    )
    preset = registry.make_preset(spec, "zcu102", variant.name)
    assert "<svg" in draw_solution(boards.solve_preset(preset), "light")
    _show(monkeypatch, preset)
    at = _open(preset)
    assert not at.error
    assert not at.dataframe
    messages = [item.value for item in at.info]
    assert not any("No diagram" in message for message in messages)
    assert any("not an entry of a release" in message for message in messages)


def test_partial_preset_lists_its_gaps(monkeypatch) -> None:
    preset = synthetic.bench_mxfe(reference=True)
    reference = preset.reference
    link = reference.links[0].name
    path = f"{link}.lane_rate_hz"
    gaps = {
        "waived": {path: "made up"},
        "not_modelled": {f"{link}.jesd.K": "invented"},
    }
    entry = dataclasses.replace(
        preset.entry, reference=dataclasses.replace(reference, **gaps)
    )
    preset = registry.make_preset(
        preset.board, preset.carrier, preset.variant, entry
    )
    assert preset.status == "partial"
    _show(monkeypatch, preset)

    def solved(preset):
        raise boards.ReferenceMismatch(preset.name, ReferenceReport())

    monkeypatch.setattr(boards, "solve_preset", solved)
    at = _open(preset)
    assert "Known differences" in _subheaders(at)
    assert "Not modelled" in _subheaders(at)
    assert "made up" in _text(at)
    assert f"- {link}.jesd.K" in _text(at)


def test_a_lane_rate_below_the_data_sheet_is_a_known_difference() -> None:
    skip_solver("CPLEX")
    preset = boards.get_preset(
        "ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1"
    )
    at = _open(preset)
    assert not at.error
    assert "Known differences" in _subheaders(at)
    # 181.25 MHz * 66 / 2, which the AD9081 has as 6 Gbps at least
    assert "- rx.bit\\_clock\\_min is set to 5981250000\\: " in _text(at)


def test_undeclared_gap_is_listed_and_fits_the_table(monkeypatch) -> None:
    preset = synthetic.bench_mxfe(reference=True)
    reference = preset.reference
    link = reference.links[0]
    path = f"{link.name}.lane_rate_hz"
    derived = boards.Val(link.lane_rate_hz.value, "derived")
    links = (
        dataclasses.replace(link, lane_rate_hz=derived),
        *reference.links[1:],
    )
    entry = dataclasses.replace(
        preset.entry, reference=dataclasses.replace(reference, links=links)
    )
    preset = registry.make_preset(
        preset.board, preset.carrier, preset.variant, entry
    )
    assert preset.status == "partial"
    reason = undeclared_gaps(preset)[path]
    row = ReportRow(path, reason, None, "", "not_compared")

    def solved(preset):
        raise boards.ReferenceMismatch(preset.name, ReferenceReport((row,)))

    _show(monkeypatch, preset)
    monkeypatch.setattr(boards, "solve_preset", solved)
    at = _open(preset)
    assert not at.exception
    assert "Not compared" in _subheaders(at)
    assert f"- {escape_markdown(f'{path}: {reason}')}" in _text(at)
    assert at.dataframe[0].value["Reference"].tolist() == [reason]

    declared = dataclasses.replace(
        preset.reference, not_modelled={path: "nobody has read this value"}
    )
    entry = dataclasses.replace(entry, reference=declared)
    assert not undeclared_gaps(dataclasses.replace(preset, entry=entry))


def test_path_reasons_shows_the_reason_when_there_is_one() -> None:
    assert path_reasons({"rx.jesd.E": "no model has E"}) == [
        "rx.jesd.E: no model has E"
    ]
    assert path_reasons(("rx.jesd.E", "clock")) == ["rx.jesd.E", "clock"]


def test_report_table_formats_rates_and_counts() -> None:
    reference = synthetic.BENCH_MXFE_REFERENCE
    link = reference.links[0]
    rows = (
        ReportRow("clock.a", Fraction(3_700_000_000, 3), 1e9, "dt", "differs"),
        ReportRow("clock.b", 5e9, 5_000_000_000, "dt", "match"),
        ReportRow("clock.c", 24, 24, "dt", "match"),
        ReportRow("clock.d", 20, None, "dt", "mismatch"),
        ReportRow("clock.e", (4, 2), [4, 2], "dt", "match"),
        ReportRow("clock.f", (), (), "hdl", "match"),
        ReportRow(f"{link.name}.jesd.M", 8, 8, "dt", "match"),
    )
    report = ReferenceReport(rows)
    table = report_table(report, reference)
    assert list(zip(table["Reference"], table["Solved"], strict=True)) == [
        ("1233.333333 MHz", "1000 MHz"),
        ("5000 MHz", "5000 MHz"),
        ("24", "24"),
        ("20", "not reported"),
        ("4, 2", "4, 2"),
        ("none", "none"),
        ("8", "8"),
    ]
    assert table["Read from"][6] == link.jesd["M"].cite
    summary = verdict_summary(report)
    assert summary == "7 values: 1 differs, 5 match, 1 mismatch"
