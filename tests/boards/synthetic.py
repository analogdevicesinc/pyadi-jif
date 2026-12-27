"""Invented boards that exercise the shapes real boards come in.

Not boards of a release: no value here is a claim about hardware, and a
citation names a file that does not exist. They exist so that the shared code and the
shared tests meet a nested converter, a PLL node, a second clock chip and
the other hard shapes before a family is entered.

``PRESETS`` holds one preset per case, by name. The static tests of
``test_reference_static.py`` run on each of them next to the Kuiper
entries; the builder tests solve the ones that build.
"""

import dataclasses

from adijif.boards import registry
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    KuiperEntry,
    LinkSetup,
    PllNode,
    Reference,
    RefLink,
    RefOut,
    SysrefPolicy,
    Val,
    Variant,
)

CITE = "synthetic.dts:1"


def val(value, source="dt"):
    """An asserted value of an invented board."""
    return Val(value, source, cite=CITE)


def entry(spec, carrier, variant, reference):
    """Release entry of an invented board (release ``synthetic``)."""
    return KuiperEntry(
        "synthetic",
        "zynqmp",
        spec.name,
        carrier,
        f"synthetic-{spec.name}-{variant}",
        spec.name,
        carrier,
        variant,
        reference,
    )


def preset(spec, carrier, variant="default", reference=None):
    """Preset of an invented board, outside the registry."""
    found = None
    if reference is not None:
        found = entry(spec, carrier, variant, reference)
    return registry.make_preset(spec, carrier, variant, found, "synthetic")


def jesd(jesd_class="jesd204b", subclass=1, **values):
    """JESD values of a reference link, all read from one place."""
    found = {key: val(value) for key, value in values.items()}
    found["subclass"] = val(subclass)
    found["jesd_class"] = val(jesd_class, "hdl")
    return found


def _dividers(pinned):
    """What a reference states of a transceiver PLL with an output at 1."""
    stated = {name: val(value) for name, value in pinned.items()}
    return {**stated, "d": Val(1, "derived")}


def _pll2(n2):
    """PLL2 of an HMC7044 whose driver turns the reference doubler on."""
    return {"vcxo_doubler": val(2), "n2": val(n2), "r2": val(1)}


# --- bench_mxfe: a converter that holds its links in parts (AD9081), two
# --- outputs that each serve both links, and a second clock chip.

_MXFE_JESD = {"M": 8, "L": 4, "F": 4, "S": 1, "Np": 16, "K": 32, "N": 16}
_MXFE_BITS = {"CS": 0, "HD": 0}
_MXFE_LINK = {"jesd_class": "jesd204b", "sample_rate_hz": 250e6}
_MXFE_LINK.update(_MXFE_JESD, **_MXFE_BITS)
# 250 MHz * 40 / 1 = 10 GHz, the first set of the driver on a GTHE4
_MXFE_QPLL = {"m": 1, "n": 40}

BENCH_MXFE = BoardSpec(
    name="bench_mxfe",
    title="Synthetic AD9081 bench",
    converters=(
        ConverterSlot(
            "mxfe",
            "ad9081",
            attrs={"clocking_option": "integrated_pll", "r": 1},
        ),
    ),
    clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
    upstream=(
        # Feeds the clock chip. Solved on its own for its two outputs.
        ClockNode(
            "ext",
            "hmc7044",
            vcxo_hz=122.88e6,
            attrs={"vco_min": 2949.12e6, "vco_max": 2949.12e6},
            outputs={"som_ref": 122.88e6, "aux": 30.72e6},
        ),
    ),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "mxfe",
                        "adc",
                        datapath={
                            "cddc_decimations": [4, 4, 4, 4],
                            "fddc_decimations": [4] * 8,
                            "fddc_enabled": [True] * 8,
                        },
                        xcvr_pll="XCVR_QPLL",
                        out_clk="XCVR_REFCLK",
                        xcvr_pll_dividers=_MXFE_QPLL,
                        **_MXFE_LINK,
                    ),
                    LinkSetup(
                        "tx",
                        "mxfe",
                        "dac",
                        datapath={
                            "cduc_interpolation": 8,
                            "fduc_interpolation": 6,
                            "fduc_enabled": [True] * 8,
                        },
                        xcvr_pll="XCVR_QPLL1",
                        out_clk="XCVR_REFCLK",
                        xcvr_pll_dividers=_MXFE_QPLL,
                        **_MXFE_LINK,
                    ),
                ),
                clock_attrs={"vco_min": 3e9, "vco_max": 3e9, "vcxo_doubler": 2},
                shared=(
                    ("rx.sysref", "tx.sysref"),
                    ("rx.fpga-ref", "tx.fpga-ref"),
                ),
                sysref=SysrefPolicy(
                    "hmc7044",
                    {"pll2_hz": 3_000_000_000, "max_sysref_hz": 2_000_000},
                ),
            ),
        )
    },
)


def _mxfe_link(name, pll, converter):
    return RefLink(
        name,
        jesd=jesd(**_MXFE_JESD, **_MXFE_BITS),
        sample_rate_hz=val(250e6),
        lane_rate_hz=val(10e9, "hdl"),
        xcvr_pll=val(pll),
        out_clk=val("XCVR_REFCLK"),
        # The link's side of the converter, and its transceiver: values
        # with a source that have no field of their own
        converter=converter,
        fpga={
            "vco": val(10e9, "hdl"),
            **_dividers(_MXFE_QPLL),
        },
    )


