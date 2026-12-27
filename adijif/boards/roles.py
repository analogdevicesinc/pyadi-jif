"""Map role ids of board data onto the clocks of a system.

Board data never uses the clock names of the model. It names a clock by the
part it serves, in the vocabulary of the ``adi.jif-dt`` contract:

==========================  ==========================================
role id                     clock
==========================  ==========================================
``<slot>.device-clock``     converter clock of a converter slot
``<link>.sysref``           SYSREF of a link (or of a slot with one link)
``<link>.fpga-ref``         transceiver reference clock of a link
``<link>.fpga-link``        device clock of a link, into or in the FPGA
``<link>.fpga-sysref``      SYSREF of a link into the FPGA
``<pll>.ref``               reference into a PLL
``<pll>.bsync``             BSYNC reference of a SYSREF PLL
==========================  ==========================================

This module is the only place that knows how those translate into
``ClocksBundle`` keys. The lookup is strict: a role that does not resolve
raises and lists what would.

The model asks for no SYSREF for the FPGA, for none for a link of subclass
0, and for no device clock and no SYSREF that is made in the FPGA. The board
can have all of them, so the roles are valid; :class:`RoleNotModelled` tells
them from a mistake.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from adijif.boards.types import ClockNode, Preset
from adijif.registry import COMPONENT_REGISTRY

ROLE_KINDS = (
    "device-clock",
    "sysref",
    "fpga-ref",
    "fpga-link",
    "fpga-sysref",
    "ref",
    "bsync",
)

NOT_MODELLED_KINDS = ("fpga-sysref",)
"""Kinds of :data:`ROLE_KINDS` the model requests no clock for, whatever
the design. See :func:`is_modelled` for those that depend on the design."""

XCVR_PLLS = {
    "cpll": "XCVR_CPLL",
    "qpll": "XCVR_QPLL0",
    "qpll0": "XCVR_QPLL0",
    "qpll1": "XCVR_QPLL1",
    "lcpll": "XCVR_LCPLL",
    "rpll": "XCVR_RPLL",
}
"""Transceiver PLL names of the Xilinx FPGA model, by their short form.

