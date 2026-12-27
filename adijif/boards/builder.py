"""Turn a preset into a wired ``adijif.system``.

The builder goes through the public, validated interface of the models
only: converter properties, the FPGA pin setters keyed by converter object,
public clock chip and PLL attributes, and ``ClocksBundle.constrain`` with
``persistent=True``. A setting that has no public attribute is an error
here, not something to reach around.

Two pin levels:

``reference``
    the transceiver PLL, its dividers and the output clock of every link,
    the dividers of the on-chip PLL of a converter, the clock chip, PLL and
    FPGA attributes of the variant, and the asserted clock rates of the
    release reference are fixed.
``topology``
    the board is wired (parts, carrier, links, framing, rates, shared
    outputs, deviations) and the solver chooses the rest.

Nothing else differs between the two: a rule of a model that the board
does not follow is a :class:`adijif.boards.types.Deviation` of the design,
stated with its source, and applies at both levels.
"""

from __future__ import annotations

import contextlib
import dataclasses
import math
import warnings
from fractions import Fraction
from numbers import Real
from typing import Any, Iterator, Mapping

import numpy as np

from adijif.boards import roles
from adijif.boards.jesd_modes import JESD_KEYS, matching_modes, resolve_mode
from adijif.boards.reference import TOLERANCE_HZ, is_not_modelled, is_waived
from adijif.boards.types import (
    PINS,
    BoardContext,
    BoardNotBuildable,
    LinkSetup,
    Preset,
    Variant,
)
from adijif.fpgas.carriers import get_carrier
from adijif.registry import COMPONENT_REGISTRY

OVERRIDE_KEYS = (
    "vcxo",
    "<link>.sample_rate",
    "<link>.jesd",
    "<link>.datapath.<attr>",
    "<link>.xcvr_pll",
    "<link>.xcvr_pll_dividers",
    "<link>.out_clk",
    "clock.<attr>",
    "pll.<name>.<attr>",
    "fpga.<attr>",
)
"""The forms an override key can take."""


def _number(value: Any) -> Any:
    """Convert a value of the board data for the model.

    Board data is exact and frozen; the models take floats and lists.

    Args:
        value: Number, possibly a ``Fraction``, or a sequence of them.

    Returns:
        Any: An integer for a whole ``Fraction``, a float for any other
        ``Fraction``, a list for a tuple or list (items converted), the
        value itself otherwise.
    """
    if isinstance(value, Fraction):
        return int(value) if value.denominator == 1 else float(value)
    if isinstance(value, (tuple, list)):
        return [_number(item) for item in value]
    return value


SOLVERS = ("CPLEX",)
"""Solvers a board preset can be solved with."""

NOT_SETTINGS = ("model", "solver", "name", "config")
"""Public attributes of a model that hold its machinery, not a setting."""

PER_LINK = {
    "sys_clk_select": "xcvr_pll",
    "xcvr_pll_dividers": "xcvr_pll_dividers",
    "out_clk_select": "out_clk",
}
"""FPGA attributes that an override sets per link, with the key to use."""

NOT_DATAPATH = ("sample_clock", "jesd_class", *JESD_KEYS)
"""Attributes of a link that ``<link>.datapath.<attr>`` does not set."""


JESD_OPTIONAL = ("N", "CS", "HD")
"""JESD values a link can leave to the mode table with ``None``."""

SHOWN_CHOICES = 32
"""Longest list of choices that is written in a message."""


def _leaves(value: Any) -> Iterator[Any]:
    """Go through the values in nested lists and mappings.

    Args:
        value: Value, sequence or mapping.

    Yields:
        Any: Every value that is not a list, tuple or mapping.
    """
    if isinstance(value, Mapping):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def _is_flag(value: Any) -> bool:
    """Tell whether a value is a boolean.

    Args:
        value: Any value.

    Returns:
        bool: True for ``True``, ``False`` and the numpy booleans.
    """
    return isinstance(value, (bool, np.bool_))


def _is_number(value: Any) -> bool:
    """Tell whether a value is a number.

    Args:
        value: Any value.

    Returns:
        bool: True for a real number that is not a boolean.
    """
    return isinstance(value, Real) and not _is_flag(value)


def _is_text(value: Any) -> bool:
    """Tell whether a value is text.

    Args:
        value: Any value.

    Returns:
        bool: True for a string.
    """
    return isinstance(value, str)


def _check_kind(obj: Any, attr: str, value: Any, key: str) -> None:
    """Refuse a value of another kind than the attribute holds.

    The models do not check this. A switch takes any object, and text such
    as ``"False"`` or a list then counts as true.

    Args:
        obj: Object with the attribute.
        attr: Attribute name.
        value: New value.
        key: Name of the setting for the error message.

    Raises:
        ValueError: The attribute holds switches, numbers or text and the
            value is something else, or the value is a list and the
            attribute takes one value. An attribute that holds ``None`` or
            nothing is not checked here, nor one that takes a mapping and
            checks it by itself.
    """
    if attr in getattr(obj, "_mapping_settings", ()):
        return
    current = getattr(obj, attr)
    held = list(_leaves(current))
    is_list = isinstance(current, (list, tuple))
    given_list = isinstance(value, (list, tuple))
    if not held:
        return
    if all(_is_flag(item) for item in held):
        kind, wanted = _is_flag, "true or false"
        fits = given_list == is_list
        wanted = f"a list of {wanted}" if is_list else wanted
    elif all(_is_number(item) for item in held):
        kind, wanted = _is_number, "a number"
        # A setting with choices takes a list of them for the solver
        fits = not given_list or is_list or hasattr(obj, f"{attr}_available")
    elif all(_is_text(item) for item in held):
        kind, wanted, fits = _is_text, "text", True
    else:
        return
    if isinstance(value, Mapping) or not (
        fits and all(kind(item) for item in _leaves(value))
    ):
        raise ValueError(f"{key} takes {wanted}, not {value!r}")


