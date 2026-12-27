"""Tables, text and diagrams for the Board Presets page."""

import logging
import re
from collections import Counter
from fractions import Fraction
from typing import Any, Iterable, Mapping, Optional, Union

import pandas as pd

from adijif.boards.reference import gaps, is_not_modelled, iter_values

logger = logging.getLogger(__name__)

_MARKDOWN = re.compile(r"([\\`*_{}\[\]<>#$~|:])")


def escape_markdown(text: str) -> str:
    """Escape text of the board data so Streamlit shows it as it is.

    Args:
        text: Plain text, such as a blocker.

    Returns:
        str: Markdown that renders as ``text``.
    """
    return _MARKDOWN.sub(r"\\\1", text)


def path_reasons(items: Union[Mapping[str, str], Iterable[str]]) -> list[str]:
    """Write the declared gaps of a reference as sentences.

    Args:
        items: Paths, with the reason of each when it is a mapping.

    Returns:
        list[str]: ``"<path>: <reason>"``, or the path alone.
    """
    if isinstance(items, Mapping):
        return [f"{path}: {reason}" for path, reason in items.items()]
    return list(items)


def undeclared_gaps(preset: Any) -> dict[str, str]:
    """Find what the reference of a preset leaves uncompared without saying so.

    Args:
        preset: A preset with a reference.

    Returns:
        dict[str, str]: Reason by path. What the reference lists in
        ``not_modelled`` is left out.
    """
    return {
        path: reason
        for path, reason in gaps(preset).items()
        if not is_not_modelled(preset.reference, path)
    }


def _format(value: Any, rate: bool) -> str:
    """Write one value of a report for the table.

    Args:
        value: Expected or solved value.
        rate: Whether the value is a rate in hertz.

    Returns:
        str: Rates from 1 kHz up in megahertz to the hertz, anything else
        as it is.
    """
    if value is None:
        return "not reported"
    if isinstance(value, (list, tuple)):
        return ", ".join(_format(item, rate) for item in value) or "none"
    if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
        return str(value)
    if rate and abs(value) >= 1e3:
        megahertz = f"{float(value) / 1e6:.6f}".rstrip("0").rstrip(".")
        return f"{megahertz} MHz"
    return f"{float(value):g}" if rate else str(value)


def report_table(report: Any, reference: Any) -> pd.DataFrame:
    """Lay a reference report out as a table.

    Args:
        report: ``ReferenceReport`` of a solved preset.
        reference: ``Reference`` the report was made with.

    Returns:
        pd.DataFrame: One row per report row, all cells text. The last
        column is the file and line the expected value was read from.
    """
    cites = {path: value.cite for path, value in iter_values(reference)}
    rows = []
    for row in report.rows:
        # Rates are floats or fractions in the board data. The solver
        # returns some of them as integers.
        rate = row.value_path.endswith("_hz") or isinstance(
            row.expected, (float, Fraction)
        )
        rows.append(
            {
                "Value": row.path,
                "Reference": _format(row.expected, rate),
                "Solved": _format(row.actual, rate),
                "Verdict": row.verdict,
                "Source": row.source,
                "Read from": cites.get(row.value_path, ""),
            }
        )
    columns = ["Value", "Reference", "Solved", "Verdict", "Source", "Read from"]
    return pd.DataFrame(rows, columns=columns)


def verdict_summary(report: Any) -> str:
    """Count the verdicts of a report.

    Args:
        report: ``ReferenceReport`` of a solved preset.

    Returns:
        str: Ex: ``"59 values: 54 match, 5 reported"``.
    """
    counts = Counter(row.verdict for row in report.rows)
    listing = ", ".join(f"{n} {verdict}" for verdict, n in counts.items())
    return f"{len(report.rows)} values: {listing}"


def draw_solution(solution: Any, theme: str) -> Optional[str]:
    """Draw the system of a solved preset, when the drawing code can.

    ``system.draw`` does not cover every system a board can be: several
    converter parts, for one. A preset is worth showing without its
    diagram, so a failure here is logged and not raised.

    Args:
        solution: ``BoardSolution`` of the preset.
        theme: JIF palette, either ``"light"`` or ``"dark"``.

    Returns:
        Optional[str]: The SVG, ``None`` when the system cannot be drawn.
    """
    try:
        return solution.system.draw(solution.config, theme=theme)
    except Exception:  # noqa: BLE001 -- unsupported systems fail in many ways
        name = solution.system.board.preset.name
        logger.warning("No system diagram for %s", name, exc_info=True)
        return None
