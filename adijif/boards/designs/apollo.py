"""Designs of the Apollo boards: AD9084-FMCA-EBZ.

The converter has two identical sides, each with a receive and a transmit
link. The FPGA has one receive and one transmit link over both. A variant
states the links of one side.

Four chips make the clocks. An HMC7044 clocks the FPGA. An ADF4382 makes the
converter clock from a fixed 125 MHz clock and does not depend on the
HMC7044. An ADF4030 makes SYSREF from two outputs of the HMC7044. The fixed
125 MHz clock also feeds the first PLL of the HMC7044, whose VCXO is a part
of its own.

A variant holds the numbers of one device profile, the file the device tree
names. All variants are ``blocked``: adijif cannot reproduce them yet. The
blockers of a preset say why.
"""

from adijif.boards.registry import register
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    LinkSetup,
    PllNode,
    ProfileRef,
    SysrefPolicy,
    Variant,
)

_ADC_HZ = _DAC_HZ = 20_000_000_000

# Transceiver PLL and output clock select of the Versal designs:
# library/xilinx/scripts/versal_xcvr_subsystem.tcl:78-81,95-97 at HDL
# 4840c81f2. The transceiver reference is the link clock, lane rate / 66.
_VERSAL = {"xcvr_pll": "XCVR_LCPLL", "out_clk": "XCVR_PROGDIV_CLK"}

# Data paths of side A, from 0. Side B has the same on the other half of the
# lists. Two complex channels make M = 4.
_COARSE = [True, True, False, False]
_FDDC = [True, False, True, False] + [False] * 4
_FDUC = [True, True] + [False] * 6

# The crossbars, the same in both profiles. Paths count from 1.
# Coarse path that feeds each fine receive path (mux2_fddc_input_sel)
_FDDC_SOURCE = [1, 1, 2, 2, 3, 3, 4, 4]

# Coarse path that a fine transmit path adds to. The first two are those of
# the profiles (fduc_cduc_summer); the others are off and have the value the
# model starts with.
_FDUC_SOURCE = [1, 2, 2, 2, 3, 3, 4, 4]

# Coarse paths that feed each DAC: path n on DAC n (mux1_sel, mux0_sel). The
# DACs of side B take nothing from side A.
_CDUC_SOURCES = [[1], [2], [], []]


