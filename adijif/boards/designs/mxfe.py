"""Designs of the MxFE boards.

AD9081, AD9082 and AD9209 on FMCA-EBZ, and the X-band phased array platform
(Stingray).

All four boards take their clocks from an HMC7044. One output of it is the
reference of the converter, whose own PLL makes the converter clocks. The
ADF4372 of the zcu102 ``m8_l4_qpllrx`` tree and the ADF4371 of Stingray are
not on a clock path of the links.

A variant states what one device tree selects: the framing of both links,
the decimation and interpolation with the crossbars between the two stages,
the transceiver PLL and the output clock select. The variants on zcu102 and
zc706 are entered, except the 204C one and the two of Stingray with an
external converter clock. Those and the versal presets are ``blocked``
without a design.
"""

from fractions import Fraction

from adijif.boards.registry import register
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    LinkSetup,
    SysrefPolicy,
    Variant,
)

# The device clock of the converter goes through its on-chip PLL
_ON_CHIP_PLL = {"clocking_option": "integrated_pll"}

# One HMC7044 output makes SYSREF for both links, and one is the transceiver
# reference of both: projects/ad9081_fmca_ebz/zcu102/system_top.v:121-131,
# 290-297 at HDL 4840c81f2 (the same on zc706)
_SHARED = (("rx.sysref", "tx.sysref"), ("rx.fpga-ref", "tx.fpga-ref"))

# The FPGA model expects the transceiver reference to be the link clock
# (lane rate / 40). In this HDL project the link clock is the output clock
# of the transceiver, so the reference is free.
_LINK_CLOCK = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "the link clock of both links is the transceiver output clock"
    " (projects/ad9081_fmca_ebz/common/ad9081_fmca_ebz_bd.tcl:404,408 and"
    " projects/scripts/adi_board.tcl:407,563 at HDL 4840c81f2), so the"
    " transceiver reference need not equal it",
)

# The channelizers each tree has a node for: four of eight for M = 8, two
# for M = 4
_RX_M8 = (0, 1, 4, 5)
_TX_M8 = (0, 1, 2, 3)
_M4 = (0, 1)

# Main data path (from 1) that feeds each receive channelizer. The driver
# sets this crossbar and takes nothing for it from the device tree:
# drivers/iio/adc/ad9081/adi_ad9081_adc.c:2578-2583 at Linux 4b2e305bc496
_FDDC_SOURCE = (1, 2, 1, 2, 3, 4, 3, 4)


def _enabled(used: tuple[int, ...], count: int) -> list[bool]:
    """Switch list of a datapath.

    Args:
        used: Indices of the paths in use.
        count: Number of paths of the part.

    Returns:
        list[bool]: True for each path in use.
    """
    return [index in used for index in range(count)]


def _rx(
    coarse: int, fine: int, xcvr_pll: str, out_clk: str, **framing: object
) -> LinkSetup:
    """Receive link (ADC to FPGA).

    Args:
        coarse: Decimation of the main data paths.
        fine: Decimation of the channelizers.
        xcvr_pll: Transceiver PLL.
        out_clk: Output clock select of the transceiver.
        framing: JESD parameters and sample rate.

    Returns:
        LinkSetup: The link.
    """
    channels = _RX_M8 if framing["M"] == 8 else _M4
    return LinkSetup(
        "rx",
        "mxfe",
        "adc",
        datapath={
            "cddc_enabled": _enabled(tuple(range(len(channels))), 4),
            "cddc_decimations": [coarse] * 4,
            "fddc_enabled": _enabled(channels, 8),
            "fddc_decimations": [fine] * 8,
            "fddc_source": list(_FDDC_SOURCE),
        },
        xcvr_pll=xcvr_pll,
        out_clk=out_clk,
        **framing,
    )


def _tx(
    coarse: int, fine: int, xcvr_pll: str, out_clk: str, **framing: object
) -> LinkSetup:
    """Transmit link (FPGA to DAC).

    Args:
        coarse: Interpolation of the main data paths.
        fine: Interpolation of the channelizers.
        xcvr_pll: Transceiver PLL.
        out_clk: Output clock select of the transceiver.
        framing: JESD parameters and sample rate.

    Returns:
        LinkSetup: The link.
    """
    channels = _TX_M8 if framing["M"] == 8 else _M4
    # Channelizer n goes to main data path n, which is DAC n, in every tree
    # (adi,crossbar-select, and drivers/iio/adc/ad9081.c:4378 where the
    # channelizers do not interpolate). The other DACs take nothing.
    sources = [[n + 1] if n in channels else [] for n in range(4)]
    return LinkSetup(
        "tx",
        "mxfe",
        "dac",
        datapath={
            "cduc_enabled": _enabled(channels, 4),
            "cduc_interpolation": coarse,
            "cduc_sources": sources,
            "fduc_enabled": _enabled(channels, 8),
            "fduc_interpolation": fine,
        },
        xcvr_pll=xcvr_pll,
        out_clk=out_clk,
        **framing,
    )