def _mxfe_out(label, channel, roles, rate, divider, source="dt"):
    return RefOut(
        label, channel, roles, val(rate, source), val(divider), parent="vco"
    )


BENCH_MXFE_REFERENCE = Reference(
    links=(
        _mxfe_link(
            "rx",
            "XCVR_QPLL",
            {
                "converter_clock": val(4e9),
                "cddc.decimations": val([4, 4, 4, 4]),
                "fddc.decimations": val([4] * 8),
            },
        ),
        _mxfe_link("tx", "XCVR_QPLL1", {"converter_clock": val(12e9)}),
    ),
    clock={"vcxo": val(100e6), "vco": val(3e9), **_pll2(15)},
    outputs=(
        _mxfe_out("DEV_REFCLK", 2, ("mxfe.device-clock",), 500e6, 6),
        _mxfe_out("FPGA_REFCLK", 8, ("rx.fpga-ref", "tx.fpga-ref"), 250e6, 12),
        _mxfe_out(
            "SYSREF", 3, ("rx.sysref", "tx.sysref"), 1953125.0, 1536, "runtime"
        ),
        # Outputs of the second chip. Its channels 2 and 3 are not those
        # of the clock chip above.
        RefOut(
            "som_ref", 2, (), val(122.88e6), val(24), parent="vco", chip="ext"
        ),
        RefOut("aux", 3, (), val(30.72e6), val(96), parent="vco", chip="ext"),
    ),
    upstream={"ext": {"vcxo": val(122.88e6), "vco": val(2949.12e6)}},
    # Values of the converter as a whole, by their place in its section of
    # the solved configuration
    converters={
        "mxfe": {
            "clocking_option": val("integrated_pll"),
            # 500 MHz * 8 * 3 is 12 GHz, the first set of the driver
            "pll_config.r": val(1, "runtime"),
            "pll_config.d": val(1, "runtime"),
            "pll_config.m_vco": val(8, "runtime"),
            "pll_config.n_vco": val(3, "runtime"),
            # Both links run at 10 Gbps
            "pll_config.serdes_pll_div": Val(1, "derived"),
        }
    },
    model_only=("rx.fpga-link", "tx.fpga-link"),
    evidence=(CITE,),
)


def bench_mxfe(reference=False):
    """The AD9081 bench, with or without its reference."""
    expected = BENCH_MXFE_REFERENCE if reference else None
    return preset(BENCH_MXFE, "zcu102", reference=expected)


# --- the MxFE bench on a Versal carrier: no source of a release has the
# --- dividers of its transceivers.

VERSAL_FPGA = {
    # 10 Gbps * 2 / 2. 5 GHz and 20 GHz are out of 8 to 16.375 GHz
    "vco": val(10e9, "derived"),
    # 250 MHz * 40
    "sdm_data": val(0, "derived"),
}


def bench_versal(pinned="XCVR_LCPLL", carrier="vck190", fpga=None, **stated):
    """The MxFE bench with 10 Gbps lanes from 250 MHz on a Versal carrier.

    Args:
        pinned: Transceiver PLL the design gives both links.
        carrier: Name of the carrier.
        fpga: Transceiver values of the reference, in place of VERSAL_FPGA.
        stated: Other fields of each link of the reference.
    """
    variant = BENCH_MXFE.carriers["zcu102"][0]
    links = tuple(
        dataclasses.replace(
            link,
            xcvr_pll=pinned,
            out_clk="XCVR_PROGDIV_CLK",
            xcvr_pll_dividers=None,
        )
        for link in variant.links
    )
    variant = dataclasses.replace(variant, links=links)
    spec = dataclasses.replace(BENCH_MXFE, carriers={carrier: (variant,)})
    changed = {
        "xcvr_pll": val("XCVR_LCPLL", "hdl"),
        "out_clk": val("XCVR_PROGDIV_CLK", "hdl"),
        "fpga": VERSAL_FPGA if fpga is None else fpga,
        **stated,
    }
    reference = dataclasses.replace(
        BENCH_MXFE_REFERENCE,
        links=tuple(
            dataclasses.replace(link, **changed)
            for link in BENCH_MXFE_REFERENCE.links
        ),
    )
    return preset(spec, carrier, reference=reference)


# --- bench_new_part: a converter adijif has no model for yet. The preset
# --- is blocked; its reference can be entered and checked all the same.

_NEW_PART_JESD = {"M": 2, "L": 4, "F": 1, "S": 1, "Np": 16, "K": 32, "N": 14}

BENCH_NEW_PART = BoardSpec(
    name="bench_new_part",
    title="Synthetic board with a part that has no model",
    converters=(ConverterSlot("adc", "AD0000"),),
    clock=ClockNode("clk0", "ad9523_1", vcxo_hz=125e6),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "adc",
                        "",
                        jesd_class="jesd204b",
                        sample_rate_hz=1e9,
                        **_NEW_PART_JESD,
                    ),
                ),
                sysref=SysrefPolicy(
                    "dt_divider", {"parent_hz": 1e9, "divider": 128}
                ),
            ),
        )
    },
)

BENCH_NEW_PART_REFERENCE = Reference(
    links=(
        RefLink(
            "rx",
            jesd=jesd(**_NEW_PART_JESD),
            sample_rate_hz=val(1e9),
            lane_rate_hz=val(10e9, "hdl"),
        ),
    ),
    clock={"vcxo": val(125e6), "m1_out": val(1e9)},
    outputs=(
        RefOut(
            "ADC_CLK",
            13,
            ("adc.device-clock",),
            val(1e9),
            val(1),
            parent="m1_out",
        ),
        RefOut(
            "ADC_SYSREF",
            5,
            ("rx.sysref",),
            val(7812500.0),
            val(128),
            parent="m1_out",
        ),
    ),
    model_only=("rx.fpga-ref", "rx.fpga-link"),
    evidence=(CITE,),
)


