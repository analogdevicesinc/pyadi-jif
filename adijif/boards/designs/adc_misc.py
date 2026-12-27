"""Designs of the remaining converter boards.

AD9083, AD9695, AD6676 and AD-FMCOMMS11-EBZ.

All variants are ``blocked``: adijif has none of the converters yet. The
blockers of a preset say what else is missing.

Three of the boards have no clock chip that Linux configures:

- ad9695_fmc is clocked by an external AD-SYNCHRONA14-EBZ, and its device
  tree states three rates. The clock is declared as the HMC7044 of the
  Synchrona. Its VCXO (100 MHz or 122.88 MHz) and its channels are not
  stated by any source, so no rate into the chip is entered;
- ad6676evb has a 200 MHz oscillator, which the converter and the
  transceivers share. The FPGA makes SYSREF;
- fmcomms11 has a 122.88 MHz oscillator into an ADF4355-2, which makes the
  clock of the DAC and, through an HMC361 divider, that of the ADC. The ADC
  makes the transceiver reference. Both links are subclass 0.

The oscillators are declared as the part ``fixed_clock``, which adijif does
not have yet.
"""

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


def _reference_apart(reason: str) -> Deviation:
    """Take the transceiver reference off the link clock.

    Args:
        reason: Why the two are not one rate, with the source.

    Returns:
        Deviation: The FPGA setting that allows it.
    """
    return Deviation("fpga.ref_clock_constraint", "Unconstrained", reason)


def _device_clock_inside(reason: str) -> Deviation:
    """Take the device clock from the transceivers.

    The FPGA model otherwise asks the clock chip for it. On a board with no
    more than an oscillator nothing makes that clock.

    Args:
        reason: What clocks the link and transport layers, with the source.

    Returns:
        Deviation: The FPGA setting that says so.
    """
    return Deviation("fpga.device_clock_source", "link_clock", reason)


# The converter has a PLL for its sample clock: 250 MHz in, 2 GHz out. The
# numbers of the AD9528 are those its driver works out from the M1 output
# rate (drivers/iio/frequency/ad9528.c:695-744 at Linux 4b2e305bc496).
_AD9083 = Variant(
    "default",
    links=(
        LinkSetup(
            "rx",
            "adc",
            "",
            jesd_class="jesd204b",
            sample_rate_hz=125e6,
            M=16,
            L=4,
            F=8,
            S=1,
            K=32,
            N=16,
            Np=16,
            CS=0,
            HD=1,
            subclass=0,
            datapath={"decimation": 16},
            xcvr_pll="XCVR_QPLL",
            out_clk="XCVR_REFCLK_DIV2",
        ),
    ),
    clock_attrs={"m1": 4, "n2": 10, "r1": 1},
    # The link asks for no SYSREF. The driver of the AD9528 sets its
    # generator up all the same and takes the rate of the link into account
    # (drivers/iio/frequency/ad9528.c:1311-1330), and the FPGA takes the
    # result. The limit: adi-ad9083-fmc-ebz.dtsi:45
    sysref=SysrefPolicy(
        "ad9528",
        {
            "vcxo_hz": 100_000_000,
            "m1": 4,
            "n2": 10,
            "r1": 1,
            "max_sysref_hz": 400_000,
        },
    ),
    deviations=(
        _reference_apart(
            "the link clock is the transceiver output clock"
            " (projects/ad9083_evb/common/ad9083_evb_bd.tcl:112-114 at HDL"
            " 4840c81f2), half of the 500 MHz reference, and the device"
            " clock comes from another output of the AD9528"
        ),
    ),
)

register(
    BoardSpec(
        name="ad9083_evb",
        title="AD9083-FMC-EBZ",
        aliases=("ad9083", "ad9083-fmc-ebz"),
        hdl_project="ad9083_evb",
        converters=(ConverterSlot("adc", "ad9083"),),
        clock=ClockNode("ad9528", "ad9528", vcxo_hz=100e6),
        carriers={"zcu102": (_AD9083,)},
    )
)

# One output of the Synchrona is the transceiver reference and the device
# clock: projects/ad9695_fmc/zcu102/system_top.v:106-120 at HDL 4840c81f2
_AD9695 = Variant(
    "default",
    links=(
        LinkSetup(
            "rx",
            "adc",
            "",
            jesd_class="jesd204b",
            sample_rate_hz=1300e6,
            M=2,
            L=4,
            F=1,
            S=1,
            K=32,
            N=16,
            Np=16,
            CS=0,
            datapath={"decimation": 1},
            xcvr_pll="XCVR_QPLL",
            out_clk="XCVR_REFCLK",
        ),
    ),
    shared=(("rx.fpga-ref", "rx.fpga-link"),),
    # The device tree states the rate and not how the Synchrona makes it
    sysref=SysrefPolicy("dt_divider", {"parent_hz": 5_078_125, "divider": 1}),
)

