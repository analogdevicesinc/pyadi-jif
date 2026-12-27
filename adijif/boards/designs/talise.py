"""Designs of the ADRV9009 family boards.

ADRV9009, ADRV9008-1, ADRV9008-2, AD-FMCOMMS8-EBZ and the ADRV9009-ZU11EG
system on module.

A transceiver has up to three links: the main receiver (framer A, ``rx``),
the observation receiver (framer B, ``orx``) and the transmitter
(deframer A, ``tx``). The device tree holds one profile per chip, which
sets the rates and the filters; the driver takes the framing of the main
links from it.

The single-chip boards take their clocks from an AD9528. One output of it
is the reference of all transceivers and of the clock generators in the
fabric that make the link clocks.

FMCOMMS8 holds two ADRV9009 and an HMC7044. The system on module holds two
ADRV9009 and an HMC7044 as well, and sits on the ADRV2CRR-FMC carrier,
which has an HMC7044 of its own, a second one for the outside (``ext``) and
an AD9545. With FMCOMMS8 fitted there are four ADRV9009, and its HMC7044
clocks two of them the way the one of the module clocks the other two. All
chips of such a board share one FPGA link per direction. A slot states the
link of one chip and how many chips there are.

Every variant states what the release selects, and every preset is
``blocked``: adijif has no model of the observation link, of the ADRV9008,
of several chips on one link, and lacks two of the carriers. The blockers
of a preset say what it waits for.
"""

import dataclasses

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

_VCXO = 122_880_000
_PLL2 = 2_949_120_000

# drivers/iio/adc/adrv9009.c:5682-5710 and talise_jesd204.c:649,793,1036 at
# Linux 4b2e305bc496: whole 16-bit samples, no control bits, no high density
_COMMON = {
    "jesd_class": "jesd204b",
    "K": 32,
    "Np": 16,
    "N": 16,
    "CS": 0,
    "HD": 0,
}

_RX = {"M": 4, "L": 2, "F": 4, "S": 1}
_TX = {"M": 4, "L": 4, "F": 2, "S": 1}
# The profiles of FMCOMMS8 and of the module put two samples in a frame of
# the observation link, those of the single-chip boards one
_ORX = {"M": 2, "L": 2, "F": 2, "S": 1}
_ORX_LONG = {"M": 2, "L": 2, "F": 4, "S": 2}


def _links(
    names: tuple[str, ...],
    rate_hz: float,
    filters: int,
    orx: dict[str, int],
    plls: dict[str, str] | None,
    **clocks: str,
) -> tuple[LinkSetup, ...]:
    """Links of one transceiver.

    Args:
        names: The links the part has.
        rate_hz: Sample rate, the same on all links of a tree.
        filters: Decimation of the receivers and interpolation of the
            transmitter, all stages together.
        orx: Framing of the observation link.
        plls: Transceiver PLL by link name. ``None`` on an Intel carrier,
            which has nothing to select.
        clocks: Where the clocks of the links come from: ``device_clock``
            and ``link_clock`` of :class:`LinkSetup`.

    Returns:
        tuple[LinkSetup, ...]: The links.
    """
    kinds = {
        "rx": ("adc", _RX, "decimation"),
        "orx": ("obs", orx, "decimation"),
        "tx": ("dac", _TX, "interpolation"),
    }
    found = []
    for name in names:
        path, framing, stage = kinds[name]
        # An ADRV9008-1 has one link, as the other single-link parts
        if names == ("rx",):
            path = ""
        found.append(
            LinkSetup(
                name,
                "trx",
                path,
                sample_rate_hz=rate_hz,
                datapath={stage: filters},
                xcvr_pll=plls[name] if plls else None,
                out_clk="XCVR_REFCLK" if plls else None,
                **clocks,
                **framing,
                **_COMMON,
            )
        )
    return tuple(found)


def _together(names: tuple[str, ...], kind: str) -> tuple[str, ...]:
    """Roles of one kind that one output serves.

    Args:
        names: Link names.
        kind: Role kind.

    Returns:
        tuple[str, ...]: One role per link.
    """
    return tuple(f"{name}.{kind}" for name in names)


# --- ADRV9009, ADRV9008-1 and ADRV9008-2 on an AD9528

# The default rule of the FPGA model makes the transceiver reference the link
# clock. In this HDL project a clock generator in the fabric makes the link
# clock and the device clock of a link, one clock, from the same clock chip
# output, so the reference is free.
_CLKGEN = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "a clock generator in the fabric makes each link clock"
    " (projects/adrv9009/common/adrv9009_bd.tcl:247-257,263-264,288,296-298,"
    "319 at HDL 4840c81f2), so the transceiver reference need not equal it",
)