def _assign(obj: Any, attr: str, value: Any, key: str) -> None:
    """Set an attribute and name the setting when the model refuses it.

    Args:
        obj: Object with the attribute.
        attr: Attribute name.
        value: New value.
        key: Name of the setting for the error message.

    Raises:
        ValueError: The model refuses the value.
    """
    try:
        setattr(obj, attr, value)
    except Exception as exc:
        choices = getattr(obj, f"{attr}_available", None)
        listed = ""
        if isinstance(choices, list) and 0 < len(choices) <= SHOWN_CHOICES:
            listed = f". Choices: {', '.join(str(item) for item in choices)}"
        raise ValueError(
            f"{key}={value!r} is refused by the model: {exc}{listed}"
        ) from exc


def _set(obj: Any, attr: str, value: Any, owner: str) -> None:
    """Set a public attribute that the object already has.

    Args:
        obj: Converter, clock, PLL or FPGA object.
        attr: Attribute name.
        value: New value.
        owner: The override key without the attribute (``"fpga"``,
            ``"rx.datapath"``), or the name of the object, for the error
            messages.

    Raises:
        ValueError: The attribute is private, the object does not have it,
            it is a method or part of the machinery of the model, or the
            value is of another kind or refused by the model.
    """
    key = f"{owner}.{attr}"
    if attr.startswith("_") or not hasattr(obj, attr):
        raise ValueError(
            f"{key}={value!r} cannot be applied:"
            f" {type(obj).__name__} has no public attribute {attr!r}"
        )
    if attr in NOT_SETTINGS:
        raise ValueError(
            f"{key}={value!r} cannot be applied: {attr!r} is not a setting"
        )
    if callable(getattr(obj, attr)):
        raise ValueError(
            f"{key}={value!r} cannot be applied: {attr!r} is a method, not"
            " a setting"
        )
    _check_kind(obj, attr, value, key)
    _assign(obj, attr, _number(value), key)


def _rate(key: str, value: Any) -> None:
    """Refuse an override value that is no rate.

    Args:
        key: Override key.
        value: Override value.

    Raises:
        ValueError: The value is not a number.
    """
    if not _is_number(value):
        raise ValueError(f"Override {key} takes a rate in hertz, not {value!r}")


def _finite(key: str, value: Any) -> None:
    """Refuse an override value that is or holds NaN or an infinity.

    Args:
        key: Override key.
        value: Override value.

    Raises:
        ValueError: A number is not finite.
    """
    for item in _leaves(value):
        # A whole number is finite, and may be too large for isfinite
        if isinstance(item, (float, np.floating)) and not math.isfinite(item):
            raise ValueError(f"Override {key}={value!r}: {item} is not finite")


def _check_jesd(key: str, values: Mapping[str, Any]) -> None:
    """Refuse JESD override values of the wrong kind.

    Args:
        key: Override key of the link.
        values: JESD values by name.

    Raises:
        ValueError: A parameter is not a number, or the JESD class is not
            text.
    """
    for name, value in values.items():
        if name == "jesd_class":
            if not _is_text(value):
                raise ValueError(
                    f"Override {key}.{name} takes text, not {value!r}"
                )
        elif value is None and name in JESD_OPTIONAL:
            continue
        elif not _is_number(value):
            raise ValueError(
                f"Override {key}.{name} takes a number, not {value!r}"
            )


@dataclasses.dataclass
class _Plan:
    """A design with the overrides folded in."""

    vcxo: Any
    links: list[LinkSetup]
    xcvr_pll: dict[str, str]
    dividers: dict[str, Mapping[str, int] | None]
    out_clk: dict[str, str]
    clock: dict[str, Any]
    plls: dict[str, dict[str, Any]]
    fpga: dict[str, Any]
    unset: dict[str, dict[str, Any]] = dataclasses.field(default_factory=dict)
    """JESD overrides, by link name, of values the design leaves to the
    mode table. Under ``pin="reference"`` each is compared with the value
    in effect once the link is configured."""


def _shown(value: Any) -> str:
    """Write a value for a message or the list of pins.

    Args:
        value: Value of the board data or of an override.

    Returns:
        str: A read-only mapping as a plain dict, any other value as it is.
    """
    return repr(dict(value) if isinstance(value, Mapping) else value)


def _contradicts(preset: Preset, key: str, value: Any, pinned: Any) -> None:
    """Refuse an override that changes a value ``pin="reference"`` fixes.

    Args:
        preset: The preset.
        key: Override key.
        value: Override value.
        pinned: Value the preset pins.

    Raises:
        ValueError: The values differ.
    """
    if _number(value) != _number(pinned):
        raise ValueError(
            f"Override {key}={_shown(value)} contradicts the pin"
            f" {key}={_shown(pinned)} of {preset.name} under"
            " pin='reference'. Build with pin='topology' to change it"
        )