# --- bench_pll: a PLL between the clock chip and the converter, and a
# --- second PLL that makes SYSREF from two outputs of the clock chip.

_PLL_JESD = {
    # N is Np in the mode table of the part, as in all of its profiles
    **{"M": 4, "L": 8, "F": 1, "S": 1, "Np": 16, "K": 256, "N": 16},
    "HD": 1,
}
_PLL_E = 1
# 125 MHz * 66 = 8.25 GHz, below the range of QPLL0
_PLL_QPLL1 = {"m": 1, "n": 66}

BENCH_PLL = BoardSpec(
    name="bench_pll",
    title="Synthetic AD9084 receive bench with two PLLs",
    converters=(
        ConverterSlot("adc", "ad9084_rx", attrs={"clocking_option": "direct"}),
    ),
    clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=125e6),
    plls=(
        # Makes the converter clock from the oscillator of the clock chip
        PllNode("devpll", "adf4382", "inline", "vcxo", drives=("adc",)),
        # Makes SYSREF; its reference and its BSYNC input are outputs of
        # the clock chip
        PllNode(
            "syspll",
            "adf4030",
            "sysref",
            "clock",
            drives=("adc", "fpga"),
            bsync_ref="clock",
        ),
    ),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "adc",
                        "",
                        jesd_class="jesd204c",
                        sample_rate_hz=1e9,
                        datapath={
                            "cddc_decimations": [4] * 4,
                            "fddc_decimations": [2] * 8,
                            "fddc_enabled": [True] * 8,
                        },
                        xcvr_pll="XCVR_QPLL1",
                        xcvr_pll_dividers=_PLL_QPLL1,
                        **_PLL_JESD,
                    ),
                ),
                clock_attrs={
                    "vco_min": 2.5e9,
                    "vco_max": 2.5e9,
                    "vcxo_doubler": 2,
                },
                pll_attrs={
                    "devpll": {"d": 1},
                    "syspll": {"r": 8, "n": 160, "o": 640},
                },
                # The driver of the SYSREF PLL sets its output to the LEMC
                # rate of the link
                sysref=SysrefPolicy(
                    "adf4030",
                    {
                        "vco_hz": 2_500_000_000,
                        "multiblocks_in_emb": {"rx": _PLL_E},
                    },
                ),
            ),
        )
    },
)


def _pll_out(label, channel, roles, rate, divider):
    return RefOut(label, channel, roles, val(rate), val(divider), parent="vco")


BENCH_PLL_REFERENCE = Reference(
    links=(
        RefLink(
            "rx",
            # E is a parameter of a 204C link. The model of this converter
            # lacks it, so it is compared with F * K / 256.
            jesd=jesd("jesd204c", E=_PLL_E, **_PLL_JESD),
            sample_rate_hz=val(1e9),
            lane_rate_hz=val(8.25e9, "hdl"),
            converter={"converter_clock": val(8e9)},
            xcvr_pll=val("XCVR_QPLL1"),
            fpga=_dividers(_PLL_QPLL1),
        ),
    ),
    clock={"vcxo": val(125e6), "vco": val(2.5e9), **_pll2(10)},
    plls={
        "devpll": {"d": val(1), "vco": Val(16e9, "derived")},
        "syspll": {"r": val(8), "n": val(160), "vco": val(2.5e9)},
    },
    outputs=(
        _pll_out("SYSPLL_REFIN", 1, ("syspll.ref",), 125e6, 20),
        _pll_out("SYSPLL_BSYNC", 3, ("syspll.bsync",), 3906250.0, 640),
        _pll_out("CORE_CLK", 9, ("rx.fpga-link",), 125e6, 20),
        _pll_out("FPGA_REFCLK", 10, ("rx.fpga-ref",), 125e6, 20),
        # The outputs the two PLLs make, each on its own chip. Channel 1
        # of the SYSREF PLL is not channel 1 of the clock chip.
        RefOut(
            "ADC_CLK",
            None,
            ("adc.device-clock",),
            val(8e9),
            val(2),
            parent="vco",
            chip="devpll",
        ),
        RefOut(
            "ADC_SYSREF",
            1,
            ("rx.sysref",),
            val(3906250.0),
            val(640),
            parent="vco",
            chip="syspll",
        ),
    ),
    evidence=(CITE,),
)


def bench_pll(reference=True, **design):
    """The two-PLL bench, optionally with fields of its variant replaced."""
    spec = BENCH_PLL
    if design:
        variant = dataclasses.replace(spec.carriers["zcu102"][0], **design)
        spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    expected = BENCH_PLL_REFERENCE if reference else None
    return preset(spec, "zcu102", reference=expected)


# --- bench_quad: four chips in one slot, clocked by two clock chips that
# --- are set up alike, behind a third that is solved on its own. It has
# --- an observation link, which the model of the part does not hold.
# --- adijif cannot build it yet (no ``obs``): entered and checked only.

_QUAD_RATE = 245.76e6
_QUAD_RX = {"M": 4, "L": 2, "F": 4, "S": 1, "Np": 16, "K": 32, "N": 16}
_QUAD_TX = {"M": 4, "L": 4, "F": 2, "S": 1, "Np": 16, "K": 32, "N": 16}
_QUAD_ORX = {"M": 2, "L": 2, "F": 2, "S": 1, "Np": 16, "K": 32, "N": 16}
_QUAD_SHARED = (
    ("rx.sysref", "orx.sysref", "tx.sysref"),
    ("rx.fpga-ref", "orx.fpga-ref", "tx.fpga-ref"),
)

