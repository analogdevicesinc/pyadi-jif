"""Designs of the ADRV9025 family boards: the ADRV9025 evaluation board.

The HDL project of the board is ``adrv9026``. The variants are the three
configurations the release ships. The device tree names a profile, and the
profile holds the framing and the sample rates:

- ``default``: receiver (``rx``) and transmitter (``tx``), 8B10B;
- ``nls``: also the observation receiver (``orx``), on lanes of its own.
  The receiver has half the lanes and half the rate;
- ``jesd204c``: the three links in 64B66B at 16.22016 Gbps.

An AD9528 with a 122.88 MHz VCXO makes the clocks:

- the device clock of the transceiver, 245.76 MHz;
- the reference of all transceivers of the FPGA;
- CORE_CLK, 245.76 MHz: the input of one clock generator per link in the
  FPGA, which makes the device clock of that link;
- one SYSREF for the transceiver and one for the FPGA.

The link clock of a link is the output clock of the transceiver, not that of
the clock generator (``projects/adrv9026/common/adrv9026_bd.tcl:314-340`` at
HDL 4840c81f2: ``ad_xcvrcon`` gets a device clock and no link clock), so the
output clock select ties the transceiver reference to it.
"""

from adijif.boards.registry import register
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    LinkSetup,
    ProfileRef,
    SysrefPolicy,
    Variant,
)

_VCXO_HZ = 122_880_000

# adi,pll2-vco-div-m1, adi,pll2-n2-div, adi,pll2-r1-div and
# adi,pll2-freq-doubler-enable. VCO 3932.16 MHz, 983.04 MHz after M1.
_AD9528 = {"m1": 4, "n2": 4, "r1": 1, "use_vcxo_double": True}

_JESD204C_REFERENCE = Deviation(
    "fpga.ref_clock_constraint",
    "Unconstrained",
    "the transceivers run from 491.52 MHz"
    " (zynqmp-zcu102-rev10-adrv9025-jesd204c.dts:47-49), twice the link"
    " clock (lane rate / 66). The link clock is the output clock of the"
    " transceiver divided by two (projects/scripts/adi_board.tcl:393-401 at"
    " HDL 4840c81f2)",
)


def _variant(
    name: str,
    profile: ProfileRef,
    links: dict[str, dict[str, object]],
    jesd_class: str = "jesd204b",
    deviations: tuple[Deviation, ...] = (),
) -> Variant:
    """One of the shipped configurations.

    Args:
        name: Variant name.
        profile: Profile the driver loads.
        links: What differs per link: framing, sample rate, transceiver PLL.
        jesd_class: JESD204 class of all links.
        deviations: Deviations of the variant.

    Returns:
        Variant: The variant.
    """
    paths = {"rx": "adc", "orx": "obs", "tx": "dac"}
    # deframer 0 starts first, then framer 0 and framer 1
    order = tuple(link for link in ("tx", "rx", "orx") if link in links)
    emb = {link: values["E"] for link, values in links.items() if "E" in values}
    params: dict[str, object] = {
        "vcxo_hz": _VCXO_HZ,
        "m1": 4,
        "n2": 4,
        "r1": 1,
        "doubler": True,
        "desired_sysref_hz": 1_920_000,
        "links": order,
    }
    if emb:
        params["multiblocks_in_emb"] = emb
    # CORE_CLK serves the links whose clock generator divides by one: their
    # device clock is that of the clock chip. A link with 8 octets per frame
    # in 8B10B has half of it, which only the clock generator makes.
    halved = {
        link
        for link, values in links.items()
        if jesd_class == "jesd204b" and values["F"] == 8
    }
    core = tuple(f"{link}.fpga-link" for link in links if link not in halved)
    shared = [
        tuple(f"{link}.sysref" for link in links),
        tuple(f"{link}.fpga-ref" for link in links),
    ]
    if len(core) > 1:
        shared.append(core)
    return Variant(
        name,
        tuple(
            # The transceiver is not given HD and no source states it, so it
            # is left to the mode table
            LinkSetup(
                link,
                "trx",
                paths[link],
                jesd_class=jesd_class,
                S=1,
                Np=16,
                N=16,
                CS=0,
                out_clk="XCVR_REFCLK",
                device_clock="fabric" if link in halved else "external",
                link_clock="out_clk",
                **{key: item for key, item in values.items() if key != "E"},
            )
            for link, values in links.items()
        ),
        clock_attrs=_AD9528,
        shared=tuple(shared),
        sysref=SysrefPolicy("ad9528", params),
        deviations=deviations,
        profile=profile,
    )