def _variant(
    name: str, fine: int, L: int, F: int, K: int, profile: ProfileRef
) -> Variant:
    """Variant with the numbers of one device profile.

    Args:
        name: Variant name.
        fine: Decimation and interpolation of the fine stage. The coarse
            stage has 4 in every profile.
        L: Lanes of a link.
        F: Octets per frame.
        K: Frames per multiblock. F * K is 256 octets, so E is 1.
        profile: The profile.

    Returns:
        Variant: Both links of one side, and how the clock chips are set.
    """
    # The high density bit is not part of the mode lookup: see deviations
    framing = {"M": 4, "L": L, "F": F, "S": 1, "Np": 16, "K": K}
    framing |= {"N": 16, "CS": 0, "jesd_class": "jesd204c"}
    source = f"firmware/{profile.name.replace('.bin', '.json')}"
    return Variant(
        name,
        links=(
            LinkSetup(
                "rx",
                "apollo",
                "adc",
                sample_rate_hz=_ADC_HZ / (4 * fine),
                datapath={
                    "cddc_enabled": _COARSE,
                    "cddc_decimations": [4] * 4,
                    "fddc_enabled": _FDDC,
                    "fddc_decimations": [fine] * 8,
                    "fddc_source": _FDDC_SOURCE,
                },
                **framing,
                **_VERSAL,
            ),
            LinkSetup(
                "tx",
                "apollo",
                "dac",
                sample_rate_hz=_DAC_HZ / (4 * fine),
                datapath={
                    "cduc_enabled": _COARSE,
                    "cduc_interpolation": 4,
                    "cduc_sources": _CDUC_SOURCES,
                    "fduc_enabled": _FDUC,
                    "fduc_interpolation": fine,
                    "fduc_source": _FDUC_SOURCE,
                },
                **framing,
                **_VERSAL,
            ),
        ),
        # adi,pll2-output-frequency, and the doubler as the driver sets it
        clock_attrs={"vco_min": 2.5e9, "vco_max": 2.5e9, "vcxo_doubler": 2},
        pll_attrs={
            # Reference doubler off, reference and output not divided
            "adf4382": {"d": 1, "r": 1, "o": 1},
            "adf4030": {"r": 8, "n": 160, "o": 256},
        },
        # One ADF4030 output is SYSREF of the converter, and one HMC7044
        # output the transceiver reference of both links
        shared=(("rx.sysref", "tx.sysref"), ("rx.fpga-ref", "tx.fpga-ref")),
        # The receive and the transmit lanes of a side are in the same quads,
        # and an LCPLL of a quad has one M, N and output rate for both:
        # projects/ad9084_ebz/common/ad9084_ebz_bd.tcl:383,436 and
        # library/xilinx/scripts/versal_xcvr_subsystem.tcl:160-171,186-198,
        # 434-455
        shared_quads=(("rx", "tx"),),
        sysref=SysrefPolicy(
            "adf4030",
            {
                "vco_hz": 2_500_000_000,
                "multiblocks_in_emb": {"rx": 1, "tx": 1},
            },
        ),
        deviations=tuple(
            Deviation(
                f"{link}.jesd.HD",
                0,
                "the device profile clears the high density bit of the link"
                f" ({source}:{line} at Linux 4b2e305bc496)",
            )
            for link, line in (("rx", 3693), ("tx", 4009))
        ),
        profile=profile,
    )


def _profile(name: str, sha256: str) -> ProfileRef:
    """Profile in the kernel sources.

    Args:
        name: File the device tree names.
        sha256: Checksum of that file.

    Returns:
        ProfileRef: The profile.
    """
    return ProfileRef(name, sha256, f"firmware/{name} at Linux 4b2e305bc496")


# The converter runs at 20 GSPS, the links of one side at 1.25 GSPS
_M4_L4 = _variant(
    "default",
    fine=4,
    L=4,
    F=2,
    K=128,
    profile=_profile(
        "204C_M4_L4_NP16_20p0_4x4.bin",
        "ab611001b04f7f5cd9ffe656751510f9356defd320b1e8741bdbf88d8eff7676",
    ),
)

# The same lane rate over a single lane: 312.5 MSPS
_M4_L1 = _variant(
    "m4_l1",
    fine=16,
    L=1,
    F=8,
    K=32,
    profile=_profile(
        "204C_M4_L1_NP16_20p0_4x16.bin",
        "4badb6df9f4d5704aefb97c2d283516b37570887b1f0f52db8c1627f7dccd01a",
    ),
)

register(
    BoardSpec(
        name="ad9084_ebz",
        title="AD9084-FMCA-EBZ",
        aliases=("ad9084", "apollo", "ad9084-fmca-ebz"),
        hdl_project="ad9084_ebz",
        converters=(
            # Sides A and B: jesd204-link-ids of the device trees
            ConverterSlot(
                "apollo",
                "ad9084",
                instances=2,
                attrs={"clocking_option": "direct"},
            ),
        ),
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=125e6),
        plls=(
            PllNode("adf4382", "adf4382", "inline", 125e6, drives=("apollo",)),
            PllNode(
                "adf4030",
                "adf4030",
                "sysref",
                "clock",
                drives=("apollo", "fpga"),
                bsync_ref="clock",
            ),
        ),
        carriers={"vck190": (_M4_L4,), "vpk180": (_M4_L4, _M4_L1)},
        notes="The variants state one of the two identical sides of the"
        " converter",
    )
)