def _ad9528() -> ClockNode:
    """The clock chip of the single-chip boards.

    Returns:
        ClockNode: An AD9528 on its VCXO.
    """
    return ClockNode("ad9528", "ad9528", vcxo_hz=_VCXO)


def _on_ad9528(
    names: tuple[str, ...],
    rate_hz: float,
    filters: int,
    plls: dict[str, str],
) -> tuple[Variant, ...]:
    """The one variant of a single-chip board on a carrier.

    Args:
        names: The links the part has.
        rate_hz: Sample rate of every link.
        filters: Decimation and interpolation.
        plls: Transceiver PLL by link name.

    Returns:
        tuple[Variant, ...]: The variant.
    """
    shared = ()
    if len(names) > 1:
        # DEV_SYSREF and FMC_CLK
        shared = (_together(names, "sysref"), _together(names, "fpga-ref"))
    return (
        Variant(
            "default",
            links=_links(
                names, rate_hz, filters, _ORX, plls, device_clock="fabric"
            ),
            clock_attrs={"m1": 3, "n2": 10, "r1": 1},
            shared=shared,
            # The trees set no limit: adi-adrv9009.dtsi has none of the
            # adi,jesd204-*-sysref-frequency-hz properties
            sysref=SysrefPolicy(
                "ad9528", {"vcxo_hz": _VCXO, "m1": 3, "n2": 10, "r1": 1}
            ),
            deviations=(_CLKGEN,),
        ),
    )


_ALL = ("rx", "orx", "tx")
_TX_OBS = ("orx", "tx")

register(
    BoardSpec(
        name="adrv9009",
        title="ADRV9009-W/PCBZ",
        aliases=("adrv9009-w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9009"),),
        clock=_ad9528(),
        carriers={
            "zcu102": _on_ad9528(
                _ALL,
                245.76e6,
                8,
                {"rx": "XCVR_CPLL", "orx": "XCVR_CPLL", "tx": "XCVR_QPLL"},
            ),
            # Half the rates. All links run on the one QPLL of the quad.
            "zc706": _on_ad9528(
                _ALL,
                122.88e6,
                16,
                {"rx": "XCVR_QPLL", "orx": "XCVR_QPLL", "tx": "XCVR_QPLL"},
            ),
        },
    )
)

register(
    BoardSpec(
        name="adrv9008_1",
        title="ADRV9008-1W/PCBZ",
        aliases=("adrv9008-1w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9008_1"),),
        clock=_ad9528(),
        carriers={
            "zcu102": _on_ad9528(("rx",), 245.76e6, 8, {"rx": "XCVR_CPLL"}),
            "zc706": _on_ad9528(("rx",), 122.88e6, 16, {"rx": "XCVR_CPLL"}),
        },
        notes="RX only. Shares its BOOT.BIN with adrv9008_2",
    )
)

_ADRV9008_2_PLLS = {"orx": "XCVR_CPLL", "tx": "XCVR_QPLL"}

register(
    BoardSpec(
        name="adrv9008_2",
        title="ADRV9008-2W/PCBZ",
        aliases=("adrv9008-2w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9008_2"),),
        clock=_ad9528(),
        carriers={
            "zcu102": _on_ad9528(_TX_OBS, 245.76e6, 8, _ADRV9008_2_PLLS),
            "zc706": _on_ad9528(_TX_OBS, 122.88e6, 16, _ADRV9008_2_PLLS),
        },
        notes="TX and observation RX. Shares its BOOT.BIN with adrv9008_1",
    )
)

# --- FMCOMMS8 and the ADRV9009-ZU11EG module on an HMC7044


def _on_hmc7044(name: str, lines: str) -> Variant:
    """Variant of a board that clocks its links from an HMC7044.

    Args:
        name: Variant name.
        lines: HDL file and lines that connect the device clocks, or ``""``
            on the Intel carrier.

    Returns:
        Variant: The variant.
    """
    plls = {"rx": "XCVR_CPLL", "orx": "XCVR_CPLL", "tx": "XCVR_QPLL"}
    free = Deviation(
        "fpga.ref_clock_constraint",
        "Unconstrained",
        f"the clock chip makes the link clocks on outputs of their own ({lines}"
        " at HDL 4840c81f2), so the transceiver reference need not equal"
        " them: it is twice the link clock of TX and ORX",
    )
    # ad_xcvrcon gets the device clock as the link clock as well
    clocks = {"link_clock": "device_clock"} if lines else {}
    return Variant(
        name,
        links=_links(
            _ALL, 245.76e6, 8, _ORX_LONG, plls if lines else None, **clocks
        ),
        clock_attrs={"vco_min": _PLL2, "vco_max": _PLL2, "vcxo_doubler": 2},
        # RX has a reference and a device clock of its own
        shared=(
            _together(_ALL, "sysref"),
            _together(_TX_OBS, "fpga-ref"),
            _together(_TX_OBS, "fpga-link"),
        ),
        # The trees set neither a limit nor a wanted rate
        sysref=SysrefPolicy("hmc7044", {"pll2_hz": _PLL2}),
        deviations=(free,) if lines else (),
    )