def _link_override(
    preset: Preset,
    plan: _Plan,
    index: int,
    key: str,
    rest: str,
    value: Any,
    strict: bool,
) -> None:
    """Fold one ``<link>.`` override into the plan.

    Args:
        preset: The preset.
        plan: Plan to change.
        index: Index of the link in the plan.
        key: Whole override key.
        rest: Key without the link name.
        value: Override value.
        strict: True under ``pin="reference"``.

    Raises:
        ValueError: Unknown key, or a contradiction with a pin.
    """
    link = plan.links[index]
    if rest == "sample_rate":
        _rate(key, value)
        if strict:
            _contradicts(preset, key, value, link.sample_rate_hz)
        link = dataclasses.replace(link, sample_rate_hz=value)
    elif rest == "jesd":
        if not isinstance(value, Mapping):
            raise ValueError(f"Override {key} takes a dict of JESD values")
        allowed = (*JESD_KEYS, "jesd_class")
        unknown = [name for name in value if name not in allowed]
        if unknown:
            raise ValueError(
                f"Override {key} has unknown name {unknown[0]!r}."
                f" Choices: {', '.join(allowed)}"
            )
        _check_jesd(key, value)
        applied = dict(value)
        wiring = {item.key for item in preset.design.deviations}
        if strict:
            for name, item in value.items():
                pinned = getattr(link, name)
                if (
                    pinned is None
                    and item is None
                    and f"{key}.{name}" not in wiring
                ):
                    # It restates the design
                    del applied[name]
                elif pinned is None:
                    # The design leaves it to the mode table of the part:
                    # the pin is what the table gives, known once the
                    # link is configured
                    plan.unset.setdefault(link.name, {})[name] = item
                    del applied[name]
                else:
                    _contradicts(preset, f"{key}.{name}", item, pinned)
        link = dataclasses.replace(link, **applied)
    elif rest.startswith("datapath.") and rest != "datapath.":
        attr = rest[len("datapath.") :]
        if attr in NOT_DATAPATH:
            other = "sample_rate" if attr == "sample_clock" else "jesd"
            raise ValueError(
                f"Override {key}: {attr!r} is no datapath attribute."
                f" Use {link.name}.{other}"
            )
        datapath = dict(link.datapath)
        if strict:
            if attr not in datapath:
                raise ValueError(
                    f"Override {key}={value!r}: {attr!r} is not a setting of"
                    f" the design of {preset.name}, which pin='reference'"
                    " keeps at the default of the model. Build with"
                    " pin='topology' to change it"
                )
            _contradicts(preset, key, value, datapath[attr])
        datapath[attr] = value
        link = dataclasses.replace(link, datapath=datapath)
    elif rest in ("xcvr_pll", "out_clk"):
        if rest == "xcvr_pll":
            try:
                roles.normalize_xcvr_pll(value)
            except ValueError as exc:
                raise ValueError(f"Override {key}: {exc}") from exc
        pinned = getattr(link, rest)
        if strict and pinned is not None:
            if rest == "xcvr_pll":
                same = roles.normalize_xcvr_pll(value) == (
                    roles.normalize_xcvr_pll(pinned)
                )
                if not same:
                    _contradicts(preset, key, value, pinned)
            else:
                _contradicts(preset, key, value, pinned)
        (plan.xcvr_pll if rest == "xcvr_pll" else plan.out_clk)[link.name] = (
            value
        )
    elif rest == "xcvr_pll_dividers":
        if value is not None and not isinstance(value, Mapping):
            raise ValueError(
                f"Override {key} takes a dict of dividers by name, not"
                f" {value!r}"
            )
        pinned = dict(link.xcvr_pll_dividers or {})
        if strict and pinned:
            # A part of the set restates that part
            if value is None or not value.items() <= pinned.items():
                _contradicts(preset, key, value, pinned)
            value = pinned
        plan.dividers[link.name] = value
    else:
        raise ValueError(
            f"Unknown override key {key!r}. Forms: {', '.join(OVERRIDE_KEYS)}"
        )
    plan.links[index] = link


def _make_plan(
    preset: Preset, pin: str, overrides: Mapping[str, Any] | None
) -> _Plan:
    """Fold the overrides into the design of a preset.

    Args:
        preset: Preset with a design.
        pin: Pin level.
        overrides: Override values by key.

    Returns:
        _Plan: Effective links and attribute settings.

    Raises:
        TypeError: ``overrides`` is not a mapping.
        ValueError: Unknown key, a value of the wrong kind, or under
            ``pin="reference"`` a value that contradicts a pin.
    """
    if overrides is not None and not isinstance(overrides, Mapping):
        raise TypeError(
            "overrides takes a mapping of key to value, not"
            f" {type(overrides).__name__}. Forms: {', '.join(OVERRIDE_KEYS)}"
        )
    design = preset.design
    spec = preset.board
    strict = pin == "reference"
    wiring = {item.key: item.value for item in design.deviations}
    clock_vcxo = spec.clock.vcxo_hz if spec.clock else None
    vcxo = design.vcxo_hz if design.vcxo_hz is not None else clock_vcxo
    plan = _Plan(vcxo, list(design.links), {}, {}, {}, {}, {}, {})
    names = [link.name for link in plan.links]
    pll_names = [node.name for node in preset.plls]
    for key, value in (overrides or {}).items():
        _finite(key, value)
        head, _, rest = str(key).partition(".")
        if key == "vcxo":
            _rate(key, value)
            if strict:
                _contradicts(preset, key, value, vcxo)
            plan.vcxo = value
        elif head in names and rest:
            index = names.index(head)
            _link_override(preset, plan, index, key, rest, value, strict)
        elif head == "clock" and rest:
            # An attribute of the variant replaces that of the board
            wired = spec.clock.attrs if spec.clock else {}
            pinned = {**wired, **design.clock_attrs}
            if strict and rest in pinned:
                _contradicts(preset, key, value, pinned[rest])
            if strict and key in wiring:
                _contradicts(preset, key, value, wiring[key])
            plan.clock[rest] = value
        elif head == "fpga" and rest:
            if rest in PER_LINK:
                raise ValueError(
                    f"Override {key!r} would replace the choice of every"
                    f" link at once. Use <link>.{PER_LINK[rest]}, which is"
                    f" checked against the pin of the link."
                    f" Links: {', '.join(names)}"
                )
            if strict and rest in design.fpga_attrs:
                _contradicts(preset, key, value, design.fpga_attrs[rest])
            if strict and key in wiring:
                _contradicts(preset, key, value, wiring[key])
            plan.fpga[rest] = value
        elif head == "pll" and "." in rest:
            name, _, attr = rest.partition(".")
            if name not in pll_names:
                raise ValueError(
                    f"Override {key!r} names no PLL of {preset.name}."
                    f" Choices: {', '.join(pll_names) or 'none'}"
                )
            pinned = design.pll_attrs.get(name, {})
            if strict and attr in pinned:
                _contradicts(preset, key, value, pinned[attr])
            if strict and key in wiring:
                _contradicts(preset, key, value, wiring[key])
            plan.plls.setdefault(name, {})[attr] = value
        else:
            raise ValueError(
                f"Unknown override key {key!r} for {preset.name}."
                f" Forms: {', '.join(OVERRIDE_KEYS)}."
                f" Links: {', '.join(names)}"
            )
    return plan


