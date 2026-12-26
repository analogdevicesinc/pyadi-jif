"""Kuiper 2026_R1: AD9083, AD9695, AD6676 and AD-FMCOMMS11-EBZ.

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
    "clk-ad9528-system-sysref-kdiv": (
        "AD9528 in system mode cannot produce SYSREF from its K-divider "
        "generator"
    ),
    "bug-jesd204b-12g5-ceiling": (
        "JESD204B lane-rate ceiling of 12.5 Gbps is hard-coded and ignores "
        "the part's own limit"
    ),
    "bug-ad9680-sysref-square-divisor": (
        "AD9680-style SYSREF is restricted to LMFC/n^2 (n = 1..10); LMFC/8 "
        "is unreachable"
    ),
    "sys-no-sysref-subclass0": (
        "System always demands a clock-chip SYSREF per converter; no "
        "subclass-0 or FPGA-generated SYSREF"
    ),
    "pll-adf4355": ("No ADF4355-2 model (FMCOMMS11 sample-clock PLL)"),
    "sys-fmcomms11-clock-tree": (
        "System cannot assemble the FMCOMMS11 clock tree (PLL as root, "
        "shared by two converters, FPGA reference from the ADC's DIVCLK)"
    ),
    "fpga-outclk-pma": (
        "Xilinx model lacks XCVR_OUTCLK_PMA / XCVR_OUTCLK_PCS as link-clock "
        "sources"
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
        "ad9083",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9083-fmc-ebz",
        "ad9083_evb",
        "default",
        "clk-ad9528-system-sysref-kdiv",
    ),
    _entry(
        "zynqmp",
        "ad9695",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9695",
        "ad9695_fmc",
        "default",
        "bug-jesd204b-12g5-ceiling",
        "bug-ad9680-sysref-square-divisor",
    ),
    _entry(
        "zynq",
        "ad6676evb",
        "zc706",
        "zynq-zc706-adv7511-ad6676-fmc",
        "ad6676evb",
        "default",
        "sys-no-sysref-subclass0",
    ),
    _entry(
        "zynq",
        "fmcomms11",
        "zc706",
        "zynq-zc706-adv7511-fmcomms11",
        "fmcomms11",
        "default",
        "pll-adf4355",
        "sys-fmcomms11-clock-tree",
        "sys-no-sysref-subclass0",
        "fpga-outclk-pma",
    ),
)
