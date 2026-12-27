"""Designs of the AD9371 family boards: ADRV9371 and ADRV9375.

One board entry covers both products: they share the HDL project and the
BOOT.BIN, and differ in the transceiver (AD9371 or AD9375). The variants
are named after the product; the one for the AD9375 states its part with
``Variant.converters``.

The transceiver has three links: the main receiver (``rx``), the
observation receiver (``orx``) and the transmitter (``tx``). An AD9528 with
a 122.88 MHz VCXO makes four clocks:

- the device clock of the transceiver;
- one clock for the FPGA. It is the reference of all transceivers and the
  input of three clock generators, one per link. Each makes the link clock
  and the device clock of its link (projects/adrv9371x/common/
  adrv9371x_bd.tcl:237-239,244-246,254-256 at HDL 4840c81f2). All lanes run
  at 4.9152 Gbps, so all of these have the same rate (lane rate / 40);
- one SYSREF for the transceiver and one for the FPGA.

The chip sends the samples of both receivers as 16 bits without control
bits, and takes those of the transmitter as 14 bits with 2 control bits. The
AD9371 model has 14 and 2 for all links, so the ADRV9371 variant can only
state that; its Kuiper entries are blocked on it. The ADRV9375 variant
states what the chip does.
"""

from adijif.boards.registry import register
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    LinkSetup,
    SysrefPolicy,
    Variant,
)

_VCXO_HZ = 122_880_000

# adi,pll2-vco-div-m1, adi,pll2-n2-div and adi,pll2-r1-div. There is no
# adi,pll2-freq-doubler-enable. VCO 3686.4 MHz, 1228.8 MHz after M1.
_AD9528 = {"m1": 3, "n2": 10, "r1": 1, "use_vcxo_double": False}

# The multiframe clocks are 7.68, 3.84 and 7.68 MHz. The driver halves the
# 3.84 MHz they have in common until it is not above the limit of the tree
# (78125 Hz): 60 kHz.
_SYSREF = SysrefPolicy(
    "ad9528",
    {
        "vcxo_hz": _VCXO_HZ,
        "m1": 3,
        "n2": 10,
        "r1": 1,
        "max_sysref_hz": 78125,
        # jesd204-link-ids: DEFRAMER_LINK_TX FRAMER_LINK_RX FRAMER_LINK_ORX
        "links": ("tx", "rx", "orx"),
    },
)

_SHARED = (
    ("rx.sysref", "orx.sysref", "tx.sysref"),
    ("rx.fpga-ref", "orx.fpga-ref", "tx.fpga-ref"),
)


def _variant(name: str, part: str) -> Variant:
    """The one configuration the release ships, for either product.

    Args:
        name: Variant name.
        part: Transceiver.

    Returns:
        Variant: The variant.
    """
    # N and CS of the receivers. Change the first pair to the second once the
    # mode tables of the AD9371 model have it.
    receive = {"N": 14, "CS": 2} if part == "ad9371" else {"N": 16, "CS": 0}
    common = {
        "slot": "trx",
        "jesd_class": "jesd204b",
        "S": 1,
        "Np": 16,
        "K": 32,
        "HD": 0,
        "out_clk": "XCVR_REFCLK",
        "device_clock": "fabric",
    }
    return Variant(
        name,
        (
            LinkSetup(
                "rx",
                path="adc",
                M=4,
                L=2,
                F=4,
                sample_rate_hz=122.88e6,
                datapath={"decimation": 10},
                xcvr_pll="XCVR_CPLL",
                **receive,
                **common,
            ),
            LinkSetup(
                "orx",
                path="obs",
                M=2,
                L=2,
                F=2,
                sample_rate_hz=245.76e6,
                datapath={"decimation": 5},
                xcvr_pll="XCVR_CPLL",
                **receive,
                **common,
            ),
            LinkSetup(
                "tx",
                path="dac",
                M=4,
                L=4,
                F=2,
                N=14,
                CS=2,
                sample_rate_hz=245.76e6,
                datapath={"interpolation": 2},
                xcvr_pll="XCVR_QPLL",
                **common,
            ),
        ),
        clock_attrs=_AD9528,
        shared=_SHARED,
        sysref=_SYSREF,
        converters=(ConverterSlot("trx", part),),
    )


_VARIANTS = (_variant("adrv9371", "ad9371"), _variant("adrv9375", "ad9375"))

register(
    BoardSpec(
        name="adrv9371x",
        title="ADRV9371-W/PCBZ, ADRV9375-W/PCBZ",
        aliases=(
            "adrv937x",
            "adrv9371",
            "adrv9375",
            "adrv9371-w-pcbz",
            "adrv9375-w-pcbz",
        ),
        hdl_project="adrv9371x",
        converters=(ConverterSlot("trx", "ad9371"),),
        clock=ClockNode("ad9528", "ad9528", vcxo_hz=_VCXO_HZ),
        # The trees of the two carriers include the same settings
        carriers={"zcu102": _VARIANTS, "zc706": _VARIANTS},
    )
)