def _is_jesd_key(key: str) -> bool:
    """Tell whether the key of a deviation is one of a JESD parameter.

    Args:
        key: Key of the deviation.

    Returns:
        bool: True for ``<link>.jesd.<name>``.
    """
    return key.partition(".")[2].startswith("jesd.")


def _is_limit_key(key: str) -> bool:
    """Tell whether the key of a deviation is that of a lowest lane rate.

    Args:
        key: Key of the deviation.

    Returns:
        bool: True for ``<link>.bit_clock_min``.
    """
    return key.partition(".")[2] == "bit_clock_min"


FRAMING = ("M", "L", "F", "S", "Np")
"""JESD parameters the high density bit of a mode follows from."""


def _hd_deviations(design: Variant) -> dict[str, Any]:
    """HD of the links whose release differs from the mode table.

    Args:
        design: The design.

    Returns:
        dict[str, Any]: HD by link name.

    Raises:
        ValueError: The deviation is not about HD, names no link, or the
            design states HD of the link as well.
    """
    links = {link.name: link for link in design.links}
    found = {}
    for item in design.deviations:
        if not _is_jesd_key(item.key):
            continue
        name, _, parameter = item.key.partition(".jesd.")
        if parameter != "HD" or name not in links:
            raise ValueError(
                f"Deviation {item.key!r} is not <link>.jesd.HD, the one JESD"
                " parameter that no rate follows from."
                f" Links: {', '.join(links)}"
            )
        if links[name].HD is not None:
            raise ValueError(
                f"Deviation {item.key!r}: leave HD out of the LinkSetup, or"
                " the mode is looked up with it"
            )
        found[name] = item.value
    return found


def _same_framing(obj: Any, link: LinkSetup, designed: LinkSetup) -> bool:
    """Whether a link has the framing the design gives it.

    Args:
        obj: Converter object of the link.
        link: Effective settings of the link.
        designed: Settings of the link in the design.

    Returns:
        bool: False when the class or a parameter of :data:`FRAMING` is
        another one. A parameter left to the mode table is not another one.
    """
    if link.jesd_class != designed.jesd_class:
        return False
    if link.jesd == designed.jesd:
        return True
    mode = resolve_mode(
        obj, designed.jesd_class, designed.jesd, designed.mode_hint
    )
    table = obj.quick_configuration_modes[designed.jesd_class]
    row = {str(key): value for key, value in table.items()}[mode]
    for name in FRAMING:
        value = getattr(link, name)
        in_design = row.get(name, getattr(designed, name))
        if None not in (value, in_design) and value != in_design:
            return False
    return True


def _settle_hd(
    link: LinkSetup,
    same_framing: bool,
    deviation: Any,
    stated: Mapping[str, Any],
) -> tuple[LinkSetup, Any]:
    """Settle where HD of a link comes from.

    HD of the design, and a deviation from the mode table, belong to the
    framing of the design. With another framing the mode table decides,
    unless an override states HD.

    Args:
        link: Effective settings of the link.
        same_framing: Whether the link has the framing of the design.
        deviation: HD the release sets other than the mode table, if any.
        stated: JESD values an override replaces.

    Returns:
        tuple[LinkSetup, Any]: The settings to look the mode up with, and
        the HD to set over the one of the mode, or ``None``.
    """
    if not same_framing:
        if "HD" not in stated:
            link = dataclasses.replace(link, HD=None)
        return link, None
    if deviation is not None and stated.get("HD", deviation) == deviation:
        return dataclasses.replace(link, HD=None), deviation
    return link, None


def _find_mode(obj: Any, link: LinkSetup, stated: Mapping[str, Any]) -> str:
    """Look up the mode of a link.

    Args:
        obj: Converter object of the link.
        link: Effective settings of the link.
        stated: JESD values an override replaces.

    Returns:
        str: Mode key.

    Raises:
        ValueError: No mode or several modes match. With an override the
            message says what it can do about it.
    """
    lookup = (obj, link.jesd_class, link.jesd, link.mode_hint)
    try:
        return resolve_mode(*lookup)
    except ValueError as exc:
        if not stated:
            raise
        key = f"Override {link.name}.jesd"
        found = matching_modes(*lookup)
        if found:
            raise ValueError(
                f"{key}: modes {', '.join(found)} of {obj.name} have this"
                " framing, and an override cannot choose between them"
            ) from exc
        kept = [
            f"{name}={getattr(link, name)}"
            for name in JESD_KEYS
            if name not in stated and getattr(link, name) is not None
        ]
        raise ValueError(
            f"{key}: {exc}. The override leaves {', '.join(kept)} as in the"
            " design. Another framing can need another value of these"
        ) from exc