register(
    BoardSpec(
        name="ad9695_fmc",
        title="AD9695 evaluation board",
        aliases=("ad9695",),
        hdl_project="ad9695_fmc",
        converters=(ConverterSlot("adc", "ad9695"),),
        clock=ClockNode("synchrona", "hmc7044"),
        carriers={"zcu102": (_AD9695,)},
        notes="clock chip of the external AD-SYNCHRONA14-EBZ; VCXO not entered",
    )
)

# The converter makes its 3.2 GHz sample clock from the 200 MHz with a PLL
# of its own.
_AD6676 = Variant(
    "default",
    links=(
        LinkSetup(
            "rx",
            "adc",
            "",
            jesd_class="jesd204b",
            sample_rate_hz=200e6,
            M=2,
            L=2,
            F=2,
            S=1,
            K=16,
            N=16,
            Np=16,
            datapath={"decimation": 16},
            xcvr_pll="XCVR_CPLL",
            out_clk="XCVR_REFCLK_DIV2",
        ),
    ),
    shared=(("adc.device-clock", "rx.fpga-ref"),),
    deviations=(
        _reference_apart(
            "the link clock is the transceiver output clock"
            " (projects/ad6676evb/common/ad6676evb_bd.tcl:83-85 at HDL"
            " 4840c81f2), half of the 200 MHz reference"
        ),
        _device_clock_inside(
            "one transceiver output clock of 100 MHz runs the link and the"
            " transport layer (projects/ad6676evb/common/ad6676evb_bd.tcl:"
            "83-85 at HDL 4840c81f2, arch/arm/boot/dts/xilinx/"
            "zynq-zc706-adv7511-ad6676-fmc.dts:113 at Linux 4b2e305bc496)"
        ),
    ),
)

register(
    BoardSpec(
        name="ad6676evb",
        title="AD6676-EBZ",
        aliases=("ad6676", "ad6676-ebz"),
        hdl_project="ad6676evb",
        converters=(ConverterSlot("adc", "ad6676"),),
        clock=ClockNode("osc", "fixed_clock", vcxo_hz=200e6),
        carriers={"zc706": (_AD6676,)},
    )
)

_FMCOMMS11 = Variant(
    "default",
    links=(
        LinkSetup(
            "rx",
            "adc",
            "",
            jesd_class="jesd204b",
            sample_rate_hz=1966.08e6,
            M=1,
            L=8,
            F=1,
            S=4,
            K=32,
            N=16,
            Np=16,
            subclass=0,
            datapath={"decimation": 1},
            xcvr_pll="XCVR_CPLL",
            out_clk="XCVR_OUTCLK_PMA",
        ),
        LinkSetup(
            "tx",
            "dac",
            "",
            jesd_class="jesd204b",
            sample_rate_hz=1966.08e6,
            M=2,
            L=8,
            F=1,
            S=2,
            K=32,
            N=16,
            Np=16,
            CS=0,
            HD=1,
            subclass=0,
            datapath={"interpolation": 2},
            xcvr_pll="XCVR_QPLL",
            out_clk="XCVR_OUTCLK_PMA",
        ),
    ),
    shared=(("rx.fpga-ref", "tx.fpga-ref"),),
    deviations=(
        _reference_apart(
            "the link clock of each link is the output clock of its"
            " transceivers (projects/fmcomms11/common/fmcomms11_bd.tcl:"
            "153-154,182-183 at HDL 4840c81f2). They run at 122.88 MHz and"
            " 245.76 MHz from one 491.52 MHz reference"
        ),
        _device_clock_inside(
            "the same two transceiver output clocks run the transport layers"
            " (projects/fmcomms11/common/fmcomms11_bd.tcl:153-154,182-183 at"
            " HDL 4840c81f2, arch/arm/boot/dts/xilinx/"
            "zynq-zc706-adv7511-fmcomms11.dts:83,108 at Linux 4b2e305bc496)"
        ),
    ),
)

register(
    BoardSpec(
        name="fmcomms11",
        title="AD-FMCOMMS11-EBZ",
        aliases=("ad-fmcomms11-ebz",),
        hdl_project="fmcomms11",
        converters=(
            ConverterSlot("adc", "ad9625"),
            ConverterSlot("dac", "ad9162"),
        ),
        clock=ClockNode("ref", "fixed_clock", vcxo_hz=122.88e6),
        plls=(
            PllNode(
                "adf4355",
                "adf4355",
                "inline",
                ref="vcxo",
                drives=("adc", "dac"),
            ),
        ),
        upstream=(ClockNode("hmc361", "hmc361"),),
        carriers={"zc706": (_FMCOMMS11,)},
        notes=(
            "the PLL is an ADF4355-2. The HMC361 halves its output for the"
            " ADC and is a fixed divider"
        ),
    )
)
