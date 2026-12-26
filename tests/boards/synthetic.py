"""Invented boards that exercise the shapes real boards come in.

Not boards of a release: no value here is a claim about hardware, and a
citation reads ``"synthetic"``. They exist so that the shared code and the
shared tests meet a nested converter, a PLL node, a second clock chip and
the other hard shapes before a family is entered.

``PRESETS`` holds one preset per case, by name. The static tests of
``test_reference_static.py`` run on each of them next to the Kuiper
entries; the builder tests solve the ones that build.
"""

from adijif.boards import registry
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    KuiperEntry,
    LinkSetup,
    Reference,
    RefLink,
    RefOut,
    SysrefPolicy,
    Val,
    Variant,
)

CITE = "synthetic"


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


# --- bench_mxfe: a converter that holds its links in parts (AD9081), two
# --- outputs that each serve both links, and a second clock chip.

_MXFE_JESD = {"M": 8, "L": 4, "F": 4, "S": 1, "Np": 16, "K": 32, "N": 16}
_MXFE_LINK = {"jesd_class": "jesd204b", "sample_rate_hz": 250e6, **_MXFE_JESD}

BENCH_MXFE = BoardSpec(
    name="bench_mxfe",
    title="Synthetic AD9081 bench",
    converters=(
        ConverterSlot(
            "mxfe", "ad9081", attrs={"clocking_option": "integrated_pll"}
        ),
    ),
    clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
    upstream=(
        ClockNode(
            "ext",
            "hmc7044",
            vcxo_hz=122.88e6,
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
                        **_MXFE_LINK,
                    ),
                ),
                clock_attrs={"vco_min": 3e9, "vco_max": 3e9},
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


def _mxfe_link(name, pll):
    return RefLink(
        name,
        jesd=jesd(**_MXFE_JESD),
        sample_rate_hz=val(250e6),
        lane_rate_hz=val(10e9, "hdl"),
        xcvr_pll=val(pll),
        out_clk=val("XCVR_REFCLK"),
    )


def _mxfe_out(label, channel, roles, rate, divider, source="dt"):
    return RefOut(
        label, channel, roles, val(rate, source), val(divider), parent="vco"
    )


BENCH_MXFE_REFERENCE = Reference(
    links=(_mxfe_link("rx", "XCVR_QPLL"), _mxfe_link("tx", "XCVR_QPLL1")),
    clock={"vcxo": val(100e6), "vco": val(3e9)},
    outputs=(
        _mxfe_out("DEV_REFCLK", 2, ("mxfe.device-clock",), 500e6, 6),
        _mxfe_out("FPGA_REFCLK", 8, ("rx.fpga-ref", "tx.fpga-ref"), 250e6, 12),
        _mxfe_out(
            "SYSREF", 3, ("rx.sysref", "tx.sysref"), 1953125.0, 1536, "runtime"
        ),
    ),
    model_only=("rx.fpga-link", "tx.fpga-link"),
    evidence=(CITE,),
)


def bench_mxfe(reference=False):
    """The AD9081 bench, with or without its reference."""
    expected = BENCH_MXFE_REFERENCE if reference else None
    return preset(BENCH_MXFE, "zcu102", reference=expected)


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


PRESETS = {
    "bench_mxfe": bench_mxfe(reference=True),
    "bench_new_part": preset(
        BENCH_NEW_PART, "zcu102", reference=BENCH_NEW_PART_REFERENCE
    ),
}