``XCVR_LCPLL`` and ``XCVR_RPLL`` are the two PLLs of a Versal transceiver.
An Intel transceiver has no such choice (the transmit side uses the ATX
PLL, the receive side the CDR), so an Intel link states no PLL here."""


class RoleNotModelled(ValueError):
    """The role is valid and the model has no clock for it."""


@dataclass(frozen=True)
class LinkBinding:
    """A link of a design bound to the objects of a system."""

    name: str
    """Link name of the design."""

    slot: str
    """Slot name of the converter."""

    converter: Any
    """Converter object of the slot."""

    link: Any
    """Object that carries the JESD settings of the link: the converter
    itself, or its ``adc`` / ``dac`` part."""

    prefix: str
    """Name the system uses for the link in clock and configuration keys."""

    __hash__ = None  # type: ignore[assignment]


def normalize_xcvr_pll(name: str) -> str:
    """Spell a transceiver PLL the way the FPGA model reports it.

    Args:
        name: ``XCVR_CPLL``, ``XCVR_QPLL`` (device tree spelling of QPLL0),
            ``XCVR_QPLL0``, ``XCVR_QPLL1``, ``XCVR_LCPLL``, ``XCVR_RPLL``,
            or the short forms (``cpll``, ``qpll``, ``qpll0``, ``qpll1``,
            ``lcpll``, ``rpll``), in any case.

    Returns:
        str: ``XCVR_CPLL``, ``XCVR_QPLL0``, ``XCVR_QPLL1``, ``XCVR_LCPLL``
        or ``XCVR_RPLL``.

    Raises:
        ValueError: Unknown name.
    """
    key = str(name).lower()
    if key.startswith("xcvr_"):
        key = key[len("xcvr_") :]
    if key not in XCVR_PLLS:
        choices = ["XCVR_QPLL", *dict.fromkeys(XCVR_PLLS.values())]
        raise ValueError(
            f"Unknown transceiver PLL {name!r}. Choices: {', '.join(choices)}"
        )
    return XCVR_PLLS[key]


def xcvr_pll_dividers(name: str | None) -> tuple[str, ...]:
    """Names of the dividers that set the VCO of a transceiver PLL.

    Args:
        name: Transceiver PLL as :func:`normalize_xcvr_pll` takes it, or
            None.

    Returns:
        tuple[str, ...]: Keys of ``LinkSetup.xcvr_pll_dividers``, empty
        without a PLL.
    """
    if name is None:
        return ()
    if normalize_xcvr_pll(name) == "XCVR_CPLL":
        return ("m", "n1", "n2")
    return ("m", "n")


def slot_objects(system: Any, preset: Preset) -> dict[str, Any]:
    """Converter object of every slot of a preset.

    Args:
        system: System built for the preset.
        preset: The preset.

    Returns:
        dict[str, Any]: Converter objects by slot name.
    """
    slots = preset.converters
    if isinstance(system.converter, list):
        objects = list(system.converter)
        return {slot.slot: objects[i] for i, slot in enumerate(slots)}
    return {slots[0].slot: system.converter}


def link_object(converter: Any, path: str, link: str = "") -> Any:
    """Object of a converter that carries the JESD settings of a link.

    Args:
        converter: Converter object of a slot.
        path: ``LinkSetup.path``: the name of the part of the converter
            that holds the link, or ``""`` when the converter is the link.
        link: Link name, for the error message.

    Returns:
        Any: ``converter`` itself, or its part named ``path``.

    Raises:
        ValueError: The converter has no such part, or it holds its links
            in parts and ``path`` names none.
    """
    nested = list(converter.nested_links)
    who = f"Link {link!r}: " if link else ""
    if path:
        if path not in nested:
            raise ValueError(
                f"{who}{converter.name} has no part {path!r}."
                f" Choices: {', '.join(nested) or 'none'}"
            )
        return getattr(converter, path)
    if nested:
        raise ValueError(
            f"{who}{converter.name} holds its links in parts."
            f" Set path to one of: {', '.join(nested)}"
        )
    return converter


def bind_links(system: Any, preset: Preset) -> dict[str, LinkBinding]:
    """Bind every link of a preset's design to its objects in a system.

    Args:
        system: System built for the preset.
        preset: Preset with a design.

    Returns:
        dict[str, LinkBinding]: Bindings by link name.

    Raises:
        ValueError: A link names a slot the board does not have, or a path
            the converter does not have.
    """
    slots = slot_objects(system, preset)
    found = {}
    links = preset.design.links if preset.design else ()
    for link in links:
        if link.slot not in slots:
            raise ValueError(
                f"Link {link.name!r} names slot {link.slot!r}."
                f" Choices: {', '.join(slots)}"
            )
        converter = slots[link.slot]
        obj = link_object(converter, link.path, link.name)
        prefix = link.path or converter.name
        found[link.name] = LinkBinding(
            link.name, link.slot, converter, obj, prefix
        )
    return found


def _split(role: str) -> tuple[str, str]:
    """Split a role id into the name and the kind.

    Args:
        role: Role id. Ex: ``"adc.device-clock"``.

    Returns:
        tuple[str, str]: Name and kind.

    Raises:
        ValueError: The id has no known kind.
    """
    name, _, kind = role.rpartition(".")
    if not name or kind not in ROLE_KINDS:
        raise ValueError(
            f"Unknown role {role!r}. A role is '<name>.<kind>' with kind"
            f" one of: {', '.join(ROLE_KINDS)}"
        )
    return name, kind


def device_clocks_in_the_fpga(preset: Preset) -> dict[str, str]:
    """Device clocks that are made in the FPGA.

    The model asks the clock chip for none of them. The solution has their
    rate in the FPGA configuration of the link.

    Args:
        preset: The preset.

    Returns:
        dict[str, str]: Name of the link by role id ``<link>.fpga-link``.
    """
    return {
        f"{link.name}.fpga-link": link.name
        for link in (preset.design.links if preset.design else ())
        if link.device_clock != "external"
    }


def sysrefs_in_the_fpga(preset: Preset) -> dict[str, str]:
    """SYSREFs that a counter in the FPGA makes.

    The model asks the clock chip for none of them. The solution has their
    rate and period in the FPGA configuration of the link. One signal runs
    to both ends of the link.

    Args:
        preset: The preset.

    Returns:
        dict[str, str]: Name of the link by role id: ``<link>.sysref``,
        ``<link>.fpga-sysref``, and ``<slot>.sysref`` of a slot with one
        link.
    """
    found = {}
    links = preset.design.links if preset.design else ()
    slots = [link.slot for link in links]
    for link in links:
        if link.sysref_period is None:
            continue
        for name in (link.name, link.slot):
            if name == link.name or slots.count(name) == 1:
                found[f"{name}.sysref"] = link.name
        found[f"{link.name}.fpga-sysref"] = link.name
    return found


def is_modelled(role: str, preset: Preset) -> bool:
    """Whether the model of a preset requests a clock for a role.

    Args:
        role: Role id.
        preset: The preset.

    Returns:
        bool: False for the kinds in :data:`NOT_MODELLED_KINDS`, and for
        the SYSREF of a link the design states as subclass 0 or with a
        SYSREF of the FPGA, or of a slot with such links only, and the
        device clock of a link that does not take it from the clock chip.
    """
    name, _, kind = role.rpartition(".")
    if kind in NOT_MODELLED_KINDS:
        return False
    if kind == "fpga-link":
        return role not in device_clocks_in_the_fpga(preset)
    if kind != "sysref" or preset.design is None:
        return True
    asked = [
        link.subclass and link.sysref_period is None
        for link in preset.design.links
        if name in (link.name, link.slot)
    ]
    return not asked or any(asked)


def is_a_fixed_source(node: ClockNode | None) -> bool:
    """Whether a clock node has rates that are given and none to solve.

    Args:
        node: Clock node of a board, or None.

    Returns:
        bool: True for a node whose model is no part, a ``fixed_clock``.
    """
    model = COMPONENT_REGISTRY["clock"].get(node.part.lower()) if node else None
    return model is not None and not model.is_a_part


def clocks_asked(preset: Preset) -> list[str]:
    """Clocks the model of a preset asks the clock of the board for.

    Args:
        preset: The preset.

    Returns:
        list[str]: Role ids. The converter clock of a slot no inline PLL
        clocks, the clocks of each link that no SYSREF PLL and nothing in
        the FPGA makes, and the references of the PLLs that take them from
        the clock chip.
    """
    clocked = {"inline": set(), "sysref": set()}
    for node in preset.plls:
        clocked[node.kind].update(node.drives)
    found = [
        f"{slot.slot}.device-clock"
        for slot in preset.converters
        if slot.slot not in clocked["inline"]
    ]
    for link in preset.design.links if preset.design else ():
        kinds = ["fpga-ref", "fpga-link"]
        if link.slot not in clocked["sysref"]:
            kinds.insert(0, "sysref")
        found += [
            f"{link.name}.{kind}"
            for kind in kinds
            if is_modelled(f"{link.name}.{kind}", preset)
        ]
    for node in preset.plls:
        for kind, source in (("ref", node.ref), ("bsync", node.bsync_ref)):
            if source == "clock":
                found.append(f"{node.name}.{kind}")
    return found


def output_name(
    role: str,
    system: Any,
    preset: Preset,
    links: Mapping[str, LinkBinding],
    plls: Mapping[str, Any],
) -> str:
    """Name a clock has in a solution, before the model is built.

    Args:
        role: Role id of :func:`clocks_asked`.
        system: System under construction, with the carrier set up.
        preset: The preset.
        links: Link bindings by link name.
        plls: PLL objects by the name the board gives them.

    Returns:
        str: Name of the output. Ex: ``"zcu102_AD9680_ref_clk"``.
    """
    key = _candidates(role, slot_objects(system, preset), links, plls)[-1]
    name, kind = _split(role)
    suffix = {"fpga-ref": "ref_clk", "fpga-link": "device_clk"}.get(kind)
    if suffix is None:
        return key
    return f"{system.fpga.name}_{links[name].prefix}_{suffix}"


def _candidates(
    role: str,
    slots: Mapping[str, Any],
    links: Mapping[str, LinkBinding],
    plls: Mapping[str, Any],
) -> list[str]:
    """Bundle keys a role can have, most specific first.

    Args:
        role: Role id.
        slots: Converter objects by slot name.
        links: Link bindings by link name.
        plls: PLL objects by the name the board gives them.

    Returns:
        list[str]: Candidate keys.

    Raises:
        RoleNotModelled: The model has no clock of that kind, or none
            for a link of subclass 0 or with a SYSREF of the FPGA.
        ValueError: The role names no slot, link or PLL of the preset.
    """
    name, kind = _split(role)
    if kind in NOT_MODELLED_KINDS:
        if name not in links:
            raise ValueError(
                f"Role {role!r} names no link. Choices: {', '.join(links)}"
            )
        raise RoleNotModelled(
            f"Role {role!r}: a preset requests no SYSREF for the FPGA, it"
            " leaves fpga.request_sysref off"
        )
    if kind == "device-clock":
        if name not in slots:
            raise ValueError(
                f"Role {role!r} names no slot. Choices: {', '.join(slots)}"
            )
        part = slots[name].name
        return [f"{part}_ref_clk_from_ext_pll", f"{part}_ref_clk"]
    if kind in ("ref", "bsync"):
        if name not in plls:
            raise ValueError(
                f"Role {role!r} names no PLL."
                f" Choices: {', '.join(plls) or 'none'}"
            )
        suffix = "_ref_clk" if kind == "ref" else "_bsync_reference"
        return [plls[name].name + suffix]
    if kind == "sysref":
        asked = [
            binding.link.sysref_source
            for binding in links.values()
            if name in (binding.name, binding.slot)
        ]
        if asked and set(asked) == {"fabric"}:
            raise RoleNotModelled(
                f"Role {role!r}: the FPGA makes the SYSREF of the link and"
                " the model requests none from the clock chip"
            )
        if asked and "clock" not in asked:
            raise RoleNotModelled(
                f"Role {role!r}: the link is subclass 0 and the model requests"
                " no SYSREF for it"
            )
    if name in links:
        prefix = links[name].prefix
    elif kind == "sysref" and name in slots:
        prefix = slots[name].name
    else:
        raise ValueError(
            f"Role {role!r} names no link. Choices: {', '.join(links)}"
        )
    suffix = {
        "sysref": "_sysref",
        "fpga-ref": "_fpga_ref_clk",
        "fpga-link": "_fpga_device_clk",
    }[kind]
    return [prefix + suffix]


def clock_key(role: str, system: Any) -> str:
    """Key of a role's clock in the ``ClocksBundle`` of a built preset.

    Args:
        role: Role id.
        system: System returned by ``adijif.boards.build``.

    Returns:
        str: Key for ``clocks.constrain`` and ``clocks.solution_name``.

    Raises:
        ValueError: The role does not resolve. ``RoleNotModelled`` when the
            role is valid and the model has no such clock.
    """
    board = system.board
    slots = slot_objects(system, board.preset)
    for key in _candidates(role, slots, board.links, board.plls):
        if key in board.clocks:
            return key
    name, kind = _split(role)
    if kind == "fpga-link" and not system.fpga._takes_device_clock(
        board.links[name].link
    ):
        raise RoleNotModelled(
            f"Role {role!r}: the device clock of the link is made in the FPGA"
            " and the model requests none from the clock chip"
        )
    raise ValueError(
        f"Role {role!r} has no clock in this system."
        f" Clocks: {', '.join(sorted(board.clocks.keys()))}"
    )


def model_roles(system: Any) -> dict[str, str]:
    """Every role the model has a clock for, with its bundle key.

    Args:
        system: System returned by ``adijif.boards.build``.

    Returns:
        dict[str, str]: Bundle key by role id.
    """
    board = system.board
    roles = [f"{slot.slot}.device-clock" for slot in board.preset.converters]
    for link in board.links:
        roles += [f"{link}.sysref", f"{link}.fpga-ref", f"{link}.fpga-link"]
    for pll in board.plls:
        roles += [f"{pll}.ref", f"{pll}.bsync"]
    found = {}
    for role in roles:
        try:
            found[role] = clock_key(role, system)
        except ValueError:
            continue
    return found