BENCH_QUAD = BoardSpec(
    name="bench_quad",
    title="Synthetic module with four transceivers",
    converters=(ConverterSlot("trx", "adrv9009", instances=4),),
    clock=ClockNode("som", "hmc7044", vcxo_hz=122.88e6),
    upstream=(
        ClockNode("fmc", "hmc7044", vcxo_hz=122.88e6, mirrors_clock=True),
        ClockNode(
            "carrier",
            "hmc7044",
            vcxo_hz=122.88e6,
            attrs={"vco_min": 2949.12e6, "vco_max": 2949.12e6},
            outputs={"REFCLK_OUT0": 30.72e6, "SYNC_OUT": 768e3},
        ),
    ),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "trx",
                        "adc",
                        jesd_class="jesd204b",
                        sample_rate_hz=_QUAD_RATE,
                        **_QUAD_RX,
                    ),
                    LinkSetup(
                        "orx",
                        "trx",
                        "obs",
                        jesd_class="jesd204b",
                        sample_rate_hz=_QUAD_RATE,
                        **_QUAD_ORX,
                    ),
                    LinkSetup(
                        "tx",
                        "trx",
                        "dac",
                        jesd_class="jesd204b",
                        sample_rate_hz=_QUAD_RATE,
                        **_QUAD_TX,
                    ),
                ),
                clock_attrs={
                    "vco_min": 2949.12e6,
                    "vco_max": 2949.12e6,
                    "vcxo_doubler": 2,
                },
                shared=_QUAD_SHARED,
                sysref=SysrefPolicy(
                    "hmc7044",
                    {
                        "pll2_hz": 2_949_120_000,
                        "desired_sysref_uhz": 768_000 * 10**6,
                    },
                ),
            ),
        )
    },
)


def _quad_outputs(chip, first, second, spare):
    """The outputs of one of the two alike clock chips, for two chips."""

    def out(label, channel, roles, rate, divider, **more):
        return RefOut(
            label,
            channel,
            roles,
            val(rate),
            val(divider),
            parent="vco",
            chip=chip,
            **more,
        )

    sysref, refclk = _QUAD_SHARED
    pair = first + second
    return (
        out(f"DEV_REFCLK_{first}", 0, ("trx.device-clock",), _QUAD_RATE, 12),
        out(f"DEV_SYSREF_{first}", 1, sysref, 768e3, 3840),
        out(f"DEV_REFCLK_{second}", 2, ("trx.device-clock",), _QUAD_RATE, 12),
        out(f"DEV_SYSREF_{second}", 3, sysref, 768e3, 3840),
        out(f"JESD_REFCLK_{pair}", 4, refclk, _QUAD_RATE, 12),
        # Programmed and switched off
        out(spare, 5, (), 122.88e6, 24, enabled=False),
    )


BENCH_QUAD_REFERENCE = Reference(
    links=(
        # jesd is the link of one chip. The FPGA has one link over the
        # four chips, with four times the converters and lanes.
        RefLink(
            "rx",
            jesd=jesd(**_QUAD_RX),
            sample_rate_hz=val(_QUAD_RATE),
            lane_rate_hz=val(9830.4e6, "hdl"),
            fpga_jesd={"M": val(16, "hdl"), "L": val(8, "hdl")},
        ),
        RefLink(
            "orx",
            jesd=jesd(**_QUAD_ORX),
            sample_rate_hz=val(_QUAD_RATE),
            lane_rate_hz=val(4915.2e6, "hdl"),
            fpga_jesd={"M": val(8, "hdl"), "L": val(8, "hdl")},
        ),
        RefLink(
            "tx",
            jesd=jesd(**_QUAD_TX),
            sample_rate_hz=val(_QUAD_RATE),
            lane_rate_hz=val(4915.2e6, "hdl"),
            fpga_jesd={"M": val(16, "hdl"), "L": val(16, "hdl"), "F": val(2)},
        ),
    ),
    clock={"vcxo": val(122.88e6), "vco": val(2949.12e6), **_pll2(12)},
    upstream={
        "fmc": {"vcxo": val(122.88e6), "vco": val(2949.12e6)},
        "carrier": {"vcxo": val(122.88e6), "vco": val(2949.12e6)},
    },
    outputs=(
        *_quad_outputs("", "A", "B", "SPARE_SOM"),
        *_quad_outputs("fmc", "C", "D", "SPARE_FMC"),
        RefOut(
            "REFCLK_OUT0",
            0,
            (),
            val(30.72e6),
            val(96),
            parent="vco",
            chip="carrier",
        ),
        RefOut(
            "SYNC_OUT",
            5,
            (),
            val(768e3),
            val(3840),
            parent="vco",
            chip="carrier",
        ),
    ),
    model_only=("rx.fpga-link", "tx.fpga-link"),
    board_only=("SPARE_SOM", "SPARE_FMC"),
    evidence=(CITE,),
)


# --- bench_subclass0: a subclass 0 link. The release programs the SYSREF
# --- channel and leaves it off, and there is no SYSREF rule. The PLL2 of the
# --- AD9523-1 runs at 125 MHz * 24 = 3 GHz.

_SUB0_JESD = {"M": 2, "L": 4, "F": 1, "S": 1, "Np": 16, "K": 32, "N": 14}

