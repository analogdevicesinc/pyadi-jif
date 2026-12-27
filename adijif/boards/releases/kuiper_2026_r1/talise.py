"""Kuiper 2026_R1: ADRV9009, ADRV9008-1, ADRV9008-2, FMCOMMS8 and ADRV9009-ZU11EG.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped, which is the one
built with the ``jesd204-fsm`` variant of each tree.

Which source wins:

- M, L, F, K and Np, the sample rates and the filters: the profile in the
  device tree of the transceiver (``adi,jesd204-framer-*``,
  ``adi,*-profile-*``), not the nodes of the FPGA link cores. The driver of
  the transceiver hands the profile to the framework when the links start.
  The octets per frame of the observation link and the control bits of the
  transmit link differ between the two in several trees;
- N, CS, S, HD and the JESD204 version: the ADRV9009 driver, which has no
  property for them;
- clock dividers and transceiver selects: the device tree;
- the dividers and the doubler of PLL2 of an HMC7044: its driver;
- SYSREF: the clock chip drivers. They replace the dividers of the device
  tree when the links start (see ``sysref_policy``, rules ``ad9528`` and
  ``hmc7044``). On the module every HMC7044 that takes part in the JESD204
  framework does so, the one of the carrier included;
- the device clocks of the FPGA: the drivers of the JESD204 link cores;
- the lane rate: the JESD204 core driver. The HDL projects round it, or
  state one lane rate for links that run at two.

Derived from source, not observed on hardware.

A reference states the link of one chip in ``jesd`` and the link of the FPGA
over all chips in ``fpga_jesd``.

The AD9528 divides SYSREF from VCXO / 2 with its K divider, not with the
divider of the channel. The channel divider next to each SYSREF output in
the device tree has no effect.

``_GAPS`` holds the reasons that keep an entry ``blocked`` and that the
registry cannot find by itself. Each was seen in a solve of what adijif can
build of an entry today: one ADRV9009 with its main receiver and its
transmitter, ``adrv9009_rx`` and ``adrv9009_tx`` in place of the ADRV9008,
``adrv9009_rx`` in place of the observation receiver, and zcu102 in place of
the carrier of the module. With the output clock select of the transceiver
left open, a longer channel divider of the AD9528 on zc706 and the filters
left out, these solve to the clocks, rates and framing below, the other
HMC7044 of the module included. The observation link of the zc706 trees is
the exception: the receive model refuses its lane rate. Nothing stands in
for the Arria 10, so a solve has not shown what its model has to do. When
the model changes, test the reasons again and remove what no longer holds.

Kuiper calls the Arria 10 SoC development kit ``socdk`` and the
ADRV2CRR-FMC carrier ``adrv9009zu11eg_adrv2crr``; adijif names them
``a10soc`` and ``adrv2crr_fmc``. Neither is in the carrier table yet.
"""

from fractions import Fraction
from typing import Mapping, NamedTuple

from adijif.boards.releases.kuiper_2026_r1 import RELEASE
from adijif.boards.types import (
    Conflict,
    KuiperEntry,
    Reference,
    RefLink,
    RefOut,
    Val,
)

_ARM64 = "arch/arm64/boot/dts/xilinx"
_ZYNQ = "arch/arm/boot/dts/xilinx"
_SOCFPGA = "arch/arm/boot/dts/intel/socfpga"
_MODULE = f"{_ARM64}/zynqmp-adrv9009-zu11eg-reva.dtsi"
_CARRIER = f"{_ARM64}/zynqmp-adrv9009-zu11eg-reva-adrv2crr-fmc-reva.dts"
_BOARD = f"{_ARM64}/zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb"
_PLUGGED = f"{_BOARD}-sync-fmcomms8.dts"
_ADRV9009 = "drivers/iio/adc/adrv9009.c"
_TALISE = "drivers/iio/adc/talise/talise_jesd204.c"
_AD9528 = "drivers/iio/frequency/ad9528.c"
_HMC7044 = "drivers/iio/frequency/hmc7044.c"
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_ALTERA = "drivers/iio/jesd204/altera_adxcvr.c"
_A10_ATX = "drivers/iio/jesd204/altera_a10_atx_pll.c:145-213"
_A10_CDR = "drivers/iio/jesd204/altera_a10_cdr_pll.c:283-394"
_CORE_DEFAULT = "library/xilinx/axi_adxcvr/axi_adxcvr.v"

_LINKS = ("rx", "orx", "tx")
_DEVICE = ("trx.device-clock",)
_SYSREF = ("rx.sysref", "orx.sysref", "tx.sysref")
_PLL2 = 2_949_120_000
_VCXO = 122_880_000

_M1_OUT = 1_228_800_000
"""Rate the channel dividers of the AD9528 divide, VCXO * N2."""


class _Tree(NamedTuple):
    """Where the device trees state the profile of one transceiver.

    A block has the same properties in the same order in every file, so its
    first line is enough.
    """

    dts: str
    framer_a: int
    """``adi,jesd204-framer-a-m``."""

    framer_b: int
    deframer: int
    rx: int
    """``adi,rx-profile-rx-fir-decimation``."""

    orx: int
    tx: int
    octets: int = 4
    """``adi,jesd204-framer-b-f``."""


class _Node(NamedTuple):
    """Where a device tree states a link core of the FPGA."""

    dts: str
    line: int
    """``adi,octets-per-frame``. For TX, K, N, Np, M and CS follow."""

    F: int
    N: int = 16
    CS: int = 0


class _Select(NamedTuple):
    """Transceiver selects of one link."""

    dts: str
    line: int
    """``adi,sys-clk-select``. ``adi,out-clk-select`` follows."""

    pll: str
    hdl_pll: str
    """PLL the HDL project selects."""

    hdl_pll_cite: str
    hdl_out: str
    hdl_out_cite: str


class _Fpga(NamedTuple):
    """The FPGA link over all chips."""

    M: int
    L: int
    cite: str
    """File and lines of M, L and S, which are three in a row."""


class _Out(NamedTuple):
    """One clock chip channel as a device tree states it."""

    label: str
    """``adi,extended-name``, with a prefix where two chips share one."""

    channel: int
    roles: tuple[str, ...]
    divider: int
    """Divider of the device tree."""

    line: int
    """Line of the divider."""

    runtime: int = 0
    """Divider the drivers leave, where they set the rate of the channel
    when the links start. 0 for a channel they do not touch."""

    dts: str = ""
    """File of the line, when it is not that of the chip."""


class _Profile(NamedTuple):
    """Rates of a profile. All links of a tree have the same."""

    rate_hz: float
    filters: int
    """Decimation or interpolation, all stages together."""


_NARROW = _Profile(122.88e6, 16)
_WIDE = _Profile(245.76e6, 8)

# First line of a block to the line of each JESD parameter
_FRAMER = {"M": 0, "K": 1, "F": 2, "Np": 3, "subclass": 5, "L": 6}
_DEFRAMER = {"M": 0, "K": 1, "subclass": 3, "L": 4, "Np": 9}


def _exact(hz: int, divider: int) -> float:
    """Rate of a channel. A whole number of hertz on all of these boards.

    Args:
        hz: Rate the divider divides.
        divider: Divider.

    Returns:
        float: Rate in hertz.
    """
    rate = Fraction(hz, divider)
    assert rate.denominator == 1
    return float(rate)


# --- Links


