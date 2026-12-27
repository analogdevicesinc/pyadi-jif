"""Registry of boards and release entries, and the status of each preset.

There is no list of families to maintain. The registry imports every module
it finds in ``adijif.boards.designs`` and in each package under
``adijif.boards.releases``:

- a design module calls :func:`register` once per board;
- a release module defines ``ENTRIES``, a tuple of
  :class:`~adijif.boards.types.KuiperEntry`.

A family is the pair of modules with the same name in both places. Nothing
is imported until the first lookup, so ``import adijif`` does not read any
board data.
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import pkgutil
import re
import sys
from typing import Any, Iterable

from adijif.boards import roles
from adijif.boards.reference import (
    CHIPS_OF_THE_MODEL,
    chip_kind,
    gaps,
    is_not_modelled,
)
from adijif.boards.types import (
    FPGA_CHIP,
    STATUSES,
    BoardSpec,
    ConverterSlot,
    KuiperEntry,
    Preset,
    Variant,
    to_jsonable,
)
from adijif.fpgas.carriers import get_carrier
from adijif.registry import COMPONENT_REGISTRY

DEFAULT_RELEASE = "kuiper_2026_r1"
ARCHITECTURES = ("zynqmp", "zynq", "versal", "arria10")

_DESIGNS = "adijif.boards.designs"
_RELEASES = "adijif.boards.releases"

_BOARDS: dict[str, BoardSpec] = {}
_BOARD_FAMILY: dict[str, str] = {}
_NAMES: dict[str, str] = {}
_ENTRIES: dict[str, tuple[KuiperEntry, ...]] = {}
_ENTRY_FAMILY: dict[tuple[str, str], str] = {}
_state = {"loaded": False, "loading": ""}


def normalize(name: str) -> str:
    """Reduce a name to lower case letters and digits.

    Args:
        name: Board, carrier, variant or boot directory name.

    Returns:
        str: The name without case and punctuation, so that ``AD-FMCDAQ2-EBZ``
        and ``ad_fmcdaq2_ebz`` are the same.
    """
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _choices(names: Iterable[str]) -> str:
    """Join names for an error message.

    Args:
        names: Names to list.

    Returns:
        str: Comma separated names.
    """
    return ", ".join(names)


def _design_module() -> str:
    """Name of the design module that is being run, if any.

    Returns:
        str: Family name of the innermost design module on the call stack,
        or ``""`` when the call does not come from one.
    """
    prefix = _DESIGNS + "."
    frame = inspect.currentframe()
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if name.startswith(prefix):
            return name[len(prefix) :].split(".")[0]
        frame = frame.f_back
    return ""


def register(spec: BoardSpec) -> BoardSpec:
    """Add a board to the registry.

    A design module calls this when it is imported, and its boards belong
    to its family whether the registry imports the module or someone else
    does first. Any other caller adds a board of its own: the built-in
    boards are loaded first, so that a name they use is refused here and
    not at a later lookup.

    Args:
        spec: Board to add.

    Returns:
        BoardSpec: ``spec``.

    Raises:
        ValueError: The name or an alias is taken by another board.
    """
    family = _state["loading"] or _design_module()
    if not family:
        load()
    if _BOARDS.get(spec.name) == spec:
        return spec
    for name in (spec.name, *spec.aliases):
        owner = _NAMES.get(normalize(name))
        if owner is not None:
            raise ValueError(
                f"Board name {name!r} of {spec.name!r} is already used by"
                f" board {owner!r}"
            )
    for name in (spec.name, *spec.aliases):
        _NAMES[normalize(name)] = spec.name
    _BOARDS[spec.name] = spec
    _BOARD_FAMILY[spec.name] = family
    return spec


def _modules(package_name: str) -> list[pkgutil.ModuleInfo]:
    """List the direct submodules of a package, by name.

    Args:
        package_name: Dotted package name.

    Returns:
        list[pkgutil.ModuleInfo]: Submodules sorted by name.
    """
    package = importlib.import_module(package_name)
    return sorted(pkgutil.iter_modules(package.__path__), key=lambda m: m.name)


def _check_entries(release: str, entries: list[KuiperEntry]) -> None:
    """Check the entries of one release against each other and the boards.

    Args:
        release: Release name.
        entries: Entries of every family of the release.

    Raises:
        ValueError: An entry names another release, an unknown board or
            architecture, or repeats a boot directory or a preset.
    """
    boot_dirs: dict[str, str] = {}
    presets: dict[tuple[str, str, str], str] = {}
    for entry in entries:
        if entry.release != release:
            raise ValueError(
                f"Entry {entry.boot_dir!r} is in release {release!r} but"
                f" names {entry.release!r}"
            )
        if entry.arch not in ARCHITECTURES:
            raise ValueError(
                f"Entry {entry.boot_dir!r} has unknown architecture"
                f" {entry.arch!r}. Choices: {_choices(ARCHITECTURES)}"
            )
        if entry.board not in _BOARDS:
            raise ValueError(
                f"Entry {entry.boot_dir!r} names board {entry.board!r},"
                f" which no design module registers."
                f" Choices: {_choices(_BOARDS)}"
            )
        key = normalize(entry.boot_dir)
        if key in boot_dirs:
            raise ValueError(
                f"Boot directories {entry.boot_dir!r} and {boot_dirs[key]!r}"
                " are the same name"
            )
        boot_dirs[key] = entry.boot_dir
        preset = (entry.board, entry.carrier, normalize(entry.variant))
        if preset in presets:
            raise ValueError(
                f"Entries {entry.boot_dir!r} and {presets[preset]!r} both"
                f" claim {entry.board}/{entry.carrier}/{entry.variant}"
            )
        presets[preset] = entry.boot_dir


def _reset() -> None:
    """Forget everything that was loaded, modules included."""
    for table in (_BOARDS, _BOARD_FAMILY, _NAMES, _ENTRIES, _ENTRY_FAMILY):
        table.clear()
    for name in list(sys.modules):
        if name.startswith((_DESIGNS + ".", _RELEASES + ".")):
            del sys.modules[name]
    _state["loaded"] = False
    _state["loading"] = ""


def load() -> None:
    """Import the family modules. Called by every lookup; runs once.

    Raises:
        Exception: A family module fails to import or its data is
            inconsistent. Nothing stays registered in that case.
    """
    if _state["loaded"]:
        return
    _state["loaded"] = True
    try:
        for info in _modules(_DESIGNS):
            _state["loading"] = info.name
            importlib.import_module(f"{_DESIGNS}.{info.name}")
        _state["loading"] = ""
        # Family by family, whatever was imported before the registry
        ordered = sorted(
            _BOARDS.items(), key=lambda item: _BOARD_FAMILY[item[0]]
        )
        _BOARDS.clear()
        _BOARDS.update(ordered)
        for release in _modules(_RELEASES):
            if not release.ispkg:
                continue
            found: list[KuiperEntry] = []
            package = f"{_RELEASES}.{release.name}"
            for info in _modules(package):
                module = importlib.import_module(f"{package}.{info.name}")
                for entry in getattr(module, "ENTRIES", ()):
                    found.append(entry)
                    _ENTRY_FAMILY[(release.name, entry.boot_dir)] = info.name
            _check_entries(release.name, found)
            _ENTRIES[release.name] = tuple(found)
    except Exception:
        _reset()
        raise


def boards() -> dict[str, BoardSpec]:
    """Registered boards by name, in registration order."""
    load()
    return dict(_BOARDS)


def releases() -> tuple[str, ...]:
    """Names of the releases that have entries."""
    load()
    return tuple(_ENTRIES)


def entries(release: str = DEFAULT_RELEASE) -> tuple[KuiperEntry, ...]:
    """Entries of a release.

    Args:
        release: Release name.

    Returns:
        tuple[KuiperEntry, ...]: Entries, family by family.

    Raises:
        ValueError: Unknown release.
    """
    load()
    if release not in _ENTRIES:
        raise ValueError(
            f"Unknown release {release!r}. Choices: {_choices(_ENTRIES)}"
        )
    return _ENTRIES[release]


def family_of(item: BoardSpec | KuiperEntry) -> str:
    """Name of the family module that declares a board or an entry.

    Args:
        item: Registered board or release entry.

    Returns:
        str: Module name, or ``""`` when the item was not loaded from a
        family module.
    """
    load()
    if isinstance(item, KuiperEntry):
        return _ENTRY_FAMILY.get((item.release, item.boot_dir), "")
    return _BOARD_FAMILY.get(item.name, "")


def get_board(name: str) -> BoardSpec:
    """Look a board up by name or alias.

    Args:
        name: Name or alias. Case and punctuation do not matter.

    Returns:
        BoardSpec: The board.

    Raises:
        ValueError: Unknown name.
    """
    load()
    key = normalize(name)
    if key not in _NAMES:
        raise ValueError(
            f"Unknown board {name!r}. Choices: {_choices(_BOARDS)}"
        )
    return _BOARDS[_NAMES[key]]


def _board_entries(spec: BoardSpec, release: str) -> list[KuiperEntry]:
    """Entries of a release that belong to a board.

    Args:
        spec: Board.
        release: Release name.

    Returns:
        list[KuiperEntry]: Entries in release order.
    """
    return [e for e in _ENTRIES.get(release, ()) if e.board == spec.name]


def carriers_of(spec: BoardSpec, release: str = DEFAULT_RELEASE) -> list[str]:
    """Carriers a board has a preset on.

    Args:
        spec: Board.
        release: Release whose entries are included.

    Returns:
        list[str]: Carriers with a design first, then those a release
        entry names.
    """
    names = list(spec.carriers)
    for entry in _board_entries(spec, release):
        if entry.carrier not in names:
            names.append(entry.carrier)
    return names


def variants_of(
    spec: BoardSpec, carrier: str, release: str = DEFAULT_RELEASE
) -> list[str]:
    """Variants of a board on a carrier. The first one is the default.

    Args:
        spec: Board.
        carrier: adijif carrier name.
        release: Release whose entries are included.

    Returns:
        list[str]: Variants with a design first, then those only a release
        entry names.
    """
    names = [variant.name for variant in spec.carriers.get(carrier, ())]
    known = {normalize(name) for name in names}
    for entry in _board_entries(spec, release):
        if entry.carrier == carrier and normalize(entry.variant) not in known:
            names.append(entry.variant)
            known.add(normalize(entry.variant))
    return names


def _carrier_lookup(spec: BoardSpec, release: str) -> dict[str, str]:
    """Every name a carrier of a board goes by.

    Args:
        spec: Board.
        release: Release whose entries are included.

    Returns:
        dict[str, str]: adijif carrier name by normalised name. The names
        are the adijif one, the one the release uses and those the carrier
        table lists.
    """
    names = carriers_of(spec, release)
    lookup = {normalize(name): name for name in names}
    for entry in _board_entries(spec, release):
        lookup.setdefault(normalize(entry.kuiper_carrier), entry.carrier)
    for name in names:
        try:
            aliases = get_carrier(name).kuiper_names
        except ValueError:
            continue
        for alias in aliases:
            lookup.setdefault(normalize(alias), name)
    return lookup


def _resolve_carrier(spec: BoardSpec, carrier: str | None, release: str) -> str:
    """Find the carrier of a board from a name the user gave.

    Args:
        spec: Board.
        carrier: adijif or Kuiper carrier name, or ``None`` when the board
            has one carrier.
        release: Release whose entries are included.

    Returns:
        str: adijif carrier name.

    Raises:
        ValueError: Unknown carrier, or none given and several exist.
    """
    names = carriers_of(spec, release)
    if carrier is None:
        if len(names) == 1:
            return names[0]
        raise ValueError(
            f"Board {spec.name!r} needs a carrier. Choices: {_choices(names)}"
        )
    lookup = _carrier_lookup(spec, release)
    key = normalize(carrier)
    if key not in lookup:
        raise ValueError(
            f"Board {spec.name!r} has no carrier {carrier!r}."
            f" Choices: {_choices(names)}"
        )
    return lookup[key]


def _capability(token: str) -> bool:
    """Whether a capability token resolves in this version of adijif.

    Args:
        token: ``"module:attribute.path"``.
            Ex: ``"adijif.fpgas.xilinx:xilinx.qpll_clkout_rate"``.

    Returns:
        bool: True when the module imports and has the attribute.
    """
    module_name, _, path = token.partition(":")
    try:
        target: Any = importlib.import_module(module_name)
        for part in filter(None, path.split(".")):
            target = getattr(target, part)
    except (ImportError, AttributeError, ValueError):
        return False
    return True


def _part_blockers(
    spec: BoardSpec,
    slots: tuple[ConverterSlot, ...],
    links: Iterable[Any],
    plls: Iterable[Any],
) -> list[str]:
    """Blockers that come from the parts on the board.

    Args:
        spec: Board.
        slots: Converter slots of the preset.
        links: Links of the design, if there is one.
        plls: PLL nodes of the preset.

    Returns:
        list[str]: One sentence per part adijif has no model for, and per
        link on a part of a converter that its model does not hold.
    """
    found = []
    converters = COMPONENT_REGISTRY["converter"]
    if not slots:
        found.append("no converter is declared for the board")
    for slot in slots:
        cls = converters.get(slot.part.lower())
        if cls is None:
            found.append(f"adijif has no converter model {slot.part!r}")
    parts = {slot.slot: slot.part for slot in slots}
    for link in links:
        cls = converters.get(parts.get(link.slot, "").lower())
        held = cls.link_parts() if cls is not None else None
        # A link without a path on a part that holds its links in parts
        # is a mistake of the design, which the build reports
        if link.path and held is not None and link.path not in held:
            found.append(
                f"link {link.name!r} is on part {link.path!r} of slot"
                f" {link.slot!r}, which the adijif model"
                f" {parts[link.slot]} does not have"
                f" (parts: {_choices(held) or 'none'})"
            )
    if spec.clock is None:
        found.append("no clock chip is declared for the board")
    # A chip that is only named is not solved and needs no model
    solved = [n for n in spec.upstream if n.outputs or n.mirrors_clock]
    for node in filter(None, (spec.clock, *solved)):
        if node.part.lower() not in COMPONENT_REGISTRY["clock"]:
            found.append(f"adijif has no clock model {node.part!r}")
    if spec.clock is not None:
        for node in spec.upstream:
            if node.mirrors_clock and node.part != spec.clock.part:
                found.append(
                    f"clock chip {node.name!r} ({node.part}) mirrors"
                    f" {spec.clock.name!r}, which is a {spec.clock.part}"
                )
    for pll in plls:
        if pll.part.lower() not in COMPONENT_REGISTRY["pll"]:
            found.append(f"adijif has no PLL model {pll.part!r}")
        clocked = [name for name in pll.drives if name != "fpga"]
        if pll.kind == "inline" and len(clocked) > 1:
            found.append(
                f"PLL {pll.name!r} is inline and clocks {len(clocked)} slots"
                f" ({_choices(clocked)}); adijif wires an inline PLL to one"
                " converter"
            )
    return found


def _pin_blockers(carrier: str, links: Iterable[Any]) -> list[str]:
    """Blockers that come from a transceiver PLL the design pins.

    Args:
        carrier: adijif carrier name.
        links: Links of the design.

    Returns:
        list[str]: One sentence per link whose ``xcvr_pll`` is no PLL name,
        or is one the transceivers of the carrier do not have.
    """
    try:
        found_carrier = get_carrier(carrier)
    except ValueError:
        pinned = {link.xcvr_pll for link in links if link.xcvr_pll}
        if not pinned:
            return []
        return [
            f"the design pins the transceiver PLL ({_choices(sorted(pinned))}),"
            " which cannot be checked before adijif has the carrier"
        ]
    fpga = COMPONENT_REGISTRY["fpga"].get(found_carrier.fpga_model)
    transceiver = found_carrier.transceiver_type
    takes = ()
    if hasattr(fpga, "sys_clk_selections_of"):
        takes = tuple(fpga.sys_clk_selections_of(transceiver))
    found = []
    for link in links:
        if link.xcvr_pll is None:
            continue
        try:
            name = roles.normalize_xcvr_pll(link.xcvr_pll)
        except ValueError as error:
            found.append(f"link {link.name!r}: {error}")
            continue
        if name not in takes:
            found.append(
                f"link {link.name!r} pins the transceiver PLL {name}, which"
                f" the {transceiver} transceivers of {carrier} do not have"
                f" (sys_clk_select takes: {_choices(takes) or 'nothing'})"
            )
    return found


def _output_blockers(preset: Preset) -> list[str]:
    """Blockers that come from a clock no chip of the model makes.

    Args:
        preset: The preset, whatever its status.

    Returns:
        list[str]: One sentence per output that serves a clock of the model
        and belongs to the FPGA, a converter or a chip that is only named,
        unless the reference declares its rate ``not_modelled``.
    """
    reference = preset.reference
    found = []
    # The converter runs on this clock itself, at a rate few clock chips
    # reach, so leaving it out of the comparison does not help
    direct = {
        f"{slot.slot}.device-clock"
        for slot in preset.converters
        if slot.attrs.get("clocking_option") == "direct"
    }
    for output in reference.outputs if reference else ():
        served = [r for r in output.roles if roles.is_modelled(r, preset)]
        try:
            kind = chip_kind(preset, output.chip)
        except ValueError:
            # A mistake of the reference, which the static tests report
            continue
        path = f"outputs.{output.label}"
        if (
            not served
            or kind in CHIPS_OF_THE_MODEL
            or is_not_modelled(reference, f"{path}.rate_hz")
        ):
            continue
        sentence = f"output {output.label!r} ({_choices(served)}) comes from "
        if output.chip != FPGA_CHIP:
            sentence += (
                f"{output.chip!r}, which adijif solves no clock of: it would"
                " take that clock from the clock chip"
            )
        elif all(role.endswith((".sysref", ".fpga-link")) for role in served):
            # adijif has these two, where the design says so
            sentence += (
                "the FPGA, and the design leaves it to the clock chip: a link"
                " states sysref_period for a SYSREF made there, and"
                " device_clock for a device clock"
            )
        else:
            sentence += (
                "the FPGA, of which adijif solves device clocks and SYSREFs"
                " only: it would take that clock from the clock chip"
            )
        if not any(role in direct for role in served):
            sentence += (
                f" (declare {path!r} in not_modelled to build the preset"
                " without it)"
            )
        found.append(sentence)
    return found


def _fixed_source_blockers(preset: Preset) -> list[str]:
    """Blockers that come from the rates of a fixed clock source.

    Args:
        preset: The preset, on a board whose clock is a fixed source.

    Returns:
        list[str]: One sentence for the clocks the source is asked for and
        states no rate of, one for the rates of clocks nobody asks it for,
        and one for the PLLs on an oscillator without a rate. A clock
        another chip of the board makes has a blocker of its own, see
        :func:`_output_blockers`, and is left out.
    """
    node = preset.board.clock
    if node is None:
        return []
    reference = preset.reference
    asked = roles.clocks_asked(preset)
    elsewhere = {
        role
        for output in (reference.outputs if reference else ())
        if output.chip
        and not is_not_modelled(reference, f"outputs.{output.label}.rate_hz")
        for role in output.roles
    }
    missing = [
        role
        for role in asked
        if role not in node.outputs and role not in elsewhere
    ]
    found = []
    if missing:
        found.append(
            f"the fixed clock {node.name!r} states no rate for"
            f" {_choices(missing)} (outputs of its ClockNode, by role)"
        )
    unasked = [role for role in node.outputs if role not in asked]
    if unasked:
        found.append(
            f"the fixed clock {node.name!r} states a rate for"
            f" {_choices(unasked)}, which the model does not ask it for"
            f" (it asks for: {_choices(asked) or 'nothing'})"
        )
    on_it = [p.name for p in preset.plls if "vcxo" in (p.ref, p.bsync_ref)]
    design = preset.design
    if on_it and node.vcxo_hz is None and not (design and design.vcxo_hz):
        found.append(
            f"the PLL {_choices(on_it)} runs on the oscillator, and no rate"
            f" of it is entered (vcxo_hz of the ClockNode {node.name!r} or"
            " of the variant)"
        )
    return found


def find_blockers(
    spec: BoardSpec,
    carrier: str,
    variant: str,
    design: Variant | None,
    entry: KuiperEntry | None,
    family: str = "",
) -> tuple[str, ...]:
    """Work out why a preset cannot be built, without running the solver.

    Args:
        spec: Board.
        carrier: adijif carrier name.
        variant: Variant name.
        design: Solver inputs of the variant, if entered.
        entry: Release entry of the preset, if it is one.
        family: Family module name, for the messages.

    Returns:
        tuple[str, ...]: Blockers. Empty when the preset can be built.
    """
    where = f"{family}.py" if family else "a design module"
    slots, plls = spec.converters, spec.plls
    if design is not None and design.converters is not None:
        slots = design.converters
    if design is not None and design.plls is not None:
        plls = design.plls
    links = design.links if design else ()
    found = _part_blockers(spec, slots, links, plls)
    try:
        get_carrier(carrier)
    except ValueError:
        found.append(
            f"adijif has no carrier {carrier!r} (adijif.fpgas.carriers)"
        )
    if design is None:
        found.append(
            f"no design is entered for {spec.name} on {carrier}, variant"
            f" {variant!r} (adijif/boards/designs/{where})"
        )
    else:
        fixed = roles.is_a_fixed_source(spec.clock)
        if spec.clock is not None and design.vcxo_hz is None and not fixed:
            if spec.clock.vcxo_hz is None:
                found.append(
                    "no rate into the clock chip is entered (vcxo_hz of the"
                    f" ClockNode {spec.clock.name!r} or of the variant)"
                )
        if fixed:
            found.extend(
                _fixed_source_blockers(
                    Preset(spec, carrier, variant, design, entry, "blocked")
                )
            )
        found.extend(_pin_blockers(carrier, design.links))
        for token in design.requires:
            if not _capability(token):
                found.append(f"adijif lacks the capability {token}")
    if entry is not None:
        if entry.reference is None:
            found.append(
                f"no reference is entered for {entry.boot_dir}"
                f" (adijif/boards/releases/{entry.release}/{where})"
            )
        found.extend(
            _output_blockers(
                Preset(spec, carrier, variant, design, entry, "blocked")
            )
        )
        found.extend(entry.blockers)
    return tuple(found)


def make_preset(
    spec: BoardSpec,
    carrier: str,
    variant: str,
    entry: KuiperEntry | None = None,
    family: str = "",
) -> Preset:
    """Resolve a preset from a board, registered or not.

    Args:
        spec: Board.
        carrier: adijif carrier name.
        variant: Variant name.
        entry: Release entry of the preset, if it is one.
        family: Family module name.

    Returns:
        Preset: The preset with its status and blockers.
    """
    key = normalize(variant)
    design = None
    for candidate in spec.carriers.get(carrier, ()):
        if normalize(candidate.name) == key:
            design = candidate
    blockers = find_blockers(spec, carrier, variant, design, entry, family)
    try:
        provisional = not get_carrier(carrier).verified
    except ValueError:
        provisional = False
    preset = Preset(
        board=spec,
        carrier=carrier,
        variant=design.name if design else variant,
        design=design,
        entry=entry,
        status="blocked" if blockers else "ready",
        blockers=blockers,
        provisional=provisional,
        family=family,
    )
    reference = preset.reference
    if reference is None or blockers:
        return preset
    if reference.not_modelled or reference.waived or gaps(preset):
        return dataclasses.replace(preset, status="partial")
    return preset


def get_preset(
    board: str,
    carrier: str | None = None,
    variant: str | None = None,
    release: str = DEFAULT_RELEASE,
) -> Preset:
    """Resolve a preset by name.

    Args:
        board: Board name or alias.
        carrier: Carrier name. May be omitted when the board has one.
        variant: Variant name. The first variant of the carrier when
            omitted.
        release: Release whose entry and reference the preset carries.

    Returns:
        Preset: The preset.

    Raises:
        ValueError: Unknown board, carrier, variant or release. The message
            lists the choices.
    """
    spec = get_board(board)
    entries(release)
    carrier = _resolve_carrier(spec, carrier, release)
    names = variants_of(spec, carrier, release)
    if variant is None:
        variant = names[0]
    lookup = {normalize(name): name for name in names}
    if normalize(variant) not in lookup:
        raise ValueError(
            f"Board {spec.name!r} on {carrier} has no variant {variant!r}."
            f" Choices: {_choices(names)}"
        )
    variant = lookup[normalize(variant)]
    entry = None
    for candidate in _board_entries(spec, release):
        same = normalize(candidate.variant) == normalize(variant)
        if candidate.carrier == carrier and same:
            entry = candidate
    return make_preset(spec, carrier, variant, entry, family_of(spec))


def from_kuiper(boot_dir: str, release: str = DEFAULT_RELEASE) -> Preset:
    """Resolve the preset of a Kuiper boot directory.

    Args:
        boot_dir: Directory of the device tree on the boot partition, with
            or without ``/boot/``. Ex: ``"zynqmp-zcu102-rev10-fmcdaq2"``.
        release: Release name.

    Returns:
        Preset: The preset.

    Raises:
        ValueError: The release has no such directory.
    """
    path = str(boot_dir).strip().strip("/")
    if path.startswith("boot/"):
        path = path[len("boot/") :]
    key = normalize(path)
    for entry in entries(release):
        if normalize(entry.boot_dir) == key:
            return get_preset(
                entry.board, entry.carrier, entry.variant, release
            )
    names = sorted(entry.boot_dir for entry in entries(release))
    raise ValueError(
        f"Release {release!r} has no boot directory {boot_dir!r}."
        f" Choices: {_choices(names)}"
    )


def carrier_names(release: str = DEFAULT_RELEASE) -> list[str]:
    """Names a carrier filter accepts.

    Args:
        release: Release whose entries name carriers the Kuiper way.

    Returns:
        list[str]: The adijif and the Kuiper name of every carrier a board
        is on, sorted.
    """
    load()
    names: set[str] = set()
    for spec in _BOARDS.values():
        names.update(spec.carriers)
        for entry in _board_entries(spec, release):
            names.update((entry.carrier, entry.kuiper_carrier))
    return sorted(names)


def converter_parts() -> list[str]:
    """Names a converter filter accepts.

    Returns:
        list[str]: The converter parts of every board and variant, sorted.
    """
    load()
    parts: set[str] = set()
    for spec in _BOARDS.values():
        parts.update(slot.part for slot in spec.converters)
        for variants in spec.carriers.values():
            for variant in variants:
                parts.update(slot.part for slot in variant.converters or ())
    return sorted(parts)


def _known(what: str, name: str, names: list[str]) -> None:
    """Refuse a filter value that no board has.

    Args:
        what: ``"carrier"`` or ``"converter"``.
        name: Value of the filter.
        names: Values that exist.

    Raises:
        ValueError: ``name`` is none of ``names``. Case and punctuation do
            not matter.
    """
    if normalize(name) not in {normalize(item) for item in names}:
        raise ValueError(f"Unknown {what} {name!r}. Choices: {_choices(names)}")


def presets(
    board: str | None = None,
    carrier: str | None = None,
    release: str | None = None,
) -> list[Preset]:
    """List presets.

    Args:
        board: Only this board.
        carrier: Only this carrier (adijif or Kuiper name).
        release: Only presets that are an entry of this release. Without
            it, every preset is listed, resolved against the default
            release.

    Returns:
        list[Preset]: Presets board by board, carrier by carrier, the
        default variant of each carrier first.
    """
    load()
    resolve = release or DEFAULT_RELEASE
    entries(resolve)
    if carrier:
        _known("carrier", carrier, carrier_names(resolve))
    specs = [get_board(board)] if board else list(_BOARDS.values())
    found = []
    for spec in specs:
        wanted = None
        if carrier:
            lookup = _carrier_lookup(spec, resolve)
            wanted = lookup.get(normalize(carrier), "")
        for name in carriers_of(spec, resolve):
            if wanted is not None and name != wanted:
                continue
            for variant in variants_of(spec, name, resolve):
                preset = get_preset(spec.name, name, variant, resolve)
                if release and preset.entry is None:
                    continue
                found.append(preset)
    return found


def board_names(
    carrier: str | None = None,
    converter: str | None = None,
    status: str | None = None,
) -> list[str]:
    """List board names, optionally filtered.

    Args:
        carrier: Only boards with a preset on this carrier.
        converter: Only boards with this converter part.
        status: Only boards with a preset of this status.

    Returns:
        list[str]: Names in registration order.

    Raises:
        ValueError: Unknown status, or a carrier or converter that no
            board has.
    """
    load()
    if status is not None and status not in STATUSES:
        raise ValueError(
            f"Unknown status {status!r}. Choices: {_choices(STATUSES)}"
        )
    if converter:
        _known("converter", converter, converter_parts())
    names = []
    for spec in _BOARDS.values():
        found = presets(spec.name, carrier)
        if carrier and not found:
            continue
        if status and not any(p.status == status for p in found):
            continue
        if converter:
            parts = {slot.part for slot in spec.converters}
            for preset in found:
                parts.update(slot.part for slot in preset.converters)
            if normalize(converter) not in {normalize(p) for p in parts}:
                continue
        names.append(spec.name)
    return names


def catalog(release: str | None = None) -> dict[str, Any]:
    """Describe every board and preset as JSON-safe data.

    This is a one-way export. Board data is not read back from it.

    Args:
        release: Only presets that are an entry of this release.

    Returns:
        dict[str, Any]: ``releases`` (entry counts) and ``boards`` (parts
        and presets with status, blockers, design and reference).
    """
    load()
    listed = presets(release=release)
    by_board: dict[str, list[Preset]] = {}
    for preset in listed:
        by_board.setdefault(preset.board.name, []).append(preset)
    out_boards = []
    for name, found in by_board.items():
        spec = _BOARDS[name]
        out_boards.append(
            {
                "name": spec.name,
                "title": spec.title,
                "aliases": list(spec.aliases),
                "family": family_of(spec),
                "hdl_project": spec.hdl_project,
                "converters": to_jsonable(spec.converters),
                "clock": to_jsonable(spec.clock),
                "plls": to_jsonable(spec.plls),
                "upstream": to_jsonable(spec.upstream),
                "notes": spec.notes,
                "presets": [
                    {
                        "name": preset.name,
                        "carrier": preset.carrier,
                        "variant": preset.variant,
                        "status": preset.status,
                        "provisional": preset.provisional,
                        "blockers": list(preset.blockers),
                        "kuiper": _kuiper_json(preset.entry),
                        "design": to_jsonable(preset.design),
                        "reference": to_jsonable(preset.reference),
                    }
                    for preset in found
                ],
            }
        )
    names = [release] if release else list(_ENTRIES)
    return {
        "releases": {name: {"entries": len(entries(name))} for name in names},
        "boards": out_boards,
    }


def _kuiper_json(entry: KuiperEntry | None) -> dict[str, str] | None:
    """Identity of a release entry as JSON-safe data.

    Args:
        entry: Release entry or ``None``.

    Returns:
        dict[str, str] | None: Release, architecture, names and boot
        directory.
    """
    if entry is None:
        return None
    return {
        "release": entry.release,
        "arch": entry.arch,
        "name": entry.kuiper_name,
        "carrier": entry.kuiper_carrier,
        "boot_dir": entry.boot_dir,
    }
