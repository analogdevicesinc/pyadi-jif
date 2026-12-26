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
from adijif.boards.types import (
    FPGA_CHIP,
    Preset,
    Reference,
    ReferenceReport,
    RefOut,
    ReportRow,
    Val,
)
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


CHIP_KINDS = (
    "clock",
    "pll",
    "mirror",
    "solved",
    "named",
    "converter",
    "fpga",
)
"""What the chip of an output can be. See :func:`chip_kind`."""


def chip_kind(preset: Preset, chip: str) -> str:
    """Say what the chip of an output is on a preset.

    Args:
        preset: The preset.
        chip: ``RefOut.chip``, or a key of ``Reference.upstream``.

    Returns:
        str: One of :data:`CHIP_KINDS`:

        - ``clock``: the clock chip (``""``);
        - ``pll``: a PLL node;
        - ``mirror``: an upstream chip with ``mirrors_clock``;
        - ``solved``: an upstream chip that states outputs and is solved on
          its own;
        - ``named``: any other upstream chip. Recorded, not solved;
        - ``converter``: a converter slot;
        - ``fpga``: the FPGA.

    Raises:
        ValueError: The preset has no chip of that name.
    """
    if chip == "":
        return "clock"
    if chip == FPGA_CHIP:
        return "fpga"
    if any(node.name == chip for node in preset.plls):
        return "pll"
    for node in preset.board.upstream:
        if node.name == chip:
            if node.mirrors_clock:
                return "mirror"
            return "solved" if node.outputs else "named"
    if any(slot.slot == chip for slot in preset.converters):
        return "converter"
    names = [node.name for node in preset.plls]
    names += [node.name for node in preset.board.upstream]
    names += [slot.slot for slot in preset.converters]
    raise ValueError(
        f"{preset.name} has no chip {chip!r}. Choices: '' (the clock chip),"
        f" {', '.join(names)}, {FPGA_CHIP}"
    )


def chip_values(
    reference: Reference, preset: Preset, chip: str
) -> Mapping[str, Val]:
    """Expected values of a chip, where the parent of an output is found.

    Args:
        reference: Expected values of the preset.
        preset: The preset.
        chip: ``RefOut.chip``.

    Returns:
        Mapping[str, Val]: ``Reference.clock`` for the clock chip, the
        entry of ``Reference.plls`` for a PLL node, of
        ``Reference.upstream`` for an upstream chip, and an empty mapping
        for the FPGA.
    """
    kind = chip_kind(preset, chip)
    if kind == "clock":
        return reference.clock
    if kind == "pll":
        return reference.plls.get(chip, {})
    if kind in ("mirror", "solved", "named"):
        return reference.upstream.get(chip, {})
    return {}


def parent_rate(
    reference: Reference, preset: Preset, output: RefOut
) -> Fraction | None:
    """Rate the divider of an output divides.

    Args:
        reference: Expected values of the preset.
        preset: The preset.
        output: The output.

    Returns:
        Fraction | None: The rate, ``None`` when ``parent`` names no
        expected value of the output's chip.
    """
    parent = output.parent
    if isinstance(parent, Val):
        return Fraction(parent.value)
    found = chip_values(reference, preset, output.chip).get(parent)
    return None if found is None else Fraction(found.value)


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
    for name, values in reference.upstream.items():
        for key, value in values.items():
            yield f"upstream.{name}.{key}", value
    for output in reference.outputs:
        yield f"outputs.{output.label}.rate_hz", output.rate_hz
        if output.divider is not None:
            yield f"outputs.{output.label}.divider", output.divider
        if isinstance(output.parent, Val):
            yield f"outputs.{output.label}.parent", output.parent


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
        compare: bool = True,
    ) -> None:
        """Add the row of one value.

        Args:
            path: Report path.
            expected: Expected value with its source.
            actual: Solved value, ``None`` when the model reports none.
            tree: The value belongs to the clock tree or the transceiver
                choice, which a free solve may change.
            same: Outcome of the comparison when the caller has made it.
            compare: False for a value the model has nothing to compare
                with: the row is ``reported``.
        """
        value = expected.value
        if same is None:
            same = _equal(value, actual)
        if self._hidden(path):
            verdict = "not_modelled"
        elif not expected.asserted or not compare:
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