def _framing(
    M: int, L: int, F: int, Np: int, sample_rate_hz: object, **more: int | None
) -> dict[str, object]:
    """JESD parameters of a link, with those every tree has in common.

    Args:
        M: Converters.
        L: Lanes.
        F: Octets per frame.
        Np: Bits per sample. The resolution N is the same in every tree.
        sample_rate_hz: Sample rate of the link in hertz.
        more: Further parameters. Ex: ``HD=0``.

    Returns:
        dict[str, object]: Keyword arguments of a ``LinkSetup``.
    """
    return {
        "jesd_class": "jesd204b",
        "M": M,
        "L": L,
        "F": F,
        "S": 1,
        "K": 32,
        "N": Np,
        "Np": Np,
        "CS": 0,
        "sample_rate_hz": sample_rate_hz,
        **more,
    }


def _variant(
    name: str,
    rx: LinkSetup,
    tx: LinkSetup,
    pll2_hz: int,
    deviations: tuple[Deviation, ...] = (),
    **more: object,
) -> Variant:
    """Variant with the clocking the MxFE boards have in common.

    Args:
        name: Variant name.
        rx: Receive link.
        tx: Transmit link.
        pll2_hz: Rate of the HMC7044 VCO (``adi,pll2-output-frequency``).
        deviations: Settings the defaults of the model forbid.
        more: Further fields of the variant.

    Returns:
        Variant: The variant.
    """
    return Variant(
        name,
        (rx, tx),
        # The driver turns the reference doubler of PLL2 on, and off only
        # where the rate comes closer without it. With it every rate here
        # is exact: drivers/iio/frequency/hmc7044.c:1043-1062
        clock_attrs={
            "vco_min": pll2_hz,
            "vco_max": pll2_hz,
            "vcxo_doubler": 2,
        },
        shared=_SHARED,
        # The driver replaces the SYSREF dividers of the device tree when
        # the links start (see sysref_policy). Every tree limits SYSREF to
        # 2 MHz (adi,jesd204-max-sysref-frequency-hz).
        sysref=SysrefPolicy(
            "hmc7044", {"pll2_hz": pll2_hz, "max_sysref_hz": 2_000_000}
        ),
        deviations=deviations,
        **more,
    )


# util_adxcvr builds both QPLLs of a GTHE4 with CLKOUT_RATE "HALF":
# library/xilinx/util_adxcvr/util_adxcvr_xcm.v:387,411 at HDL 4840c81f2
_ZCU102 = {
    "fpga_attrs": {"qpll_clkout_rate": 2},
    "deviations": (_LINK_CLOCK,),
}


def _m8_l4(
    name: str,
    *,
    sample_rate_hz: object = 250e6,
    pll2_hz: int = 3_000_000_000,
    rx: tuple[int, int] = (4, 4),
    tx: tuple[int, int] = (8, 6),
    rx_pll: str = "XCVR_CPLL",
    **more: object,
) -> Variant:
    """M = 8, L = 4 on zcu102: mode 10 for receive and 9 for transmit.

    Args:
        name: Variant name.
        sample_rate_hz: Sample rate of both links.
        pll2_hz: Rate of the HMC7044 VCO.
        rx: Decimation of the main data paths and of the channelizers.
        tx: Interpolation of the main data paths and of the channelizers.
        rx_pll: Transceiver PLL of the receive link.
        more: Further fields of the variant.

    Returns:
        Variant: The variant.
    """
    framing = _framing(8, 4, 4, 16, sample_rate_hz, HD=0)
    return _variant(
        name,
        _rx(*rx, rx_pll, "XCVR_REFCLK_DIV2", **framing),
        _tx(*tx, "XCVR_QPLL", "XCVR_REFCLK_DIV2", **framing),
        pll2_hz,
        **_ZCU102,
        **more,
    )


def _m4_l8(
    name: str,
    decimation: tuple[int, int],
    *,
    rx_hd: int | None = None,
    tx_hd: int | None = None,
) -> Variant:
    """M = 4, L = 8 at 1.5 GSPS on zcu102: mode 18 and 17, 15 Gbps lanes.

    Args:
        name: Variant name.
        decimation: Decimation of the main data paths and of the
            channelizers.
        rx_hd: HD of the receive link. ``None`` where the model cannot
            take the value of the tree: see the blocker of the entry.
        tx_hd: HD of the transmit link, likewise.

    Returns:
        Variant: The variant.
    """
    framing = _framing(4, 8, 1, 16, 1.5e9)
    return _variant(
        name,
        _rx(*decimation, "XCVR_QPLL", "XCVR_REFCLK_DIV2", HD=rx_hd, **framing),
        _tx(8, 1, "XCVR_QPLL", "XCVR_REFCLK_DIV2", HD=tx_hd, **framing),
        3_000_000_000,
        **_ZCU102,
    )


