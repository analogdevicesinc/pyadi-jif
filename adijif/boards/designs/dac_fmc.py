"""Designs of the DAC evaluation boards.

AD9144, AD9154 and AD9172 on FMC-EBZ. Each board has one link, from the FPGA
to the DAC, and the three share the HDL project ``dac_fmc_ebz``.

The AD9144 and AD9154 boards take their clocks from an AD9516-1. Its PLL is
not used: a 2 GHz signal on the CLK input runs through the channel dividers,
which a register file sets. That rate is the ``vcxo_hz`` of the clock node.
The DAC runs on the 2 GHz itself.

The AD9172 board has an HMC7044 with a 122.88 MHz VCXO. The PLL of the DAC
makes its 11796.48 MHz clock from a 368.64 MHz reference.

adijif has no model of the AD9516, the AD9154 and the AD9172, so every
preset of this family is ``blocked``. The variants state what the release
selects, as the target of those models.
"""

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

# The CLK input of the AD9516-1 (adi-ad9144-fmc-ebz.dtsi:13,30-31 and the same
# lines of adi-ad9154-fmc-ebz.dtsi). The register file sets the SYSREF divider
# to 64 (firmware/ad9144_fmc_ebz_ad9516.stp:57-60). The DAC driver could ask
# for another SYSREF rate, but keeps this one, the LMFC itself
# (drivers/iio/frequency/ad9144.c:433-435).
_AD9516_CLKIN = 2_000_000_000
_AD9516_SYSREF = SysrefPolicy(
    "dt_divider", {"parent_hz": _AD9516_CLKIN, "divider": 64}
)


# The Linux driver finds N 40 with M 1 first for a 250 MHz reference and
# 10 Gbps (drivers/iio/jesd204/xilinx_transceiver.c:535-564)
_AD9516_DIVIDERS = {"m": 1, "n": 40}


def _ad9516_variant(link: LinkSetup) -> Variant:
    """The ``default`` variant of a zcu102 board with an AD9516-1.

    QPLL0 of the zcu102 has QPLL0CLKOUT_RATE "HALF" (qpll_clkout_rate 2).
    The transceiver reference, 250 MHz, is the link clock.

    Args:
        link: The link of the board.

    Returns:
        Variant: The variant.
    """
    return Variant(
        "default",
        (link,),
        fpga_attrs={"qpll_clkout_rate": 2},
        sysref=_AD9516_SYSREF,
    )


register(
    BoardSpec(
        name="ad9144_fmc_ebz",
        title="AD9144-FMC-EBZ",
        aliases=("ad9144",),
        hdl_project="dac_fmc_ebz",
        converters=(ConverterSlot("dac", "ad9144"),),
        clock=ClockNode("ad9516", "ad9516", vcxo_hz=2e9),
        carriers={
            # Link mode 4: two converters over four 10 Gbps lanes
            "zcu102": (
                _ad9516_variant(
                    LinkSetup(
                        "tx",
                        "dac",
                        "",
                        jesd_class="jesd204b",
                        M=2,
                        L=4,
                        F=1,
                        S=1,
                        Np=16,
                        K=32,
                        N=16,
                        HD=1,
                        sample_rate_hz=1e9,
                        datapath={"interpolation": 2},
                        xcvr_pll="XCVR_QPLL",
                        xcvr_pll_dividers=_AD9516_DIVIDERS,
                        out_clk="XCVR_REFCLK",
                        mode_hint={"DualLink": False},
                    )
                ),
            ),
        },
    )
)

register(
    BoardSpec(
        name="ad9154_fmc_ebz",
        title="AD9154-FMC-EBZ",
        aliases=("ad9154",),
        hdl_project="dac_fmc_ebz",
        converters=(ConverterSlot("dac", "ad9154"),),
        clock=ClockNode("ad9516", "ad9516", vcxo_hz=2e9),
        carriers={
            # Link mode 0: four converters over eight 10 Gbps lanes. The
            # Linux driver of the AD9144 drives the AD9154 as well
            "zcu102": (
                _ad9516_variant(
                    LinkSetup(
                        "tx",
                        "dac",
                        "",
                        jesd_class="jesd204b",
                        M=4,
                        L=8,
                        F=1,
                        S=1,
                        Np=16,
                        K=32,
                        N=16,
                        HD=1,
                        sample_rate_hz=1e9,
                        datapath={"interpolation": 2},
                        xcvr_pll="XCVR_QPLL",
                        xcvr_pll_dividers=_AD9516_DIVIDERS,
                        out_clk="XCVR_REFCLK",
                    )
                ),
            ),
        },
    )
)

_AD9172_LINK_CLOCK = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "the link clock is the transceiver output clock"
    " (projects/dac_fmc_ebz/common/dac_fmc_ebz_bd.tcl:101 at HDL 4840c81f2:"
    " util_dac_jesd204_xcvr/tx_out_clk_0 drives link_clk), so the"
    " transceiver reference (dac_fmc_ebz_bd.tcl:86-87), 368.64 MHz, need not"
    " equal it, 184.32 MHz",
)


def _ad9172_mode4(name: str, n: int, **pins: object) -> Variant:
    """Link mode 4: four converters over four 7.3728 Gbps lanes.

    The HMC7044 driver takes twice the 122.88 MHz of the VCXO times 12 for
    the 2949.12 MHz VCO (drivers/iio/frequency/hmc7044.c:1043-1062), and
    sets SYSREF from the LMFC, 11.52 MHz, halved to 2 MHz or less.

    Args:
        name: Variant name.
        n: Feedback divider of the QPLL that the Linux driver finds first
            for the 368.64 MHz reference, with M 1
            (drivers/iio/jesd204/xilinx_transceiver.c:535-564).
        pins: FPGA attributes the carrier's HDL fixes.

    Returns:
        Variant: The variant.
    """
    pll2_hz = 2_949_120_000
    return Variant(
        name,
        (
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
                CS=0,
                HD=1,
                sample_rate_hz=368.64e6,
                # 8 in the main datapaths times 4 in the channels
                datapath={"interpolation": 32},
                xcvr_pll="XCVR_QPLL",
                xcvr_pll_dividers={"m": 1, "n": n},
                out_clk="XCVR_REFCLK_DIV2",
            ),
        ),
        clock_attrs={
            "vco_min": pll2_hz,
            "vco_max": pll2_hz,
            "vcxo_doubler": 2,
        },
        fpga_attrs=pins,
        sysref=SysrefPolicy(
            "hmc7044", {"pll2_hz": pll2_hz, "max_sysref_hz": 2_000_000}
        ),
        deviations=(_AD9172_LINK_CLOCK,),
    )


register(
    BoardSpec(
        name="ad9172_fmc_ebz",
        title="AD9172-FMC-EBZ",
        aliases=("ad9172", "ad9172_fmc"),
        hdl_project="dac_fmc_ebz",
        converters=(
            ConverterSlot(
                "dac", "ad9172", attrs={"clocking_option": "integrated_pll"}
            ),
        ),
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=122.88e6),
        carriers={
            # zcu102 (GTHE4): QPLL0CLKOUT_RATE "HALF" (qpll_clkout_rate 2)
            # and its VCO, 14.7456 GHz, is twice the lane rate. 7.3728 GHz
            # is in the lower band of the GTXE2 of the zc706
            "zcu102": (_ad9172_mode4("mode4", 40, qpll_clkout_rate=2),),
            "zc706": (_ad9172_mode4("default", 20),),
        },
    )
)