def _output_rows(
    rows: _Rows,
    system: Any,
    config: Mapping[str, Any],
    upstream: Mapping[str, Any],
) -> None:
    """Add the rows of the clock outputs and of the ``model_only`` list.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
        upstream: Configuration of the solved upstream chips, by name.
    """
    reference = rows.reference
    preset = system.board.preset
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
        kind = chip_kind(preset, output.chip)
        base = f"outputs.{output.label}"
        if kind == "solved":
            # An output of a chip that is solved on its own: found by its
            # label in the configuration of that chip
            solved = upstream.get(output.chip, {}).get("output_clocks", {})
            found = solved.get(output.label, {})
            rows.add(
                f"{base}.rate_hz", output.rate_hz, found.get("rate"), tree=True
            )
            if output.divider is not None:
                rows.add(
                    f"{base}.divider",
                    output.divider,
                    found.get("divider"),
                    tree=True,
                )
            continue
        if not output.roles:
            listed = output.label in reference.board_only
            rows.add(
                base,
                Val("a role, or the label in board_only", "dt"),
                "no role",
                same=listed,
            )
        for role in output.roles:
            path = f"{base}.{role}"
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
                # The model makes the clock of a role in the clock chip or
                # in a PLL. A divider of the FPGA, of a converter or of a
                # chip that is only named has no counterpart there.
                rows.add(
                    f"{path}.divider",
                    output.divider,
                    dividers.get(name),
                    tree=True,
                    compare=kind in ("clock", "mirror", "pll"),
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


def _chip_rows(
    rows: _Rows,
    system: Any,
    config: Mapping[str, Any],
    upstream: Mapping[str, Any],
) -> None:
    """Add the rows of the clock chip, the PLLs and the upstream chips.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
        upstream: Configuration of the solved upstream chips, by name.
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
    for name, values in rows.reference.upstream.items():
        kind = chip_kind(system.board.preset, name)
        # A mirror is set up like the clock chip and compared with it
        section = clock if kind == "mirror" else upstream.get(name, {})
        for key, expected in values.items():
            rows.add(
                f"upstream.{name}.{key}",
                expected,
                section.get(key),
                tree=True,
                compare=kind in ("mirror", "solved"),
            )


def _needs_upstream(reference: Reference, preset: Preset) -> bool:
    """Whether a reference states a value of a solved upstream chip.

    Args:
        reference: Expected values.
        preset: The preset.

    Returns:
        bool: True when an output or a chip value has to be compared with
        the configuration of an upstream chip.
    """
    chips = [output.chip for output in reference.outputs]
    chips += list(reference.upstream)
    return any(chip_kind(preset, chip) == "solved" for chip in chips)


def check(
    system: Any,
    config: Mapping[str, Any],
    *,
    reference: Reference | None = None,
    upstream: Mapping[str, Any] | None = None,
) -> ReferenceReport:
    """Compare a solved preset with a reference.

    Args:
        system: System returned by ``adijif.boards.build``, solved.
        config: Configuration ``system.solve()`` returned.
        reference: Expected values. The reference of the system's preset
            when omitted.
        upstream: Configuration of the upstream clock chips, as
            :func:`adijif.boards.solve_upstream` returns it. When omitted
            and the reference states a value of such a chip, the chips are
            solved here.

    Returns:
        ReferenceReport: One row per expected value. Empty when the preset
        has no reference.

    Raises:
        ValueError: The system was not built by ``adijif.boards.build``,
            or an output names a chip the preset does not have.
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
    if upstream is None:
        upstream = {}
        if _needs_upstream(reference, board.preset):
            from adijif.boards.builder import solve_upstream

            upstream = solve_upstream(
                board.preset, getattr(system, "solver", "CPLEX")
            )
    rows = _Rows(reference, free=board.pin == "topology")
    _link_rows(rows, system, config)
    _chip_rows(rows, system, config, upstream)
    _output_rows(rows, system, config, upstream)
    return ReferenceReport(tuple(rows.rows))
