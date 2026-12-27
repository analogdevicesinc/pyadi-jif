"""A declared gap that no longer exists has to be removed.

``waived``, ``not_modelled`` and ``model_only`` each hide a difference
between the model and the board. When the model is fixed the item is stale,
and would hide the next regression.
"""

import dataclasses

import pytest

from adijif import boards
from adijif.boards.reference import check, iter_values, known_paths, stale

from ..common import skip_solver
from . import manifest

SOLVER = "CPLEX"


@pytest.fixture(scope="module")
def daq2():
    skip_solver(SOLVER)
    return boards.solve("daq2", "zcu102", solver=SOLVER)


@pytest.mark.parametrize("boot_dir", manifest.BUILDABLE)
def test_no_stale_waiver(boot_dir):
    skip_solver(SOLVER)
    preset = boards.from_kuiper(boot_dir)
    solution = boards.solve_preset(preset, solver=SOLVER)
    assert stale(solution.report, preset.reference) == ()
    # model_only is compared as a whole: an item the model no longer asks
    # for is a mismatch, so a pinned solve that passes has none stale
    assert solution.report.row("model_only").verdict == "match"


def test_partial_status_follows_the_declared_gaps():
    for boot_dir in manifest.BUILDABLE:
        preset = boards.from_kuiper(boot_dir)
        reference = preset.reference
        gaps = bool(reference.waived or reference.not_modelled)
        assert (preset.status == "partial") == gaps


def test_waiver_of_a_value_that_matches_is_stale(daq2):
    reference = daq2.system.board.preset.reference
    waived = dataclasses.replace(
        reference, waived={"clock.m1": "pretend the model gets M1 wrong"}
    )
    report = check(daq2.system, daq2.config, reference=waived)
    assert stale(report, waived) == ("waived 'clock.m1' now is match",)


def test_waiver_that_names_nothing_is_stale(daq2):
    reference = daq2.system.board.preset.reference
    waived = dataclasses.replace(
        reference, waived={"clock.m9": "no such value in the reference"}
    )
    report = check(daq2.system, daq2.config, reference=waived)
    assert stale(report, waived) == (
        "waived 'clock.m9' names no reported value",
    )


def test_waiver_hides_a_real_difference(daq2):
    reference = daq2.system.board.preset.reference
    clock = dict(reference.clock)
    clock["n2"] = dataclasses.replace(clock["n2"], value=25)
    wrong = dataclasses.replace(reference, clock=clock)
    report = check(daq2.system, daq2.config, reference=wrong)
    assert [row.path for row in report.mismatches] == ["clock.n2"]

    waived = dataclasses.replace(
        wrong, waived={"clock.n2": "the model cannot reach N2 of 25"}
    )
    report = check(daq2.system, daq2.config, reference=waived)
    assert report.ok
    assert report.row("clock.n2").verdict == "waived"
    assert stale(report, waived) == ()


def test_not_modelled_item_the_model_now_reports_is_stale(daq2):
    reference = daq2.system.board.preset.reference
    hidden = dataclasses.replace(
        reference, not_modelled={"rx.jesd.CS": "pretend the model has no CS"}
    )
    report = check(daq2.system, daq2.config, reference=hidden)
    assert report.row("rx.jesd.CS").verdict == "not_modelled"
    assert stale(report, hidden) == (
        "not_modelled 'rx.jesd.CS' now has a value in the model",
    )


def test_model_only_item_the_model_no_longer_has_is_a_mismatch(daq2):
    reference = daq2.system.board.preset.reference
    more = dataclasses.replace(
        reference, model_only=(*reference.model_only, "rx.sysref2")
    )
    report = check(daq2.system, daq2.config, reference=more)
    assert [row.path for row in report.mismatches] == ["model_only"]


def test_board_output_without_a_model_clock_has_to_be_declared(daq2):
    reference = daq2.system.board.preset.reference
    undeclared = dataclasses.replace(reference, board_only=())
    report = check(daq2.system, daq2.config, reference=undeclared)
    assert [row.path for row in report.mismatches] == [
        "outputs.CLKD_ADC_SYSREF.rx.fpga-sysref",
        "outputs.CLKD_DAC_SYSREF.tx.fpga-sysref",
    ]


# --- one value, two paths: an output is one value of the reference
# --- (outputs.<label>.rate_hz) and one row of the report per role it
# --- serves (outputs.<label>.<role>.rate_hz)


def _wrong_sysref(daq2, **declared):
    reference = daq2.system.board.preset.reference
    outputs = tuple(
        dataclasses.replace(
            output, divider=dataclasses.replace(output.divider, value=64)
        )
        if output.label == "ADC_SYSREF"
        else output
        for output in reference.outputs
    )
    wrong = dataclasses.replace(reference, outputs=outputs, **declared)
    return wrong, check(daq2.system, daq2.config, reference=wrong)


@pytest.mark.parametrize(
    "path",
    ["outputs.ADC_SYSREF.divider", "outputs.ADC_SYSREF.rx.sysref.divider"],
)
def test_a_waiver_takes_the_value_path_or_the_row_path(daq2, path):
    wrong, report = _wrong_sysref(daq2)
    row = report.row("outputs.ADC_SYSREF.rx.sysref.divider")
    assert row.verdict == "mismatch"
    assert row.value_path == "outputs.ADC_SYSREF.divider"
    assert report.row("clock.m1").value_path == "clock.m1"

    wrong, report = _wrong_sysref(daq2, waived={path: "the divider is wrong"})
    assert report.ok
    row = report.row("outputs.ADC_SYSREF.rx.sysref.divider")
    assert row.verdict == "waived"
    assert stale(report, wrong) == ()


def test_a_waiver_by_value_path_goes_stale_too(daq2):
    reference = daq2.system.board.preset.reference
    path = "outputs.ADC_SYSREF.rate_hz"
    waived = dataclasses.replace(reference, waived={path: "nothing differs"})
    report = check(daq2.system, daq2.config, reference=waived)
    assert stale(report, waived) == (f"waived {path!r} now is match",)


def test_not_modelled_takes_the_value_path(daq2):
    path = "outputs.ADC_SYSREF.divider"
    wrong, report = _wrong_sysref(
        daq2, not_modelled={path: "pretend the model has no divider"}
    )
    row = report.row("outputs.ADC_SYSREF.rx.sysref.divider")
    assert row.verdict == "not_modelled"
    assert stale(report, wrong) == (
        f"not_modelled {path!r} now has a value in the model",
    )


def test_every_value_of_a_reference_has_a_row(daq2):
    # iter_values and the report name the same values
    reference = daq2.system.board.preset.reference
    values = {path for path, _ in iter_values(reference)}
    rows = {row.value_path for row in daq2.report.rows}
    # An output the model has no clock for has one row that says so, and
    # none for its rate and divider
    board_only = {
        f"outputs.{label}.{name}"
        for label in reference.board_only
        for name in ("rate_hz", "divider")
    }
    assert values - rows == board_only
    assert rows - values == {
        "model_only",
        "outputs.CLKD_ADC_SYSREF.rx.fpga-sysref",
        "outputs.CLKD_DAC_SYSREF.tx.fpga-sysref",
    }
    assert rows <= known_paths(reference)
