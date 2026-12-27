"""Kuiper 2026_R1: the ADRV9025 evaluation board.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped.

Which source wins:

- the framing, the sample rates and their factors: the profile the device
  tree names (``adi,device-profile-name``). The tree itself states none of
  them. The three profiles are in the ``firmware`` directory of the pinned
  kernel, and its configuration for this carrier builds them in;
- N, CS and the subclass: the ADRV9025 driver, which sets them for every
  profile;
- S: the HDL project;
- the clock dividers and the transceiver selects: the device tree;
- SYSREF: the AD9528 driver. It replaces the K divider of the device tree
  when the links start (see ``sysref_policy``, rule ``ad9528``);
- the lane rate: the JESD204 core driver. The HDL parameters round it.

No source states the clock of the data converters, so no reference has one.

Derived from source, not observed on hardware.

``_GAPS`` holds the reasons that keep an entry ``blocked`` and that the
registry cannot find by itself. adijif has no model of the ADRV9025, so they
were seen in a solve with the ADRV9042 model in its place. When the model
changes, test them again and remove what no longer holds.
"""

from typing import NamedTuple

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import (
    Conflict,
    KuiperEntry,
    Reference,
    RefLink,
    RefOut,
    Val,
)

_ADRV9025 = "drivers/iio/adc/adrv902x/adrv9025.c"
_ADRV9025_INIT = (
    "drivers/iio/adc/adrv902x/devices/adrv9025/private/src/adrv9025_init.c"
)
_ADRV9025_CPU = (
    "drivers/iio/adc/adrv902x/devices/adrv9025/private/src/adrv9025_cpu.c"
)
_AD9528 = "drivers/iio/frequency/ad9528.c"
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_GT = "drivers/iio/jesd204/xilinx_transceiver.c"
_CLKGEN = "drivers/clk/clk-axi-clkgen.c"
_DTS = "arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-adrv9025"
_HDL = "projects/adrv9026/zcu102"
_BD = "projects/adrv9026/common/adrv9026_bd.tcl"
_DOC = "docs/projects/adrv9026/index.rst"
_BOOT = "zynqmp-zcu102-rev10-adrv9025"

_VCXO_HZ = 122.88e6
_M1_HZ = 983.04e6
_CLK_HZ = 245.76e6
_SYSREF_SOURCE = Val(122.88e6, "derived")
"""Rate the K divider of the AD9528 divides: half the doubled VCXO."""


class _Place(NamedTuple):
    """Lines of the profile that belong to one link."""

    c_class: int
    """``enableJesd204C``."""

    framing: int
    """``jesd204M``. K, F, Np and E are on the next lines."""

    lanes: int
    """``serializerLanesEnabled``, ``deserializerLanesEnabled``."""

    converter: int
    """``adcCrossbar.conv0``, ``dacCrossbar.tx1DacChanI``: which converter
    the driver takes the sample rate of."""

    rate: int
    """``rxOutputRate_kHz``, ``txInputRate_kHz``."""

    factors: str
    """The factors between the sample rate and the converter. The driver
    leaves ``rxFir2Decimation`` out for the observation receiver."""

    product: str
    """Lines of the driver that multiply them."""

    init: tuple[int, ...]
    """Lines of M, L, F, K, Np, N, E, CS, version and subclass in the
    function of the driver that hands the link to the JESD204 core."""


_PLACES = {
    "rx": _Place(
        37,
        41,
        47,
        12,
        405,
        "397-399,401-404,487",
        "823-858",
        (2563, 2564, 2565, 2566, 2570, 2571, 2572, 2573, 2574, 2576),
    ),
    "orx": _Place(
        92,
        96,
        102,
        67,
        997,
        "989-991,993-995,1079",
        "1048-1083",
        (2563, 2564, 2565, 2566, 2570, 2571, 2572, 2573, 2574, 2576),
    ),
    "tx": _Place(
        178,
        182,
        188,
        196,
        1881,
        "1886-1892",
        "610-613",
        (2580, 2581, 2582, 2583, 2587, 2588, 2589, 2590, 2591, 2593),
    ),
}


class _Link(NamedTuple):
    """What a configuration has for one link."""

    M: int
    L: int
    F: int
    K: int
    sample_rate_hz: float
    factor: int
    """Decimation or interpolation, all stages together."""

    pll: str
    pll_at: str
    out_at: str
    s_at: str