def _framing(
    name: str, tree: _Tree, node: _Node, project: tuple[int, str] | None
) -> tuple[dict[str, Val], tuple[Conflict, ...]]:
    """JESD parameters of the link of one chip.

    Args:
        name: Link name.
        tree: Where the profile is stated.
        node: Where the link core of the FPGA is stated.
        project: S of the HDL project and its file and line, where the
            project states one.

    Returns:
        tuple[dict[str, Val], tuple[Conflict, ...]]: The parameters, and
        what the sources state differently.
    """
    dts, conflicts = tree.dts, []
    line, at = {
        "rx": (tree.framer_a, _FRAMER),
        "orx": (tree.framer_b, _FRAMER),
        "tx": (tree.deframer, _DEFRAMER),
    }[name]
    M, L, F = {
        "rx": (4, 2, 4),
        "tx": (4, 4, 2),
        "orx": (2, 2, tree.octets),
    }[name]
    framer = name != "tx"
    values = {
        key: Val(value, "dt", cite=f"{dts}:{line + at[key]}")
        for key, value in {"M": M, "K": 32, "Np": 16}.items()
    }
    lanes = {"rx": "0x03", "orx": "0x0C", "tx": "0x0F"}[name]
    values["L"] = Val(L, "dt", cite=f"{dts}:{line + at['L']} (lanes {lanes})")
    values["subclass"] = Val(
        1,
        "dt",
        cite=f"{dts}:{line + at['subclass']} (external SYSREF,"
        f" {_ADRV9009}:{'5693-5694' if framer else '5709-5710'})",
    )
    values["jesd_class"] = Val(
        "jesd204b",
        "runtime",
        cite=f"{_ADRV9009}:{5692 if framer else 5708}",
    )
    # S: a frame holds F * L octets
    S = F * L // (2 * M)
    values["S"] = Val(
        S, "runtime", cite=f"{_TALISE}:{'773,941' if framer else '1023,1295'}"
    )
    values["HD"] = Val(
        0, "runtime", cite=f"{_TALISE}:{'793,945' if framer else '1144,1299'}"
    )
    n_cite = f"{_ADRV9009}:{5690 if framer else 5706}"
    cs_cite = (
        f"{_ADRV9009}:{5691 if framer else 5707},"
        f" {_TALISE}:{'649,933' if framer else '1036,1287'}"
    )
    values["N"] = Val(16, "runtime", cite=n_cite)
    values["CS"] = Val(0, "runtime", cite=cs_cite)

    octets = f"{node.dts}:{node.line}"
    if not framer:
        values["F"] = Val(
            F, "dt", cite=f"{octets} (the driver computes it, {_ADRV9009}:5699)"
        )
    else:
        values["F"] = Val(F, "dt", cite=f"{dts}:{line + at['F']}")
    if node.F != F:
        cite = f"{_ADRV9009}:5667-5668,5684 ({dts}:{line + at['F']})"
        values["F"] = Val(F, "runtime", {"dt": node.F}, cite)
        conflicts.append(
            Conflict(
                path=f"{name}.jesd.F",
                chosen="runtime",
                values={"runtime": F, "dt": node.F},
                cites={"runtime": cite, "dt": octets},
                note="The node of the link core and framer B of the"
                " transceiver state different octets per frame. The driver of"
                " the transceiver gives the framework the one of the framer,"
                " and the link core takes its parameters from there when the"
                " links start.",
            )
        )
    note = (
        "The node of the link core states a 14 bit converter with two"
        " control bits. The driver of the transceiver gives the framework 16"
        " bits and none, writes zero control bits to the part, and the link"
        " core takes its parameters from there when the links start. The"
        " part sends or takes whole 16 bit samples either way."
    )
    for key, wrong, cite, offset in (
        ("N", node.N, n_cite, 2),
        ("CS", node.CS, cs_cite, 5),
    ):
        value = values[key].value
        if wrong == value:
            continue
        where = f"{node.dts}:{node.line + offset}"
        values[key] = Val(value, "runtime", {"dt": wrong}, cite)
        conflicts.append(
            Conflict(
                path=f"{name}.jesd.{key}",
                chosen="runtime",
                values={"runtime": value, "dt": wrong},
                cites={"runtime": cite, "dt": where},
                note=note,
            )
        )
    if project and project[0] != S:
        stated, where = project
        cite = values["S"].cite
        values["S"] = Val(S, "runtime", {"hdl": stated}, cite)
        conflicts.append(
            Conflict(
                path=f"{name}.jesd.S",
                chosen="runtime",
                values={"runtime": S, "hdl": stated},
                cites={"runtime": cite, "hdl": where},
                note="The HDL project states one sample per frame, which goes"
                " with F = 2. The framer of the transceiver has F = 4, so two"
                " samples. Lane and order of the samples are the same: each"
                " lane carries one converter.",
            )
        )
    return values, tuple(conflicts)


def _lane_rate(
    name: str, profile: _Profile, built: tuple[float, str] | None
) -> tuple[Val, tuple[Conflict, ...]]:
    """Lane rate of a link.

    Args:
        name: Link name.
        profile: Rates of the profile.
        built: Lane rate the HDL project states, and where.

    Returns:
        tuple[Val, tuple[Conflict, ...]]: The rate, and the conflict with
        the HDL project.
    """
    # Bits per sample and lane, M * Np * 10 / 8 / L
    rate = profile.rate_hz * (40 if name == "rx" else 20)
    cite = f"{_JESD_CORE}:254-260"
    if built is None:
        return Val(rate, "runtime", cite=cite), ()
    stated, where = built
    driver = f"{_ADXCVR}:597-642"
    if "qsys" in where:
        driver = _A10_CDR if name != "tx" else _A10_ATX
    conflict = Conflict(
        path=f"{name}.lane_rate_hz",
        chosen="runtime",
        values={"runtime": rate, "hdl": stated},
        cites={"runtime": cite, "hdl": where},
        note="The HDL project states one rounded lane rate for all links. It"
        " picks the settings the transceiver is generated with. The driver"
        " computes the lane rate from the profile and sets the transceiver"
        f" for it ({driver}).",
    )
    return Val(rate, "runtime", {"hdl": stated}, cite), (conflict,)


def _selects(
    name: str, select: _Select
) -> tuple[Val, Val, tuple[Conflict, ...]]:
    """Transceiver PLL and output clock select of a link.

    Args:
        name: Link name.
        select: What the tree and the project state.

    Returns:
        tuple[Val, Val, tuple[Conflict, ...]]: PLL, output clock select, and
        the conflicts with the HDL project.
    """
    found, conflicts = [], []
    note = (
        "The select of the HDL project is the reset value. The driver writes"
        " the one of the device tree when it probes"
        f" ({_ADXCVR}:909-913,1167-1170)."
    )
    for key, value, line, stated, where in (
        (
            "xcvr_pll",
            select.pll,
            select.line,
            select.hdl_pll,
            select.hdl_pll_cite,
        ),
        (
            "out_clk",
            "XCVR_REFCLK",
            select.line + 1,
            select.hdl_out,
            select.hdl_out_cite,
        ),
    ):
        cite = f"{select.dts}:{line}"
        if stated == value:
            found.append(Val(value, "dt", cite=cite))
            continue
        found.append(Val(value, "dt", {"hdl": stated}, cite))
        conflicts.append(
            Conflict(
                path=f"{name}.{key}",
                chosen="dt",
                values={"dt": value, "hdl": stated},
                cites={"dt": cite, "hdl": where},
                note=note,
            )
        )
    return found[0], found[1], tuple(conflicts)