def _configure_link(
    binding: roles.LinkBinding,
    link: LinkSetup,
    designed: LinkSetup,
    deviation: Any = None,
    stated: Mapping[str, Any] | None = None,
) -> bool:
    """Apply the datapath, rate and framing of a link to its object.

    Args:
        binding: Link bound to the system.
        link: Effective settings of the link.
        designed: Settings of the link in the design.
        deviation: HD the release sets other than the mode table, if any.
        stated: JESD values an override replaces.

    Returns:
        bool: Whether the link has the framing of the design.

    Raises:
        ValueError: ``deviation`` is what the mode table has, N and CS do
            not fit in Np, or an override leaves a value to the mode table
            that the table does not have.
    """
    obj = binding.link
    stated = stated or {}
    for attr, value in link.datapath.items():
        datapath = getattr(obj, "datapath", None)
        on_datapath = datapath is not None and hasattr(datapath, attr)
        target = datapath if on_datapath else obj
        _set(target, attr, value, f"{link.name}.datapath")
    obj.sample_clock = _number(link.sample_rate_hz)
    same_framing = _same_framing(obj, link, designed)
    link, hd = _settle_hd(link, same_framing, deviation, stated)
    mode = _find_mode(obj, link, stated)
    obj.set_quick_configuration_mode(mode, link.jesd_class)
    row = next(iter(obj.quick_configuration_modes[link.jesd_class].values()))
    for name, value in stated.items():
        if value is None and name not in row:
            raise ValueError(
                f"Override {link.name}.jesd.{name}=None leaves {name} to the"
                f" mode table, and that of {obj.name} has none. Give a number"
            )
    for name in ("K", "N", "CS", "HD"):
        value = getattr(link, name)
        if value is not None and getattr(obj, name) != value:
            _assign(obj, name, value, f"{link.name}.jesd.{name}")
    if None not in (obj.N, obj.CS, obj.Np) and obj.N + obj.CS > obj.Np:
        raise ValueError(
            f"{link.name}.jesd: N={obj.N} and CS={obj.CS} do not fit in"
            f" Np={obj.Np}. An override of Np has to state N as well"
        )
    if hd is not None:
        if obj.HD == hd:
            raise ValueError(
                f"Deviation {link.name}.jesd.HD = {hd!r} is what mode {mode}"
                " has. State HD in the LinkSetup and drop the deviation"
            )
        _assign(obj, "HD", hd, f"{link.name}.jesd.HD")
    if link.subclass == 0:
        obj.sysref_source = "none"
    elif link.sysref_period is not None:
        obj.sysref_source = "fabric"
    return same_framing


def _reference_value(value: Any, vcxo: Any, clock: Any) -> Any:
    """Resolve the reference of a PLL node.

    Args:
        value: Rate in hertz, ``"vcxo"`` or ``"clock"``.
        vcxo: Reference of the clock chip.
        clock: Clock chip object of the system.

    Returns:
        Any: Rate in hertz, or the clock chip object for ``"clock"``: the
        system then requests an output of the clock chip for the PLL.

    Raises:
        ValueError: Another name.
    """
    if value == "clock":
        return clock
    if value == "vcxo":
        return _number(vcxo)
    if isinstance(value, str):
        raise ValueError(
            f"Unknown PLL reference {value!r}. Give a rate, 'vcxo' or 'clock'"
        )
    return _number(value)


def _check_pll_nodes(preset: Preset, slots: Mapping[str, Any]) -> None:
    """Check the PLL nodes of a preset against what the system can wire.

    Args:
        preset: The preset.
        slots: Converter objects by slot name.

    Raises:
        ValueError: Two nodes share a name or a part, a node drives a slot
            the preset does not have, an inline node does not drive
            exactly one slot, or a SYSREF node drives nothing or several
            slots.
    """
    names: dict[str, str] = {}
    parts: dict[str, str] = {}
    for node in preset.plls:
        if node.name in names:
            raise ValueError(f"Two PLL nodes are named {node.name!r}")
        names[node.name] = node.part
        part = node.part.lower()
        if part in parts:
            raise ValueError(
                f"PLL nodes {parts[part]!r} and {node.name!r} both are the"
                f" part {part}. The model names the clocks of a PLL after"
                " its part, so a preset can hold one of each"
            )
        parts[part] = node.name
        unknown = [n for n in node.drives if n != "fpga" and n not in slots]
        if unknown:
            raise ValueError(
                f"PLL {node.name!r} drives unknown slot {unknown[0]!r}."
                f" Choices: {', '.join(slots)}, fpga"
            )
        targets = [name for name in node.drives if name != "fpga"]
        if node.kind == "inline" and (
            len(targets) != 1 or "fpga" in node.drives
        ):
            raise ValueError(
                f"PLL {node.name!r} is inline and drives exactly one slot,"
                f" not {list(node.drives)}. Choices: {', '.join(slots)}"
            )
        if node.kind == "sysref" and (len(targets) > 1 or not node.drives):
            raise ValueError(
                f"PLL {node.name!r} makes SYSREF and drives one slot,"
                f" 'fpga' or both, not {list(node.drives)}."
                f" Choices: {', '.join(slots)}, fpga"
            )


def _add_plls(system: Any, preset: Preset, vcxo: Any) -> dict[str, Any]:
    """Add the PLL nodes of a preset to a system.

    Args:
        system: System under construction.
        preset: The preset.
        vcxo: Reference of the clock chip.

    Returns:
        dict[str, Any]: PLL objects by node name.
    """
    slots = roles.slot_objects(system, preset)
    _check_pll_nodes(preset, slots)
    found = {}
    for node in preset.plls:
        targets = [slots[name] for name in node.drives if name != "fpga"]
        ref = _reference_value(node.ref, vcxo, system.clock)
        if node.kind == "inline":
            system.add_pll_inline(node.part, ref, targets[0])
            pll = system.plls[-1]
        else:
            bsync = node.bsync_ref
            if bsync is not None:
                bsync = _reference_value(bsync, vcxo, system.clock)
            system.add_pll_sysref(
                node.part,
                ref,
                targets[0] if targets else None,
                system.fpga if "fpga" in node.drives else None,
                bsync,
            )
            pll = system.plls_sysref[-1]
        for attr, value in node.attrs.items():
            _set(pll, attr, value, f"pll.{node.name}")
        found[node.name] = pll
    return found


