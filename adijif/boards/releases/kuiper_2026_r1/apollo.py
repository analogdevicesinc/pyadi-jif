"""Kuiper 2026_R1: AD9084-FMCA-EBZ (Apollo).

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

The boot directories of this family are below ``versal_apollo``, which has
its own kernel image.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {
    "conv-ad9084-profile-v10": (
        "Apollo profile import rejects the Kuiper profiles (version 10.1.2, "
        "renamed clock key)"
    ),
    "bug-ad9084-jesd-k-n-hd": (
        "AD9084 mode table leaves K=4, N=12 and forces HD=1; the profile's "
        "HD=0 is rejected"
    ),
    "bug-versal-pll-frac-eq-1": (
        "Versal LCPLL solution uses N=32 plus a fractional part of exactly "
        "1.0 and reports it as n=33"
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
        "versal",
        "ad9084",
        "vck190",
        "versal_apollo/versal-vck190-reva-ad9084",
        "ad9084_ebz",
        "default",
        "conv-ad9084-profile-v10",
        "bug-ad9084-jesd-k-n-hd",
        "bug-versal-pll-frac-eq-1",
    ),
    _entry(
        "versal",
        "ad9084",
        "vpk180",
        "versal_apollo/versal-vpk180-reva-ad9084",
        "ad9084_ebz",
        "default",
        "conv-ad9084-profile-v10",
        "bug-ad9084-jesd-k-n-hd",
        "bug-versal-pll-frac-eq-1",
    ),
    _entry(
        "versal",
        "ad9084_m4_l1",
        "vpk180",
        "versal_apollo/versal-vpk180-reva-ad9084/m4_l1",
        "ad9084_ebz",
        "m4_l1",
        "conv-ad9084-profile-v10",
        "bug-ad9084-jesd-k-n-hd",
        "bug-versal-pll-frac-eq-1",
    ),
)