def _reference(
    dts: str,
    profile: str,
    links: dict[str, _Link],
    lane_rate_hz: float,
    hdl_rate_hz: float,
    hdl_rate_at: str,
    fmc_clk: Val,
    evidence: tuple[str, ...],
    c_class: bool = False,
) -> Reference:
    """Reference of one entry.

    Args:
        dts: Device tree of the entry.
        profile: Profile it names.
        links: The links.
        lane_rate_hz: Lane rate, the same on all links.
        hdl_rate_hz: Lane rate of the HDL parameters.
        hdl_rate_at: File and line, or file and parameters, of that rate.
        fmc_clk: Divider of the transceiver reference.
        evidence: Further files and lines of the entry.
        c_class: The links are JESD204C in 64B66B.

    Returns:
        Reference: Expected values with sources.
    """
    tree = f"{_DTS}.dts"

    def from_tree(value: object, line: int, note: str = "") -> Val:
        return Val(value, "dt", cite=f"{tree}:{line}{note}")

    def link(name: str, has: _Link) -> RefLink:
        """One link.

        Args:
            name: Link name.
            has: Its values.

        Returns:
            RefLink: The link.
        """
        at = _PLACES[name]
        init = dict(
            zip(
                ("M", "L", "F", "K", "Np", "N", "E", "CS", "class", "sub"),
                at.init,
                strict=True,
            )
        )

        def stated(value: object, key: str, line: int) -> Val:
            return Val(
                value,
                "profile",
                cite=f"firmware/{profile}:{line}, taken at"
                f" {_ADRV9025}:{init[key]}",
            )

        def driver(value: object, key: str) -> Val:
            return Val(value, "runtime", cite=f"{_ADRV9025}:{init[key]}")

        jesd = {
            "M": stated(has.M, "M", at.framing),
            "L": stated(has.L, "L", at.lanes),
            "F": stated(has.F, "F", at.framing + 2),
            "S": Val(1, "hdl", cite=has.s_at),
            "K": stated(has.K, "K", at.framing + 1),
            "Np": stated(16, "Np", at.framing + 3),
            "N": driver(16, "N"),
            "CS": driver(0, "CS"),
            # No source states it: the firmware of the transceiver is not
            # given HD, and the driver only reads back what it checks
            # (adi_adrv9025_data_interface.c:2989,2993). A sample is two
            # whole octets on one lane
            "HD": Val(0, "derived"),
            "jesd_class": stated(
                "jesd204c" if c_class else "jesd204b", "class", at.c_class
            ),
            "subclass": driver(1, "sub"),
        }
        if c_class:
            jesd["E"] = stated(1, "E", at.framing + 4)
        built_with = (
            {} if has.pll == _BUILT_WITH[name] else {"hdl": _BUILT_WITH[name]}
        )
        factor = "interpolation" if name == "tx" else "decimation"
        return RefLink(
            name,
            jesd=jesd,
            sample_rate_hz=Val(
                has.sample_rate_hz,
                "profile",
                cite=f"firmware/{profile}:{at.rate}, for the converter at"
                f" :{at.converter}",
            ),
            lane_rate_hz=Val(
                lane_rate_hz,
                "runtime",
                {"hdl": hdl_rate_hz},
                f"{_JESD_CORE}:219-263",
            ),
            xcvr_pll=Val(has.pll, "dt", built_with, cite=has.pll_at),
            out_clk=Val("XCVR_REFCLK", "dt", cite=has.out_at),
            converter={
                factor: Val(
                    has.factor,
                    "profile",
                    cite=f"firmware/{profile}:{at.factors}, multiplied as in"
                    f" {_ADRV9025_INIT}:{at.product}",
                )
            },
        )

    def clock(
        label: str, channel: int, roles: tuple[str, ...], line: int
    ) -> RefOut:
        """One output that divides the M1 output by 4.

        Args:
            label: Name of the output.
            channel: Its channel.
            roles: Its roles.
            line: Line of the divider.

        Returns:
            RefOut: The output.
        """
        return RefOut(
            label,
            channel,
            roles,
            from_tree(
                _CLK_HZ,
                line,
                " (divider of the M1 output, see clock.m1_out)",
            ),
            from_tree(4, line),
            parent="m1_out",
        )

    generator = f"{_AD9528}:1077,1245-1290,1292-1331,1371-1414"

    def sysref(label: str, channel: int, kind: str) -> RefOut:
        """One output of the SYSREF generator.

        Args:
            label: Name of the output.
            channel: Its channel.
            kind: ``sysref`` or ``fpga-sysref``.

        Returns:
            RefOut: The output.
        """
        return RefOut(
            label,
            channel,
            tuple(f"{name}.{kind}" for name in links),
            Val(1.92e6, "runtime", {"dt": 240e3}, generator),
            Val(64, "runtime", {"dt": 512}, generator),
            parent=_SYSREF_SOURCE,
        )

    # A clock generator of the FPGA divides by one, unless the transport
    # layer of its link is wider than the link layer
    width = 8 if c_class else 4
    halved = [name for name, has in links.items() if has.F > width]
    outputs = [
        sysref("DEV_SYSREF", 0, "sysref"),
        clock("DEV_CLK", 1, ("trx.device-clock",), 88),
        clock(
            "CORE_CLK",
            3,
            tuple(f"{name}.fpga-link" for name in links if name not in halved),
            97,
        ),
        sysref("FMC_SYSREF", 12, "fpga-sysref"),
        RefOut(
            "FMC_CLK",
            13,
            tuple(f"{name}.fpga-ref" for name in links),
            Val(
                _M1_HZ / fmc_clk.value,
                "dt",
                cite=f"{fmc_clk.cite} (divider of the M1 output, see"
                " clock.m1_out)",
            ),
            fmc_clk,
            parent="m1_out",
        ),
    ]
    outputs += [
        RefOut(
            f"axi_{name}_clkgen",
            None,
            (f"{name}.fpga-link",),
            Val(
                _CLK_HZ * width / links[name].F,
                "runtime",
                cite=f"{_JESD_RX}:135-143,854-856",
            ),
            chip="fpga",
        )
        for name in halved
    ]
    pll2 = f"{_AD9528}:1022,1052-1054"
    return Reference(
        links=tuple(link(name, has) for name, has in links.items()),
        clock={
            "vcxo": from_tree(_VCXO_HZ, 43),
            "m1": from_tree(4, 54),
            "n2": from_tree(4, 55),
            "r1": from_tree(1, 56),
            "vco": Val(3932.16e6, "runtime", cite=f"{pll2}; {tree}:58"),
            "m1_out": Val(_M1_HZ, "runtime", cite=f"{_AD9528}:1069-1073"),
        },
        outputs=tuple(outputs),
        # The model requests no SYSREF for the FPGA
        board_only=("FMC_SYSREF",),
        conflicts=(
            *(
                Conflict(
                    path=f"{name}.lane_rate_hz",
                    chosen="runtime",
                    values={"runtime": lane_rate_hz, "hdl": hdl_rate_hz},
                    cites={
                        "runtime": f"{_JESD_CORE}:219-263",
                        "hdl": hdl_rate_at,
                    },
                    note="The HDL parameter is the same rate, rounded. The"
                    " driver computes the exact one from the framing and the"
                    " sample rate of the profile, and sets the transceiver"
                    " PLL for it over its reconfiguration port"
                    f" ({_ADXCVR}:612-642).",
                )
                for name in links
            ),
            *(
                Conflict(
                    path=f"{name}.xcvr_pll",
                    chosen="dt",
                    values={"dt": has.pll, "hdl": _BUILT_WITH[name]},
                    cites={"dt": has.pll_at, "hdl": f"{_BD}:{line}"},
                    note="The select of the HDL project is the reset value."
                    " The driver writes the one of the device tree"
                    f" ({_ADXCVR}:909,1167-1170). The CPLL stops at"
                    f" 12.5 Gbps, twice its highest VCO rate ({_GT}:353-357,"
                    "394-395).",
                )
                for name, line in (("rx", 162), ("orx", 208))
                if (has := links.get(name)) and has.pll != _BUILT_WITH[name]
            ),
            *(
                Conflict(
                    path=f"outputs.{label}.{key}",
                    chosen="runtime",
                    values={"runtime": now, "dt": then},
                    cites={"runtime": generator, "dt": f"{tree}:63"},
                    note="When the links start, the driver sets the rate of"
                    " adi,jesd204-desired-sysref-frequency-hz, 1.92 MHz"
                    f" ({tree}:65), because it divides the multiframe rates"
                    " of all links. The K divider of the device tree holds"
                    " from the probe of the driver until then"
                    f" ({_AD9528}:1079-1080,1160-1161). One generator feeds"
                    " all SYSREF outputs; it does not go through the channel"
                    " dividers.",
                )
                for label in ("DEV_SYSREF", "FMC_SYSREF")
                for key, now, then in (
                    ("rate_hz", 1.92e6, 240e3),
                    ("divider", 64, 512),
                )
            ),
        ),
        evidence=(
            f"{dts} names the profile, {_ADRV9025}:3665-3671 loads it, and"
            " arch/arm64/configs/adi_zynqmp_defconfig:115 builds it into the"
            " kernel",
            f"{_ADRV9025_CPU}:586-596,656-666 the firmware of the transceiver"
            " is given Np, and neither N, CS nor HD. The driver takes N ="
            f" Np = 16 and CS = 0 ({_ADRV9025}:2571,2573,2588,2590). The"
            f" transport layers of the HDL project have N = Np ({_BD}:52,61,"
            "72)",
            f"{tree}:58 the doubler of PLL2 is on; :74-117 the five channels"
            " in use; :134 channel 1 is the device clock of the transceiver,"
            f" and {_ADRV9025}:2473-2478 asks for the 245.76 MHz it has"
            f" (firmware/{profile}:369)",
            f"{tree}:273,282 channel 3 is the input of the clock generators."
            f" {_BD}:96-101,150-155,196-201 which multiply and divide by 4,"
            " and :314-315,323-324,336-337 make the device clock of each"
            f" link. {_JESD_RX}:135-143,854-856 and {_JESD_TX}:615-617 set"
            " the rate of the generator: the link clock times the width of"
            " the link layer over that of the transport layer. They do not"
            f" set that of its input ({_CLKGEN}:634)",
            f"{tree}:350,372 and {_HDL}/system_top.v:130-135,235-236,257"
            " channel 13 is the reference of all transceivers",
            f"{_HDL}/system_top.v:137-144,226 CORE_CLK, :166-169,239-240,259"
            f" one SYSREF for all links; {_HDL}/system_constr.xdc:8-11,36-37"
            " their pins",
            *evidence,
        ),
    )


