"""Kuiper 2026_R1: ADRV9371 and ADRV9375.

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

The two products of a carrier share one BOOT.BIN; each has its own device
tree directory below it.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {
    "clk-ad9528-sysref-kdiv": (
        "AD9528 in a system makes SYSREF with an output divider, not the "
        "SYSREF K divider, and allows channel dividers above 256"
    ),
    "conv-ad9371-max-sysref": (
        "AD9371 model reports the 78125 Hz SYSREF ceiling but does not apply it"
    ),
    "conv-ad9375": ("AD9375 is not a selectable part"),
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
        "adrv9371",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv937x/zynqmp-zcu102-rev10-adrv9371",
        "adrv9371x",
        "adrv9371",
        "clk-ad9528-sysref-kdiv",
        "conv-ad9371-max-sysref",
    ),
    _entry(
        "zynqmp",
        "adrv9375",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv937x/zynqmp-zcu102-rev10-adrv9375",
        "adrv9371x",
        "adrv9375",
        "conv-ad9375",
        "clk-ad9528-sysref-kdiv",
        "conv-ad9371-max-sysref",
    ),
    _entry(
        "zynq",
        "adrv9371",
        "zc706",
        "zynq-zc706-adv7511-adrv937x/zynq-zc706-adv7511-adrv9371",
        "adrv9371x",
        "adrv9371",
        "clk-ad9528-sysref-kdiv",
        "conv-ad9371-max-sysref",
    ),
    _entry(
        "zynq",
        "adrv9375",
        "zc706",
        "zynq-zc706-adv7511-adrv937x/zynq-zc706-adv7511-adrv9375",
        "adrv9371x",
        "adrv9375",
        "conv-ad9375",
        "clk-ad9528-sysref-kdiv",
        "conv-ad9371-max-sysref",
    ),
)
