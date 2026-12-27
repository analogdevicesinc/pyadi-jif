"""Named board presets.

A preset is a board on a carrier in one variant. ``build`` returns the
``adijif.system`` of a preset, wired and pinned to the configuration a
release ships, and ``solve`` solves it and compares the result with the
values of that release::

    from adijif import boards

    solution = boards.solve("daq2", "zcu102")
    solution.config["clock"]["output_clocks"]
    print(solution.report)

    boards.from_kuiper("zynq-zc706-adv7511-fmcdaq2").status   # "ready"

Every JESD204 boot directory of Kuiper Linux 2026_R1 is listed by
``kuiper_entries()``. An entry adijif cannot reproduce yet is ``blocked``
and says why in ``Preset.blockers``.
"""

from __future__ import annotations

from typing import Any, Mapping

from adijif.boards import registry as _registry
from adijif.boards.builder import OVERRIDE_KEYS, build_preset, solve_upstream
from adijif.boards.reference import TOLERANCE_HZ, check
from adijif.boards.registry import DEFAULT_RELEASE, register
from adijif.boards.types import (
    BoardContext,
    BoardNotBuildable,
    BoardSolution,
    BoardSpec,
    ClockNode,
    Conflict,
    ConverterSlot,
    Deviation,
    KuiperEntry,
    LinkSetup,
    PinnedSolveFailed,
    PllNode,
    Preset,
    ProfileRef,
    Reference,
    ReferenceMismatch,
    ReferenceReport,
    RefLink,
    RefOut,
    ReportRow,
    SysrefPolicy,
    Val,
    Variant,
)

__all__ = [
    "DEFAULT_RELEASE",
    "OVERRIDE_KEYS",
    "TOLERANCE_HZ",
    "BoardContext",
    "BoardNotBuildable",
    "BoardSolution",
    "BoardSpec",
    "ClockNode",
    "Conflict",
    "ConverterSlot",
    "Deviation",
    "KuiperEntry",
    "LinkSetup",
    "PinnedSolveFailed",
    "PllNode",
    "Preset",
    "ProfileRef",
    "RefLink",
    "RefOut",
    "Reference",
    "ReferenceMismatch",
    "ReferenceReport",
    "ReportRow",
    "SysrefPolicy",
    "Val",
    "Variant",
    "build",
    "build_preset",
    "catalog",
    "check",
    "from_kuiper",
    "get_board",
    "get_preset",
    "kuiper_entries",
    "list_boards",
    "list_presets",
    "reference",
    "register",
    "solve",
    "solve_preset",
    "solve_upstream",
]


def list_boards(
    *,
    carrier: str | None = None,
    converter: str | None = None,
    status: str | None = None,
) -> list[str]:
    """List the names of the boards.

    Args:
        carrier: Only boards with a preset on this carrier. Ex: ``"zcu102"``.
        converter: Only boards with this converter part. Ex: ``"ad9680"``.
        status: Only boards with a preset of this status: ``"ready"``,
            ``"partial"`` or ``"blocked"``.

    Returns:
        list[str]: Board names.

    Raises:
        ValueError: No board has the carrier, the converter or the status
            asked for. The message lists the choices.
    """
    return _registry.board_names(carrier, converter, status)


def get_board(name: str) -> BoardSpec:
    """Look a board up.

    Args:
        name: Name or alias. Case and punctuation do not matter.

    Returns:
        BoardSpec: The board.
    """
    return _registry.get_board(name)


def list_presets(
    board: str | None = None,
    *,
    carrier: str | None = None,
    release: str | None = None,
) -> list[Preset]:
    """List presets.

    Args:
        board: Only this board.
        carrier: Only this carrier.
        release: Only presets that are an entry of this release.

    Returns:
        list[Preset]: Presets, the default variant of each carrier first.
        Empty when the board is not on the carrier.

    Raises:
        ValueError: No board has the carrier. The message lists the
            choices.
    """
    return _registry.presets(board, carrier, release)


def get_preset(
    board: str,
    carrier: str | None = None,
    variant: str | None = None,
    *,
    release: str = DEFAULT_RELEASE,
) -> Preset:
    """Resolve a preset.

    Args:
        board: Board name or alias.
        carrier: Carrier name. May be omitted when the board has one.
        variant: Variant name. The default variant of the carrier when
            omitted.
        release: Release whose reference the preset carries.

    Returns:
        Preset: The preset, with its status and blockers.
    """
    return _registry.get_preset(board, carrier, variant, release)


def from_kuiper(boot_dir: str, *, release: str = DEFAULT_RELEASE) -> Preset:
    """Resolve the preset of a Kuiper boot directory.

    Args:
        boot_dir: Directory of the device tree on the boot partition.
            Ex: ``"zynqmp-zcu102-rev10-fmcdaq2"``.
        release: Release name.

    Returns:
        Preset: The preset.
    """
    return _registry.from_kuiper(boot_dir, release)


