"""Kuiper 2026_R1: AD9144, AD9154 and AD9172 on FMC-EBZ.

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

No entry of this family has an item of its own: each lacks a part
(AD9516-1, AD9154 or AD9172), which the registry reports by itself.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {}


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
        "ad9144",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9144-fmc-ebz",
        "ad9144_fmc_ebz",
    ),
    _entry(
        "zynqmp",
        "ad9154",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9154-fmc-ebz",
        "ad9154_fmc_ebz",
    ),
    _entry(
        "zynqmp",
        "ad9172_mode4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4",
        "ad9172_fmc_ebz",
        "mode4",
    ),
    _entry(
        "zynq",
        "ad9172_fmc",
        "zc706",
        "zynq-zc706-adv7511-ad9172-fmc-ebz",
        "ad9172_fmc_ebz",
    ),
)
