"""Kuiper 2026_R1: the ADRV9025 evaluation board.

No reference is entered yet. Each entry states its identity (architecture,
Kuiper project and carrier name, boot directory) and the board, carrier and
variant it resolves to, and is ``blocked``.

``_GAPS`` holds what the review of the release against adijif found missing
for these entries, by the identifier the review gave each item. Not listed
here: a part or a carrier adijif does not have (the registry finds those by
itself), what the foundation work has fixed since, and what the review's
own check took off an entry.

The items were found before the foundation work and were not tested again
at this commit. When the family is entered, test each one and remove what
no longer holds. A reference goes in ``reference=``; see ``daq.py``.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {
    "data-adrv9025-profiles": (
        "The three ADRV9025 Kuiper profiles are not available to pyadi-jif"
    ),
    "clk-ad9528-sysref-kdiv": (
        "AD9528 in a system makes SYSREF with an output divider, not the "
        "SYSREF K divider, and allows channel dividers above 256"
    ),
    "fpga-gth-204c-2x-outclk": (
        "GTH transceivers in 64B66B need an out clock of twice the link "
        "clock; pyadi-jif assumes out clock = lane rate / 66"
    ),
}


def _entry(
    arch: str,
    name: str,
    carrier: str,
    boot_dir: str,
    board: str,
    variant: str = "default",
    *gaps: str,
    kuiper_carrier: str = "",
    reference: Reference | None = None,
) -> KuiperEntry:
    """Entry of this family.

    Args:
        arch: Kuiper architecture.
        name: Kuiper project name.
        carrier: adijif carrier name.
        boot_dir: Boot directory.
        board: Board name.
        variant: Variant name.
        gaps: Keys of ``_GAPS`` that block the entry.
        kuiper_carrier: Kuiper carrier name, when it differs.
        reference: Expected values, when entered.

    Returns:
        KuiperEntry: The entry.
    """
    return KuiperEntry(
        RELEASE,
        arch,
        name,
        kuiper_carrier or carrier,
        boot_dir,
        board,
        carrier,
        variant,
        reference,
        tuple(f"{_GAPS[gap]} [{gap}]" for gap in gaps),
    )


ENTRIES = (
    _entry(
        "zynqmp",
        "adrv9025",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025",
        "adrv9025",
        "default",
        "data-adrv9025-profiles",
        "clk-ad9528-sysref-kdiv",
    ),
    _entry(
        "zynqmp",
        "adrv9025_jesd204c",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025/jesd204c",
        "adrv9025",
        "jesd204c",
        "data-adrv9025-profiles",
        "clk-ad9528-sysref-kdiv",
        "fpga-gth-204c-2x-outclk",
    ),
    _entry(
        "zynqmp",
        "adrv9025_nls",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025/nls",
        "adrv9025",
        "nls",
        "data-adrv9025-profiles",
        "clk-ad9528-sysref-kdiv",
    ),
)