_VARIANTS = (
    _variant(
        "default",
        ProfileRef(
            "ActiveUseCase.profile",
            "0be37c021d455193f5ad75511e74ebc3154aba7ccfa684265ac2f655532d1729",
            "firmware/ActiveUseCase.profile at Linux 4b2e305bc496",
        ),
        {
            "rx": {
                "M": 8,
                "L": 4,
                "F": 4,
                "K": 32,
                "sample_rate_hz": 245.76e6,
                "xcvr_pll": "XCVR_CPLL",
            },
            "tx": {
                "M": 8,
                "L": 4,
                "F": 4,
                "K": 32,
                "sample_rate_hz": 245.76e6,
                "xcvr_pll": "XCVR_QPLL",
            },
        },
    ),
    _variant(
        "nls",
        ProfileRef(
            "ActiveUseCase_NLS.profile",
            "f6370e428272aa0b108f283b2f74c50dc26873f2086d601c5c069d0bea0a5124",
            "firmware/ActiveUseCase_NLS.profile at Linux 4b2e305bc496",
        ),
        {
            "rx": {
                "M": 8,
                "L": 2,
                "F": 8,
                "K": 32,
                "sample_rate_hz": 122.88e6,
                "xcvr_pll": "XCVR_CPLL",
            },
            "orx": {
                "M": 4,
                "L": 2,
                "F": 4,
                "K": 32,
                "sample_rate_hz": 245.76e6,
                "xcvr_pll": "XCVR_CPLL",
            },
            "tx": {
                "M": 8,
                "L": 4,
                "F": 4,
                "K": 32,
                "sample_rate_hz": 245.76e6,
                "xcvr_pll": "XCVR_QPLL",
            },
        },
    ),
    _variant(
        "jesd204c",
        ProfileRef(
            "ActiveUseCase_204C.profile",
            "322ff7f799c7821503b73b0b0e025c4f0bffb3208d29c6489e946602b7259b7f",
            "firmware/ActiveUseCase_204C.profile at Linux 4b2e305bc496",
        ),
        {
            "rx": {
                "M": 8,
                "L": 2,
                "F": 8,
                "K": 32,
                "E": 1,
                "sample_rate_hz": 245.76e6,
                "xcvr_pll": "XCVR_QPLL",
            },
            "orx": {
                "M": 4,
                "L": 2,
                "F": 4,
                "K": 64,
                "E": 1,
                "sample_rate_hz": 491.52e6,
                "xcvr_pll": "XCVR_QPLL",
            },
            "tx": {
                "M": 8,
                "L": 4,
                "F": 4,
                "K": 64,
                "E": 1,
                "sample_rate_hz": 491.52e6,
                "xcvr_pll": "XCVR_QPLL",
            },
        },
        jesd_class="jesd204c",
        deviations=(_JESD204C_REFERENCE,),
    ),
)

register(
    BoardSpec(
        name="adrv9025",
        title="ADRV9025 evaluation board",
        aliases=("adrv9026",),
        hdl_project="adrv9026",
        converters=(ConverterSlot("trx", "adrv9025"),),
        clock=ClockNode("ad9528", "ad9528", vcxo_hz=_VCXO_HZ),
        carriers={"zcu102": _VARIANTS},
    )
)