def _select_per_link(
    system: Any,
    bindings: Mapping[str, roles.LinkBinding],
    attr: str,
    key: str,
    values: Mapping[str, Any],
) -> None:
    """Set a choice of the FPGA per link.

    Args:
        system: System under construction.
        bindings: Link bindings by link name.
        attr: Attribute of the FPGA.
        key: Name of the choice in the board data, without the link.
        values: Choice by link name.

    Raises:
        ValueError: The FPGA model refuses a choice.
    """
    choices = {bindings[name].link: value for name, value in values.items()}
    try:
        setattr(system.fpga, attr, choices)
    except Exception as exc:
        given = ", ".join(f"{n}.{key}={v!r}" for n, v in values.items())
        raise ValueError(f"{given} is refused by the model: {exc}") from exc


def _pin_transceivers(
    system: Any,
    bindings: Mapping[str, roles.LinkBinding],
    xcvr_pll: Mapping[str, str],
    dividers: Mapping[str, Mapping[str, int] | None],
    out_clk: Mapping[str, str],
) -> None:
    """Fix the transceiver PLL, its dividers and the output clock per link.

    Args:
        system: System under construction.
        bindings: Link bindings by link name.
        xcvr_pll: Transceiver PLL by link name.
        dividers: Dividers of that PLL by link name.
        out_clk: ``out_clk_select`` by link name.

    Raises:
        ValueError: ``out_clk`` is given for some links and not for all, or
            the FPGA model refuses a choice.
    """
    if xcvr_pll:
        plls = {
            name: roles.normalize_xcvr_pll(value)
            for name, value in xcvr_pll.items()
        }
        _select_per_link(system, bindings, "sys_clk_select", "xcvr_pll", plls)
    if dividers:
        _select_per_link(
            system,
            bindings,
            "xcvr_pll_dividers",
            "xcvr_pll_dividers",
            dividers,
        )
    if out_clk:
        missing = [name for name in bindings if name not in out_clk]
        if missing:
            raise ValueError(
                "out_clk has to be given for every link or for none."
                f" Missing: {', '.join(missing)}"
            )
        _select_per_link(system, bindings, "out_clk_select", "out_clk", out_clk)


def _initialize(
    system: Any, preset: Preset, overrides: Mapping[str, Any] | None
) -> Any:
    """Wire the model of a system.

    Args:
        system: Configured system.
        preset: The preset.
        overrides: Override values by key.

    Returns:
        ClocksBundle: The requested clocks.

    Raises:
        ValueError: The models refuse the settings together. They report
            that with a bare ``Exception`` or an assertion; an exception of
            another type is a failure and is passed on.
    """
    try:
        return system.initialize()
    except Exception as exc:
        if type(exc) is not Exception and not isinstance(exc, AssertionError):
            raise
        given = ", ".join(f"{k}={v!r}" for k, v in (overrides or {}).items())
        changed = f" with the overrides {given}" if given else ""
        raise ValueError(
            f"The models refuse {preset.name}{changed}: {exc}"
        ) from exc


def _apply_attr_key(
    system: Any, plls: Mapping[str, Any], key: str, value: Any
) -> None:
    """Apply a ``clock.``, ``pll.`` or ``fpga.`` setting by key.

    Args:
        system: System under construction.
        plls: PLL objects by node name.
        key: ``clock.<attr>``, ``pll.<name>.<attr>`` or ``fpga.<attr>``.
        value: Value to set.

    Raises:
        ValueError: The key has another form or names an unknown PLL.
    """
    head, _, rest = key.partition(".")
    if head == "clock" and rest:
        _set(system.clock, rest, value, "clock")
    elif head == "fpga" and rest:
        _set(system.fpga, rest, value, "fpga")
    elif head == "pll" and rest.partition(".")[0] in plls:
        name, _, attr = rest.partition(".")
        _set(plls[name], attr, value, f"pll.{name}")
    else:
        raise ValueError(
            f"Setting {key!r} is not clock.<attr>, pll.<name>.<attr>,"
            " fpga.<attr>, <link>.jesd.HD or <link>.bit_clock_min"
        )


def _limit_deviations(design: Variant) -> dict[str, Any]:
    """Lowest lane rate of the links that run below that of their part.

    Args:
        design: The design.

    Returns:
        dict[str, Any]: Lane rate in bits per second by link name.

    Raises:
        ValueError: The deviation names no link.
    """
    links = [link.name for link in design.links]
    found = {}
    for item in design.deviations:
        if not _is_limit_key(item.key):
            continue
        name = item.key.partition(".")[0]
        if name not in links:
            raise ValueError(
                f"Deviation {item.key!r} names no link."
                f" Links: {', '.join(links)}"
            )
        found[name] = item.value
    return found


def _lower_the_limit(obj: Any, designed: LinkSetup, value: Any) -> None:
    """Let a link run below the lowest lane rate of its part.

    The limit is that of the JESD class of the design. Another class, from
    an override, keeps its own.

    Args:
        obj: Converter object of the link.
        designed: Settings of the link in the design.
        value: Lane rate of the release in bits per second.

    Raises:
        ValueError: The part takes that rate as it is.
    """
    if obj.jesd_class != designed.jesd_class:
        return
    if obj.bit_clock_min <= value:
        raise ValueError(
            f"Deviation {designed.name}.bit_clock_min = {value!r} is no"
            f" deviation: {obj.name} takes {obj.bit_clock_min} bps and up"
        )
    obj.bit_clock_min = _number(value)