_BUILT_WITH = {"rx": "XCVR_CPLL", "orx": "XCVR_CPLL", "tx": "XCVR_QPLL"}
"""Transceiver PLL the HDL project selects, in every configuration."""

_PROJECT = f"{_HDL}/system_project.tcl"
_NLS_PARAMS = f"{_BOOT}/nls/make_parameters.txt"
_204C_PARAMS = f"{_BOOT}/jesd204c/make_parameters.txt"

_TX = _Link(
    8,
    4,
    4,
    32,
    245.76e6,
    8,
    "XCVR_QPLL",
    f"{_DTS}.dts:378",
    f"{_DTS}.dts:379",
    f"{_PROJECT}:48",
)

_DEFAULT = _reference(
    f"{_DTS}.dts:150",
    "ActiveUseCase.profile",
    {
        "rx": _Link(
            8,
            4,
            4,
            32,
            245.76e6,
            20,
            "XCVR_CPLL",
            f"{_DTS}.dts:356",
            f"{_DTS}.dts:357",
            f"{_PROJECT}:53",
        ),
        "tx": _TX,
    },
    9830.4e6,
    9.83e9,
    f"{_PROJECT}:41-42",
    Val(4, "dt", cite=f"{_DTS}.dts:115"),
    (
        f"{_DTS}.dts:144 the links start in the order transmit, receive",
        f"{_PROJECT}:46-61 the framing the HDL project is built with: M 8, L"
        " 4, S 1, Np 16 in both directions, no observation link. The entry"
        " ships no make_parameters.txt, which a build with other values has",
        f"{_DOC}:114-132 the same framing and rates",
    ),
)

