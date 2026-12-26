"""Find the quick configuration mode of a converter from JESD parameters.

Board data states the JESD parameters of a link (M, L, F, ...) and never the
mode key of a part's table, because the keys differ from part to part and
are not what a device tree or a profile states. This resolver turns the
parameters into the one mode key the model needs.

It differs from ``adijif.utils.get_jesd_mode_from_params`` in three ways:
it looks only in the table of the requested JESD class, it compares only
the parameters the table of the part has a column for (the AD9680 table has
no K, N or CS), and it takes an explicit tie-break for parts that list one
framing twice (the AD9144 single-link and dual-link modes). Rows that are
equal in every column are one mode.
"""

from __future__ import annotations

from typing import Any, Mapping

JESD_KEYS = ("M", "L", "F", "S", "Np", "K", "N", "CS", "HD")
"""Parameters that are compared when the table has a column for them."""


def _same(a: Any, b: Any) -> bool:
    """Compare two table values, so that 2 and 2.0 are the same.

    Args:
        a: Value from the table.
        b: Value from the board data.

    Returns:
        bool: True when they are equal.
    """
    try:
        return float(a) == float(b)
    except (TypeError, ValueError):
        return a == b


def matching_modes(
    converter: Any,
    jesd_class: str,
    params: Mapping[str, Any],
    hint: Mapping[str, Any] | None = None,
) -> list[str]:
    """List the modes of a converter that have the given JESD parameters.

    Args:
        converter: Converter object or class. Ex: ``adijif.ad9680``.
        jesd_class: ``"jesd204b"`` or ``"jesd204c"``.
        params: JESD parameters by name. Names outside :data:`JESD_KEYS`,
            ``None`` values and names the table has no column for are not
            compared.
        hint: Further columns that must match. Ex: ``{"DualLink": False}``.

    Returns:
        list[str]: Mode keys, in table order.

    Raises:
        ValueError: The part has no table for the JESD class, or the hint
            names a column the table does not have.
    """
    tables = converter.quick_configuration_modes
    name = getattr(converter, "name", getattr(converter, "__name__", "part"))
    if jesd_class not in tables:
        raise ValueError(
            f"{name} has no {jesd_class} modes. Choices: {', '.join(tables)}"
        )
    hint = dict(hint or {})
    found = []
    for mode, row in tables[jesd_class].items():
        unknown = [key for key in hint if key not in row]
        if unknown:
            raise ValueError(
                f"{name} modes have no column {unknown[0]!r}."
                f" Choices: {', '.join(row)}"
            )
        wanted = {
            key: params[key]
            for key in JESD_KEYS
            if params.get(key) is not None and key in row
        }
        wanted.update(hint)
        if all(_same(row[key], value) for key, value in wanted.items()):
            found.append(str(mode))
    return found


def resolve_mode(
    converter: Any,
    jesd_class: str,
    params: Mapping[str, Any],
    hint: Mapping[str, Any] | None = None,
) -> str:
    """Return the one mode of a converter with the given JESD parameters.

    Args:
        converter: Converter object or class.
        jesd_class: ``"jesd204b"`` or ``"jesd204c"``.
        params: JESD parameters by name.
        hint: Further columns that must match, to break a tie.

    Returns:
        str: Mode key for ``set_quick_configuration_mode``. When the table
        lists one row under several keys (rows equal in every column, as
        modes 10 and 16 of the AD9371 observation receiver), the first of
        them: they set the same values and no hint could tell them apart.

    Raises:
        ValueError: No mode matches, or modes that differ in a column do.
    """
    name = getattr(converter, "name", getattr(converter, "__name__", "part"))
    modes = matching_modes(converter, jesd_class, params, hint)
    shown = {k: v for k, v in params.items() if v is not None}
    if not modes:
        raise ValueError(f"{name} has no {jesd_class} mode with {shown}")
    table = converter.quick_configuration_modes[jesd_class]
    rows = {str(mode): row for mode, row in table.items()}
    distinct: list[str] = []
    for mode in modes:
        if not any(rows[mode] == rows[other] for other in distinct):
            distinct.append(mode)
    if len(distinct) > 1:
        raise ValueError(
            f"{name} has {len(distinct)} {jesd_class} modes with {shown}:"
            f" {', '.join(distinct)}. Add a mode_hint that picks one"
        )
    return distinct[0]