BENCH_SUBCLASS0 = BoardSpec(
    name="bench_subclass0",
    title="Synthetic board with a subclass 0 link",
    converters=(ConverterSlot("adc", "ad9680"),),
    clock=ClockNode("clk0", "ad9523_1", vcxo_hz=125e6),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "adc",
                        "",
                        jesd_class="jesd204b",
                        sample_rate_hz=1e9,
                        subclass=0,
                        CS=2,
                        HD=1,
                        xcvr_pll="XCVR_QPLL",
                        xcvr_pll_dividers={"m": 1, "n": 20},
                        **_SUB0_JESD,
                    ),
                ),
                clock_attrs={"m1": 3, "n2": 24, "r2": 1},
                deviations=(
                    Deviation(
                        "fpga.ref_clock_constraint",
                        "Unconstrained",
                        "the reference of 500 MHz is twice the link clock,"
                        " lane rate / 40",
                    ),
                ),
            ),
        )
    },
)

BENCH_SUBCLASS0_REFERENCE = Reference(
    links=(
        RefLink(
            "rx",
            jesd=jesd(subclass=0, CS=2, HD=1, **_SUB0_JESD),
            sample_rate_hz=val(1e9),
            lane_rate_hz=val(10e9, "hdl"),
            xcvr_pll=val("XCVR_QPLL"),
            fpga=_dividers({"m": 1, "n": 20}),
        ),
    ),
    clock={
        "vcxo": val(125e6),
        "r2": val(1),
        "n2": val(24),
        "vco": val(3e9),
        "m1": val(3),
        "m1_out": val(1e9),
    },
    outputs=(
        RefOut(
            "ADC_CLK",
            13,
            ("adc.device-clock",),
            val(1e9),
            val(1),
            parent="m1_out",
        ),
        RefOut(
            "FPGA_REFCLK",
            4,
            ("rx.fpga-ref",),
            val(500e6),
            val(2),
            parent="m1_out",
        ),
        RefOut(
            "ADC_SYSREF",
            5,
            (),
            val(7812500.0),
            val(128),
            parent="m1_out",
            enabled=False,
        ),
    ),
    model_only=("rx.fpga-link",),
    board_only=("ADC_SYSREF",),
    evidence=(CITE,),
)

# --- bench_fixed: no clock chip. Three fixed rates come from outside the
# --- board, and the FPGA makes SYSREF.

BENCH_FIXED = BoardSpec(
    name="bench_fixed",
    title="Synthetic board clocked from outside",
    converters=(ConverterSlot("adc", "ad9680"),),
    clock=ClockNode(
        "ext",
        "fixed_clock",
        outputs={
            "adc.device-clock": 1e9,
            "rx.fpga-ref": 250e6,
            "rx.fpga-link": 250e6,
        },
    ),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "adc",
                        "",
                        jesd_class="jesd204b",
                        sample_rate_hz=1e9,
                        CS=2,
                        HD=1,
                        sysref_period=320,
                        xcvr_pll="XCVR_QPLL",
                        xcvr_pll_dividers={"m": 1, "n": 40},
                        **_SUB0_JESD,
                    ),
                ),
            ),
        )
    },
)

BENCH_FIXED_REFERENCE = Reference(
    links=(
        RefLink(
            "rx",
            jesd=jesd(CS=2, HD=1, **_SUB0_JESD),
            sample_rate_hz=val(1e9),
            lane_rate_hz=val(10e9, "hdl"),
            xcvr_pll=val("XCVR_QPLL"),
            fpga=_dividers({"m": 1, "n": 40}),
        ),
    ),
    outputs=(
        RefOut("ADC_CLK", None, ("adc.device-clock",), val(1e9)),
        RefOut("FPGA_REFCLK", None, ("rx.fpga-ref",), val(250e6)),
        # A counter in the fabric, on the device clock: 250 MHz / 320
        RefOut(
            "sysref_gen",
            None,
            ("rx.sysref",),
            val(781250.0, "hdl"),
            val(320, "hdl"),
            parent=val(250e6, "hdl"),
            chip="fpga",
        ),
    ),
    model_only=("rx.fpga-link",),
    evidence=(CITE,),
)


# --- bench_trx: a transceiver clocked by an AD9528. Its channel dividers
# --- divide the M1 output; SYSREF comes from the SYSREF generator, which
# --- divides VCXO / 2 by K, and the driver sets K when the links start.
# --- The ADRV9009 model has no limit for SYSREF, so it gets the 7.68 MHz of
# --- the links. An ADRV9371 takes 78.125 kHz at most: bench_trx_60khz.

_TRX_VCXO = 122_880_000
_TRX_JESD = {
    **{"M": 2, "L": 2, "F": 2, "S": 1, "Np": 16, "K": 32, "N": 16},
    **{"CS": 0, "HD": 0},
}
# 122.88 MHz * 5 * 4 * 2 = 4915.2 Mbps, the first set of the driver on a GTXE2
_TRX_CPLL = {"m": 1, "n1": 5, "n2": 4}
_TRX_SHARED = (
    ("rx.sysref", "tx.sysref"),
    ("rx.fpga-ref", "tx.fpga-ref"),
)

