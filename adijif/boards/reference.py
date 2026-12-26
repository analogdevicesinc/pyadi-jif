"""Compare a solved system with the values a release ships.

Every expected value carries its source. A value whose source is
``derived`` is reported next to the solved one and not compared; every other
value is compared:

- JESD parameters, dividers, counts and names: exactly;
- rates: within :data:`TOLERANCE_HZ`;
- transceiver PLL names: after spelling ``XCVR_QPLL`` as ``XCVR_QPLL0``.

Transceiver dividers (N, M, D, the clock output rate) are never part of a
reference, because several sets give the same clocks.

Under ``pin="topology"`` the solver is free to choose another clock tree
and transceiver PLL, so a difference there gets the verdict ``differs``
instead of ``mismatch``. Framing and link rates must match at both levels.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Iterator, Mapping

from adijif.boards import roles
from adijif.boards.types import Reference, ReferenceReport, ReportRow, Val
from adijif.sys.verification import output_clock_rates

TOLERANCE_HZ = 1.0
"""Largest accepted difference between an expected and a solved rate."""

_JESD_FROM_CONFIG = ("M", "L", "F", "S", "K", "Np", "CS", "HD", "jesd_class")


def _is_rate(value: Any) -> bool:
    """Whether an expected value is a rate (compared with a tolerance).

    Args:
        value: Expected value.

    Returns:
        bool: True for a float or a ``Fraction``. Integers are counts and
        dividers.
    """
    return isinstance(value, (float, Fraction))


def _equal(expected: Any, actual: Any) -> bool:
    """Compare an expected value with a solved one.

    Args:
        expected: Value of the reference.
        actual: Value of the solved system.

    Returns:
        bool: True when they agree under the rules of this module.
    """
    if actual is None:
        return False
    if isinstance(expected, str) or isinstance(actual, str):
        return str(expected) == str(actual)
    if _is_rate(expected):
        return abs(float(expected) - float(actual)) <= TOLERANCE_HZ
    return expected == actual


def iter_values(reference: Reference) -> Iterator[tuple[str, Val]]:
    """Walk every expected value of a reference with its report path.

    Args:
        reference: Expected values of a preset.

    Yields:
        tuple[str, Val]: Path and value. An output is listed once, under
        ``outputs.<label>``, whatever roles it serves.
    """
    for link in reference.links:
        for key, value in link.jesd.items():
            yield f"{link.name}.jesd.{key}", value
        yield f"{link.name}.sample_rate_hz", link.sample_rate_hz
        yield f"{link.name}.lane_rate_hz", link.lane_rate_hz
        if link.xcvr_pll is not None:
            yield f"{link.name}.xcvr_pll", link.xcvr_pll
        if link.out_clk is not None:
            yield f"{link.name}.out_clk", link.out_clk
    for key, value in reference.clock.items():
        yield f"clock.{key}", value
    for name, values in reference.plls.items():
        for key, value in values.items():
            yield f"pll.{name}.{key}", value
    for output in reference.outputs:
        yield f"outputs.{output.label}.rate_hz", output.rate_hz
        if output.divider is not None:
            yield f"outputs.{output.label}.divider", output.divider


def stale(report: ReferenceReport, reference: Reference) -> tuple[str, ...]:
    """List the declared gaps of a reference that no longer exist.

    A waiver or a ``not_modelled`` item hides a difference. When the model
    is fixed the item has to go, or it would hide the next regression.

    Args:
        report: Report of a solved preset.
        reference: The reference the report was made with.

    Returns:
        tuple[str, ...]: One sentence per stale item: a waived path whose
        value now matches or that names no row, and a ``not_modelled`` item
        the model now reports a value for or that names no row.
    """
    found = []
    by_path = {row.path: row for row in report.rows}
    for path in reference.waived:
        if path not in by_path:
            found.append(f"waived {path!r} names no reported value")
        elif by_path[path].verdict != "waived":
            found.append(f"waived {path!r} now is {by_path[path].verdict}")
    for item in reference.not_modelled:
        rows = [
            row
            for row in report.rows
            if row.path == item or row.path.startswith(item + ".")
        ]
        if not rows:
            found.append(f"not_modelled {item!r} names no reported value")
        elif any(row.actual is not None for row in rows):
            found.append(f"not_modelled {item!r} now has a value in the model")
    return tuple(found)


class _Rows:
    """Collects report rows and applies the waivers of a reference."""

    def __init__(self, reference: Reference, free: bool) -> None:
        self.reference = reference
        self.free = free
        self.rows: list[ReportRow] = []

    def _hidden(self, path: str) -> bool:
        """Whether a path is under a ``not_modelled`` item."""
        return any(
            path == item or path.startswith(item + ".")
            for item in self.reference.not_modelled
        )

    def add(
        self,
        path: str,
        expected: Val,
        actual: Any,
        *,
        tree: bool = False,
        same: bool | None = None,
    ) -> None:
        """Add the row of one value.

        Args:
            path: Report path.
            expected: Expected value with its source.
            actual: Solved value, ``None`` when the model reports none.
            tree: The value belongs to the clock tree or the transceiver
                choice, which a free solve may change.
            same: Outcome of the comparison when the caller has made it.
        """
        value = expected.value
        if same is None:
            same = _equal(value, actual)
        if self._hidden(path):
            verdict = "not_modelled"
        elif not expected.asserted:
            verdict = "reported"
        elif same:
            verdict = "match"
        elif path in self.reference.waived:
            verdict = "waived"
        elif tree and self.free:
            verdict = "differs"
        else:
            verdict = "mismatch"
        self.rows.append(
            ReportRow(path, value, actual, expected.source, verdict)
        )


def _link_rows(rows: _Rows, system: Any, config: Mapping[str, Any]) -> None:
    """Add the rows of the JESD links.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
    """
    board = system.board
    for ref in rows.reference.links:
        binding = board.links.get(ref.name)
        if binding is None:
            for key, expected in ref.jesd.items():
                rows.add(f"{ref.name}.jesd.{key}", expected, None)
            rows.add(f"{ref.name}.sample_rate_hz", ref.sample_rate_hz, None)
            rows.add(f"{ref.name}.lane_rate_hz", ref.lane_rate_hz, None)
            continue
        jesd = config.get(f"jesd_{binding.prefix}", {})
        fpga = config.get(f"fpga_{binding.prefix}", {})
        for key, expected in ref.jesd.items():
            if key in _JESD_FROM_CONFIG:
                actual = jesd.get(key)
            elif key == "N":
                actual = getattr(binding.link, "N", None)
            elif key == "subclass":
                sysref = f"{binding.prefix}_sysref" in board.clocks
                actual = 1 if sysref else 0
            else:
                actual = None
            rows.add(f"{ref.name}.jesd.{key}", expected, actual)
        rows.add(
            f"{ref.name}.sample_rate_hz",
            ref.sample_rate_hz,
            jesd.get("sample_clock"),
        )
        rows.add(
            f"{ref.name}.lane_rate_hz", ref.lane_rate_hz, jesd.get("bit_clock")
        )
        if ref.xcvr_pll is not None:
            actual = fpga.get("sys_clk_select")
            wanted = roles.normalize_xcvr_pll(ref.xcvr_pll.value)
            rows.add(
                f"{ref.name}.xcvr_pll",
                ref.xcvr_pll,
                actual,
                tree=True,
                same=actual == wanted,
            )
        if ref.out_clk is not None:
            rows.add(
                f"{ref.name}.out_clk",
                ref.out_clk,
                fpga.get("out_clk_select"),
                tree=True,
            )


def _output_rows(rows: _Rows, system: Any, config: Mapping[str, Any]) -> None:
    """Add the rows of the clock outputs and of the ``model_only`` list.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
    """
    reference = rows.reference
    clocks = system.board.clocks
    rates = output_clock_rates(dict(config))
    dividers = {}
    for section in config.values():
        outputs = (
            section.get("output_clocks") if isinstance(section, dict) else None
        )
        if isinstance(outputs, dict):
            for name, output in outputs.items():
                if isinstance(output, dict):
                    dividers[name] = output.get("divider")

    covered = set()
    for output in reference.outputs:
        if not output.roles:
            listed = output.label in reference.board_only
            rows.add(
                f"outputs.{output.label}",
                Val("a role, or the label in board_only", "dt"),
                "no role",
                same=listed,
            )
        for role in output.roles:
            path = f"outputs.{output.label}.{role}"
            try:
                name = clocks.solution_name(roles.clock_key(role, system))
            except roles.RoleNotModelled:
                listed = output.label in reference.board_only
                rows.add(
                    path,
                    Val("a model clock, or the label in board_only", "dt"),
                    "no model clock",
                    same=listed,
                )
                continue
            covered.add(role)
            rows.add(
                f"{path}.rate_hz", output.rate_hz, rates.get(name), tree=True
            )
            if output.divider is not None:
                rows.add(
                    f"{path}.divider",
                    output.divider,
                    dividers.get(name),
                    tree=True,
                )

    extra = sorted(
        role for role in roles.model_roles(system) if role not in covered
    )
    declared = sorted(reference.model_only)
    rows.add(
        "model_only",
        Val(tuple(declared), "hdl"),
        tuple(extra),
        same=extra == declared,
    )


def _chip_rows(rows: _Rows, system: Any, config: Mapping[str, Any]) -> None:
    """Add the rows of the clock chip and the PLLs.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
    """
    clock = config.get("clock", {})
    for key, expected in rows.reference.clock.items():
        rows.add(f"clock.{key}", expected, clock.get(key), tree=True)
    for name, values in rows.reference.plls.items():
        pll = system.board.plls.get(name)
        part = getattr(pll, "name", name)
        section = config.get(f"clock_ext_pll_{part}")
        if section is None:
            section = config.get(f"clock_ext_pll_sysref_{part}", {})
        for key, expected in values.items():
            rows.add(f"pll.{name}.{key}", expected, section.get(key), tree=True)


def check(
    system: Any,
    config: Mapping[str, Any],
    *,
    reference: Reference | None = None,
) -> ReferenceReport:
    """Compare a solved preset with a reference.

    Args:
        system: System returned by ``adijif.boards.build``, solved.
        config: Configuration ``system.solve()`` returned.
        reference: Expected values. The reference of the system's preset
            when omitted.

    Returns:
        ReferenceReport: One row per expected value. Empty when the preset
        has no reference.

    Raises:
        ValueError: The system was not built by ``adijif.boards.build``.
    """
    board = getattr(system, "board", None)
    if board is None:
        raise ValueError(
            "check() needs a system built by adijif.boards.build: it has no"
            " 'board' attribute"
        )
    if reference is None:
        reference = board.preset.reference
    if reference is None:
        return ReferenceReport()
    rows = _Rows(reference, free=board.pin == "topology")
    _link_rows(rows, system, config)
    _chip_rows(rows, system, config)
    _output_rows(rows, system, config)
    return ReferenceReport(tuple(rows.rows))
