"""Designs of the data acquisition boards: AD-FMCDAQ2-EBZ, AD-FMCDAQ3-EBZ.

daq2 carries an AD9680 (two ADCs, 1 GSPS), an AD9144 (two of its four DACs
in use, 1 GSPS) and an AD9523-1 clock chip with a 125 MHz VCXO. PLL1 of the
clock chip is bypassed and PLL2 runs from the VCXO.

daq3 carries an AD9680 and an AD9152 (two DACs) at 1233.33 MSPS and an
AD9528 clock chip with a 100 MHz VCXO. PLL1 is bypassed here too. Every rate
of the board is a fraction of the 3.7 GHz VCO: the converters run at a third
of it, which is no whole number of hertz.

The variants state what the device tree of each carrier selects: the JESD
framing of both links, the transceiver PLL and the output clock select.
Framing and rates are in ``adi-daq2.dtsi`` and ``adi-daq3.dtsi``; the
transceiver settings differ per carrier and are in the carrier's own tree.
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

# AD9523-1 PLL2 as the Linux driver sets it from adi,vcxo-freq (125 MHz)
# and adi,pll2-m1-freq (1000 MHz): ad9523_calc_dividers,
# drivers/iio/frequency/ad9523.c:798-871. M1 is the first of 3, 4, 5 that
# puts the VCO in 2940..3100 MHz (3), and N2/R2 is the best rational for
# 3000/125 (24/1); the PFD is 125 MHz and no doubler is needed.
_DAQ2_CLOCK = {"m1": 3, "n2": 24, "r2": 1, "use_vcxo_double": False}

# The SYSREF outputs keep adi,channel-divider = 128 of the 1000 MHz M1
# output: the AD9523 driver has no jesd204 code (see sysref_policy).
_DAQ2_SYSREF = SysrefPolicy("dt_divider", {"parent_hz": 1e9, "divider": 128})

# The FPGA model expects the transceiver reference to be the link clock
# (lane rate / 40). On daq2 the link clock is the output clock of the
# transceiver, so the reference is free: 500 MHz against a 250 MHz link
# clock. This is the wiring of the board and holds at both pin levels.
_DAQ2_LINK_CLOCK = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "the link clock of both links is the transceiver output clock"
    " (projects/daq2/common/daq2_bd.tcl:162,190 at HDL 4840c81f2:"
    " util_daq2_xcvr/tx_out_clk_0 and rx_out_clk_0 drive link_clk), so the"
    " transceiver reference (daq2_bd.tcl:154-155) need not equal it",
)


# Dividers of the transceiver PLL that the Linux driver finds first for a
# 500 MHz reference (drivers/iio/jesd204/xilinx_transceiver.c:397-417,535-564):
# 500 MHz * 5 * 2 is 5 GHz and 500 MHz * 20 is 10 GHz, both for 10 Gbps.
_DAQ2_DIVIDERS = {
    "XCVR_CPLL": {"m": 1, "n1": 5, "n2": 2},
    "XCVR_QPLL": {"m": 1, "n": 20},
}


def _daq2(rx_pll: str, tx_pll: str, out_clk: str, **pins: object) -> Variant:
    """Full-rate daq2: both converters at 1 GSPS over four 10 Gbps lanes.

    Args:
        rx_pll: Transceiver PLL of the AD9680 link.
        tx_pll: Transceiver PLL of the AD9144 link.
        out_clk: Output clock select of both links.
        pins: FPGA attributes the carrier's HDL fixes.

    Returns:
        Variant: The ``default`` variant of a carrier.
    """
    framing = {"jesd_class": "jesd204b", "M": 2, "L": 4, "F": 1, "S": 1}
    return Variant(
        "default",
        (
            LinkSetup(
                "rx",
                "adc",
                "",
                Np=16,
                K=32,
                N=14,
                CS=2,
                HD=1,
                sample_rate_hz=1e9,
                datapath={"decimation": 1},
                xcvr_pll=rx_pll,
                xcvr_pll_dividers=_DAQ2_DIVIDERS[rx_pll],
                out_clk=out_clk,
                **framing,
            ),
            LinkSetup(
                "tx",
                "dac",
                "",
                Np=16,
                K=32,
                N=16,
                HD=1,
                sample_rate_hz=1e9,
                datapath={"interpolation": 1},
                xcvr_pll=tx_pll,
                xcvr_pll_dividers=_DAQ2_DIVIDERS[tx_pll],
                out_clk=out_clk,
                # The AD9144 table lists mode 4 twice: single and dual link
                mode_hint={"DualLink": False},
                **framing,
            ),
        ),
        clock_attrs=_DAQ2_CLOCK,
        fpga_attrs=pins,
        sysref=_DAQ2_SYSREF,
        deviations=(_DAQ2_LINK_CLOCK,),
    )


# Both converters still run at 1 GSPS. The AD9680 mixes both inputs down and
# decimates by four, the AD9144 uses all four converters and interpolates by
# two, so the links run at 250 and 500 MSPS, and at 5 and 10 Gbps per lane.
# Only the framing and the data paths differ from the full-rate variant: the
# clock chip, the references and SYSREF are the same
# (zynqmp-zcu102-rev10-fmcdaq2_m4_l4.dts:12,22-50).
_DAQ2_M4_L4 = Variant(
    "m4_l4",
    (
        LinkSetup(
            "rx",
            "adc",
            "",
            jesd_class="jesd204b",
            M=4,
            L=4,
            F=2,
            S=1,
            Np=16,
            K=32,
            N=14,
            CS=2,
            HD=0,
            sample_rate_hz=250e6,
            datapath={"decimation": 4},
            xcvr_pll="XCVR_CPLL",
            # 500 MHz * 5 * 1 for 5 Gbps
            xcvr_pll_dividers={"m": 1, "n1": 5, "n2": 1},
            out_clk="XCVR_PROGDIV_CLK",
        ),
        LinkSetup(
            "tx",
            "dac",
            "",
            jesd_class="jesd204b",
            M=4,
            L=4,
            F=2,
            S=1,
            Np=16,
            K=32,
            N=16,
            HD=0,
            sample_rate_hz=500e6,
            datapath={"interpolation": 2},
            xcvr_pll="XCVR_QPLL",
            xcvr_pll_dividers=_DAQ2_DIVIDERS["XCVR_QPLL"],
            out_clk="XCVR_PROGDIV_CLK",
            mode_hint={"DualLink": False},
        ),
    ),
    clock_attrs=_DAQ2_CLOCK,
    fpga_attrs={"qpll_clkout_rate": 2},
    sysref=_DAQ2_SYSREF,
    deviations=(_DAQ2_LINK_CLOCK,),
)


register(
    BoardSpec(
        name="daq2",
        title="AD-FMCDAQ2-EBZ",
        aliases=("fmcdaq2", "ad-fmcdaq2-ebz"),
        hdl_project="daq2",
        converters=(
            ConverterSlot("adc", "ad9680"),
            ConverterSlot("dac", "ad9144"),
        ),
        clock=ClockNode("clk0", "ad9523_1", vcxo_hz=125e6),
        carriers={
            # zcu102 (GTHE4): RX on the CPLL, TX on QPLL0, link clocks from
            # the programmable divider. util_adxcvr builds the QPLL with
            # QPLL0CLKOUT_RATE "HALF" (qpll_clkout_rate 2).
            "zcu102": (
                _daq2(
                    "XCVR_CPLL",
                    "XCVR_QPLL",
                    "XCVR_PROGDIV_CLK",
                    qpll_clkout_rate=2,
                ),
                _DAQ2_M4_L4,
            ),
            # zc706 (GTXE2): one QPLL serves both directions, link clocks
            # are the reference clock divided by two.
            "zc706": (_daq2("XCVR_QPLL", "XCVR_QPLL", "XCVR_REFCLK_DIV2"),),
        },
    )
)

# AD9528 PLL2 as the Linux driver sets it from adi,vcxo-freq (100 MHz) and
# adi,pll2-m1-frequency (1233333333 Hz): ad9528_calc_dividers,
# drivers/iio/frequency/ad9528.c:695-744. M1 is the first of 3, 4, 5 that
# puts the VCO in its range (3), and N2/R1 is the best rational for
# 1233333/100000 (37/3) without the doubler. The VCO runs at
# 100 MHz * 37 * 3 / 3 = 3700 MHz.
_DAQ3_CLOCK = {"m1": 3, "n2": 37, "r1": 3, "use_vcxo_double": False}

_DAQ3_RATE = Fraction(3_700_000_000, 3)

# SYSREF comes from the generator of the AD9528. The driver takes the LMFC of
# the links that lead to the clock chip and sets the K divider from it when
# they start. In both trees only the RX transceiver names the clock chip in
# jesd204-inputs (zynqmp-zcu102-rev10-fmcdaq3.dts:121,
# zynq-zc706-adv7511-fmcdaq3.dts:135). The TX link has the same LMFC.
_DAQ3_SYSREF = SysrefPolicy(
    "ad9528",
    {
        "vcxo_hz": 100_000_000,
        "m1": 3,
        "n2": 37,
        "r1": 3,
        "doubler": False,
        "links": ("rx",),
    },
)

_DAQ3_LINK_CLOCK = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "the link clock of both links is the transceiver output clock"
    " (projects/daq3/common/daq3_bd.tcl:171,199 at HDL 4840c81f2:"
    " util_daq3_xcvr/tx_out_clk_0 and rx_out_clk_0 drive link_clk), so the"
    " transceiver reference (daq3_bd.tcl:160-161), 616.67 MHz, need not"
    " equal it, 308.33 MHz",
)

_DAQ3_ZC706_PART = Deviation(
    "fpga.speed_grade",
    -3,
    "the project is implemented for xc7z045ffg900-3"
    " (projects/daq3/zc706/system_project.tcl:79-80 at HDL 4840c81f2). The"
    " QPLL of a -2 part ends at 10.3125 GHz, and the device tree raises"
    " that limit of the driver to 12.33334 GHz"
    " (zynq-zc706-adv7511-fmcdaq3.dts:129,152, adi,vco1-max-khz)",
)


# Dividers of the transceiver PLL that the Linux driver finds first for the
# 616.67 MHz reference and 12.33 Gbps
# (drivers/iio/jesd204/xilinx_transceiver.c:397-417,535-564). M is 2: it
# compares 616667 kHz / M with 12333333 kHz / 20 or 40 in whole numbers, and
# with M 1 these are 616667 and 616666.
_DAQ3_DIVIDERS = {
    "XCVR_CPLL": {"m": 2, "n1": 5, "n2": 4},
    "XCVR_QPLL": {"m": 2, "n": 40},
}


def _daq3(
    rx_pll: str,
    tx_pll: str,
    out_clk: str,
    deviations: tuple[Deviation, ...] = (),
    **pins: object,
) -> Variant:
    """Both daq3 converters at 1233.33 MSPS over four 12.33 Gbps lanes.

    Args:
        rx_pll: Transceiver PLL of the AD9680 link.
        tx_pll: Transceiver PLL of the AD9152 link.
        out_clk: Output clock select of both links.
        deviations: What the carrier's HDL does further.
        pins: FPGA attributes the carrier's HDL fixes.

    Returns:
        Variant: The ``default`` variant of a carrier.
    """
    framing = {
        "jesd_class": "jesd204b",
        "M": 2,
        "L": 4,
        "F": 1,
        "S": 1,
        "Np": 16,
        "K": 32,
        "HD": 1,
        "sample_rate_hz": _DAQ3_RATE,
        "out_clk": out_clk,
    }
    return Variant(
        "default",
        (
            LinkSetup(
                "rx",
                "adc",
                "",
                N=14,
                CS=2,
                datapath={"decimation": 1},
                xcvr_pll=rx_pll,
                xcvr_pll_dividers=_DAQ3_DIVIDERS[rx_pll],
                **framing,
            ),
            LinkSetup(
                "tx",
                "dac",
                "",
                N=16,
                datapath={"interpolation": 1},
                xcvr_pll=tx_pll,
                xcvr_pll_dividers=_DAQ3_DIVIDERS[tx_pll],
                **framing,
            ),
        ),
        clock_attrs=_DAQ3_CLOCK,
        fpga_attrs=pins,
        sysref=_DAQ3_SYSREF,
        deviations=(_DAQ3_LINK_CLOCK, *deviations),
    )


register(
    BoardSpec(
        name="daq3",
        title="AD-FMCDAQ3-EBZ",
        aliases=("fmcdaq3", "ad-fmcdaq3-ebz"),
        hdl_project="daq3",
        converters=(
            ConverterSlot("adc", "ad9680"),
            ConverterSlot("dac", "ad9152"),
        ),
        clock=ClockNode("clk0", "ad9528", vcxo_hz=100e6),
        carriers={
            # zcu102 (GTHE4): as on daq2, RX on the CPLL and TX on QPLL0
            # with QPLL0CLKOUT_RATE "HALF" (qpll_clkout_rate 2)
            "zcu102": (
                _daq3(
                    "XCVR_CPLL",
                    "XCVR_QPLL",
                    "XCVR_PROGDIV_CLK",
                    qpll_clkout_rate=2,
                ),
            ),
            # zc706 (GTXE2): one QPLL serves both directions
            "zc706": (
                _daq3(
                    "XCVR_QPLL",
                    "XCVR_QPLL",
                    "XCVR_REFCLK_DIV2",
                    (_DAQ3_ZC706_PART,),
                ),
            ),
        },
    )
)