_NLS = _reference(
    f"{_DTS}-nls.dts:18",
    "ActiveUseCase_NLS.profile",
    {
        "rx": _Link(
            8,
            2,
            8,
            32,
            122.88e6,
            40,
            "XCVR_CPLL",
            f"{_DTS}.dts:356",
            f"{_DTS}.dts:357",
            f"{_PROJECT}:53",
        ),
        "orx": _Link(
            4,
            2,
            4,
            32,
            245.76e6,
            20,
            "XCVR_CPLL",
            f"{_DTS}-nls.dts:91",
            f"{_DTS}-nls.dts:92",
            f"{_NLS_PARAMS} RX_OS_JESD_S=1",
        ),
        "tx": _TX,
    },
    9830.4e6,
    9.83e9,
    f"{_PROJECT}:41-42",
    Val(4, "dt", cite=f"{_DTS}.dts:115"),
    (
        f"{_DTS}-nls.dts:12 includes the tree of the default configuration;"
        " :23 the links start in the order transmit, receive, observation;"
        " :46,85 the clocks of the observation link",
        f"{_NLS_PARAMS} RX: L 2, a transport layer 8 octets wide; RX_OS: M"
        f" 4, L 2, S 1. The rest are the defaults of {_PROJECT}:46-55. The"
        " README of the project gives M 4 for the receiver"
        f" ({_HDL}/README.md:75), which neither the profile nor the"
        " bitstream has",
        f"{_DOC}:201-230 the same framing and rates; the device clock of the"
        " receiver is 122.88 MHz, half its link clock",
    ),
)

