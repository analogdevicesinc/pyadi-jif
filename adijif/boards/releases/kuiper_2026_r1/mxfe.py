"""Kuiper 2026_R1: AD9081, AD9082 and AD9209 on FMCA-EBZ, and Stingray.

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

The five ``m8_l4`` trees on zcu102 share one BOOT.BIN; the first of them is
the default variant of that carrier.
"""

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import KuiperEntry, Reference

_GAPS: dict[str, str] = {
    "conv-ad9081-204c-min-lane": (
        "AD9081 JESD204C minimum lane rate 6 Gbps rejects the shipped "
        "5.98125 Gbps RX link"
    ),
    "fpga-versal-pll-controls": (
        "No public way to force LCPLL or integer-N on Versal"
    ),
    "bug-versal-lcpll-frac-one": (
        "Versal LCPLL solution reported with fractional part equal to 1.0"
    ),
    "data-vck190-txmode22-refclk": (
        "vck190 txmode22_rxmode23: DT GT reference 360 MHz versus "
        "make_parameters REF_CLK_RATE 180 MHz"
    ),
    "conv-ad9082-limits": (
        "ad9082_rx keeps the AD9081 sample-rate limit (4 GSPS) and AD9081 "
        "clock names"
    ),
    "sys-external-direct-clock": (
        "No fixed / external clock source for a directly clocked converter"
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
        "ad9081_m8_l4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4",
        "ad9081_fmca_ebz",
        "m8_l4",
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_vcxo122p88",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_vcxo122p88",
        "ad9081_fmca_ebz",
        "m8_l4_vcxo122p88",
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_tdd",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_tdd",
        "ad9081_fmca_ebz",
        "m8_l4_tdd",
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_qpllrx",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_qpllrx",
        "ad9081_fmca_ebz",
        "m8_l4_qpllrx",
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_overlay",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_overlay",
        "ad9081_fmca_ebz",
        "m8_l4_overlay",
    ),
    _entry(
        "zynqmp",
        "ad9081_m4_l8",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m4_l8",
        "ad9081_fmca_ebz",
        "m4_l8",
    ),
    _entry(
        "zynqmp",
        "ad9081_204b_txmode9_rxmode4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4",
        "ad9081_fmca_ebz",
        "204b_txmode9_rxmode4",
    ),
    _entry(
        "zynqmp",
        "ad9081_204c_txmode0_rxmode1",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1",
        "ad9081_fmca_ebz",
        "204c_txmode0_rxmode1",
        "conv-ad9081-204c-min-lane",
    ),
    _entry(
        "zynq",
        "ad9081",
        "zc706",
        "zynq-zc706-adv7511-ad9081",
        "ad9081_fmca_ebz",
    ),
    _entry(
        "zynq",
        "ad9081_np12",
        "zc706",
        "zynq-zc706-adv7511-ad9081/np12",
        "ad9081_fmca_ebz",
        "np12",
    ),
    _entry(
        "versal",
        "ad9081",
        "vck190",
        "versal-vck190-reva-ad9081",
        "ad9081_fmca_ebz",
        "default",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "versal",
        "ad9081_204c_txmode22_rxmode23",
        "vck190",
        "versal-vck190-reva-ad9081-204c-txmode22-rxmode23",
        "ad9081_fmca_ebz",
        "204c_txmode22_rxmode23",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
        "data-vck190-txmode22-refclk",
    ),
    _entry(
        "versal",
        "ad9081_204c_txmode23_rxmode25",
        "vck190",
        "versal-vck190-reva-ad9081-204c-txmode23-rxmode25",
        "ad9081_fmca_ebz",
        "204c_txmode23_rxmode25",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "versal",
        "ad9081",
        "vpk180",
        "versal-vpk180-reva-ad9081",
        "ad9081_fmca_ebz",
        "default",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "zynqmp",
        "ad9082_m4_l8",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9082-m4-l8",
        "ad9082_fmca_ebz",
        "m4_l8",
    ),
    _entry(
        "zynq",
        "ad9082",
        "zc706",
        "zynq-zc706-adv7511-ad9082",
        "ad9082_fmca_ebz",
    ),
    _entry(
        "versal",
        "ad9082",
        "vck190",
        "versal-vck190-reva-ad9082",
        "ad9082_fmca_ebz",
        "default",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "versal",
        "ad9082_204c_txmode22_rxmode23",
        "vck190",
        "versal-vck190-reva-ad9082-204c-txmode22-rxmode23",
        "ad9082_fmca_ebz",
        "204c_txmode22_rxmode23",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
        "data-vck190-txmode22-refclk",
    ),
    _entry(
        "versal",
        "ad9082",
        "vpk180",
        "versal-vpk180-reva-ad9082",
        "ad9082_fmca_ebz",
        "default",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "versal",
        "ad9082_m1_l8",
        "vpk180",
        "versal-vpk180-reva-ad9082/m1_l8",
        "ad9082_fmca_ebz",
        "m1_l8",
        "conv-ad9082-limits",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "versal",
        "ad9209",
        "vck190",
        "versal-vck190-reva-ad9209",
        "ad9209_fmca_ebz",
        "default",
        "fpga-versal-pll-controls",
        "bug-versal-lcpll-frac-one",
    ),
    _entry(
        "zynqmp",
        "stingray",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray",
        "stingray",
    ),
    _entry(
        "zynqmp",
        "stingray_vcxo100",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/vcxo100",
        "stingray",
        "vcxo100",
    ),
    _entry(
        "zynqmp",
        "stingray_direct_clk",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/direct-clk",
        "stingray",
        "direct_clk",
        "sys-external-direct-clock",
    ),
    _entry(
        "zynqmp",
        "stingray_vcxo100_direct_clk",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/vcxo100-direct-clk",
        "stingray",
        "vcxo100_direct_clk",
        "sys-external-direct-clock",
    ),
)
