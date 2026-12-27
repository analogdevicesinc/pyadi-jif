"""Designs of the MxFE boards.

AD9081, AD9082 and AD9209 on FMCA-EBZ, and the X-band phased array platform
(Stingray).

All four boards take their clocks from an HMC7044. One output of it is the
reference of the converter, whose own PLL makes the converter clocks. The
ADF4372 of the zcu102 ``m8_l4_qpllrx`` tree and the ADF4371 of Stingray are
not on a clock path of the links.

A variant states what one device tree selects: the framing of both links,
the decimation and interpolation with the crossbars between the two stages,
the transceiver PLL and the output clock select.

In two Stingray variants the converter runs on a clock from outside instead
(``external_clock``), with its PLL off.
"""

import dataclasses
from fractions import Fraction

from adijif.boards.registry import register
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    LinkSetup,
    PllNode,
    SysrefPolicy,
    Variant,
)

# The device clock of the converter goes through its on-chip PLL. Its driver
# takes the first set of dividers that fits, with R from 1 up
# (adi_ad9081_device.c:422-462 at Linux 4b2e305bc496), and R = 1 fits for every
# tree. With it one set is left, but for the variant np12 below.
_ON_CHIP_PLL = {"clocking_option": "integrated_pll", "r": 1}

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

# Main data paths and channelizers the trees have a node for, by M. The
# driver turns on what has a node: drivers/iio/adc/ad9081.c:4643,4690 at
# Linux 4b2e305bc496
_RX_PATHS = {
    8: ((0, 1, 2, 3), (0, 1, 4, 5)),
    4: ((0, 1), (0, 1)),
    2: ((0,), (0,)),
    1: ((0,), (0,)),
}