def _link(
    name: str,
    tree: _Tree,
    node: _Node,
    profile: _Profile,
    select: _Select | None = None,
    built: tuple[float, str] | None = None,
    fpga: _Fpga | None = None,
    project: tuple[int, str] | None = None,
) -> tuple[RefLink, tuple[Conflict, ...]]:
    """Reference of one link.

    Args:
        name: ``"rx"``, ``"orx"`` or ``"tx"``.
        tree: Where the profile is stated.
        node: Where the link core of the FPGA is stated.
        profile: Rates of the profile.
        select: Transceiver selects. ``None`` on the Intel carrier.
        built: Lane rate the HDL project states, and where.
        fpga: The FPGA link, where several chips share it.
        project: S of the HDL project, and where it is stated.

    Returns:
        tuple[RefLink, tuple[Conflict, ...]]: The link and its conflicts.
    """
    jesd, conflicts = _framing(name, tree, node, project)
    lane_rate, lane_conflict = _lane_rate(name, profile, built)
    pll = out = None
    select_conflicts = ()
    if select:
        pll, out, select_conflicts = _selects(name, select)
    dts = tree.dts
    first, stages, rate_line = {
        "rx": (tree.rx, 3, tree.rx + 3),
        "orx": (tree.orx, 3, tree.orx + 3),
        "tx": (tree.tx, 5, tree.tx + 5),
    }[name]
    factor = "interpolation" if name == "tx" else "decimation"
    span = f"{dts}:{first}-{first + stages - 1}"
    link = RefLink(
        name,
        jesd=jesd,
        sample_rate_hz=Val(profile.rate_hz, "dt", cite=f"{dts}:{rate_line}"),
        lane_rate_hz=lane_rate,
        xcvr_pll=pll,
        out_clk=out,
        converter={
            "converter_clock": Val(
                1966.08e6,
                "dt",
                cite=f"{dts}:{first}-{rate_line} (sample rate times the"
                f" {factor})",
            ),
            factor: Val(
                profile.filters, "dt", cite=f"{span} (product of the stages)"
            ),
        },
        fpga_jesd={}
        if fpga is None
        else {
            "M": Val(fpga.M, "hdl", cite=fpga.cite),
            "L": Val(fpga.L, "hdl", cite=fpga.cite),
        },
    )
    return link, (*conflicts, *lane_conflict, *select_conflicts)


# --- AD9528 boards


def _pair(value: object, wrong: object, cites: tuple[str, str]) -> Val:
    """A value a driver sets in place of the one of the device tree.

    Args:
        value: Value of the driver.
        wrong: Value of the device tree.
        cites: Files and lines, driver first.

    Returns:
        Val: The value of the driver, with that of the tree as alternative.
    """
    return Val(value, "runtime", {"dt": wrong}, cites[0])


def _sysref_conflicts(
    label: str,
    found: Mapping[str, object],
    in_tree: Mapping[str, object],
    cites: tuple[str, str],
    note: str,
) -> tuple[Conflict, ...]:
    """Conflicts about an output a driver sets another rate on.

    Args:
        label: Output label.
        found: Rate and divider of the driver.
        in_tree: Rate and divider of the device tree.
        cites: Files and lines, driver first.
        note: Why the driver wins.

    Returns:
        tuple[Conflict, ...]: One for the rate and one for the divider.
    """
    return tuple(
        Conflict(
            path=f"outputs.{label}.{key}",
            chosen="runtime",
            values={"runtime": found[key], "dt": in_tree[key]},
            cites={"runtime": cites[0], "dt": cites[1]},
            note=note,
        )
        for key in ("rate_hz", "divider")
    )