_JESD204C = _reference(
    f"{_DTS}-jesd204c.dts:17",
    "ActiveUseCase_204C.profile",
    {
        "rx": _Link(
            8,
            2,
            8,
            32,
            245.76e6,
            20,
            "XCVR_QPLL",
            f"{_DTS}-jesd204c.dts:36",
            f"{_DTS}.dts:357",
            f"{_PROJECT}:53",
        ),
        "orx": _Link(
            4,
            2,
            4,
            64,
            491.52e6,
            10,
            "XCVR_QPLL",
            f"{_DTS}-jesd204c.dts:42",
            f"{_DTS}-nls.dts:92",
            f"{_204C_PARAMS} RX_OS_JESD_S=1",
        ),
        "tx": _TX._replace(K=64, sample_rate_hz=491.52e6, factor=4),
    },
    16220.16e6,
    16.22e9,
    f"{_204C_PARAMS} TX_LANE_RATE=16.22 RX_LANE_RATE=16.22",
    Val(2, "dt", cite=f"{_DTS}-jesd204c.dts:48"),
    (
        f"{_DTS}-jesd204c.dts:12 includes the tree of the nls configuration,"
        f" {_DTS}-nls.dts:23 where the links start in the order transmit,"
        " receive, observation; :46,85 the clocks of the observation link",
        f"{_204C_PARAMS} JESD_MODE=64B66B; RX: L 2; RX_OS: M 4, L 2, S 1."
        f" The rest are the defaults of {_PROJECT}:46-55",
        "projects/scripts/adi_board.tcl:393-401 a GTH transceiver in 64B66B"
        " has twice the link clock as its output clock, and the link clock"
        " is that divided by two",
        f"{_GT}:480-598 the QPLL makes 16.22016 GHz from 491.52 MHz (N 66, M"
        f" 2), so the drivers of the link cores leave the reference as it is"
        f" ({_JESD_RX}:872-906)",
        f"{_DOC}:304-332 the same framing and rates. It gives a reference of"
        " 245.76 MHz, and :240-243 corrects that to 491.52 MHz for this"
        " carrier",
    ),
    c_class=True,
)

_GAPS: dict[str, str] = {
    "clk-ad9528-sysref-kdiv": (
        "The AD9528 makes SYSREF, 1.92 MHz, with the K divider of its SYSREF"
        " generator. In a system adijif makes it with a channel divider"
        " instead. That needs a divider of 512, which the model accepts and"
        " the part does not have: its channel dividers stop at 256"
    ),
    "fpga-gth-204c-2x-outclk": (
        "In 64B66B the output clock of a GTH transceiver is twice the link"
        " clock. adijif expects it to equal the link clock, lane rate / 66,"
        " and finds no solution for a reference of 491.52 MHz with the"
        " reference as output clock"
    ),
}


def _entry(
    arch: str,
    name: str,
    carrier: str,
    boot_dir: str,
    board: str,
    variant: str = "default",
    *gaps: str,
    kuiper_carrier: str = "",
    reference: Reference | None = None,
) -> KuiperEntry:
    """Entry of this family.

    Args:
        arch: Kuiper architecture.
        name: Kuiper project name.
        carrier: adijif carrier name.
        boot_dir: Boot directory.
        board: Board name.
        variant: Variant name.
        gaps: Keys of ``_GAPS`` that block the entry.
        kuiper_carrier: Kuiper carrier name, when it differs.
        reference: Expected values, when entered.

    Returns:
        KuiperEntry: The entry.
    """
    return KuiperEntry(
        RELEASE,
        arch,
        name,
        kuiper_carrier or carrier,
        boot_dir,
        board,
        carrier,
        variant,
        reference,
        tuple(_GAPS[gap] for gap in gaps),
    )


ENTRIES = (
    _entry(
        "zynqmp",
        "adrv9025",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025",
        "adrv9025",
        "default",
        "clk-ad9528-sysref-kdiv",
        reference=_DEFAULT,
    ),
    _entry(
        "zynqmp",
        "adrv9025_jesd204c",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025/jesd204c",
        "adrv9025",
        "jesd204c",
        "clk-ad9528-sysref-kdiv",
        "fpga-gth-204c-2x-outclk",
        reference=_JESD204C,
    ),
    _entry(
        "zynqmp",
        "adrv9025_nls",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9025/nls",
        "adrv9025",
        "nls",
        "clk-ad9528-sysref-kdiv",
        reference=_NLS,
    ),
)
