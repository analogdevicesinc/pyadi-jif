"""Kuiper 2026_R1: ADRV9009, ADRV9008-1, ADRV9008-2, FMCOMMS8 and ADRV9009-ZU11EG.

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

Kuiper calls the Arria 10 SoC development kit ``socdk`` and the
ADRV2CRR-FMC carrier ``adrv9009zu11eg_adrv2crr``; adijif names them
``a10soc`` and ``adrv2crr_fmc``. Neither is in the carrier table yet.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {
    "conv-adrv9009-orx": ("ADRV9009 has no observation (ORX, framer B) link"),
    "fpga-link-clock-clkgen": (
        "FPGA model ties the transceiver ref clock to the link clock; "
        "Kuiper designs do not"
    ),
    "clk-ad9528-sysref-generator": (
        "AD9528 SYSREF is modelled as a channel divider, not the SYSREF "
        "generator"
    ),
    "bug-ad9528-sysref-k-keyerror": (
        "Setting ad9528.sysref inside a system raises KeyError 'k'"
    ),
    "bug-adrv9009-nested-config-empty": (
        "Combined ADRV9009 returns an empty converter config"
    ),
    "data-adrv9009-lane-rate-limits": (
        "ADRV9009 lane-rate minimums are tighter than the Talise API"
    ),
    "fpga-shared-qpll": ("No constraint that links in one quad share a QPLL"),
    "data-ad9528-channel-divider-range": (
        "AD9528 channel divider range allows 1..1023, the part has 1..256"
    ),
    "bug-adrv9009-single-link-var-collision": (
        "Two single-link ADRV9009 converters in one system collide on a "
        "solver variable"
    ),
    "sys-multichip-link-aggregation": (
        "FPGA links that aggregate several identical converters are not "
        "modelled"
    ),
    "sys-multi-clock-chip": (
        "Only one clock chip per system; ZU11EG boards have several"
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
        "adrv9009",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9009",
        "adrv9009",
        "default",
        "conv-adrv9009-orx",
        "fpga-link-clock-clkgen",
        "clk-ad9528-sysref-generator",
        "bug-ad9528-sysref-k-keyerror",
        "bug-adrv9009-nested-config-empty",
    ),
    _entry(
        "zynq",
        "adrv9009",
        "zc706",
        "zynq-zc706-adv7511-adrv9009",
        "adrv9009",
        "default",
        "conv-adrv9009-orx",
        "data-adrv9009-lane-rate-limits",
        "fpga-link-clock-clkgen",
        "fpga-shared-qpll",
        "data-ad9528-channel-divider-range",
        "clk-ad9528-sysref-generator",
        "bug-ad9528-sysref-k-keyerror",
        "bug-adrv9009-nested-config-empty",
    ),
    _entry(
        "zynqmp",
        "adrv9008-1",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9008-1-2/zynqmp-zcu102-rev10-adrv9008-1",
        "adrv9008_1",
        "default",
        "clk-ad9528-sysref-generator",
        "bug-ad9528-sysref-k-keyerror",
    ),
    _entry(
        "zynq",
        "adrv9008-1",
        "zc706",
        "zynq-zc706-adv7511-adrv9008-1-2/zynq-zc706-adv7511-adrv9008-1",
        "adrv9008_1",
        "default",
        "clk-ad9528-sysref-generator",
        "data-ad9528-channel-divider-range",
    ),
    _entry(
        "zynqmp",
        "adrv9008-2",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9008-1-2/zynqmp-zcu102-rev10-adrv9008-2",
        "adrv9008_2",
        "default",
        "conv-adrv9009-orx",
        "bug-adrv9009-single-link-var-collision",
        "fpga-link-clock-clkgen",
        "clk-ad9528-sysref-generator",
    ),
    _entry(
        "zynq",
        "adrv9008-2",
        "zc706",
        "zynq-zc706-adv7511-adrv9008-1-2/zynq-zc706-adv7511-adrv9008-2",
        "adrv9008_2",
        "default",
        "conv-adrv9009-orx",
        "data-adrv9009-lane-rate-limits",
        "bug-adrv9009-single-link-var-collision",
        "fpga-link-clock-clkgen",
        "clk-ad9528-sysref-generator",
        "data-ad9528-channel-divider-range",
    ),
    _entry(
        "zynqmp",
        "fmcomms8",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9009-fmcomms8",
        "fmcomms8",
        "default",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "fpga-link-clock-clkgen",
    ),
    _entry(
        "arria10",
        "fmcomms8",
        "a10soc",
        "socfpga_arria10_socdk_fmcomms8",
        "fmcomms8",
        "default",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        kuiper_carrier="socdk",
    ),
    _entry(
        "zynqmp",
        "adrv9009zu11eg_adrv2crr",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb",
        "adrv9009zu11eg",
        "default",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "fpga-link-clock-clkgen",
        "sys-multi-clock-chip",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
    _entry(
        "zynqmp",
        "multisom-primary",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb/zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-multisom-primary",
        "adrv9009zu11eg",
        "multisom_primary",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "fpga-link-clock-clkgen",
        "sys-multi-clock-chip",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
    _entry(
        "zynqmp",
        "multisom-secondary",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb/zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-multisom-secondary",
        "adrv9009zu11eg",
        "multisom_secondary",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "fpga-link-clock-clkgen",
        "sys-multi-clock-chip",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
    _entry(
        "zynqmp",
        "fmcomms8",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-fmcomms8",
        "adrv9009zu11eg_fmcomms8",
        "default",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "sys-multi-clock-chip",
        "fpga-link-clock-clkgen",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
    _entry(
        "zynqmp",
        "fmcomms8_multisom_primary",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-fmcomms8/zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-fmcomms8-multisom-primary",
        "adrv9009zu11eg_fmcomms8",
        "multisom_primary",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "sys-multi-clock-chip",
        "fpga-link-clock-clkgen",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
    _entry(
        "zynqmp",
        "fmcomms8_multisom_secondary",
        "adrv2crr_fmc",
        "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-fmcomms8/zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb-sync-fmcomms8-multisom-secondary",
        "adrv9009zu11eg_fmcomms8",
        "multisom_secondary",
        "sys-multichip-link-aggregation",
        "conv-adrv9009-orx",
        "sys-multi-clock-chip",
        "fpga-link-clock-clkgen",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
    ),
)