# The slowest links of the family: 2 Gbps lanes to the FPGA, 4 Gbps from it
_204B_TXMODE9_RXMODE4 = _variant(
    "204b_txmode9_rxmode4",
    _rx(6, 16, "XCVR_CPLL", "XCVR_REFCLK_DIV2", **_framing(8, 2, 8, 16, 25e6)),
    _tx(12, 4, "XCVR_QPLL", "XCVR_REFCLK", **_framing(8, 4, 4, 16, 100e6)),
    2_400_000_000,
    **_ZCU102,
)

# zc706 (GTXE2): one QPLL serves both directions, and the transceiver
# reference is the link clock, 250 MHz.
_ZC706_M8_L4 = _variant(
    "default",
    _rx(4, 4, "XCVR_QPLL", "XCVR_REFCLK", **_framing(8, 4, 4, 16, 250e6, HD=0)),
    _tx(6, 8, "XCVR_QPLL", "XCVR_REFCLK", **_framing(8, 4, 4, 16, 250e6, HD=0)),
    3_000_000_000,
)

# 12-bit samples: 6 octets per frame, and a sample rate that is not a whole
# number of hertz (2 GHz / 12)
_ZC706_NP12 = _variant(
    "np12",
    _rx(
        4,
        3,
        "XCVR_QPLL",
        "XCVR_REFCLK",
        **_framing(8, 2, 6, 12, Fraction(500_000_000, 3)),
    ),
    _tx(
        6,
        6,
        "XCVR_QPLL",
        "XCVR_REFCLK",
        **_framing(8, 2, 6, 12, Fraction(500_000_000, 3)),
    ),
    3_000_000_000,
)

register(
    BoardSpec(
        name="ad9081_fmca_ebz",
        title="AD9081-FMCA-EBZ",
        aliases=("ad9081", "ad9081-fmca-ebz"),
        hdl_project="ad9081_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9081", attrs=_ON_CHIP_PLL),),
        # Boards of the A2 revision. Earlier ones have 122.88 MHz.
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
        carriers={
            "zcu102": (
                _m8_l4("m8_l4"),
                _m8_l4("m8_l4_vcxo122p88", vcxo_hz=122.88e6),
                _m8_l4("m8_l4_tdd", same_as="m8_l4"),
                _m8_l4(
                    "m8_l4_qpllrx",
                    sample_rate_hz=287.5e6,
                    pll2_hz=2_875_000_000,
                    rx=(2, 4),
                    tx=(4, 6),
                    rx_pll="XCVR_QPLL",
                ),
                _m8_l4(
                    "m8_l4_overlay",
                    sample_rate_hz=144e6,
                    pll2_hz=2_880_000_000,
                    rx=(3, 8),
                    rx_pll="XCVR_QPLL",
                ),
                _m4_l8("m4_l8", (2, 1), tx_hd=0),
                _204B_TXMODE9_RXMODE4,
            ),
            "zc706": (_ZC706_M8_L4, _ZC706_NP12),
        },
    )
)

register(
    BoardSpec(
        name="ad9082_fmca_ebz",
        title="AD9082-FMCA-EBZ",
        aliases=("ad9082", "ad9082-fmca-ebz"),
        hdl_project="ad9082_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9082", attrs=_ON_CHIP_PLL),),
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
        carriers={
            "zcu102": (_m4_l8("m4_l8", (4, 1), rx_hd=1),),
            "zc706": (_ZC706_M8_L4,),
        },
    )
)

register(
    BoardSpec(
        name="ad9209_fmca_ebz",
        title="AD9209-FMCA-EBZ",
        aliases=("ad9209", "ad9209-fmca-ebz"),
        hdl_project="ad9209_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9209"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)

register(
    BoardSpec(
        name="stingray",
        title="X-Band Phased Array Platform (AD9081-FMCA-EBZ + ADXUD1AEBZ)",
        aliases=("ad9081_fmca_ebz_x_band", "xband"),
        hdl_project="ad9081_fmca_ebz_x_band",
        converters=(ConverterSlot("mxfe", "ad9081", attrs=_ON_CHIP_PLL),),
        # The two trees differ in the VCXO only
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=122.88e6),
        carriers={
            "zcu102": (_m8_l4("default"), _m8_l4("vcxo100", vcxo_hz=100e6)),
        },
    )
)