BENCH_TRX = BoardSpec(
    name="bench_trx",
    title="Synthetic ADRV9009 bench with an AD9528",
    converters=(ConverterSlot("trx", "adrv9009"),),
    clock=ClockNode("ad9528", "ad9528", vcxo_hz=_TRX_VCXO),
    carriers={
        "zc706": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "trx",
                        "adc",
                        jesd_class="jesd204b",
                        sample_rate_hz=245.76e6,
                        datapath={"decimation": 4},
                        xcvr_pll="XCVR_CPLL",
                        xcvr_pll_dividers=_TRX_CPLL,
                        **_TRX_JESD,
                    ),
                    LinkSetup(
                        "tx",
                        "trx",
                        "dac",
                        jesd_class="jesd204b",
                        sample_rate_hz=245.76e6,
                        datapath={"interpolation": 4},
                        xcvr_pll="XCVR_CPLL",
                        xcvr_pll_dividers=_TRX_CPLL,
                        **_TRX_JESD,
                    ),
                ),
                clock_attrs={"m1": 5, "n2": 6},
                shared=_TRX_SHARED,
                sysref=SysrefPolicy(
                    "ad9528", {"vcxo_hz": _TRX_VCXO, "m1": 5, "n2": 6}
                ),
            ),
        )
    },
)


def _trx_out(label, channel, roles, rate, divider):
    return RefOut(
        label, channel, roles, val(rate), val(divider), parent="m1_out"
    )


