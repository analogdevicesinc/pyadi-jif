"""What the pinned solve of an entry has to show.

Shared by the Kuiper entries (``test_kuiper_2026_r1.py``) and by the
invented boards (``test_pinned.py``), so that the rules here are met by the
hard shapes before a family has them.
"""

import pytest

from adijif import boards
from adijif.boards import roles
from adijif.boards.reference import (
    VERSAL_DIVIDERS,
    incomparable,
    is_not_modelled,
    is_waived,
    required_roles,
    stale,
)
from adijif.fpgas.carriers import get_carrier

from . import manifest

READY = {"match", "rule", "design", "reported"}
PARTIAL = {*READY, "waived", "not_modelled"}


def required_spot_checks(preset, system):
    """Paths the spot checks of a preset have to state, with the role.

    The spot checks are typed in a second time from what the release ships.
    They are the one guard against a reference that is consistent with
    itself and describes another board: half the transceiver reference with
    twice the divider solves as well.

    Args:
        preset: Preset with a reference that builds.
        system: System built from it.

    Returns:
        dict[str, tuple[str, ...]]: By name of the clock, the paths of
        which one has to be stated.
    """
    reference = preset.reference
    sections = {"": "clock"}
    for name, pll in system.board.plls.items():
        kind = "pll_sysref" if pll in system.plls_sysref else "pll"
        sections[name] = f"clock_ext_{kind}_{pll.name}"
    found = {}
    for role, others in required_roles(preset).items():
        for output in reference.outputs:
            served = [name for name in (role, *others) if name in output.roles]
            if not served:
                continue
            base = f"outputs.{output.label}"
            paths = (f"{base}.{served[0]}.rate_hz", f"{base}.rate_hz")
            if is_waived(reference, *paths) or is_not_modelled(
                reference, *paths
            ):
                # The model makes another clock, or this one elsewhere
                continue
            made = roles.device_clocks_in_the_fpga(preset).get(role)
            if made is not None:
                # No clock chip makes it. The solution has it with the link
                prefix = system.board.links[made].prefix
                found[role] = (f"fpga_{prefix}.device_clock_rate",)
                continue
            made = roles.sysrefs_in_the_fpga(preset).get(role)
            if made is not None:
                prefix = system.board.links[made].prefix
                found[role] = (f"fpga_{prefix}.sysref_rate",)
                continue
            key = roles.clock_key(served[0], system)
            name = system.board.clocks.solution_name(key)
            section = sections.get(output.chip, "clock")
            found[role] = (f"{section}.output_clocks.{name}.rate",)
    for link in preset.design.links:
        prefix = system.board.links[link.name].prefix
        found[f"{link.name} lane rate"] = (f"jesd_{prefix}.bit_clock",)
    stated = [key for key in ("vco", "m1_out") if key in reference.clock]
    if stated:
        found["clock chip"] = ("clock.vco", "clock.m1_out")
    return found


def missing_spot_checks(preset, system, spots):
    """The spot checks a preset lacks, one sentence each."""
    return [
        f"{name}: {' or '.join(paths)}"
        for name, paths in required_spot_checks(preset, system).items()
        if not set(paths) & set(spots)
    ]


def same_value(expected, actual):
    """Compare a spot check with the solved value.

    Args:
        expected: Value typed in: a float is a rate, within a hertz.
            Anything else is a count, a name or a list of them, exact.
        actual: Value of the solved configuration.

    Returns:
        bool: True when they agree.
    """
    if isinstance(expected, (list, tuple)):
        return (
            isinstance(actual, (list, tuple))
            and len(expected) == len(actual)
            and all(map(same_value, expected, actual))
        )
    if isinstance(expected, float) and not isinstance(actual, (str, list)):
        return actual == pytest.approx(expected, abs=1.0)
    return bool(actual == expected)


def check_pinned(preset, spots, solver="CPLEX"):
    """Solve a preset with every pin and hold it to its reference.

    Args:
        preset: Preset with a reference that is not blocked.
        spots: Spot checks: expected value by dotted path into the solved
            configuration.
        solver: Solver name.

    Returns:
        BoardSolution: The solution.
    """
    # Raises ReferenceMismatch when an asserted value is not reproduced
    solution = boards.solve_preset(preset, pin="reference", solver=solver)
    report = solution.report
    assert report.rows and report.ok
    assert solution.system.board.preset is preset
    verdicts = {row.verdict for row in report.rows}
    allowed = READY if preset.status == "ready" else PARTIAL
    # Only a Versal transceiver has values that no source states: the split
    # of its VCO into dividers, for every link and nothing else
    open_rows = {r.path for r in report.rows if r.verdict == "not_stated"}
    versal = get_carrier(preset.carrier).fpga_family == "Versal"
    assert open_rows == {
        f"{link.name}.fpga.{name}"
        for link in preset.design.links
        for name in (VERSAL_DIVIDERS if versal else ())
    }
    assert verdicts - {"not_stated"} <= allowed, str(report)
    silent = incomparable(preset.reference, preset)
    for row in report.rows:
        if row.verdict != "reported":
            continue
        if row.actual is None and row.value_path in silent:
            # Derived, of a chip or a divider the model does not have
            continue
        # A derived value is not asserted; it still has to be right
        assert row.actual == pytest.approx(row.expected), row.path
    assert stale(report, preset.reference) == ()

    missing = missing_spot_checks(preset, solution.system, spots)
    assert not missing, "SPOT_CHECKS lacks " + "; ".join(missing)
    for path, expected in spots.items():
        actual = manifest.lookup(solution.config, path)
        assert same_value(expected, actual), f"{path}: {actual!r}"
    return solution