def kuiper_entries(release: str = DEFAULT_RELEASE) -> tuple[KuiperEntry, ...]:
    """List the entries of a Kuiper release.

    Args:
        release: Release name.

    Returns:
        tuple[KuiperEntry, ...]: One entry per boot directory.
    """
    return _registry.entries(release)


def reference(
    board: str,
    carrier: str | None = None,
    variant: str | None = None,
    *,
    release: str = DEFAULT_RELEASE,
) -> Reference:
    """Return what a release ships for a preset.

    Args:
        board: Board name or alias.
        carrier: Carrier name.
        variant: Variant name.
        release: Release name.

    Returns:
        Reference: Expected values with their sources.

    Raises:
        BoardNotBuildable: The preset is an entry of the release and no
            reference is entered for it yet.
        ValueError: The preset is not an entry of the release, so there
            is nothing it could be compared with.
    """
    preset = _registry.get_preset(board, carrier, variant, release)
    if preset.entry is None:
        raise ValueError(
            f"{preset.name} is not an entry of {release}, so it has no"
            " reference. boards.kuiper_entries() lists the entries"
        )
    if preset.reference is None:
        blockers = preset.blockers or (
            f"no reference is entered for {preset.name}",
        )
        raise BoardNotBuildable(preset.name, blockers)
    return preset.reference


def build(
    board: str,
    carrier: str | None = None,
    variant: str | None = None,
    *,
    release: str = DEFAULT_RELEASE,
    pin: str = "reference",
    overrides: Mapping[str, Any] | None = None,
    solver: str = "CPLEX",
) -> Any:
    """Build the system of a preset.

    Args:
        board: Board name or alias.
        carrier: Carrier name.
        variant: Variant name.
        release: Release whose reference pins the system.
        pin: ``"reference"`` fixes the transceiver PLLs with their
            dividers, the clock chip settings and the clock rates to those
            of the release. ``"topology"`` wires the board and lets the solver choose.
            The wiring is the same at both levels, including the
            deviations of the design (``Variant.deviations``): daq2, for
            one, sets ``fpga.ref_clock_constraint`` to
            ``"Unconstrained"``.
        overrides: Values that replace settings of the preset. Keys:
            ``vcxo``, ``<link>.sample_rate``, ``<link>.jesd``,
            ``<link>.datapath.<attr>``, ``<link>.xcvr_pll``,
            ``<link>.xcvr_pll_dividers``, ``<link>.out_clk``,
            ``clock.<attr>``, ``pll.<name>.<attr>`` and ``fpga.<attr>``.
        solver: Solver name.

    Returns:
        adijif.system: A plain system, initialized, with the preset
        attached as ``system.board``.
    """
    preset = _registry.get_preset(board, carrier, variant, release)
    return build_preset(preset, pin=pin, overrides=overrides, solver=solver)


def solve_preset(preset: Preset, **build_kwargs: Any) -> BoardSolution:
    """Build and solve a preset, and compare it with its reference.

    Args:
        preset: The preset.
        build_kwargs: ``pin``, ``overrides`` and ``solver`` as for
            :func:`build`.

    Returns:
        BoardSolution: The system, its configuration, the configuration
        of the upstream clock chips, and the report.

    A board that is not in the registry is solved this way, from a preset
    made with ``adijif.boards.registry.make_preset``.

    Raises:
        TypeError: ``preset`` is not a preset.
        PinnedSolveFailed: The preset has no solution with the pins of its
            reference applied. The message lists them.
        ReferenceMismatch: An asserted value of the reference is not
            reproduced.
    """
    system = build_preset(preset, **build_kwargs)
    try:
        config = system.solve()
    except Exception as error:
        # The solver names no constraint. Under pin="reference" the pins
        # are the ones this package added, so they are listed.
        if "No solution found" in str(error) and system.board.pins:
            raise PinnedSolveFailed(preset.name, system) from error
        raise
    upstream = solve_upstream(preset, build_kwargs.get("solver", "CPLEX"))
    report = check(system, config, upstream=upstream)
    if not report.ok:
        raise ReferenceMismatch(preset.name, report)
    return BoardSolution(system, config, upstream, report)


def solve(
    board: str,
    carrier: str | None = None,
    variant: str | None = None,
    **build_kwargs: Any,
) -> BoardSolution:
    """Build and solve a preset, and compare it with its reference.

    Args:
        board: Board name or alias.
        carrier: Carrier name.
        variant: Variant name.
        build_kwargs: ``release``, ``pin``, ``overrides`` and ``solver`` as
            for :func:`build`.

    Returns:
        BoardSolution: ``.system``, ``.config``, ``.upstream`` and
        ``.report``.
    """
    release = build_kwargs.pop("release", DEFAULT_RELEASE)
    preset = _registry.get_preset(board, carrier, variant, release)
    return solve_preset(preset, **build_kwargs)


def catalog(release: str | None = None) -> dict[str, Any]:
    """Describe every board and preset as JSON-safe data.

    Args:
        release: Only presets that are an entry of this release.

    Returns:
        dict[str, Any]: ``releases`` and ``boards``.
    """
    return _registry.catalog(release)