def _hertz(rate: Any) -> str:
    """Write a rate for a message.

    Args:
        rate: Rate in hertz.

    Returns:
        str: Whole hertz without a fraction, anything else as it is.
    """
    return str(int(rate)) if rate == int(rate) else str(float(rate))


def _constrain_clocks(system: Any, preset: Preset, pin: str) -> list[str]:
    """Add the shared-output and reference rate constraints.

    A rate of the reference is pinned within
    :data:`adijif.boards.reference.TOLERANCE_HZ`, the tolerance of the
    comparison: a rate that a device tree rounds to whole hertz then has a
    solution. A rate that is waived or ``not_modelled`` is one the model
    makes otherwise or not at all, and is not pinned.

    Args:
        system: System with ``system.board`` attached.
        preset: The preset.
        pin: Pin level.

    Returns:
        list[str]: One sentence per rate that was pinned.
    """
    clocks = system.board.clocks
    for group in preset.design.shared:
        keys = []
        for role in group:
            # The output can also serve a clock the model does not ask for
            with contextlib.suppress(roles.RoleNotModelled):
                keys.append(roles.clock_key(role, system))
        for other in keys[1:]:
            clocks.constrain(other, equal_to=keys[0], persistent=True)
    reference = preset.reference
    if pin != "reference" or reference is None:
        return []
    pinned = []
    for output in reference.outputs:
        # An output of a chip that is solved on its own has no role, and
        # neither has one that is switched off
        if not output.rate_hz.asserted or not output.enabled:
            continue
        base = f"outputs.{output.label}"
        for role in output.roles:
            paths = (f"{base}.{role}.rate_hz", f"{base}.rate_hz")
            if is_waived(reference, *paths) or is_not_modelled(
                reference, *paths
            ):
                continue
            try:
                key = roles.clock_key(role, system)
            except roles.RoleNotModelled:
                continue
            rate = Fraction(output.rate_hz.value)
            clocks.constrain(
                key,
                range=(
                    _number(rate - TOLERANCE_HZ),
                    _number(rate + TOLERANCE_HZ),
                ),
                persistent=True,
            )
            pinned.append(
                f"{base}: {role} at {_hertz(rate)} Hz"
                f" (clock {clocks.solution_name(key)})"
            )
    return pinned


def _check_preset(preset: Any) -> None:
    """Refuse anything that is not a preset.

    Args:
        preset: Argument of a function that takes a preset.

    Raises:
        TypeError: It is not a :class:`adijif.boards.types.Preset`.
    """
    if not isinstance(preset, Preset):
        raise TypeError(
            f"This function takes a Preset, not {type(preset).__name__}."
            " get_preset and from_kuiper return one for a board of the"
            " registry, and build and solve take the names"
        )


def _check_solver(solver: Any) -> None:
    """Refuse a solver the board presets cannot be solved with.

    Args:
        solver: Solver name.

    Raises:
        ValueError: The name is not in :data:`SOLVERS`.
    """
    if solver not in SOLVERS:
        raise ValueError(
            f"Board presets cannot be solved with solver={solver!r}: the"
            " FPGA transceiver models they use have no other form."
            f" Choices: {', '.join(SOLVERS)}"
        )