def _ad9528_reference(
    dts: str,
    base: str,
    shift: int,
    channel_divider: int,
    k: int,
    links: tuple[tuple[RefLink, tuple[Conflict, ...]], ...],
    evidence: tuple[str, ...],
) -> Reference:
    """Reference of a single-chip board.

    Args:
        dts: Device tree of the board.
        base: File of the clock chip and the profile, which it includes.
        shift: Lines the copy of the file for arm is behind that for arm64.
        channel_divider: Divider of the two clock outputs.
        k: K divider of SYSREF once the links run.
        links: The links with their conflicts.
        evidence: Further files and lines.

    Returns:
        Reference: Expected values with sources.
    """
    names = tuple(link.name for link, _ in links)

    def at(line: int) -> str:
        return f"{base}:{line + shift}"

    def together(kind: str) -> tuple[str, ...]:
        return tuple(f"{name}.{kind}" for name in names)

    def clock_out(
        label: str, channel: int, roles: tuple[str, ...], line: int
    ) -> RefOut:
        return RefOut(
            label,
            channel,
            roles,
            Val(
                _exact(_M1_OUT, channel_divider),
                "dt",
                cite=f"{at(line)} (divider of VCXO * N2, {at(36)},{49 + shift})",
            ),
            Val(channel_divider, "dt", cite=at(line)),
            parent="m1_out",
        )

    cites = (f"{_AD9528}:1292-1331,1371-1405", f"{at(56)} (K divider)")
    found = {"rate_hz": _exact(_VCXO // 2, k), "divider": k}
    in_tree = {"rate_hz": 120e3, "divider": 512}

    def sysref_out(label: str, channel: int, roles: tuple[str, ...]) -> RefOut:
        return RefOut(
            label,
            channel,
            roles,
            _pair(found["rate_hz"], in_tree["rate_hz"], cites),
            _pair(found["divider"], in_tree["divider"], cites),
            parent=Val(_VCXO // 2, "derived"),
        )

    note = (
        "The driver writes K = 512 of the device tree when it probes. When"
        " the links start it sets K so that SYSREF runs at the multiframe"
        " rate the links have in common. The tree sets no upper limit."
    )
    conflicts = [item for _, items in links for item in items]
    for label in ("DEV_SYSREF", "FMC_SYSREF"):
        conflicts.extend(_sysref_conflicts(label, found, in_tree, cites, note))
    return Reference(
        links=tuple(link for link, _ in links),
        clock={
            "vcxo": Val(float(_VCXO), "dt", cite=at(36)),
            "vco": Val(
                3_686_400_000.0,
                "dt",
                cite=f"{at(36)},{48 + shift}-{50 + shift}"
                f" ({_AD9528}:1052-1054, and M1 runs inside the loop)",
            ),
            "m1": Val(3, "dt", cite=at(48)),
            "n2": Val(10, "dt", cite=at(49)),
            "r1": Val(1, "dt", cite=at(50)),
            "m1_out": Val(
                float(_M1_OUT),
                "dt",
                cite=f"{at(36)},{49 + shift},{50 + shift}",
            ),
        },
        outputs=(
            clock_out("DEV_CLK", 13, _DEVICE, 73),
            clock_out("FMC_CLK", 1, together("fpga-ref"), 82),
            sysref_out("DEV_SYSREF", 12, together("sysref")),
            sysref_out("FMC_SYSREF", 3, together("fpga-sysref")),
        ),
        # The clock generators in the fabric make the link clocks
        model_only=together("fpga-link"),
        board_only=("FMC_SYSREF",),
        conflicts=tuple(conflicts),
        evidence=(
            *evidence,
            f"{at(92)},{101 + shift} DEV_SYSREF and FMC_SYSREF take the SYSREF"
            f" generator as their source; the driver then ignores the"
            f" divider of the channel ({_AD9528}:602-616,804-807,1139-1143)",
            f"{at(54)} the generator divides VCXO / 2 ({_AD9528}:1077)",
            f"{_AD9528}:619,811 a channel divider is 1 to 256;"
            " :1544 no upper limit on SYSREF unless the tree sets one",
            f"{_ADRV9009}:5580-5616 the driver sets the device clock to the"
            " rate the profile names, which is the one of the tree",
            f"{at(243)} the observation bandwidth is not above 200 MHz, so"
            f" the driver keeps the framing of framer B ({_ADRV9009}:5651-5670)",
            f"{_JESD_RX}:135-143,854-856 and {_JESD_TX}:107-115,615-617 the"
            " drivers of the link cores set the clock generators to the link"
            " clock, lane rate / 40",
            "projects/adrv9009/common/adrv9009_bd.tcl:247-257,263-264,288,"
            "296-298,319 one clock generator per link, all on ref_clk",
        ),
    )


_ZCU102 = f"{_ARM64}/zynqmp-zcu102-rev10-"
_ZC706 = f"{_ZYNQ}/zynq-zc706-adv7511-"
_BD = "projects/adrv9009/common/adrv9009_bd.tcl"

_AD9528_ARM64 = _Tree(
    f"{_ARM64}/adi-adrv9009.dtsi", 135, 155, 175, 205, 239, 270, 2
)
_AD9528_ARM = _Tree(
    "arch/arm/boot/dts/adi-adrv9009.dtsi", 137, 157, 177, 207, 241, 272, 2
)

# SYS_CLK_SEL and OUT_CLK_SEL of the HDL project
_BUILT_PLL = {
    "rx": ("XCVR_CPLL", f"{_BD}:141", f"{_BD}:142"),
    "orx": ("XCVR_CPLL", f"{_BD}:190", f"{_BD}:191"),
    "tx": ("XCVR_QPLL", f"{_BD}:81", f"{_BD}:82"),
}
_SHARED_BOOT = "the ADRV9008 trees use the BOOT.BIN of the adrv9009 project"


def _single(
    dts: str,
    tree: _Tree,
    profile: _Profile,
    built: tuple[float, str],
    nodes: Mapping[str, _Node],
    selects: Mapping[str, tuple[int, str]],
    evidence: tuple[str, ...],
) -> Reference:
    """Reference of a board with one transceiver and an AD9528.

    Args:
        dts: Device tree of the board.
        tree: Where the profile is stated.
        profile: Rates of the profile.
        built: Lane rate the HDL project states, and where.
        nodes: Link cores by link name.
        selects: Line of ``adi,sys-clk-select`` and the PLL, by link name.
        evidence: Further files and lines.

    Returns:
        Reference: Expected values with sources.
    """
    links = []
    for name, node in nodes.items():
        line, pll = selects[name]
        hdl_pll, pll_cite, out_cite = _BUILT_PLL[name]
        select = _Select(
            dts, line, pll, hdl_pll, pll_cite, "XCVR_REFCLK", out_cite
        )
        links.append(_link(name, tree, node, profile, select, built))
    wide = profile is _WIDE
    return _ad9528_reference(
        dts,
        tree.dts,
        0 if tree is _AD9528_ARM64 else 2,
        5 if wide else 10,
        8 if wide else 16,
        tuple(links),
        evidence,
    )


def _adrv9009_zcu102() -> Reference:
    """Reference of the ADRV9009 on zcu102.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ZCU102}adrv9009.dts"
    fsm = f"{_ZCU102}adrv9009-jesd204-fsm.dts"
    return _single(
        dts,
        _AD9528_ARM64,
        _WIDE,
        (10e9, "projects/adrv9009/zcu102/system_project.tcl:53"),
        {
            "rx": _Node(dts, 138, 4),
            "orx": _Node(dts, 174, 4),
            "tx": _Node(dts, 154, 2, 14, 2),
        },
        {
            "rx": (217, "XCVR_CPLL"),
            "orx": (234, "XCVR_CPLL"),
            "tx": (251, "XCVR_QPLL"),
        },
        (
            f"{fsm}:22 the links of the framework; :83 the AD9528 provides"
            f" SYSREF; :85 in bursts, of four pulses ({_ARM64}/"
            "adi-adrv9009.dtsi:58)",
            f"{dts}:182,191,200 the clock generators and :211,228,245 the"
            " transceivers take channel 1; :132,148,168 the link cores take"
            " the clock generators",
        ),
    )


def _adrv9009_zc706() -> Reference:
    """Reference of the ADRV9009 on zc706.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ZC706}adrv9009.dts"
    fsm = f"{_ZC706}adrv9009-jesd204-fsm.dts"
    return _single(
        dts,
        _AD9528_ARM,
        _NARROW,
        (5e9, "projects/adrv9009/zc706/system_project.tcl:53"),
        {
            "rx": _Node(dts, 108, 4),
            "orx": _Node(dts, 144, 4),
            "tx": _Node(dts, 124, 2),
        },
        {
            "rx": (187, "XCVR_QPLL"),
            "orx": (204, "XCVR_QPLL"),
            "tx": (221, "XCVR_QPLL"),
        },
        (
            f"{fsm}:22 the links of the framework; :83 the AD9528 provides"
            " SYSREF",
            f"{dts}:152,161,170 the clock generators and :181,198,215 the"
            " transceivers take channel 1",
            f"{_BD}:79,139,188 only the TX instance has access to the QPLL"
            f" ({_ADXCVR}:629), so RX and ORX run on what it programs",
        ),
    )


def _adrv9008_1(carrier: str) -> Reference:
    """Reference of the ADRV9008-1.

    Args:
        carrier: ``"zcu102"`` or ``"zc706"``.

    Returns:
        Reference: Expected values with sources.
    """
    zcu102 = carrier == "zcu102"
    prefix = _ZCU102 if zcu102 else _ZC706
    dts, fsm = (f"{prefix}adrv9008-1{end}.dts" for end in ("", "-jesd204-fsm"))
    project = f"projects/adrv9009/{carrier}/system_project.tcl:53"
    return _single(
        dts,
        _AD9528_ARM64 if zcu102 else _AD9528_ARM,
        _WIDE if zcu102 else _NARROW,
        (10e9 if zcu102 else 5e9, project),
        {"rx": _Node(dts, 77 if zcu102 else 67, 4)},
        {"rx": (102 if zcu102 else 92, "XCVR_CPLL")},
        (
            f"{fsm}:22 the receive link alone; :47 the AD9528 provides SYSREF",
            f"{dts}:{153 if zcu102 else 137} the part;"
            f" :{85 if zcu102 else 75} the clock generator and"
            f" :{96 if zcu102 else 86} the transceiver take channel 1",
            _SHARED_BOOT,
        ),
    )


def _adrv9008_2(carrier: str) -> Reference:
    """Reference of the ADRV9008-2.

    Args:
        carrier: ``"zcu102"`` or ``"zc706"``.

    Returns:
        Reference: Expected values with sources.
    """
    zcu102 = carrier == "zcu102"
    prefix = _ZCU102 if zcu102 else _ZC706
    dts, fsm = (f"{prefix}adrv9008-2{end}.dts" for end in ("", "-jesd204-fsm"))
    project = f"projects/adrv9009/{carrier}/system_project.tcl:53"
    return _single(
        dts,
        _AD9528_ARM64 if zcu102 else _AD9528_ARM,
        _WIDE if zcu102 else _NARROW,
        (10e9 if zcu102 else 5e9, project),
        {
            "orx": _Node(dts, 120 if zcu102 else 107, 4),
            "tx": _Node(dts, 100 if zcu102 else 87, 2, 14, 2),
        },
        {
            "orx": (154 if zcu102 else 141, "XCVR_CPLL"),
            "tx": (171 if zcu102 else 158, "XCVR_QPLL"),
        },
        (
            f"{fsm}:21 the transmit and the observation link; :67 the AD9528"
            " provides SYSREF",
            f"{dts}:{221 if zcu102 else 202} the part;"
            f" :{'128,137' if zcu102 else '115,124'} the clock generators and"
            f" :{'148,165' if zcu102 else '135,152'} the transceivers take"
            " channel 1",
            _SHARED_BOOT,
        ),
    )


# --- HMC7044 boards


def _hmc7044_values(dts: str, vcxo: int, pll2: int) -> dict[str, Val]:
    """Expected values of an HMC7044.

    Args:
        dts: Device tree file.
        vcxo: Line of the VCXO rate.
        pll2: Line of the PLL2 rate.

    Returns:
        dict[str, Val]: The two rates, and PLL2 as the driver sets it.
    """
    rate = f"{dts}:{pll2}"
    if dts in (_MODULE, _CARRIER, _PLUGGED):
        rate += f" (HMC7044_PLL2_OUTPUT_FREQUENCY, {_MODULE}:21)"
    return {
        "vcxo": Val(float(_VCXO), "dt", cite=f"{dts}:{vcxo}"),
        "vco": Val(float(_PLL2), "dt", cite=rate),
        "vcxo_doubler": Val(
            2, "runtime", cite=f"{_HMC7044}:1043-1062,1175-1177"
        ),
        "n2": Val(12, "runtime", cite=f"{_HMC7044}:1043-1069,1166-1171"),
        "r2": Val(1, "runtime", cite=f"{_HMC7044}:1043-1069,1158-1163"),
    }


_SYSREF_LINES = f"{_HMC7044}:810-822,2008-2044,2046-2099,2253-2338"
_SYSREF_NOTE = (
    "The driver takes the LMFC rate the links have in common, which is that"
    " of the observation link. The tree sets no upper limit"
    f" ({_HMC7044}:1720-1722), so the driver sets every SYSREF channel to it"
    " when the links start."
)


def _core_clock_lines(roles: tuple[str, ...]) -> str:
    """Driver lines that set the device clock of the links.

    Args:
        roles: Roles of the channel.

    Returns:
        str: Files and lines.
    """
    lines = []
    if any(not role.startswith("tx.") for role in roles):
        lines.append(f"{_JESD_RX}:135-143,854-856")
    if any(role.startswith("tx.") for role in roles):
        lines.append(f"{_JESD_TX}:107-115,615-617")
    return ", ".join(lines)


def _hmc7044_outputs(
    dts: str, pll2: int, outs: tuple[_Out, ...], chip: str = ""
) -> tuple[tuple[RefOut, ...], tuple[Conflict, ...]]:
    """Expected values of the channels of an HMC7044.

    Args:
        dts: Device tree file of the chip.
        pll2: Line of the PLL2 rate.
        outs: The channels.
        chip: Name of the chip, ``""`` for the clock chip of the board.

    Returns:
        tuple[tuple[RefOut, ...], tuple[Conflict, ...]]: The outputs, and
        the conflicts between the device tree and the drivers.
    """
    outputs, conflicts = [], []
    for out in outs:
        where = f"{out.dts or dts}:{out.line}"
        rate_cite = f"{where} (divider of the rate at {dts}:{pll2})"
        divider = out.runtime or out.divider
        rate = _exact(_PLL2, divider)
        if not out.runtime:
            values = (
                Val(rate, "dt", cite=rate_cite),
                Val(divider, "dt", cite=where),
            )
        elif out.runtime == out.divider:
            lines = _core_clock_lines(out.roles)
            text = f"{lines} (the device tree states the same at {where})"
            values = (
                Val(rate, "runtime", cite=text),
                Val(divider, "runtime", cite=text),
            )
        else:
            cites = (_SYSREF_LINES, where)
            found = {"rate_hz": rate, "divider": divider}
            in_tree = {
                "rate_hz": _exact(_PLL2, out.divider),
                "divider": out.divider,
            }
            values = (
                _pair(rate, in_tree["rate_hz"], cites),
                _pair(divider, out.divider, cites),
            )
            conflicts.extend(
                _sysref_conflicts(
                    out.label, found, in_tree, cites, _SYSREF_NOTE
                )
            )
        outputs.append(
            RefOut(
                out.label,
                out.channel,
                out.roles,
                *values,
                parent="vco",
                chip=chip,
            )
        )
    return tuple(outputs), tuple(conflicts)


_TX_OBS_REF = ("orx.fpga-ref", "tx.fpga-ref")
_TX_OBS_CORE = ("orx.fpga-link", "tx.fpga-link")
_TX_OBS_SYSREF = ("orx.fpga-sysref", "tx.fpga-sysref")
_RX_REF = ("rx.fpga-ref",)
_RX_CORE = ("rx.fpga-link",)
_RX_SYSREF = ("rx.fpga-sysref",)


def _hmc7044_evidence(dts: str, bandwidth: str) -> tuple[str, ...]:
    """Files and lines behind every HMC7044 board.

    Args:
        dts: File of the profiles.
        bandwidth: Lines of ``adi,orx-profile-rf-bandwidth_hz``, one for
            each transceiver of the file.

    Returns:
        tuple[str, ...]: The evidence.
    """
    return (
        f"{_ADRV9009}:5580-5616 the driver sets the device clock to the rate"
        " the profile names, which is the one of the tree",
        f"{dts}:{bandwidth} the observation bandwidth is 200 MHz and not"
        " above, so the driver keeps the framing of framer B"
        f" ({_ADRV9009}:5651-5670)",
        f"{_JESD_CORE}:304-341 link clock, lane rate / 40; :396-447 LMFC rate",
    )


# Neither project sets the selects, so they are those of the core
_CORE_PLL = ("XCVR_QPLL", f"{_CORE_DEFAULT}:59 (SYS_CLK_SEL)")
_CORE_OUT = ("XCVR_REFCLK_DIV2", f"{_CORE_DEFAULT}:60 (OUT_CLK_SEL)")


def _core_select(dts: str, line: int, pll: str) -> _Select:
    """Selects of a link whose HDL project leaves them to the core.

    Args:
        dts: Device tree file.
        line: Line of ``adi,sys-clk-select``.
        pll: PLL of the device tree.

    Returns:
        _Select: The selects.
    """
    return _Select(dts, line, pll, *_CORE_PLL, *_CORE_OUT)


def _multi(
    tree: _Tree,
    nodes: Mapping[str, _Node],
    selects: Mapping[str, _Select | None],
    fpga: Mapping[str, _Fpga],
    built: Mapping[str, tuple[float, str]],
    samples: Mapping[str, tuple[int, str]],
) -> tuple[tuple[RefLink, ...], tuple[Conflict, ...]]:
    """Links of a board whose transceivers share the FPGA links.

    Args:
        tree: Where the profile is stated.
        nodes: Link cores by link name.
        selects: Transceiver selects by link name, empty on Intel.
        fpga: The FPGA links.
        built: Lane rates of the HDL project, where it states them.
        samples: S of the HDL project, where it states it.

    Returns:
        tuple[tuple[RefLink, ...], tuple[Conflict, ...]]: The links and
        their conflicts.
    """
    found = [
        _link(
            name,
            tree,
            nodes[name],
            _WIDE,
            selects.get(name),
            built.get(name),
            fpga[name],
            samples.get(name),
        )
        for name in _LINKS
    ]
    return (
        tuple(link for link, _ in found),
        tuple(item for _, items in found for item in items),
    )


def _project_links(
    project: str, chips: int
) -> tuple[dict[str, _Fpga], dict[str, tuple[int, str]]]:
    """The FPGA links as the HDL project of a Xilinx carrier states them.

    Args:
        project: ``system_project.tcl`` with M, L and S of RX, TX and the
            observation link in lines 28 to 36.
        chips: Number of transceivers.

    Returns:
        tuple[dict[str, _Fpga], dict[str, tuple[int, str]]]: M and L by
        link, and S by link.
    """
    first = {"rx": 28, "tx": 31, "orx": 34}
    size = {"rx": (4, 2), "tx": (4, 4), "orx": (2, 2)}
    fpga = {
        name: _Fpga(
            chips * size[name][0],
            chips * size[name][1],
            f"{project}:{line}-{line + 1}",
        )
        for name, line in first.items()
    }
    return fpga, {name: (1, f"{project}:{first[name] + 2}") for name in first}


def _fmcomms8_channels(
    lines: tuple[int, ...], core_first: bool, dts: str = ""
) -> tuple[_Out, ...]:
    """The ten channels of the HMC7044 of FMCOMMS8.

    Args:
        lines: Lines of the dividers, by channel.
        core_first: Channels 6 and 7 are the device clocks and 8 and 9 the
            SYSREF of the FPGA (Arria 10), or the other way round (zcu102).
        dts: File of channels 6 to 9, when it is not that of the chip.

    Returns:
        tuple[_Out, ...]: The channels.
    """
    core, sysref = (6, 8) if core_first else (8, 6)
    # The Arria 10 project feeds all three links from the SYSREF input of TX
    tx_sysref, rx_sysref = _TX_OBS_SYSREF, _RX_SYSREF
    if core_first:
        tx_sysref, rx_sysref = (*_RX_SYSREF, *_TX_OBS_SYSREF), ()
    return (
        _Out("DEV_REFCLK_C", 0, _DEVICE, 12, lines[0]),
        _Out("DEV_SYSREF_C", 1, _SYSREF, 3840, lines[1], 768),
        _Out("DEV_REFCLK_D", 2, _DEVICE, 12, lines[2]),
        _Out("DEV_SYSREF_D", 3, _SYSREF, 3840, lines[3], 768),
        _Out("JESD_REFCLK_TX_OBS_CD", 4, _TX_OBS_REF, 12, lines[4]),
        _Out("JESD_REFCLK_RX_CD", 5, _RX_REF, 12, lines[5]),
        _Out(
            "CORE_CLK_TX_OBS_CD", core, _TX_OBS_CORE, 24, lines[core], 24, dts
        ),
        _Out(
            "CORE_CLK_RX_CD", core + 1, _RX_CORE, 12, lines[core + 1], 12, dts
        ),
        _Out(
            "FPGA_SYSREF_TX_OBS_CD",
            sysref,
            tx_sysref,
            3840,
            lines[sysref],
            768,
            dts,
        ),
        _Out(
            "FPGA_SYSREF_RX_CD",
            sysref + 1,
            rx_sysref,
            3840,
            lines[sysref + 1],
            768,
            dts,
        ),
    )


_FMCOMMS8_SYSREFS = ("FPGA_SYSREF_TX_OBS_CD", "FPGA_SYSREF_RX_CD")


def _fmcomms8_zcu102() -> Reference:
    """Reference of FMCOMMS8 on zcu102.

    Returns:
        Reference: Expected values with sources.
    """
    base = f"{_ARM64}/adi-fmcomms8.dtsi"
    dts = f"{_ZCU102}adrv9009-fmcomms8.dts"
    fsm = f"{_ZCU102}adrv9009-fmcomms8-jesd204-fsm.dts"
    project = "projects/fmcomms8/zcu102/system_project.tcl"
    bd = "projects/fmcomms8/common/fmcomms8_bd.tcl"
    top = "projects/fmcomms8/zcu102/system_top.v"
    tree = _Tree(base, 34, 54, 74, 104, 138, 169)
    fpga, samples = _project_links(project, 2)
    links, conflicts = _multi(
        tree,
        {
            "rx": _Node(dts, 164, 4),
            "orx": _Node(dts, 180, 4),
            "tx": _Node(dts, 196, 2, 14, 2),
        },
        {
            "rx": _core_select(dts, 114, "XCVR_CPLL"),
            "orx": _core_select(dts, 131, "XCVR_CPLL"),
            "tx": _core_select(dts, 148, "XCVR_QPLL"),
        },
        fpga,
        {},
        samples,
    )
    outputs, changed = _hmc7044_outputs(
        base,
        736,
        _fmcomms8_channels(
            (760, 767, 777, 784, 794, 800, 806, 815, 824, 830), False
        ),
    )
    return Reference(
        links=links,
        clock=_hmc7044_values(base, 734, 736),
        outputs=outputs,
        board_only=_FMCOMMS8_SYSREFS,
        conflicts=(*conflicts, *changed),
        evidence=(
            f"{fsm}:20,38 the device clocks of the two transceivers;"
            " :50,59,68 the transceiver references; :97 the HMC7044 provides"
            " SYSREF",
            f"{dts}:158,174,190 the device clocks of the link cores",
            f"{base}:385-391,405-411,425-434,455-458,489-492,520-525 the"
            " second transceiver has the same framing and rates",
            f"{bd}:79,111,143 only the TX instance has access to the QPLL;"
            " :181-190 the references of the PLLs; :207,219,259 the device"
            " clocks",
            f"{top}:339,340,358 RX takes the SYSREF of channel 7, ORX and TX"
            " that of channel 6",
            *_hmc7044_evidence(base, "142,493"),
        ),
    )


def _fmcomms8_a10soc() -> Reference:
    """Reference of FMCOMMS8 on the Arria 10 SoC development kit.

    Returns:
        Reference: Expected values with sources.
    """
    base = f"{_SOCFPGA}/adi-fmcomms8.dtsi"
    dts = f"{_SOCFPGA}/socfpga_arria10_socdk_fmcomms8.dts"
    qsys = "projects/fmcomms8/common/fmcomms8_qsys.tcl"
    top = "projects/fmcomms8/a10soc/system_top.v"
    tree = _Tree(base, 36, 56, 76, 106, 140, 171)
    links, conflicts = _multi(
        tree,
        {
            "rx": _Node(dts, 149, 4),
            "orx": _Node(dts, 170, 2),
            "tx": _Node(dts, 191, 2),
        },
        {},
        {
            "rx": _Fpga(8, 4, f"{qsys}:15-16"),
            "orx": _Fpga(4, 4, f"{qsys}:23-24"),
            "tx": _Fpga(8, 8, f"{qsys}:7-8"),
        },
        {
            "rx": (9840e6, f"{qsys}:75"),
            "orx": (9840e6, f"{qsys}:97"),
            "tx": (9840e6, f"{qsys}:52"),
        },
        {},
    )
    outputs, changed = _hmc7044_outputs(
        base,
        738,
        _fmcomms8_channels(
            (762, 769, 778, 785, 794, 800, 304, 312, 320, 329), True, dts
        ),
    )
    return Reference(
        links=links,
        clock=_hmc7044_values(base, 736, 738),
        outputs=outputs,
        board_only=_FMCOMMS8_SYSREFS,
        conflicts=(*conflicts, *changed),
        evidence=(
            f"{dts}:346,371 the device clocks of the two transceivers;"
            " :79,99,125 the transceiver references; :143,164,185 the device"
            " clocks of the link cores; :278 the HMC7044 provides SYSREF",
            f"{dts}:302-334 channels 6 to 9 are the other way round than in"
            " the file it includes, and :306,314 the device clocks are no"
            " SYSREF channels",
            f"{base}:387-393,407-413,427-436,457-460,491-494,522-527 the"
            " second transceiver has the same framing and rates",
            f"{qsys}:34-36 the lane rate and the reference are rounded up"
            " because the fPLL takes no fractions; :56,78,100 the link clocks"
            " come from outside",
            f"{top}:407-419 the device clocks, references and SYSREF: all"
            " three links take sysref_c",
            "projects/fmcomms8/a10soc/system_project.tcl:85-88,109-112 the"
            " pins of the device clocks and of SYSREF are the other way round"
            " than on zcu102",
            f"{_ALTERA}:506-510 the ATX PLL makes the transmit lane clock and"
            " the CDR the receive ones",
            *_hmc7044_evidence(base, "144,495"),
        ),
    )


# --- ADRV9009-ZU11EG

_MODULE_BD = "projects/adrv9009zu11eg/common/adrv9009zu11eg_bd.tcl"

_MODULE_CHANNELS = (
    _Out("DEV_REFCLK_A", 0, _DEVICE, 12, 952),
    _Out("DEV_SYSREF_A", 1, _SYSREF, 3840, 959, 768),
    _Out("DEV_REFCLK_B", 2, _DEVICE, 12, 968),
    _Out("DEV_SYSREF_B", 3, _SYSREF, 3840, 975, 768),
    _Out("JESD_REFCLK_TX_OBS_AB", 4, _TX_OBS_REF, 12, 984),
    _Out("JESD_REFCLK_RX_AB", 5, _RX_REF, 12, 990),
    _Out("CORE_CLK_TX_OBS_AB", 6, _TX_OBS_CORE, 24, 996, 24),
    _Out("CORE_CLK_RX_AB", 7, _RX_CORE, 12, 1002, 12),
    _Out("FPGA_SYSREF_TX_OBS_AB", 8, _TX_OBS_SYSREF, 3840, 1008, 768),
    _Out("FPGA_SYSREF_RX_AB", 9, _RX_SYSREF, 3840, 1016, 768),
)

_CARRIER_CHANNELS = (
    _Out("CAR_REFCLK_OUT0", 0, (), 96, 501),
    _Out("CAR_REFCLK_OUT2", 2, (), 96, 508),
    _Out("CAR_SYNC_OUT1", 5, (), 3840, 515, 768),
    _Out("CAR_SYNC_OUT2", 6, (), 3840, 525, 768),
    _Out("CAR_REFCLK_OUT3", 8, (), 96, 535),
    _Out("CAR_REFCLK_OUT4", 9, (), 96, 542),
    _Out("CAR_REFCLK_QSFP", 10, (), 96, 549),
    _Out("CAR_REFCLK_SFP", 11, (), 24, 556),
)

# Channels of the HMC7044 of FMCOMMS8 the tree of the module has a node for.
# The device clocks and the SYSREF of the FPGA come from the module.
_PLUGGED_CHANNELS = (
    _Out("DEV_REFCLK_C", 0, _DEVICE, 12, 873),
    _Out("DEV_SYSREF_C", 1, _SYSREF, 3840, 880, 768),
    _Out("DEV_REFCLK_D", 2, _DEVICE, 12, 890),
    _Out("DEV_SYSREF_D", 3, _SYSREF, 3840, 897, 768),
    _Out("JESD_REFCLK_TX_OBS_CD", 4, _TX_OBS_REF, 12, 907),
    _Out("JESD_REFCLK_RX_CD", 5, _RX_REF, 12, 913),
)


def _outside_channels(runtime: int) -> tuple[_Out, ...]:
    """Channels of the HMC7044 that clocks other modules.

    Args:
        runtime: Divider of the SYSREF channels once the links run, or 0
            when the chip takes no part in the JESD204 framework.

    Returns:
        tuple[_Out, ...]: The channels.
    """
    return (
        _Out("EXT_SYNC_OUT1", 4, (), 3840, 654, runtime),
        _Out("EXT_REFCLK_OUT0", 5, (), 96, 664),
        _Out("EXT_SYNC_OUT2", 6, (), 3840, 671, runtime),
        _Out("EXT_REFCLK_OUT2", 12, (), 96, 681),
    )


def _module(variant: str, chips: int, evidence: tuple[str, ...]) -> Reference:
    """Reference of the module, alone or with FMCOMMS8.

    Args:
        variant: ``"default"``, ``"multisom_primary"`` or
            ``"multisom_secondary"``. It says what the HMC7044 for the
            outside does: nothing with the links, start SYSREF, or be off.
        chips: Number of transceivers, 2 or 4.
        evidence: Files and lines particular to the entry.

    Returns:
        Reference: Expected values with sources.
    """
    plugged = chips == 4
    name = "adrv2crr_fmcomms8" if plugged else "adrv2crr_fmc"
    project = f"projects/adrv9009zu11eg/{name}/system_project.tcl"
    top = f"projects/adrv9009zu11eg/{name}/system_top.v"
    # The tree with FMCOMMS8 states N = 16 and CS = 0 anew
    tx = _Node(_MODULE, 1310, 2, 14, 2)
    if plugged:
        tx = _Node(_MODULE, 1310, 2)
    fpga, samples = _project_links(project, chips)
    links, conflicts = _multi(
        _Tree(_MODULE, 211, 231, 251, 281, 315, 346),
        {
            "rx": _Node(_MODULE, 1245, 4),
            "orx": _Node(_MODULE, 1278, 4),
            "tx": tx,
        },
        {
            "rx": _core_select(_MODULE, 1228, "XCVR_CPLL"),
            "orx": _core_select(_MODULE, 1261, "XCVR_CPLL"),
            "tx": _core_select(_MODULE, 1294, "XCVR_QPLL"),
        },
        fpga,
        {},
        samples,
    )
    upstream = {"hmc7044_car": _hmc7044_values(_CARRIER, 474, 476)}
    found = [
        _hmc7044_outputs(_MODULE, 928, _MODULE_CHANNELS),
        _hmc7044_outputs(_CARRIER, 476, _CARRIER_CHANNELS, "hmc7044_car"),
    ]
    if plugged:
        upstream["hmc7044_fmc"] = _hmc7044_values(_PLUGGED, 845, 847)
        found.append(
            _hmc7044_outputs(_PLUGGED, 847, _PLUGGED_CHANNELS, "hmc7044_fmc")
        )
    if variant != "multisom_secondary":
        upstream["hmc7044_ext"] = _hmc7044_values(_CARRIER, 626, 628)
        outside = _outside_channels(768 if variant == "multisom_primary" else 0)
        found.append(_hmc7044_outputs(_CARRIER, 628, outside, "hmc7044_ext"))
    upstream["ad9545"] = {
        "vcxo": Val(49_152_000.0, "dt", cite=f"{_CARRIER}:342")
    }
    q0a = RefOut(
        "AD9545_Q0A",
        0,
        (),
        Val(30.72e6, "dt", cite=f"{_CARRIER}:351-352"),
        chip="ad9545",
    )
    outputs = (*(out for outs, _ in found for out in outs), q0a)
    second = "575-581,595-601,615-624,645-648,679-682,710-715"
    return Reference(
        links=links,
        clock=_hmc7044_values(_MODULE, 926, 928),
        upstream=upstream,
        outputs=outputs,
        board_only=tuple(
            out.label
            for out in outputs
            if all(role.endswith(".fpga-sysref") for role in out.roles)
        ),
        conflicts=(
            *conflicts,
            *(item for _, items in found for item in items),
        ),
        evidence=(
            *evidence,
            f"{_BOARD}-jesd204-fsm.dts:57,65,73 the device clocks of the link"
            " cores; :101-125 the HMC7044 of the module and of the carrier"
            " take part in the JESD204 framework",
            f"{_BOARD}.dts:31-34 channel 2 of the carrier is the reference of"
            " the module",
            f"{_MODULE}:{second} the second transceiver has the same framing"
            " and rates",
            f"{_MODULE_BD}:259,293,331 only the TX instance has access to the"
            " QPLL; :375-384 the references of the PLLs;"
            f" :{'403,416,484' if plugged else '552,565,605'} the device"
            " clocks",
            f"{top}:{'767,768,786' if plugged else '514,515,533'} RX takes the"
            " SYSREF of channel 9, ORX and TX that of channel 8",
            f"{_CARRIER}:334-352 the AD9545 makes 30.72 MHz. No device tree"
            " node takes it",
            *_hmc7044_evidence(_MODULE, "319,683"),
        ),
    )


_ALONE = (f"{_BOARD}-jesd204-fsm.dts:82,90,98 the transceiver references",)
_PLUGGED_EVIDENCE = (
    f"{_PLUGGED}:44-46 the transmit link core, with N = 16, CS = 0 and the 16"
    " converters of all chips",
    f"{_PLUGGED}:121-127,141-147,161-170,191-194,225-228,256-261 and"
    " :491-497,511-517,531-540,561-564,595-598,626-631 the two transceivers"
    " of FMCOMMS8 have the same framing and rates as those of the module",
    f"{_PLUGGED}:229,599 their observation bandwidth is 200 MHz as well",
    f"{_PLUGGED}:831 channel 9 of the carrier is the reference of the HMC7044"
    " of FMCOMMS8",
    f"{_BOARD}-sync-fmcomms8-jesd204-fsm.dts:78,86,94 the device clocks of"
    " all four transceivers come from the module; :103,111,119 half of the"
    " transceivers of the FPGA take their reference from FMCOMMS8;"
    " :122-164 all three HMC7044 take part in the JESD204 framework",
    "projects/adrv9009zu11eg/adrv2crr_fmcomms8/system_bd.tcl:61-70 the"
    " references of the PLLs of lanes 8 to 15",
)

# What the three trees of a board do with the HMC7044 for the outside
_NO_PART = (
    f"{_CARRIER}:610-684 the tree does not add the HMC7044 for the outside to"
    " the JESD204 framework, so its SYSREF channels keep the divider of the"
    " tree",
)


# --- Entries

_GAPS: dict[str, str] = {
    "reference-is-not-the-link-clock": (
        "The FPGA model takes the output clock select XCVR_REFCLK to mean"
        " that the transceiver reference is the link clock, lane rate / 40."
        " The transmit and observation links of this board have twice that"
        " as their reference and get the link clock on another path, so the"
        " model finds no solution for them"
    ),
    "sysref-generator": (
        "The SYSREF of this board, 3.84 MHz, comes from the SYSREF generator"
        " of the AD9528 (K divider 16). The model of the chip has the"
        " generator, but a system never asks it for SYSREF: it requests"
        " SYSREF as a channel divider output. That would take a divider of"
        " 320 from the 1228.8 MHz the channels divide, and a channel divider"
        " ends at 256 on the part"
    ),
    "observation-lane-rate": (
        "The receive model of the ADRV9009, the closest adijif has to the"
        " observation receiver, refuses lane rates below 3686.4 Mbps. The"
        " observation link of this board runs at 2457.6 Mbps"
    ),
    "filters-not-in-the-solution": (
        "The solved configuration of the ADRV9009 models, those with one"
        " link included, states neither decimation nor interpolation, so the"
        " filters of the profile cannot be compared with it"
    ),
}

_BOOT = "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb"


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


def _module_entry(
    name: str, boot_dir: str, variant: str, chips: int, *evidence: str
) -> KuiperEntry:
    """Entry of the module on its carrier.

    Args:
        name: Kuiper project name.
        boot_dir: Boot directory.
        variant: Variant name.
        chips: Number of transceivers, 2 or 4.
        evidence: Files and lines particular to the entry.

    Returns:
        KuiperEntry: The entry.
    """
    return _entry(
        "zynqmp",
        name,
        "adrv2crr_fmc",
        boot_dir,
        "adrv9009zu11eg" if chips == 2 else "adrv9009zu11eg_fmcomms8",
        variant,
        "reference-is-not-the-link-clock",
        "filters-not-in-the-solution",
        kuiper_carrier="adrv9009zu11eg_adrv2crr",
        reference=_module(
            variant,
            chips,
            (*evidence, *(_ALONE if chips == 2 else _PLUGGED_EVIDENCE)),
        ),
    )


_PRIMARY = ":43-51 the HMC7044 for the outside starts SYSREF; :35-41 the one of the carrier follows it"
_SECONDARY = ":34-37 the HMC7044 of the carrier takes SYSREF from another module; :39-41 the one for the outside is off"

ENTRIES = (
    _entry(
        "zynqmp",
        "adrv9009",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9009",
        "adrv9009",
        "default",
        "reference-is-not-the-link-clock",
        "filters-not-in-the-solution",
        reference=_adrv9009_zcu102(),
    ),
    _entry(
        "zynq",
        "adrv9009",
        "zc706",
        "zynq-zc706-adv7511-adrv9009",
        "adrv9009",
        "default",
        "reference-is-not-the-link-clock",
        "sysref-generator",
        "observation-lane-rate",
        "filters-not-in-the-solution",
        reference=_adrv9009_zc706(),
    ),
    _entry(
        "zynqmp",
        "adrv9008-1",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9008-1-2/zynqmp-zcu102-rev10-adrv9008-1",
        "adrv9008_1",
        "default",
        "filters-not-in-the-solution",
        reference=_adrv9008_1("zcu102"),
    ),
    _entry(
        "zynq",
        "adrv9008-1",
        "zc706",
        "zynq-zc706-adv7511-adrv9008-1-2/zynq-zc706-adv7511-adrv9008-1",
        "adrv9008_1",
        "default",
        "sysref-generator",
        "filters-not-in-the-solution",
        reference=_adrv9008_1("zc706"),
    ),
    _entry(
        "zynqmp",
        "adrv9008-2",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9008-1-2/zynqmp-zcu102-rev10-adrv9008-2",
        "adrv9008_2",
        "default",
        "reference-is-not-the-link-clock",
        "filters-not-in-the-solution",
        reference=_adrv9008_2("zcu102"),
    ),
    _entry(
        "zynq",
        "adrv9008-2",
        "zc706",
        "zynq-zc706-adv7511-adrv9008-1-2/zynq-zc706-adv7511-adrv9008-2",
        "adrv9008_2",
        "default",
        "reference-is-not-the-link-clock",
        "sysref-generator",
        "observation-lane-rate",
        "filters-not-in-the-solution",
        reference=_adrv9008_2("zc706"),
    ),
    _entry(
        "zynqmp",
        "fmcomms8",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv9009-fmcomms8",
        "fmcomms8",
        "default",
        "reference-is-not-the-link-clock",
        "filters-not-in-the-solution",
        reference=_fmcomms8_zcu102(),
    ),
    _entry(
        "arria10",
        "fmcomms8",
        "a10soc",
        "socfpga_arria10_socdk_fmcomms8",
        "fmcomms8",
        "default",
        "filters-not-in-the-solution",
        kuiper_carrier="socdk",
        reference=_fmcomms8_a10soc(),
    ),
    _module_entry("adrv9009zu11eg_adrv2crr", _BOOT, "default", 2, *_NO_PART),
    _module_entry(
        "multisom-primary",
        f"{_BOOT}/{_BOOT}-sync-multisom-primary",
        "multisom_primary",
        2,
        f"{_BOARD}-sync-jesd204-fsm-multisom-primary.dts{_PRIMARY}",
    ),
    _module_entry(
        "multisom-secondary",
        f"{_BOOT}/{_BOOT}-sync-multisom-secondary",
        "multisom_secondary",
        2,
        f"{_BOARD}-sync-jesd204-fsm-multisom-secondary.dts{_SECONDARY}",
    ),
    _module_entry(
        "fmcomms8", f"{_BOOT}-sync-fmcomms8", "default", 4, *_NO_PART
    ),
    _module_entry(
        "fmcomms8_multisom_primary",
        f"{_BOOT}-sync-fmcomms8/{_BOOT}-sync-fmcomms8-multisom-primary",
        "multisom_primary",
        4,
        f"{_BOARD}-sync-fmcomms8-jesd204-fsm-multisom-primary.dts{_PRIMARY}",
    ),
    _module_entry(
        "fmcomms8_multisom_secondary",
        f"{_BOOT}-sync-fmcomms8/{_BOOT}-sync-fmcomms8-multisom-secondary",
        "multisom_secondary",
        4,
        f"{_BOARD}-sync-fmcomms8-jesd204-fsm-multisom-secondary.dts{_SECONDARY}",
    ),
)