register(
    BoardSpec(
        name="fmcomms8",
        title="AD-FMCOMMS8-EBZ",
        aliases=("ad-fmcomms8-ebz",),
        hdl_project="fmcomms8",
        converters=(ConverterSlot("trx", "adrv9009", instances=2),),
        clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=_VCXO),
        carriers={
            "zcu102": (
                _on_hmc7044(
                    "default",
                    "projects/fmcomms8/common/fmcomms8_bd.tcl:207,219,259",
                ),
            ),
            "a10soc": (_on_hmc7044("default", ""),),
        },
    )
)


def _on_module(lines: str) -> tuple[Variant, ...]:
    """The three variants of the module: alone, and as one of several.

    The device trees differ in where SYSREF starts and in the clock chip
    for the outside, not in the links or their clocks.

    Args:
        lines: HDL file and lines that connect the device clocks.

    Returns:
        tuple[Variant, ...]: The variants.
    """
    default = _on_hmc7044("default", lines)
    return (
        default,
        *(
            dataclasses.replace(default, name=name, same_as="default")
            for name in ("multisom_primary", "multisom_secondary")
        ),
    )


# Clock chips of the ADRV2CRR-FMC carrier. The first feeds the chips of the
# module and of FMCOMMS8 with 30.72 MHz and passes SYSREF requests on.
_CARRIER_CLOCKS = (
    ClockNode(
        "hmc7044_car",
        "hmc7044",
        vcxo_hz=_VCXO,
        attrs={"vco_min": _PLL2, "vco_max": _PLL2, "vcxo_doubler": 2},
        outputs={
            "CAR_REFCLK_OUT0": 30.72e6,
            "CAR_REFCLK_OUT2": 30.72e6,
            "CAR_SYNC_OUT1": 3.84e6,
            "CAR_SYNC_OUT2": 3.84e6,
            "CAR_REFCLK_OUT3": 30.72e6,
            "CAR_REFCLK_OUT4": 30.72e6,
            "CAR_REFCLK_QSFP": 30.72e6,
            "CAR_REFCLK_SFP": 122.88e6,
        },
    ),
    # Only named: the rates of its SYSREF outputs depend on the device tree,
    # and the secondary trees switch the chip off
    ClockNode("hmc7044_ext", "hmc7044", vcxo_hz=_VCXO),
    # Makes 30.72 MHz from its crystal or a reference from outside
    ClockNode("ad9545", "ad9545", vcxo_hz=49_152_000),
)

_MODULE_BD = "projects/adrv9009zu11eg/common/adrv9009zu11eg_bd.tcl"

register(
    BoardSpec(
        name="adrv9009zu11eg",
        title="ADRV9009-ZU11EG on ADRV2CRR-FMC",
        aliases=("adrv9009-zu11eg", "adrv9009zu11eg_adrv2crr"),
        hdl_project="adrv9009zu11eg",
        converters=(ConverterSlot("trx", "adrv9009", instances=2),),
        clock=ClockNode("hmc7044_som", "hmc7044", vcxo_hz=_VCXO),
        upstream=_CARRIER_CLOCKS,
        carriers={"adrv2crr_fmc": _on_module(f"{_MODULE_BD}:552,565,605")},
    )
)

register(
    BoardSpec(
        name="adrv9009zu11eg_fmcomms8",
        title="ADRV9009-ZU11EG on ADRV2CRR-FMC with AD-FMCOMMS8-EBZ",
        aliases=("adrv9009zu11eg+fmcomms8",),
        hdl_project="adrv9009zu11eg",
        converters=(ConverterSlot("trx", "adrv9009", instances=4),),
        clock=ClockNode("hmc7044_som", "hmc7044", vcxo_hz=_VCXO),
        upstream=(
            ClockNode(
                "hmc7044_fmc", "hmc7044", vcxo_hz=_VCXO, mirrors_clock=True
            ),
            *_CARRIER_CLOCKS,
        ),
        carriers={"adrv2crr_fmc": _on_module(f"{_MODULE_BD}:403,416,484")},
        notes="the device clocks of all four chips come from the module",
    )
)