def build_preset(
    preset: Preset,
    *,
    pin: str = "reference",
    overrides: Mapping[str, Any] | None = None,
    solver: str = "CPLEX",
) -> Any:
    """Build the system of a preset.

    Args:
        preset: Preset to build.
        pin: ``"reference"`` or ``"topology"``.
        overrides: Values that replace settings of the design, by key. The
            forms are in :data:`OVERRIDE_KEYS`.
        solver: Solver name.

    Returns:
        adijif.system: Initialized system, with the preset and its link
        bindings attached as ``system.board``.

    Raises:
        BoardNotBuildable: The preset is blocked.
        TypeError: ``preset`` is not a preset, or ``overrides`` is not a
            mapping.
        ValueError: Unknown pin level, solver or override key, an override
            that contradicts a pin, or board data the models reject.
    """
    from adijif.system import system as system_class

    _check_preset(preset)
    if pin not in PINS:
        raise ValueError(f"Unknown pin {pin!r}. Choices: {', '.join(PINS)}")
    _check_solver(solver)
    if preset.blockers or preset.design is None:
        blockers = preset.blockers or ("no design is entered",)
        raise BoardNotBuildable(preset.name, blockers)
    design = preset.design
    spec = preset.board
    plan = _make_plan(preset, pin, overrides)
    fixed = roles.is_a_fixed_source(spec.clock)
    if plan.vcxo is None and not fixed:
        raise ValueError(f"{preset.name} states no VCXO rate")

    parts = [slot.part for slot in preset.converters]
    system = system_class(
        parts[0] if len(parts) == 1 else parts,
        spec.clock.part,
        get_carrier(preset.carrier).fpga_model,
        None if plan.vcxo is None else _number(plan.vcxo),
        solver=solver,
    )
    system.fpga.setup_by_dev_kit_name(preset.carrier)
    if preset.provisional:
        warnings.warn(
            f"{preset.name}: the limits of carrier {preset.carrier} are not"
            " confirmed, so the result is provisional",
            stacklevel=3,
        )

    pins = []
    slots = roles.slot_objects(system, preset)
    for slot in preset.converters:
        converter = slots[slot.slot]
        if slot.instances != 1:
            _set(converter, "instances", slot.instances, f"slot {slot.slot}")
        for attr, value in slot.attrs.items():
            # Another DAC rate can need other dividers
            if attr in getattr(converter, "_on_chip_pll_dividers", ()):
                if pin != "reference":
                    continue
                pins.append(f"converters.{slot.slot}.{attr} = {value!r}")
            _set(converter, attr, value, f"slot {slot.slot}")
    bindings = roles.bind_links(system, preset)
    deviating = _hd_deviations(design)
    lowest = _limit_deviations(design)
    reframed = []
    for link, designed in zip(plan.links, design.links, strict=True):
        unset = plan.unset.get(link.name, {})
        stated = (overrides or {}).get(f"{link.name}.jesd", {})
        same_framing = _configure_link(
            bindings[link.name],
            link,
            designed,
            deviating.get(link.name),
            {key: item for key, item in stated.items() if key not in unset},
        )
        if not same_framing:
            reframed.append(link.name)
        if link.name in lowest:
            obj = bindings[link.name].link
            _lower_the_limit(obj, designed, lowest[link.name])
        for name, value in unset.items():
            in_effect = getattr(bindings[link.name].link, name)
            _contradicts(preset, f"{link.name}.jesd.{name}", value, in_effect)
    plls = _add_plls(system, preset, plan.vcxo)
    for attr, value in spec.clock.attrs.items():
        _set(system.clock, attr, value, "clock")
    if fixed:
        system.clock.rates = {
            roles.output_name(role, system, preset, bindings, plls): _number(
                Fraction(rate)
            )
            for role, rate in spec.clock.outputs.items()
        }
    if design.configure is not None:
        design.configure(system, preset)
    for attr, key, default in (
        ("device_clock_source", "device_clock", "external"),
        ("link_clock_source", "link_clock", None),
    ):
        sources = {link.name: getattr(link, key) for link in design.links}
        if set(sources.values()) != {default}:
            _select_per_link(system, bindings, attr, key, sources)
    periods = {
        link.name: link.sysref_period
        for link in design.links
        if link.sysref_period is not None
    }
    if periods:
        _select_per_link(
            system, bindings, "sysref_period", "sysref_period", periods
        )
    if design.shared_quads:
        groups = [
            [bindings[name].link for name in group]
            for group in design.shared_quads
        ]
        _set(system.fpga, "shared_quads", groups, "fpga")
    for deviation in design.deviations:
        if _is_jesd_key(deviation.key) or _is_limit_key(deviation.key):
            continue
        _apply_attr_key(system, plls, deviation.key, deviation.value)

    xcvr_pll = dict(plan.xcvr_pll)
    dividers = dict(plan.dividers)
    out_clk = dict(plan.out_clk)
    if pin == "reference":
        for link in plan.links:
            if link.xcvr_pll is not None:
                xcvr_pll.setdefault(link.name, link.xcvr_pll)
                pins.append(f"{link.name}.xcvr_pll = {xcvr_pll[link.name]}")
            if link.xcvr_pll_dividers is not None:
                given = dict(link.xcvr_pll_dividers)
                dividers.setdefault(link.name, given)
                pins.append(f"{link.name}.xcvr_pll_dividers = {given}")
            if link.out_clk is not None:
                out_clk.setdefault(link.name, link.out_clk)
                pins.append(f"{link.name}.out_clk = {out_clk[link.name]}")
    _pin_transceivers(system, bindings, xcvr_pll, dividers, out_clk)
    if pin == "reference":
        for attr, value in design.fpga_attrs.items():
            _set(system.fpga, attr, value, "fpga")
            pins.append(f"fpga.{attr} = {plan.fpga.get(attr, value)!r}")
        for attr, value in design.clock_attrs.items():
            _set(system.clock, attr, value, "clock")
        for attr, value in {**spec.clock.attrs, **design.clock_attrs}.items():
            value = plan.clock.get(attr, value)
            pins.append(f"clock.{attr} = {_shown(value)}")
        for name, attrs in design.pll_attrs.items():
            for attr, value in attrs.items():
                _apply_attr_key(system, plls, f"pll.{name}.{attr}", value)
                value = plan.plls.get(name, {}).get(attr, value)
                pins.append(f"pll.{name}.{attr} = {value!r}")
    for attr, value in plan.fpga.items():
        _set(system.fpga, attr, value, "fpga")
    for attr, value in plan.clock.items():
        _set(system.clock, attr, value, "clock")
    for name, attrs in plan.plls.items():
        for attr, value in attrs.items():
            _set(plls[name], attr, value, f"pll.{name}")

    clocks = _initialize(system, preset, overrides)
    system.board = BoardContext(
        preset=preset,
        pin=pin,
        links=bindings,
        plls=plls,
        overrides=dict(overrides or {}),
        clocks=clocks,
        reframed=tuple(reframed),
    )
    pins += _constrain_clocks(system, preset, pin)
    system.board = dataclasses.replace(system.board, pins=tuple(pins))
    return system


def solve_upstream(preset: Preset, solver: str = "CPLEX") -> dict[str, Any]:
    """Solve the upstream clock chips of a board, each on its own.

    Only a chip that states output rates is solved. A chip that mirrors
    the clock chip, or that is only named, is skipped.

    Args:
        preset: The preset.
        solver: Solver name.

    Returns:
        dict[str, Any]: Configuration of each solved chip, by node name.

    Raises:
        TypeError: ``preset`` is not a preset.
        ValueError: A node states outputs and no reference rate, or the
            solver is unknown.
    """
    _check_preset(preset)
    _check_solver(solver)
    found = {}
    for node in preset.board.upstream:
        if not node.outputs:
            continue
        if node.vcxo_hz is None:
            raise ValueError(
                f"Upstream chip {node.name!r} states outputs and needs"
                " vcxo_hz to be solved for them"
            )
        part: Any = COMPONENT_REGISTRY["clock"][node.part.lower()]
        chip = part(solver=solver)
        for attr, value in node.attrs.items():
            _set(chip, attr, value, f"upstream chip {node.name}")
        names = list(node.outputs)
        rates = [_number(Fraction(node.outputs[name])) for name in names]
        chip.set_requested_clocks(_number(node.vcxo_hz), rates, names)
        chip.solve()
        found[node.name] = chip.get_config()
    return found