def _trx_sysref(label, channel, roles):
    # K is no channel divider: it divides VCXO / 2, which the configuration
    # has no key for. The parent is therefore stated as a rate.
    return RefOut(
        label,
        channel,
        roles,
        val(7.68e6, "runtime"),
        val(8, "runtime"),
        parent=Val(_TRX_VCXO // 2, "derived"),
    )


def _trx_link(name):
    return RefLink(
        name,
        jesd=jesd(**_TRX_JESD),
        sample_rate_hz=val(245.76e6),
        lane_rate_hz=val(4915.2e6, "hdl"),
        xcvr_pll=val("XCVR_CPLL"),
        fpga=_dividers(_TRX_CPLL),
    )


BENCH_TRX_REFERENCE = Reference(
    links=(_trx_link("rx"), _trx_link("tx")),
    clock={
        "vcxo": val(_TRX_VCXO),
        "vco": val(3686.4e6),
        "m1": val(5),
        "r1": val(1),
        "n2": val(6),
        "m1_out": val(737.28e6),
    },
    outputs=(
        _trx_out("DEV_CLK", 13, ("trx.device-clock",), 245.76e6, 3),
        _trx_out("FMC_CLK", 1, _TRX_SHARED[1], 122.88e6, 6),
        _trx_sysref("DEV_SYSREF", 12, _TRX_SHARED[0]),
        _trx_sysref("FMC_SYSREF", 3, ("rx.fpga-sysref", "tx.fpga-sysref")),
    ),
    model_only=("rx.fpga-link", "tx.fpga-link"),
    board_only=("FMC_SYSREF",),
    evidence=(CITE,),
)


def bench_trx_60khz(clock_attrs=None, **reference):
    """The AD9528 bench with an ADRV9371, at the SYSREF rate of its trees.

    ``adi,jesd204-max-sysref-frequency-hz = <78125>`` makes the driver
    halve the 7.68 MHz of the links down to 60 kHz, K = 1024.
    """
    (variant,) = BENCH_TRX.carriers["zc706"]
    params = {**variant.sysref.params, "max_sysref_hz": 78125}
    variant = dataclasses.replace(
        variant,
        sysref=dataclasses.replace(variant.sysref, params=params),
        clock_attrs={**variant.clock_attrs, **(clock_attrs or {})},
    )
    spec = dataclasses.replace(
        BENCH_TRX,
        name="bench_trx_60khz",
        converters=(ConverterSlot("trx", "adrv9371"),),
        carriers={"zc706": (variant,)},
    )
    outputs = tuple(
        dataclasses.replace(
            output, rate_hz=val(60e3, "runtime"), divider=val(1024, "runtime")
        )
        if output.label in ("DEV_SYSREF", "FMC_SYSREF")
        else output
        for output in BENCH_TRX_REFERENCE.outputs
    )
    expected = dataclasses.replace(
        BENCH_TRX_REFERENCE, outputs=outputs, **reference
    )
    return preset(spec, "zc706", reference=expected)


def bench_trx_channels(**reference):
    """The 60 kHz bench with SYSREF from channel dividers in the model.

    The board still uses the generator. A channel divider of at most 256
    cannot go from 737.28 MHz to 60 kHz, and the model has no K.
    """
    return bench_trx_60khz({"sysref_from": "channel_divider"}, **reference)


def bench_trx_subclass0(sysref=(960e3, 64), **reference):
    """The AD9528 bench with links of subclass 0 only.

    The links ask for no SYSREF. The driver sets the generator up all the
    same, the board has both outputs, and the model has none of them. The
    LMFC is 245.76 MHz / 32 = 7.68 MHz. It divides the 61.44 MHz of the
    generator, and halved three times it is within the limit of 1 MHz.

    Args:
        sysref: Rate and K the reference states.
        reference: Other fields of the reference.
    """
    (variant,) = BENCH_TRX.carriers["zc706"]
    params = {**variant.sysref.params, "max_sysref_hz": 1_000_000}
    variant = dataclasses.replace(
        variant,
        links=tuple(
            dataclasses.replace(link, subclass=0) for link in variant.links
        ),
        sysref=dataclasses.replace(variant.sysref, params=params),
    )
    spec = dataclasses.replace(
        BENCH_TRX, name="bench_trx_subclass0", carriers={"zc706": (variant,)}
    )
    rate, k = sysref
    expected = dataclasses.replace(
        BENCH_TRX_REFERENCE,
        links=tuple(
            dataclasses.replace(link, jesd=jesd(subclass=0, **_TRX_JESD))
            for link in BENCH_TRX_REFERENCE.links
        ),
        outputs=tuple(
            dataclasses.replace(
                output, rate_hz=val(rate, "runtime"), divider=val(k, "runtime")
            )
            if output.label in ("DEV_SYSREF", "FMC_SYSREF")
            else output
            for output in BENCH_TRX_REFERENCE.outputs
        ),
        board_only=("DEV_SYSREF", "FMC_SYSREF"),
        **reference,
    )
    return preset(spec, "zc706", reference=expected)


def bench_trx_inside(rate=122.88e6, **reference):
    """The AD9528 bench with the device clock of the receive link inside.

    The output clock of the receive transceivers, 4915.2 Mbps / 40, runs
    the link and the transport layer. The transmit link still asks the
    clock chip for its device clock, which the board does not have either.

    Args:
        rate: Rate the reference states for the output of the FPGA.
        reference: Other fields of the reference.
    """
    (variant,) = BENCH_TRX.carriers["zc706"]
    rx, tx = variant.links
    variant = dataclasses.replace(
        variant,
        links=(dataclasses.replace(rx, device_clock="link_clock"), tx),
    )
    spec = dataclasses.replace(
        BENCH_TRX, name="bench_trx_inside", carriers={"zc706": (variant,)}
    )
    made = RefOut(
        "rx_out_clk", None, ("rx.fpga-link",), val(rate, "hdl"), chip="fpga"
    )
    fields = {
        "outputs": (*BENCH_TRX_REFERENCE.outputs, made),
        "model_only": ("tx.fpga-link",),
        **reference,
    }
    expected = dataclasses.replace(BENCH_TRX_REFERENCE, **fields)
    return preset(spec, "zc706", reference=expected)


def bench_trx_clkgen(rate=122.88e6, **clocks):
    """The AD9528 bench with a clock generator in the FPGA for each link.

    The transceivers run from 245.76 MHz, twice the link clock of 122.88 MHz
    (4915.2 Mbps / 40), and have the reference as output clock. So it is on
    the ADRV9009 boards. The clock chip makes no device clock.

    Args:
        rate: Rate the reference states for the output of the generators.
        clocks: ``device_clock`` and ``link_clock`` of both links, where
            they are not those of such a board.
    """
    clocks = {"device_clock": "fabric", **clocks}
    # Half the feedback of the other benches, from twice the reference
    cpll = {**_TRX_CPLL, "n2": 2}
    (variant,) = BENCH_TRX.carriers["zc706"]
    variant = dataclasses.replace(
        variant,
        links=tuple(
            dataclasses.replace(
                link, out_clk="XCVR_REFCLK", xcvr_pll_dividers=cpll, **clocks
            )
            for link in variant.links
        ),
        deviations=(
            Deviation(
                "fpga.ref_clock_constraint",
                "Unconstrained",
                "a clock generator in the fabric makes the link clocks",
            ),
        ),
    )
    spec = dataclasses.replace(
        BENCH_TRX, name="bench_trx_clkgen", carriers={"zc706": (variant,)}
    )
    reference = dataclasses.replace(
        BENCH_TRX_REFERENCE,
        links=tuple(
            dataclasses.replace(
                link,
                out_clk=val("XCVR_REFCLK"),
                fpga=_dividers(cpll),
            )
            for link in BENCH_TRX_REFERENCE.links
        ),
        outputs=(
            *(
                _trx_out("FMC_CLK", 1, _TRX_SHARED[1], 245.76e6, 3)
                if out.label == "FMC_CLK"
                else out
                for out in BENCH_TRX_REFERENCE.outputs
            ),
            *(
                RefOut(
                    f"axi_{name}_clkgen",
                    None,
                    (f"{name}.fpga-link",),
                    val(rate, "runtime"),
                    chip="fpga",
                )
                for name in ("rx", "tx")
            ),
        ),
        model_only=(),
    )
    return preset(spec, "zc706", reference=reference)


def bench_trx_pair():
    """The transceiver bench with two chips on the links of the FPGA.

    Each chip has a clock and a SYSREF of its own, at one rate. The FPGA
    has one link per direction, with twice the M and L of a chip.
    """
    (slot,) = BENCH_TRX.converters
    spec = dataclasses.replace(
        BENCH_TRX, converters=(dataclasses.replace(slot, instances=2),)
    )
    return preset(
        spec,
        "zc706",
        reference=dataclasses.replace(
            BENCH_TRX_REFERENCE,
            links=tuple(
                dataclasses.replace(
                    link, fpga_jesd={"M": val(4, "hdl"), "L": val(4, "hdl")}
                )
                for link in BENCH_TRX_REFERENCE.links
            ),
            outputs=(
                *BENCH_TRX_REFERENCE.outputs,
                _trx_out("DEV_CLK_B", 4, ("trx.device-clock",), 245.76e6, 3),
                _trx_sysref("DEV_SYSREF_B", 5, _TRX_SHARED[0]),
            ),
        ),
    )


SYSREF_OF_A_CHANNEL = {
    "waived": {
        "outputs.DEV_SYSREF.rate_hz": (
            "the design sets SYSREF to channel dividers, which end at 256"
        )
    },
    "not_modelled": {
        "outputs.DEV_SYSREF.divider": "a channel divider is no K divider",
        "outputs.FMC_SYSREF": "the generator is not in use",
    },
}

PRESETS = {
    "bench_mxfe": bench_mxfe(reference=True),
    "bench_pll": bench_pll(),
    "bench_trx": preset(BENCH_TRX, "zc706", reference=BENCH_TRX_REFERENCE),
    "bench_trx_60khz": bench_trx_60khz(),
    "bench_trx_channels": bench_trx_channels(**SYSREF_OF_A_CHANNEL),
    "bench_trx_subclass0": bench_trx_subclass0(),
    "bench_trx_inside": bench_trx_inside(),
    "bench_trx_clkgen": bench_trx_clkgen(),
    "bench_trx_pair": bench_trx_pair(),
    "bench_quad": preset(BENCH_QUAD, "zcu102", reference=BENCH_QUAD_REFERENCE),
    "bench_subclass0": preset(
        BENCH_SUBCLASS0, "zcu102", reference=BENCH_SUBCLASS0_REFERENCE
    ),
    "bench_fixed": preset(
        BENCH_FIXED, "zcu102", reference=BENCH_FIXED_REFERENCE
    ),
    "bench_new_part": preset(
        BENCH_NEW_PART, "zcu102", reference=BENCH_NEW_PART_REFERENCE
    ),
}

# As a family module states them for a Kuiper entry
SPOT_CHECKS = {
    "bench_fixed": {
        "clock.output_clocks.AD9680_ref_clk.rate": 1e9,
        "clock.output_clocks.zcu102_AD9680_ref_clk.rate": 250e6,
        "clock.output_clocks.zcu102_AD9680_device_clk.rate": 250e6,
        # 250 MHz / 320
        "fpga_AD9680.sysref_rate": 781250.0,
        "jesd_AD9680.bit_clock": 10e9,
    },
    "bench_mxfe": {
        "clock.vco": 3e9,
        "clock.output_clocks.AD9081_ref_clk.rate": 500e6,
        "clock.output_clocks.adc_sysref.rate": 1953125.0,
        "clock.output_clocks.dac_sysref.rate": 1953125.0,
        "clock.output_clocks.zcu102_adc_ref_clk.rate": 250e6,
        "clock.output_clocks.zcu102_dac_ref_clk.rate": 250e6,
        "jesd_adc.bit_clock": 10e9,
        "jesd_dac.bit_clock": 10e9,
    },
    "bench_pll": {
        "clock.vco": 2.5e9,
        "clock_ext_pll_adf4382.output_clocks"
        ".AD9084_RX_ref_clk_from_ext_pll.rate": 8e9,
        "clock_ext_pll_sysref_adf4030.output_clocks.AD9084_RX_sysref.rate": (
            3906250.0
        ),
        "clock.output_clocks.zcu102_AD9084_RX_ref_clk.rate": 125e6,
        "jesd_AD9084_RX.bit_clock": 8.25e9,
    },
    "bench_trx": {
        "clock.m1_out": 737.28e6,
        "clock.output_clocks.ADRV9009_ref_clk.rate": 245.76e6,
        "clock.output_clocks.adc_sysref.rate": 7.68e6,
        "clock.output_clocks.dac_sysref.rate": 7.68e6,
        "clock.output_clocks.zc706_adc_ref_clk.rate": 122.88e6,
        "clock.output_clocks.zc706_dac_ref_clk.rate": 122.88e6,
        "jesd_adc.bit_clock": 4915.2e6,
        "jesd_dac.bit_clock": 4915.2e6,
    },
}
# The links ask for no SYSREF, so the model has none
SPOT_CHECKS["bench_trx_subclass0"] = {
    path: value
    for path, value in SPOT_CHECKS["bench_trx"].items()
    if "sysref" not in path
}
SPOT_CHECKS["bench_subclass0"] = {
    "clock.vco": 3e9,
    "clock.n2": 24,
    "clock.output_clocks.AD9680_ref_clk.rate": 1e9,
    "clock.output_clocks.zcu102_AD9680_ref_clk.rate": 500e6,
    "jesd_AD9680.bit_clock": 10e9,
}
SPOT_CHECKS["bench_trx"]["clock.k"] = 8
SPOT_CHECKS["bench_trx_inside"] = {
    **SPOT_CHECKS["bench_trx"],
    "fpga_adc.device_clock_rate": 122.88e6,
}
SPOT_CHECKS["bench_trx_pair"] = {
    **SPOT_CHECKS["bench_trx"],
    "fpga_adc.jesd.M": 4,
    "fpga_adc.jesd.L": 4,
    "fpga_dac.jesd.M": 4,
    "fpga_dac.jesd.L": 4,
}
SPOT_CHECKS["bench_trx_clkgen"] = {
    **SPOT_CHECKS["bench_trx"],
    "clock.output_clocks.zc706_adc_ref_clk.rate": 245.76e6,
    "clock.output_clocks.zc706_dac_ref_clk.rate": 245.76e6,
    "fpga_adc.device_clock_rate": 122.88e6,
    "fpga_dac.device_clock_rate": 122.88e6,
}
# The same clocks of an ADRV9371
SPOT_CHECKS["bench_trx_60khz"] = {
    **{
        path.replace("ADRV9009", "ADRV9371"): value
        for path, value in SPOT_CHECKS["bench_trx"].items()
    },
    "clock.k": 1024,
    "clock.output_clocks.adc_sysref.rate": 60e3,
    "clock.output_clocks.dac_sysref.rate": 60e3,
}
# The rate of SYSREF is waived: the model makes another one
SPOT_CHECKS["bench_trx_channels"] = {
    path: value
    for path, value in SPOT_CHECKS["bench_trx_60khz"].items()
    if "sysref" not in path and path != "clock.k"
}