# Channelizers of the transmit side. Each has a main data path of its own.
_TX_PATHS = {8: (0, 1, 2, 3), 4: (0, 1), 2: (0,), 1: (0,)}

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
    coarse: int,
    fine: int,
    xcvr_pll: str,
    out_clk: str,
    nodes: int = 0,
    **framing: object,
) -> LinkSetup:
    """Receive link (ADC to FPGA).

    Args:
        coarse: Decimation of the main data paths.
        fine: Decimation of the channelizers.
        xcvr_pll: Transceiver PLL.
        out_clk: Output clock select of the transceiver.
        nodes: M whose data paths the tree has nodes for, when that is not
            the M of the link.
        framing: JESD parameters, sample rate and any further field of the
            link.

    Returns:
        LinkSetup: The link.
    """
    main, channels = _RX_PATHS[nodes or framing["M"]]
    return LinkSetup(
        "rx",
        "mxfe",
        "adc",
        datapath={
            "cddc_enabled": _enabled(main, 4),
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
    coarse: int,
    fine: int,
    xcvr_pll: str,
    out_clk: str,
    nodes: int = 0,
    **framing: object,
) -> LinkSetup:
    """Transmit link (FPGA to DAC).

    Args:
        coarse: Interpolation of the main data paths.
        fine: Interpolation of the channelizers.
        xcvr_pll: Transceiver PLL.
        out_clk: Output clock select of the transceiver.
        nodes: M whose data paths the tree has nodes for, when that is not
            the M of the link.
        framing: JESD parameters, sample rate and any further field of the
            link.

    Returns:
        LinkSetup: The link.
    """
    channels = _TX_PATHS[nodes or framing["M"]]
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
    M: int, L: int, F: int, Np: int, sample_rate_hz: object, **more: object
) -> dict[str, object]:
    """JESD parameters of a link, with those the trees have in common.

    The class, S and K are those of the JESD204B trees.

    Args:
        M: Converters.
        L: Lanes.
        F: Octets per frame.
        Np: Bits per sample. The resolution N is the same in every tree.
        sample_rate_hz: Sample rate of the link in hertz.
        more: Further parameters, or another value of one. Ex: ``HD=0``.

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


def _framing_c(
    M: int,
    L: int,
    F: int,
    S: int,
    K: int,
    sample_rate_hz: object,
    **more: object,
) -> dict[str, object]:
    """JESD204C parameters of a link. All but one tree have 12-bit samples.

    Args:
        M: Converters.
        L: Lanes.
        F: Octets per frame.
        S: Samples per converter and frame.
        K: Frames per multiframe.
        sample_rate_hz: Sample rate of the link in hertz.
        more: Further parameters, or another value of one. Ex: ``HD=0``.

    Returns:
        dict[str, object]: Keyword arguments of a ``LinkSetup``.
    """
    settings = {"jesd_class": "jesd204c", "S": S, "K": K, **more}
    return _framing(M, L, F, settings.pop("Np", 12), sample_rate_hz, **settings)


def _variant(
    name: str,
    rx: LinkSetup,
    tx: LinkSetup | None,
    pll2_hz: int,
    deviations: tuple[Deviation, ...] = (),
    **more: object,
) -> Variant:
    """Variant with the clocking the MxFE boards have in common.

    Args:
        name: Variant name.
        rx: Receive link.
        tx: Transmit link. ``None`` on a board that only receives.
        pll2_hz: Rate of the HMC7044 VCO (``adi,pll2-output-frequency``).
        deviations: Settings the defaults of the model forbid.
        more: Further fields of the variant, or another value of one.

    Returns:
        Variant: The variant.
    """
    settings = {
        # The driver turns the reference doubler of PLL2 on, and off only
        # where the rate comes closer without it. With it every rate here
        # is exact: drivers/iio/frequency/hmc7044.c:1043-1062
        "clock_attrs": {
            "vco_min": pll2_hz,
            "vco_max": pll2_hz,
            "vcxo_doubler": 2,
        },
        "shared": _SHARED,
        # The driver replaces the SYSREF dividers of the device tree when
        # the links start (see sysref_policy). Every tree limits SYSREF to
        # 2 MHz (adi,jesd204-max-sysref-frequency-hz).
        "sysref": SysrefPolicy(
            "hmc7044", {"pll2_hz": pll2_hz, "max_sysref_hz": 2_000_000}
        ),
        "deviations": deviations,
        **more,
    }
    return Variant(name, (rx, tx) if tx else (rx,), **settings)


_ARM64 = "arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-ad9081"


def _hd(value: int, dts: str, tx_line: int, rx_line: int) -> tuple:
    """Deviations of a tree with another HD than the mode table, both links.

    Args:
        value: High density bit of both links in the device tree. The mode
            table has the other value for the framing.
        dts: Device tree file, under ``arch``.
        tx_line: Line of the bit of the transmit link.
        rx_line: Line of the bit of the receive link.

    Returns:
        tuple: One ``Deviation`` per link.
    """
    return tuple(
        Deviation(
            f"{link}.jesd.HD",
            value,
            f"the device tree sets adi,high-density to {value} (arch/{dts}:"
            f"{line} at Linux 4b2e305bc496), the mode table has {1 - value}"
            " for this framing, and the AD9081 driver writes the value of"
            " the tree to the part (drivers/iio/adc/ad9081/"
            f"adi_ad9081_jesd.c:{source}). No rate follows from it",
        )
        # The JESD transmitter of the part is the receive link here
        for link, line, source in (
            ("rx", rx_line, "2642-2644"),
            ("tx", tx_line, "347-349"),
        )
    )


# Dividers of the transceiver PLLs that the Linux driver finds first
# (drivers/iio/jesd204/xilinx_transceiver.c:397-417,535-564 at Linux
# 4b2e305bc496). M is 1 on every board here.


def _qpll(n: int) -> dict[str, int]:
    """Dividers of a QPLL.

    Args:
        n: Feedback divider.

    Returns:
        dict[str, int]: The set, as ``xcvr_pll_dividers`` takes it.
    """
    return {"m": 1, "n": n}


def _cpll(n1: int, n2: int) -> dict[str, int]:
    """Dividers of a CPLL.

    Args:
        n1: Feedback divider N1.
        n2: Feedback divider N2.

    Returns:
        dict[str, int]: The set, as ``xcvr_pll_dividers`` takes it.
    """
    return {"m": 1, "n1": n1, "n2": n2}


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
    n: int = 20,
    **more: object,
) -> Variant:
    """M = 8, L = 4 on zcu102: mode 10 for receive and 9 for transmit.

    Args:
        name: Variant name.
        sample_rate_hz: Sample rate of both links.
        pll2_hz: Rate of the HMC7044 VCO.
        rx: Decimation of the main data paths and of the channelizers.
        tx: Interpolation of the main data paths and of the channelizers.
        rx_pll: Transceiver PLL of the receive link. A CPLL has the
            dividers for a 500 MHz reference and 10 Gbps.
        n: Feedback divider of the QPLL.
        more: Further fields of the variant.

    Returns:
        Variant: The variant.
    """
    framing = _framing(8, 4, 4, 16, sample_rate_hz, HD=0)
    return _variant(
        name,
        _rx(
            *rx,
            rx_pll,
            "XCVR_REFCLK_DIV2",
            xcvr_pll_dividers=(
                _cpll(5, 2) if rx_pll == "XCVR_CPLL" else _qpll(n)
            ),
            **framing,
        ),
        _tx(
            *tx,
            "XCVR_QPLL",
            "XCVR_REFCLK_DIV2",
            xcvr_pll_dividers=_qpll(n),
            **framing,
        ),
        pll2_hz,
        **_ZCU102,
        **more,
    )


def _m4_l8(
    name: str,
    decimation: tuple[int, int],
    hd: int | None,
    deviations: tuple[Deviation, ...] = (),
) -> Variant:
    """M = 4, L = 8 at 1.5 GSPS on zcu102: mode 18 and 17, 15 Gbps lanes.

    The one QPLL makes the 15 GHz of both links from a 750 MHz reference.

    Args:
        name: Variant name.
        decimation: Decimation of the main data paths and of the
            channelizers.
        hd: HD of both links, or ``None`` where it is a deviation.
        deviations: Settings the mode table has otherwise.

    Returns:
        Variant: The variant.
    """
    framing = _framing(4, 8, 1, 16, 1.5e9, HD=hd)
    framing["xcvr_pll_dividers"] = _qpll(20)
    return _variant(
        name,
        _rx(*decimation, "XCVR_QPLL", "XCVR_REFCLK_DIV2", **framing),
        _tx(8, 1, "XCVR_QPLL", "XCVR_REFCLK_DIV2", **framing),
        3_000_000_000,
        fpga_attrs=_ZCU102["fpga_attrs"],
        deviations=(_LINK_CLOCK, *deviations),
    )


# The slowest links of the family: 2 Gbps lanes to the FPGA, 4 Gbps from it
_204B_TXMODE9_RXMODE4 = _variant(
    "204b_txmode9_rxmode4",
    # 100 MHz * 5 * 4 is 2 GHz, for 2 Gbps with an output divider of 2, and
    # 100 MHz * 160 is 16 GHz, for 4 Gbps with one of 4
    _rx(
        6,
        16,
        "XCVR_CPLL",
        "XCVR_REFCLK_DIV2",
        xcvr_pll_dividers=_cpll(5, 4),
        **_framing(8, 2, 8, 16, 25e6),
    ),
    _tx(
        12,
        4,
        "XCVR_QPLL",
        "XCVR_REFCLK",
        xcvr_pll_dividers=_qpll(160),
        **_framing(8, 4, 4, 16, 100e6),
    ),
    2_400_000_000,
    fpga_attrs=_ZCU102["fpga_attrs"],
    deviations=(
        _LINK_CLOCK,
        *_hd(1, f"{_ARM64}-204b-txmode9-rxmode4.dts", 291, 401),
    ),
)

# JESD204C on zcu102: one lane each way, 5.98125 Gbps to the FPGA and twice
# that from it.
# The transceivers of a GTH make twice the link clock and divide it by two.
# Both links run on 181.25 MHz * 66 = 11.9625 GHz.
_204C_TXMODE0_RXMODE1 = _variant(
    "204c_txmode0_rxmode1",
    _rx(
        6,
        8,
        "XCVR_QPLL",
        "XCVR_PROGDIV_CLK",
        xcvr_pll_dividers=_qpll(66),
        **_framing_c(8, 1, 12, 1, 64, Fraction(181_250_000, 3)),
    ),
    _tx(
        12,
        4,
        "XCVR_QPLL",
        "XCVR_PROGDIV_CLK",
        xcvr_pll_dividers=_qpll(66),
        **_framing_c(8, 1, 12, 1, 64, Fraction(362_500_000, 3)),
    ),
    2_900_000_000,
    fpga_attrs={"qpll_clkout_rate": 2},
    deviations=(
        Deviation(
            "fpga.ref_clock_constraint",
            "Unconstrained",
            "the link clock of both links comes from the transceiver"
            " (projects/ad9081_fmca_ebz/common/ad9081_fmca_ebz_bd.tcl:404,408"
            " and projects/scripts/adi_board.tcl:395-401,563 at HDL"
            " 4840c81f2), and the links share one reference and have"
            " different link clocks",
        ),
        Deviation(
            "rx.bit_clock_min",
            5_981_250_000,
            "the data sheets (AD9081 Rev. 0 table 11, AD9082 Rev. C) and"
            " UG-1578 Rev. A start JESD204C at 6 Gbps. The tree runs the"
            " receive link below that, at 8 * 12 bits * 66 / 64 of"
            " 60.416667 MSPS (zynqmp-zcu102-rev10-ad9081-204c-txmode0-"
            "rxmode1.dts:305,314,353), and the driver has no such limit: it"
            " repeats every bit for 4 to 8 Gbps, whatever the class"
            " (adi_ad9081_jesd.c:4925-5057 at Linux 4b2e305bc496)",
        ),
        *_hd(1, f"{_ARM64}-204c-txmode0-rxmode1.dts", 294, 412),
    ),
)

# zc706 (GTXE2): one QPLL serves both directions, and the transceiver
# reference is the link clock, 250 MHz. Times 40 it is the VCO, 10 GHz.
_ZC706_XCVR = {
    "xcvr_pll": "XCVR_QPLL",
    "out_clk": "XCVR_REFCLK",
    "xcvr_pll_dividers": _qpll(40),
}
_ZC706_M8_L4 = _variant(
    "default",
    _rx(4, 4, **_ZC706_XCVR, **_framing(8, 4, 4, 16, 250e6, HD=0)),
    _tx(6, 8, **_ZC706_XCVR, **_framing(8, 4, 4, 16, 250e6, HD=0)),
    3_000_000_000,
)

# 12-bit samples: 6 octets per frame, and a sample rate that is not a whole
# number of hertz (2 GHz / 12)
_ZC706_NP12 = _variant(
    "np12",
    _rx(
        4,
        3,
        **_ZC706_XCVR,
        **_framing(8, 2, 6, 12, Fraction(500_000_000, 3)),
    ),
    _tx(
        6,
        6,
        **_ZC706_XCVR,
        **_framing(8, 2, 6, 12, Fraction(500_000_000, 3)),
    ),
    3_000_000_000,
    deviations=_hd(
        1, "arm/boot/dts/xilinx/zynq-zc706-adv7511-ad9081-np12.dts", 215, 320
    ),
    # A DAC rate of 6 GHz is a VCO of 6 or 12 GHz. The driver tries D = 1 first
    converters=(
        ConverterSlot("mxfe", "ad9081", attrs={**_ON_CHIP_PLL, "d": 1}),
    ),
)

# The Versal transceivers. The HDL project builds both links on the LCPLL,
# with the programmable divider as output clock, and no driver changes it:
# library/xilinx/scripts/versal_xcvr_subsystem.tcl:78-81,95-97 at HDL
# 4840c81f2. The transceiver reference is the link clock (lane rate / 66)
# unless a variant says otherwise.
_VERSAL = ("XCVR_LCPLL", "XCVR_PROGDIV_CLK")

# Lane n of the receive and of the transmit link are in one channel, and both
# protocols of a quad run from its LCPLLs and one reference: :160-171,186-198,
# 450-455 of the same file. An LCPLL then has one M, N and output rate for
# the two links.
_ONE_QUAD = (("rx", "tx"),)


def _versal_default(name: str = "default") -> Variant:
    """M = 8, L = 8 at 2 GSPS: mode 26 for receive and 24 for transmit.

    Args:
        name: Variant name.

    Returns:
        Variant: The variant.
    """
    framing = _framing_c(8, 8, 3, 2, 256, 2e9, HD=0)
    return _variant(
        name,
        _rx(1, 1, *_VERSAL, **framing),
        _tx(2, 1, *_VERSAL, **framing),
        3_000_000_000,
        shared_quads=_ONE_QUAD,
    )


# M = 2, L = 2 at 960 MSPS, subclass 0: the tree turns the SYSREF outputs of
# the HMC7044 off
_204C_TXMODE22_RXMODE23 = _variant(
    "204c_txmode22_rxmode23",
    _rx(
        4,
        1,
        *_VERSAL,
        **_framing_c(2, 2, 6, 4, 128, 960e6, HD=0, subclass=0),
    ),
    _tx(
        12,
        1,
        *_VERSAL,
        **_framing_c(2, 2, 3, 2, 256, 960e6, HD=0, subclass=0),
    ),
    2_880_000_000,
    shared=(("rx.fpga-ref", "tx.fpga-ref"),),
    shared_quads=_ONE_QUAD,
    sysref=None,
    deviations=(
        Deviation(
            "fpga.ref_clock_constraint",
            "Unconstrained",
            "the link clock of both links is the output clock of the"
            " transceiver (projects/ad9081_fmca_ebz/common/"
            "ad9081_fmca_ebz_bd.tcl:412,417,430,435 at HDL 4840c81f2), and"
            " the device tree sets the reference to twice that",
        ),
    ),
)

# M = 4, L = 4 at 2 GSPS
_204C_TXMODE23_RXMODE25 = _variant(
    "204c_txmode23_rxmode25",
    _rx(2, 1, *_VERSAL, **_framing_c(4, 4, 3, 2, 256, 2e9, HD=0)),
    _tx(6, 1, *_VERSAL, **_framing_c(4, 4, 3, 2, 256, 2e9, HD=0)),
    3_000_000_000,
    shared_quads=_ONE_QUAD,
)

# M = 4, L = 8 at 4 GSPS: mode 27 for receive and 35 for transmit
_M4_L8_4GSPS = _framing_c(4, 8, 3, 4, 256, 4e9, HD=0)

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
                    # 288 MHz * 40 is 11.52 GHz, for 5.76 Gbps: 20 would
                    # put the VCO below its band
                    n=40,
                ),
                _m4_l8(
                    "m4_l8",
                    (2, 1),
                    None,
                    _hd(0, f"{_ARM64}.dts", 227, 302),
                ),
                _204B_TXMODE9_RXMODE4,
                _204C_TXMODE0_RXMODE1,
            ),
            "zc706": (_ZC706_M8_L4, _ZC706_NP12),
            "vck190": (
                _versal_default(),
                _204C_TXMODE22_RXMODE23,
                _204C_TXMODE23_RXMODE25,
            ),
            "vpk180": (_versal_default(),),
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
            "zcu102": (_m4_l8("m4_l8", (4, 1), 1),),
            "zc706": (_ZC706_M8_L4,),
            "vck190": (
                # The tree changes the one of the AD9081 and leaves the
                # nodes of the data paths M = 4 does not use
                _variant(
                    "default",
                    _rx(1, 1, *_VERSAL, nodes=8, **_M4_L8_4GSPS),
                    _tx(1, 1, *_VERSAL, nodes=8, **_M4_L8_4GSPS),
                    3_000_000_000,
                    shared_quads=_ONE_QUAD,
                ),
                _204C_TXMODE22_RXMODE23,
            ),
            "vpk180": (
                # The tree changes the part only: this is the AD9081 variant
                _versal_default(),
                # One real converter each way
                _variant(
                    "m1_l8",
                    _rx(
                        1,
                        1,
                        *_VERSAL,
                        **_framing_c(1, 8, 1, 4, 256, 5.76e9, Np=16, HD=1),
                    ),
                    _tx(
                        1,
                        1,
                        *_VERSAL,
                        **_framing_c(1, 8, 1, 4, 256, 5.76e9, Np=16, HD=1),
                    ),
                    2_880_000_000,
                    shared_quads=_ONE_QUAD,
                ),
            ),
        },
    )
)

register(
    BoardSpec(
        name="ad9209_fmca_ebz",
        title="AD9209-FMCA-EBZ",
        aliases=("ad9209", "ad9209-fmca-ebz"),
        hdl_project="ad9209_fmca_ebz",
        # The on-chip PLL runs at the 12 GHz the tree has as DAC rate, three
        # times the ADC clock (versal-vck190-reva-ad9209.dts:377,383)
        converters=(
            ConverterSlot("mxfe", "ad9209", attrs={**_ON_CHIP_PLL, "l": 3}),
        ),
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
        carriers={
            "vck190": (
                _variant(
                    "default",
                    # The part only receives, so it is the link itself
                    dataclasses.replace(
                        _rx(1, 1, *_VERSAL, **_M4_L8_4GSPS), path=""
                    ),
                    None,
                    3_000_000_000,
                    shared=(),
                ),
            ),
        },
    )
)

# The converter runs on a clock from outside at the DAC rate, 12 GHz, and its
# PLL is off. The trees state the rate and nothing about the source.
_DIRECT_CLOCK = {
    "converters": (
        ConverterSlot("mxfe", "ad9081", attrs={"clocking_option": "direct"}),
    ),
    "plls": (
        PllNode(
            "direct_clk", "external_clock", "inline", 12e9, drives=("mxfe",)
        ),
    ),
}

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
            "zcu102": (
                _m8_l4("default"),
                _m8_l4("vcxo100", vcxo_hz=100e6),
                _m8_l4("direct_clk", **_DIRECT_CLOCK),
                _m8_l4(
                    "vcxo100_direct_clk",
                    vcxo_hz=100e6,
                    **_DIRECT_CLOCK,
                ),
            ),
        },
    )
)
