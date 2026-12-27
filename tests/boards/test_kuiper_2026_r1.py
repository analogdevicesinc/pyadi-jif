"""One pinned solve per Kuiper 2026_R1 entry, and a free solve of each
entry that builds.

A blocked entry is a strict expected failure: when its family is entered
the test passes, pytest reports the unexpected pass as a failure, and the
entry's line in the manifest has to be set to ready.
"""

import pytest

from adijif import boards

from ..common import skip_solver
from . import manifest

SOLVER = "CPLEX"
SPOT_CHECKS = manifest.spot_checks()


def _pinned(boot_dir):
    line = manifest.BY_BOOT_DIR[boot_dir]
    if line.status != "blocked":
        return pytest.param(boot_dir, id=boot_dir)
    blocked = pytest.mark.xfail(
        strict=True, raises=boards.BoardNotBuildable, reason="blocked"
    )
    return pytest.param(boot_dir, id=boot_dir, marks=blocked)


@pytest.mark.parametrize("boot_dir", [_pinned(d) for d in manifest.BOOT_DIRS])
def test_pinned_solve_reproduces_kuiper(boot_dir, record_property):
    preset = boards.from_kuiper(boot_dir)
    record_property("preset", preset.name)
    record_property("status", preset.status)
    if not preset.blockers:
        skip_solver(SOLVER)
    # Raises ReferenceMismatch when an asserted value is not reproduced
    solution = boards.solve_preset(preset, pin="reference", solver=SOLVER)

    report = solution.report
    assert report.rows and report.ok
    assert solution.system.board.preset is preset
    verdicts = {row.verdict for row in report.rows}
    compared = {"match", "rule", "design", "reported"}
    assert verdicts <= {*compared, "waived", "not_modelled"}
    if preset.status == "ready":
        assert verdicts <= compared
    for row in report.rows:
        if row.verdict == "reported":
            # A derived value is not asserted; it still has to be right
            assert row.actual == pytest.approx(row.expected), row.path

    for path, expected in SPOT_CHECKS[boot_dir].items():
        actual = manifest.lookup(solution.config, path)
        if isinstance(expected, str):
            assert actual == expected, path
        else:
            assert actual == pytest.approx(expected, abs=1.0), path


@pytest.mark.parametrize("boot_dir", manifest.BUILDABLE)
def test_free_solve_closes(boot_dir, record_property):
    skip_solver(SOLVER)
    preset = boards.from_kuiper(boot_dir)
    solution = boards.solve_preset(preset, pin="topology", solver=SOLVER)
    report = solution.report
    assert report.ok
    differs = [row.path for row in report.rows if row.verdict == "differs"]
    record_property("differs", ", ".join(differs))
    # Framing and rates are the board's at either pin level
    for ref in preset.reference.links:
        for key in ref.jesd:
            assert report.row(f"{ref.name}.jesd.{key}").verdict in (
                "match",
                "rule",
                "design",
                "reported",
                "not_modelled",
            )
        assert report.row(f"{ref.name}.lane_rate_hz").verdict == "match"
        assert report.row(f"{ref.name}.sample_rate_hz").verdict == "match"


def test_floor_of_buildable_entries():
    # The count may only grow
    assert len(manifest.BUILDABLE) >= 2
    assert "zynqmp-zcu102-rev10-fmcdaq2" in manifest.BUILDABLE
    assert "zynq-zc706-adv7511-fmcdaq2" in manifest.BUILDABLE


@pytest.mark.parametrize("boot_dir", manifest.BLOCKED[:3])
def test_blocked_entry_does_not_build_at_either_pin(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    for pin in ("reference", "topology"):
        with pytest.raises(boards.BoardNotBuildable):
            boards.solve_preset(preset, pin=pin, solver=SOLVER)
