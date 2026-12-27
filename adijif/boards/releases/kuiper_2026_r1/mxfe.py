"""Kuiper 2026_R1: AD9081, AD9082 and AD9209 on FMCA-EBZ, and Stingray.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped.

Which source wins:

- framing, converter rates, decimation, interpolation, clock dividers and
  transceiver selects: the device tree;
- the dividers and the doubler of PLL2 of the HMC7044: its driver, which
  works them out from the two rates of the device tree;
- the dividers of the on-chip PLL of the converter: the AD9081 driver, which
  takes the first set its search finds;
- the crossbar from the receive main data paths to the channelizers: the
  AD9081 driver, which sets a fixed one;
- SYSREF: the HMC7044 driver. It replaces the dividers of the device tree
  when the links start (see ``sysref_policy``, rule ``hmc7044``);
- the device clocks of the FPGA: the driver of the JESD204 link core, which
  sets them when the links start;
- the reference and feedback dividers of a transceiver PLL on zcu102 and
  zc706: the driver, which takes the first set its search finds;
- the lane rate: the HDL project, or the JESD204 core driver where the
  device tree runs another rate than the project was built for;
- the transceivers of a Versal carrier: the HDL project. No driver changes
  them, so a reference the device tree sets to another rate than the project
  was built for is not reconciled. The tree is chosen there, because it is
  what the clock chip makes, and a ``Conflict`` states both.

Derived from source, not observed on hardware.

The five ``m8_l4`` trees on zcu102 share one BOOT.BIN; the first of them is
the default variant of that carrier.
"""

import dataclasses
from fractions import Fraction
from types import MappingProxyType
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
_HMC7044 = "drivers/iio/frequency/hmc7044.c"
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_XCVR = "drivers/iio/jesd204/xilinx_transceiver.c"
_AD9081 = "drivers/iio/adc/ad9081.c"
_AD9081_ADC = "drivers/iio/adc/ad9081/adi_ad9081_adc.c"
_AD9081_DEVICE = "drivers/iio/adc/ad9081/adi_ad9081_device.c"
_BD = "projects/ad9081_fmca_ebz/common/ad9081_fmca_ebz_bd.tcl"
_FMC = "projects/ad9081_fmca_ebz/common/ad9081_fmca_ebz_fmc.txt"
_ZCU102_TOP = "projects/ad9081_fmca_ebz/zcu102/system_top.v"

# The outputs by what they drive. Channel 12 is the transceiver reference
# and channel 13 the SYSREF of both FPGA links.
_DEVICE = ("mxfe.device-clock",)
_SYSREF = ("rx.sysref", "tx.sysref")
_TX_CORE = ("tx.fpga-link",)
_RX_CORE = ("rx.fpga-link",)
_FPGA_REF = ("rx.fpga-ref", "tx.fpga-ref")
_FPGA_SYSREF = ("rx.fpga-sysref", "tx.fpga-sysref")


class _Out(NamedTuple):
    """One HMC7044 channel as a device tree states it."""

    label: str
    """``adi,extended-name``."""

    channel: int
    roles: tuple[str, ...]
    divider: int
    """``adi,divider``."""

    line: int
    """Line of the divider."""

    runtime: int = 0
    """Divider the drivers leave, where they set the rate of the channel
    when the links start. 0 for a channel they do not touch."""

    dts: str = ""
    """File of the line, when it is not the main file of the reference."""

    enabled: bool = True
    """False for a channel with ``adi,disable``."""

    built: tuple[float, str, str] | None = None
    """Rate the HDL project expects of the channel, where it states it and
    what follows, when no driver reconciles it with the device tree."""


def _divided(parent_hz: int, divider: int) -> float | Fraction:
    """Rate of a channel, exact.

    Args:
        parent_hz: Rate the divider divides.
        divider: Divider.

    Returns:
        float | Fraction: A ``Fraction`` when it is not a whole number of
        hertz.
    """
    rate = Fraction(parent_hz, divider)
    return float(rate) if rate.denominator == 1 else rate


def _runtime_cite(roles: tuple[str, ...]) -> tuple[str, str]:
    """Driver lines that set the rate of a channel, and what they do.

    Args:
        roles: Roles of the channel.

    Returns:
        tuple[str, str]: Files and lines, and a note.
    """
    if all(role.endswith("sysref") for role in roles):
        return (
            f"{_HMC7044}:810-822,2008-2044,2046-2099,2253-2338",
            "The driver takes the LMFC or LEMC rate the links have in common and"
            " halves it until it is not above the largest SYSREF rate of the"
            " device tree, 2 MHz, or no longer divides exactly. It sets"
            " every SYSREF channel to the result, rounded to whole hertz,"
            " when the links start.",
        )
    lines = (
        f"{_JESD_RX}:135-143,854-856"
        if roles == _RX_CORE
        else f"{_JESD_TX}:107-115,615-617"
    )
    return (
        lines,
        "When the links start, the driver of the link core sets its device"
        " clock to the link clock (lane rate / 40, or / 66 for 64B66B),"
        " times the width of the link layer (4 octets, or 8), over the width"
        " of the transport layer.",
    )


def _output(
    out: _Out, main: str, pll2_hz: int, pll2_cite: str
) -> tuple[RefOut, tuple[Conflict, ...]]:
    """Expected values of one HMC7044 channel.

    Args:
        out: The channel.
        main: Main device tree file of the reference.
        pll2_hz: Rate the dividers divide.
        pll2_cite: File and line of that rate.

    Returns:
        tuple[RefOut, tuple[Conflict, ...]]: The output, and the conflicts
        between the device tree and the driver.
    """
    where = f"{out.dts or main}:{out.line}"
    in_tree = {
        "rate_hz": _divided(pll2_hz, out.divider),
        "divider": out.divider,
    }
    cites = {
        "rate_hz": f"{where} (divider of the rate at {pll2_cite})",
        "divider": where,
    }
    if not out.runtime:
        values = {
            key: Val(value, "dt", cite=cites[key])
            for key, value in in_tree.items()
        }
        conflicts = ()
        if out.built:
            rate, built, follows = out.built
            values["rate_hz"] = Val(
                in_tree["rate_hz"], "dt", {"hdl": rate}, cites["rate_hz"]
            )
            conflicts = (
                Conflict(
                    path=f"outputs.{out.label}.rate_hz",
                    chosen="dt",
                    values={"dt": in_tree["rate_hz"], "hdl": rate},
                    cites={"dt": cites["rate_hz"], "hdl": built},
                    note="The clock chip makes the rate of the device tree."
                    " The transceiver PLL of the bitstream is generated for"
                    " the other one. No driver changes either: this carrier"
                    " has no transceiver driver, and the lane clock of the"
                    " device tree is a fixed clock at the lane rate, so the"
                    " drivers of the link cores leave the reference alone"
                    f" ({_JESD_RX}:872-876, {_JESD_TX}:633-637). {follows}"
                    " Not observed on hardware.",
                ),
            )
    else:
        lines, note = _runtime_cite(out.roles)
        found = {
            "rate_hz": _divided(pll2_hz, out.runtime),
            "divider": out.runtime,
        }
        same = out.runtime == out.divider
        text = f"{lines} (the device tree states the same at {where})"
        values = {
            key: Val(
                value,
                "runtime",
                {} if same else {"dt": in_tree[key]},
                text if same else lines,
            )
            for key, value in found.items()
        }
        conflicts = tuple(
            Conflict(
                path=f"outputs.{out.label}.{key}",
                chosen="runtime",
                values={"runtime": found[key], "dt": in_tree[key]},
                cites={"runtime": lines, "dt": cites[key]},
                note=note,
            )
            for key in found
            if not same
        )
    output = RefOut(
        out.label,
        out.channel,
        out.roles,
        values["rate_hz"],
        values["divider"],
        parent="vco",
        enabled=out.enabled,
    )
    return output, conflicts


class _OnChipPll(NamedTuple):
    """Dividers of the clock tree of the converter, as its driver finds them.

    The driver takes the first set that makes the DAC rate of the device tree
    from the device clock. It tries R from 1, D from 1, then N 5, 7, 8 and 11
    for the whole M of the feedback that goes with it, for a phase detector
    of up to 750 MHz, a VCO of 5.8 to 12 GHz and N * M below 256. A test
    repeats the search.
    """

    r: int
    d: int
    m_vco: int
    """N of the driver, 5, 7, 8 or 11."""

    n_vco: int
    """M of the driver, 2 to 50."""

    l: int = 0  # noqa: E741
    """DAC rate over ADC rate, for a part without a transmit side. The two
    rates of any other part say it."""

    def values(self) -> dict[str, Val]:
        """Expected values by their place in a solution.

        Returns:
            dict[str, Val]: Expected values.
        """
        search = f"{_AD9081_DEVICE}:422-462"
        found = {
            "clocking_option": Val(
                "integrated_pll", "runtime", cite=f"{_AD9081_DEVICE}:591-593"
            )
        }
        if self.l:
            found["l"] = Val(
                self.l, "runtime", cite=f"{_AD9081_DEVICE}:638-660"
            )
        for name in ("r", "d", "m_vco", "n_vco"):
            found[f"pll_config.{name}"] = Val(
                getattr(self, name), "runtime", cite=search
            )
        return found


def _reference(
    dts: str,
    links: tuple[RefLink, ...],
    on_chip: _OnChipPll | None,
    outs: tuple[_Out, ...],
    pll2: tuple[int, object],
    dividers: tuple[int, int],
    vcxo: Val,
    conflicts: tuple[Conflict, ...],
    evidence: tuple[str, ...],
    common: tuple[str, ...] = (),
) -> Reference:
    """Reference of an MxFE board: its links and the HMC7044 channels.

    Args:
        dts: Device tree file that states the channels.
        links: The links.
        on_chip: Dividers of the on-chip PLL. None for a tree that bypasses
            it.
        outs: The channels.
        pll2: Rate of PLL2 (``adi,pll2-output-frequency``) and its lines.
        dividers: N2 and R2 as the driver works them out: the reduced
            fraction of the PLL2 rate over twice the VCXO rate.
        vcxo: Rate of the VCXO.
        conflicts: Values the sources state differently, other than what
            the drivers change on a clock channel.
        evidence: Further files and lines.
        common: Files and lines that hold for every tree of the same kind.
            Those of the JESD204B trees when omitted.

    Returns:
        Reference: Expected values with sources.
    """
    hz, line = pll2
    n2, r2 = dividers
    cite = f"{dts}:{line}"
    found = [_output(out, dts, hz, cite) for out in outs]
    return Reference(
        links=links,
        clock={
            "vcxo": vcxo,
            "vco": Val(float(hz), "dt", cite=cite),
            "vcxo_doubler": Val(
                2, "runtime", cite=f"{_HMC7044}:1043-1062,1175-1177"
            ),
            "n2": Val(n2, "runtime", cite=f"{_HMC7044}:1043-1069,1166-1171"),
            "r2": Val(r2, "runtime", cite=f"{_HMC7044}:1043-1069,1158-1163"),
        },
        outputs=tuple(output for output, _ in found),
        converters={"mxfe": on_chip.values()} if on_chip else {},
        # The preset leaves fpga.request_sysref off. No node of the tree
        # takes the outputs without a role, and no port of the HDL does
        board_only=tuple(
            out.label
            for out in outs
            if all(role.endswith(".fpga-sysref") for role in out.roles)
        ),
        conflicts=(
            *conflicts,
            *(item for _, items in found for item in items),
        ),
        evidence=(*evidence, *(common or _EVIDENCE)),
    )


def _at(paths: tuple[int, ...], count: int) -> tuple[bool, ...]:
    """Switch list of a set of data paths.

    Args:
        paths: Indices of the paths the tree has a node for.
        count: Number of paths of the part.

    Returns:
        tuple[bool, ...]: True for each path in use.
    """
    return tuple(index in paths for index in range(count))


def _adc(
    dts: str,
    rate: tuple[float, object],
    coarse: tuple[int, str],
    fine: tuple[int, str],
    M: int = 8,
) -> dict[str, Val]:
    """Receive data path: the ADC rate and how it is decimated.

    Args:
        dts: Device tree file that states the path.
        rate: Rate of the ADC and its lines.
        coarse: ``adi,decimation`` of the main data paths, and the line of
            each one in use.
        fine: That of the channelizers, likewise.
        M: Converters the data paths of the tree serve. M = 8 uses all
            four main data paths and channelizers 0, 1, 4 and 5, M = 4 the
            first two of each, M = 2 and 1 the first of each. It is not the
            M of the link where a tree leaves nodes the link does not use.

    Returns:
        dict[str, Val]: Expected values. The model has a factor for every
        path. That of a path that is off is not in the tree and has no
        effect.
    """
    main, channels = {
        8: ((0, 1, 2, 3), (0, 1, 4, 5)),
        4: ((0, 1), (0, 1)),
        2: ((0,), (0,)),
        1: ((0,), (0,)),
    }[M]
    off = "; the factor of a path that is off is not in the tree"
    hz, line = rate
    return {
        "converter_clock": Val(hz, "dt", cite=f"{dts}:{line}"),
        "cddc.enabled": Val(_at(main, 4), "dt", cite=f"{dts}:{coarse[1]}"),
        "cddc.decimations": Val(
            (coarse[0],) * 4,
            "dt",
            cite=f"{dts}:{coarse[1]}{'' if M == 8 else off}",
        ),
        "fddc.enabled": Val(_at(channels, 8), "dt", cite=f"{dts}:{fine[1]}"),
        "fddc.decimations": Val(
            (fine[0],) * 8, "dt", cite=f"{dts}:{fine[1]}{off}"
        ),
        # Main data path, from 1, of each channelizer
        "fddc.source": Val(
            (1, 2, 1, 2, 3, 4, 3, 4),
            "runtime",
            cite=f"{_AD9081_ADC}:2578-2583",
        ),
    }


def _dac(
    dts: str,
    rate: tuple[float, object],
    coarse: tuple[int, int],
    fine: tuple[int, int],
    sources: Val,
) -> dict[str, Val]:
    """Transmit data path: the DAC rate and the interpolation up to it.

    Args:
        dts: Device tree file that states the path.
        rate: Rate of the DAC and its lines.
        coarse: ``adi,interpolation`` of the main data paths and its line.
        fine: That of the channelizers and its line.
        sources: What feeds each of the four DACs, see ``_crossbar``.

    Returns:
        dict[str, Val]: Expected values.
    """
    hz, line = rate
    return {
        "converter_clock": Val(hz, "dt", cite=f"{dts}:{line}"),
        "cduc.interpolation": Val(coarse[0], "dt", cite=f"{dts}:{coarse[1]}"),
        "fduc.interpolation": Val(fine[0], "dt", cite=f"{dts}:{fine[1]}"),
        "cduc.sources": sources,
    }


def _crossbar(dts: str, lines: str) -> Val:
    """Transmit crossbar of the M = 8 trees.

    Args:
        dts: Device tree file.
        lines: Lines of the four ``adi,crossbar-select``.

    Returns:
        Val: Channelizer n on main data path n, which is DAC n, from 1.
    """
    return Val(((1,), (2,), (3,), (4,)), "dt", cite=f"{dts}:{lines}")


def _crossbar_1x(dts: str, lines: str, dacs: int = 2) -> Val:
    """Transmit crossbar of the trees whose channelizers do not interpolate.

    The driver then takes another crossbar than ``adi,crossbar-select``,
    which connects each DAC to the path of its own number where the tree
    does not say otherwise.

    Args:
        dts: Device tree file.
        lines: Lines of the ``reg`` of the DACs with a node, comma separated.
        dacs: Number of DACs with a node, from the first.

    Returns:
        Val: Path n on DAC n, from 1, for the DACs with a node.
    """
    named = {1: "the DAC", 2: "the two DACs", 4: "the four DACs"}[dacs]
    return Val(
        tuple((n + 1,) if n < dacs else () for n in range(4)),
        "runtime",
        cite=f"{_AD9081}:2179,4371-4378 ({dts}:{lines} {named})",
    )


class _Framing(NamedTuple):
    """JESD204C parameters a device tree states, next to M, L, F and Np."""

    S: int
    K: int
    subclass: int = 1


# Distance of each JESD parameter from ``adi,link-mode``. Some of the trees
# with JESD204C have no blank lines between the parameters.
_SPACED = {
    "subclass": 1,
    "jesd_class": 2,
    "M": 5,
    "F": 6,
    "K": 8,
    "N": 9,
    "Np": 10,
    "CS": 11,
    "L": 12,
    "S": 13,
    "HD": 14,
}
_COMPACT = {
    "subclass": 1,
    "jesd_class": 2,
    "M": 4,
    "F": 5,
    "K": 6,
    "N": 7,
    "Np": 8,
    "CS": 9,
    "L": 10,
    "S": 11,
    "HD": 12,
}


def _dividers(
    vco: float, rates: str, d: int = 1, **feedback: int
) -> dict[str, Val]:
    """Dividers of a transceiver PLL as its driver computes them.

    M is 1 in every set.

    Args:
        vco: VCO rate in hertz.
        rates: Reference and lane rate the driver searches for.
        d: Output divider D.
        feedback: ``n1`` and ``n2`` of a CPLL, or ``n`` of a QPLL.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    lines = "535-564" if "n" in feedback else "397-417"
    cite = f"{_XCVR}:{lines} (first hit for {rates})"
    values = {
        key: Val(value, "runtime", cite=cite)
        for key, value in {**feedback, "m": 1, "d": d}.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


def _link(
    name: str,
    dts: str,
    line: int,
    framing: tuple[int, int, int, int],
    sample_rate: tuple[object, str],
    converter: Mapping[str, Val],
    lane_rate: Val,
    xcvr_pll: Val,
    out_clk: Val,
    HD: int,
    jesd204c: _Framing | None = None,
    lines_apart: Mapping[str, int] = MappingProxyType(_SPACED),
    fpga: Mapping[str, Val] = MappingProxyType({}),
) -> RefLink:
    """Reference of one link.

    Args:
        name: Link name.
        dts: Device tree file that states the link.
        line: Line of its ``adi,link-mode``. The JESD parameters follow in
            the same order.
        framing: M, L, F and Np. N equals Np in every tree.
        sample_rate: Sample rate and the lines it follows from.
        converter: Expected values of the data path, from ``_adc`` or
            ``_dac``.
        lane_rate: Lane rate.
        xcvr_pll: Transceiver PLL.
        out_clk: Output clock select of the transceiver.
        HD: High density. Where the mode table has another value for the
            framing, the design states a deviation.
        jesd204c: Parameters of a JESD204C link. A JESD204B link has S = 1
            and K = 32 in every tree.
        lines_apart: ``_SPACED`` or ``_COMPACT``.
        fpga: Dividers of the transceiver PLL, from ``_dividers``.

    Returns:
        RefLink: Expected values of the link.
    """
    M, L, F, Np = framing
    S, K, subclass = jesd204c or _Framing(1, 32)
    values = {
        "subclass": subclass,
        # adi,version = <1> or <2>
        "jesd_class": "jesd204c" if jesd204c else "jesd204b",
        "M": M,
        "F": F,
        "K": K,
        "N": Np,
        "Np": Np,
        "CS": 0,
        "L": L,
        "S": S,
    }
    values["HD"] = HD
    jesd = {
        key: Val(value, "dt", cite=f"{dts}:{line + lines_apart[key]}")
        for key, value in values.items()
    }
    rate, lines = sample_rate
    return RefLink(
        name,
        jesd=jesd,
        sample_rate_hz=Val(rate, "dt", cite=f"{dts}:{lines}"),
        lane_rate_hz=lane_rate,
        xcvr_pll=xcvr_pll,
        out_clk=out_clk,
        converter=converter,
        fpga=fpga,
    )


def _another_lane_rate(
    rate_hz: float, built_hz: float, project: tuple[str, str]
) -> tuple[tuple[Val, Val], tuple[Conflict, ...]]:
    """Lane rates of a tree that runs a bitstream at another rate.

    Args:
        rate_hz: Lane rate of both links.
        built_hz: Lane rate the HDL project was built for.
        project: Where that is stated, for RX and TX.

    Returns:
        tuple[tuple[Val, Val], tuple[Conflict, ...]]: The RX and the TX lane
        rate, and a conflict for each.
    """
    cite = f"{_JESD_CORE}:254-260"
    value = tuple(
        Val(rate_hz, "runtime", {"hdl": built_hz}, cite) for _ in project
    )
    conflicts = tuple(
        Conflict(
            path=f"{link}.lane_rate_hz",
            chosen="runtime",
            values={"runtime": rate_hz, "hdl": built_hz},
            cites={"runtime": cite, "hdl": built},
            note="The lane rate of the HDL project picks the transceiver"
            " settings it is generated with. The driver computes the lane"
            " rate from the framing and the converter rate of the device"
            " tree, and sets the transceiver PLL for it over its"
            f" reconfiguration port ({_ADXCVR}:612-642).",
        )
        for link, built in zip(("rx", "tx"), project, strict=True)
    )
    return value, conflicts


def _rx_on_cpll(cite: str) -> Conflict:
    """The RX transceiver is built for the QPLL and runs on the CPLL.

    Args:
        cite: File and line of the select in the device tree.

    Returns:
        Conflict: About the transceiver PLL of the RX link.
    """
    return Conflict(
        path="rx.xcvr_pll",
        chosen="dt",
        values={"dt": "XCVR_CPLL", "hdl": "XCVR_QPLL0"},
        cites={"dt": cite, "hdl": f"{_BD}:264 (SYS_CLK_SEL)"},
        note="The select of the HDL project is the reset value. The driver"
        " writes the one of the device tree when it probes"
        f" ({_ADXCVR}:909,1167-1170), and programs the CPLL. The"
        " project connects the reset of the CPLLs to the RX transceiver"
        f" and that of the QPLLs to the TX one ({_BD}:403,407).",
    )


def _link_clock_select(
    link: str, cite: str, select: str = "XCVR_REFCLK"
) -> Conflict:
    """The output clock of a transceiver is not the one it is built with.

    Args:
        link: Link name.
        cite: File and line of the select in the device tree.
        select: The select of the device tree.

    Returns:
        Conflict: About the output clock select of the link.
    """
    return Conflict(
        path=f"{link}.out_clk",
        chosen="dt",
        values={"dt": select, "hdl": "XCVR_REFCLK_DIV2"},
        cites={
            "dt": cite,
            "hdl": "library/xilinx/axi_adxcvr/axi_adxcvr.v:60 (OUT_CLK_SEL;"
            " the project does not set it)",
        },
        note="The select of the HDL core is the reset value. The driver"
        " writes the one of the device tree when it probes"
        f" ({_ADXCVR}:909-913,1167-1170).",
    )


def _shared_device_clock(tree: str, built: str, wired: str) -> Conflict:
    """The FPGA takes one device clock for both links.

    Args:
        tree: File and line that names the RX device clock.
        built: Where the project turns SHARED_DEVCLK on.
        wired: File and line of the switch in the top level.

    Returns:
        Conflict: About the output that serves the RX device clock.
    """
    return Conflict(
        path="outputs.CORE_CLK_RX_ALT.rx.fpga-link",
        chosen="dt",
        values={"dt": "channel 10", "hdl": "channel 6"},
        cites={"dt": tree, "hdl": f"{wired}, {built}"},
        note="The bitstream is built with SHARED_DEVCLK = 1 and clocks both"
        " links with CLKIN6, which is channel 6. The device tree names"
        " channel 10 as the RX device clock and the driver sets its rate."
        " Both channels run at the same rate.",
    )


_EVIDENCE = (
    f"{_BD}:404,408 and projects/scripts/adi_board.tcl:393-408,562-563 the"
    " link clock of each link is the output clock of its transceiver; the"
    " device clock comes from the clock chip",
    f"{_BD}:391-398 the transceiver reference goes to all PLLs; :262,330"
    " only the TX instance has access to the QPLLs, so an RX link on the"
    " QPLL uses what the TX instance programs"
    f" ({_ADXCVR}:942-948). Both links run at one lane rate there",
    f"{_FMC}:47-56 net list of the FMC connector: transceiver reference"
    " (GBTCLK0), SYSREF2 (CLK0), CLKIN6 (CLK1), CLKIN10 (LA00). CLKIN8"
    " (GBTCLK1) is in the list and not in the projects",
    f"{_AD9081}:4173-4211 the converter driver takes the JESD parameters"
    " from the device tree; :5036-5062 the sample rate is the converter"
    " rate over both decimations or interpolations, and version 1 is 8B10B",
    f"{_JESD_CORE}:219-264 lane rate; :304-341 link clock, lane rate / 40;"
    " :396-447 LMFC rate",
    f"{_HMC7044}:436-453 the output divider for a rate the clock framework"
    " asks for",
    f"{_HMC7044}:1043-1062 the driver tries PLL2 with the reference doubler"
    " first, and turns the doubler off only when the rate comes closer"
    " without it. The rate is exact with it here",
)

_DEFAULT = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-default.dtsi"
_M8_L4_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4.dts"
_M8_L4_PARAMS = "zynqmp-zcu102-rev10-ad9081/m8_l4/make_parameters.txt"

_ZCU102_WIRING = (
    f"{_ZCU102_TOP}:121-131,290-297 one transceiver reference and one"
    " SYSREF serve both links; :133-141,153-161 the device clocks",
    "projects/ad9081_fmca_ebz/zcu102/system_constr.xdc:18-23,89-90 their"
    " pins: CLKIN10, CLKIN6, GBTCLK0, SYSREF2",
)


def _m8_l4_reference(
    vcxo: Val,
    dividers: tuple[int, int],
    lane_rates: tuple[Val, Val],
    shared_clock: tuple[str, str],
    evidence: tuple[str, ...],
    converter_clock: str = "",
) -> Reference:
    """Reference of the trees that are or include the m8_l4 tree.

    They state another VCXO, or other parts than clocks and links, and
    leave the rest as it is. This was checked in the tree each one ships.

    Args:
        vcxo: Rate of the VCXO.
        dividers: N2 and R2 for it.
        lane_rates: Lane rates of the RX and the TX link.
        shared_clock: Where the project turns SHARED_DEVCLK on, and the
            line of the top level that uses it.
        evidence: Files and lines particular to the entry.
        converter_clock: Evidence line about the converter clock, of a tree
            that does not take it from channel 2 as the m8_l4 tree does.

    Returns:
        Reference: Expected values with sources.
    """
    dts = _M8_L4_DTS
    rx_lane, tx_lane = lane_rates
    links = (
        _link(
            "rx",
            dts,
            346,
            (8, 4, 4, 16),
            (250e6, "260,269,304 (ADC rate over both decimations)"),
            _adc(
                dts,
                (4e9, 260),
                (4, "269,276,283,290"),
                (4, "304,311,318,325"),
            ),
            rx_lane,
            Val("XCVR_CPLL", "dt", {"hdl": "XCVR_QPLL0"}, f"{dts}:18"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:133"),
            HD=0,
            fpga=_dividers(5e9, "500 MHz and 10 Gbps", n1=5, n2=2),
        ),
        _link(
            "tx",
            dts,
            236,
            (8, 4, 4, 16),
            (250e6, "164,170,197 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (12e9, 164),
                (8, 170),
                (6, 197),
                _crossbar(dts, "174,179,184,189"),
            ),
            tx_lane,
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:153"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:154"),
            HD=0,
            fpga=_dividers(10e9, "500 MHz and 10 Gbps", n=20),
        ),
    )
    return _reference(
        dts,
        links,
        None if converter_clock else _OnChipPll(1, 1, 8, 6),
        (
            _Out("CORE_CLK_RX", 0, (), 12, 81),
            _Out("DEV_REFCLK", 2, () if converter_clock else _DEVICE, 12, 88),
            _Out("DEV_SYSREF", 3, _SYSREF, 1536, 94, 1536),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 12, 102, 12),
            _Out("FPGA_REFCLK1", 8, (), 6, 109),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 12, 115, 12),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 6, 122),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 1536, 128, 1536),
        ),
        (3_000_000_000, 59),
        dividers,
        vcxo,
        (
            _rx_on_cpll(f"{dts}:18"),
            _shared_device_clock(f"{_DEFAULT}:92", *shared_clock),
        ),
        (
            *evidence,
            converter_clock or f"{dts}:145 the converter clock is channel 2",
            f"{dts}:36 SYSREF is at most 2 MHz",
            f"{_DEFAULT}:126,147 both transceivers take channel 12;"
            " :92,109 the device clocks are channels 10 and 6",
        ),
    )


def _make_parameter(key: str) -> Val:
    """Lane rate the shared m8_l4 bitstream was built for.

    Args:
        key: ``"RX"`` or ``"TX"``.

    Returns:
        Val: 10 Gbps.
    """
    return Val(10e9, "hdl", cite=f"{_M8_L4_PARAMS} {key}_LANE_RATE=10")


_M8_L4_LANES = (_make_parameter("RX"), _make_parameter("TX"))
_M8_L4_SHARED_CLOCK = (
    f"{_M8_L4_PARAMS} SHARED_DEVCLK=1",
    f"{_ZCU102_TOP}:161",
)
_M8_L4_BUILD = (
    f"{_M8_L4_PARAMS} JESD_MODE=8B10B, RX and TX: M 8, L 4, S 1 for the one"
    " BOOT.BIN of the five m8_l4 trees",
    *_ZCU102_WIRING,
)

_M8_L4 = _m8_l4_reference(
    Val(100e6, "dt", cite=f"{_M8_L4_DTS}:53"),
    (15, 1),
    _M8_L4_LANES,
    _M8_L4_SHARED_CLOCK,
    _M8_L4_BUILD,
)

_M8_L4_VCXO122P88_DTS = (
    f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4-vcxo122p88.dts"
)
_M8_L4_VCXO122P88 = _m8_l4_reference(
    Val(122.88e6, "dt", cite=f"{_M8_L4_VCXO122P88_DTS}:26"),
    (3125, 256),
    _M8_L4_LANES,
    _M8_L4_SHARED_CLOCK,
    (
        f"{_M8_L4_VCXO122P88_DTS}:13 includes the m8_l4 tree; :25-26 the"
        " VCXO and the PLL1 references are all it changes",
        *_M8_L4_BUILD,
    ),
)

_M8_L4_TDD_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4-tdd.dts"
_M8_L4_TDD = _m8_l4_reference(
    Val(100e6, "dt", cite=f"{_M8_L4_DTS}:53"),
    (15, 1),
    _M8_L4_LANES,
    _M8_L4_SHARED_CLOCK,
    (
        f"{_M8_L4_TDD_DTS}:13 includes the data offload tree, which includes"
        f" the m8_l4 tree ({_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4-do.dts"
        ":13); neither changes a clock or a link",
        f"{_M8_L4_TDD_DTS}:29 the TDD core runs on channel 6 too",
        *_M8_L4_BUILD,
    ),
)

_M8_L4_BUILT_FOR = (
    f"{_M8_L4_PARAMS} RX_LANE_RATE=10",
    f"{_M8_L4_PARAMS} TX_LANE_RATE=10",
)


def _m8_l4_qpllrx_reference() -> Reference:
    """Reference of the tree that runs the m8_l4 bitstream at 11.5 Gbps.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4-qpllrx.dts"
    lanes, conflicts = _another_lane_rate(11.5e9, 10e9, _M8_L4_BUILT_FOR)
    links = (
        _link(
            "rx",
            dts,
            429,
            (8, 4, 4, 16),
            (287.5e6, "57,343,352,387 (ADC rate over both decimations)"),
            _adc(
                dts,
                (2.3e9, "57,343"),
                (2, "352,359,366,373"),
                (4, "387,394,401,408"),
            ),
            lanes[0],
            Val("XCVR_QPLL", "dt", cite=f"{dts}:79"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{dts}:80"),
            HD=0,
            fpga=_dividers(11.5e9, "575 MHz and 11.5 Gbps", n=20),
        ),
        _link(
            "tx",
            dts,
            320,
            (8, 4, 4, 16),
            (287.5e6, "56,248,254,281 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (6.9e9, "56,248"),
                (4, 254),
                (6, 281),
                _crossbar(dts, "258,263,268,273"),
            ),
            lanes[1],
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:153"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:154"),
            HD=0,
            fpga=_dividers(11.5e9, "575 MHz and 11.5 Gbps", n=20),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 3),
        (
            _Out("DEV_REFCLK", 2, _DEVICE, 10, 165),
            _Out("DEV_SYSREF", 3, _SYSREF, 1280, 171, 2560),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 10, 179, 10),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 10, 192, 10),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 5, 199),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 1280, 205, 2560),
        ),
        (2_875_000_000, "55,135"),
        (115, 8),
        Val(100e6, "dt", cite=f"{dts}:53,133"),
        (
            *conflicts,
            _shared_device_clock(f"{_DEFAULT}:92", *_M8_L4_SHARED_CLOCK),
        ),
        (
            f"{dts}:222 the converter clock is channel 2. The direct clock"
            " and the ADF4372 (:87-109) are commented out as its source"
            " (:224-228)",
            f"{dts}:123 SYSREF is at most 2 MHz; :156-161,183-188 channels 0"
            " and 8 are commented out",
            f"{_DEFAULT}:126,147 both transceivers take channel 12;"
            " :92,109 the device clocks are channels 10 and 6",
            *_M8_L4_BUILD,
        ),
    )


def _m8_l4_overlay_reference() -> Reference:
    """Reference of the overlay that runs the m8_l4 bitstream at 5.76 Gbps.

    The overlay states every node it needs, so all lines are its own.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-m8-l4-overlay.dts"
    lanes, conflicts = _another_lane_rate(5.76e9, 10e9, _M8_L4_BUILT_FOR)
    links = (
        _link(
            "rx",
            dts,
            377,
            (8, 4, 4, 16),
            (144e6, "291,300,335 (ADC rate over both decimations)"),
            _adc(
                dts,
                (3.456e9, 291),
                (3, "300,307,314,321"),
                (8, "335,342,349,356"),
            ),
            lanes[0],
            Val("XCVR_QPLL", "dt", cite=f"{dts}:445"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{dts}:446"),
            HD=0,
            fpga=_dividers(11.52e9, "288 MHz and 5.76 Gbps", d=2, n=40),
        ),
        _link(
            "tx",
            dts,
            268,
            (8, 4, 4, 16),
            (144e6, "196,202,229 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (6.912e9, 196),
                (8, 202),
                (6, 229),
                _crossbar(dts, "206,211,216,221"),
            ),
            lanes[1],
            Val("XCVR_QPLL", "dt", cite=f"{dts}:466"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{dts}:467"),
            HD=0,
            fpga=_dividers(11.52e9, "288 MHz and 5.76 Gbps", d=2, n=40),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 3),
        (
            _Out("CORE_CLK_RX", 0, (), 20, 98),
            _Out("DEV_REFCLK", 2, _DEVICE, 10, 105),
            _Out("DEV_SYSREF", 3, _SYSREF, 1536, 111, 2560),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 20, 119, 20),
            _Out("FPGA_REFCLK1", 8, (), 10, 126),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 20, 132, 20),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 10, 139),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 1536, 145, 2560),
        ),
        (2_880_000_000, 76),
        (72, 5),
        Val(100e6, "dt", cite=f"{dts}:70"),
        (
            *conflicts,
            _shared_device_clock(f"{dts}:482", *_M8_L4_SHARED_CLOCK),
        ),
        (
            f"{dts}:169 the converter clock is channel 2; :55 SYSREF is at"
            " most 2 MHz",
            f"{dts}:439,460 both transceivers take channel 12; :482,499 the"
            " device clocks are channels 10 and 6",
            *_M8_L4_BUILD,
        ),
    )


def _m4_l8_reference() -> Reference:
    """Reference of M = 4, L = 8 on zcu102.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081.dts"
    params = "zynqmp-zcu102-rev10-ad9081/m4_l8/make_parameters.txt"
    links = (
        _link(
            "rx",
            dts,
            288,
            (4, 8, 1, 16),
            (1.5e9, "238,246,266 (ADC rate over both decimations)"),
            _adc(dts, (3e9, 238), (2, "246,253"), (1, "266,272"), M=4),
            Val(15e9, "hdl", cite=f"{params} RX_LANE_RATE=15"),
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:132"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:133"),
            HD=0,
            fpga=_dividers(15e9, "750 MHz and 15 Gbps", n=20),
        ),
        _link(
            "tx",
            dts,
            213,
            (4, 8, 1, 16),
            (1.5e9, "163,169,186 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (12e9, 163),
                (8, 169),
                (1, 186),
                _crossbar_1x(dts, "172,177"),
            ),
            Val(15e9, "hdl", cite=f"{params} TX_LANE_RATE=15"),
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:153"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:154"),
            HD=0,
            fpga=_dividers(15e9, "750 MHz and 15 Gbps", n=20),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 3),
        (
            _Out("CORE_CLK_RX", 0, (), 8, 81),
            _Out("DEV_REFCLK", 2, _DEVICE, 6, 88),
            _Out("DEV_SYSREF", 3, _SYSREF, 256, 94, 2048),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 8, 102, 8),
            _Out("FPGA_REFCLK1", 8, (), 4, 109),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 8, 115, 8),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 4, 121),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 256, 127, 2048),
        ),
        (3_000_000_000, 59),
        (15, 1),
        Val(100e6, "dt", cite=f"{dts}:53"),
        (),
        (
            f"{dts}:144 the converter clock is channel 2; :36 SYSREF is at"
            " most 2 MHz",
            f"{_DEFAULT}:126,147 both transceivers take channel 12;"
            " :92,109 the device clocks are channels 10 and 6",
            f"{params} JESD_MODE=8B10B, RX and TX: M 4, L 8, S 1",
            *_ZCU102_WIRING,
        ),
    )


def _204b_txmode9_rxmode4_reference() -> Reference:
    """Reference of the slow 204B links.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-204b-txmode9-rxmode4.dts"
    params = (
        "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4/make_parameters.txt"
    )
    links = (
        _link(
            "rx",
            dts,
            387,
            (8, 2, 8, 16),
            (25e6, "302,311,345 (ADC rate over both decimations)"),
            _adc(
                dts,
                (2.4e9, 302),
                (6, "311,318,325,332"),
                (16, "345,352,359,366"),
            ),
            Val(2e9, "hdl", cite=f"{params} RX_LANE_RATE=2"),
            Val("XCVR_CPLL", "dt", {"hdl": "XCVR_QPLL0"}, f"{dts}:52"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{dts}:53"),
            HD=1,
            fpga=_dividers(2e9, "100 MHz and 2 Gbps", d=2, n1=5, n2=4),
        ),
        _link(
            "tx",
            dts,
            277,
            (8, 4, 4, 16),
            (100e6, "205,211,238 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (4.8e9, 205),
                (12, 211),
                (4, 238),
                _crossbar(dts, "215,220,225,230"),
            ),
            Val(4e9, "hdl", cite=f"{params} TX_LANE_RATE=4"),
            Val("XCVR_QPLL", "dt", cite=f"{dts}:57"),
            Val("XCVR_REFCLK", "dt", {"hdl": "XCVR_REFCLK_DIV2"}, f"{dts}:58"),
            HD=1,
            fpga=_dividers(16e9, "100 MHz and 4 Gbps", d=4, n=160),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 2, 8, 2),
        (
            _Out("CORE_CLK_RX", 0, (), 48, 121),
            _Out("DEV_REFCLK", 2, _DEVICE, 4, 128),
            _Out("DEV_SYSREF", 3, _SYSREF, 768, 134, 3072),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 24, 142, 24),
            _Out("FPGA_REFCLK1", 8, (), 24, 149),
            # 50 MHz in the tree, and the link clock is 2 Gbps / 40 as well.
            # F = 8 makes the transport layer 8 octets wide, which halves it
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 48, 156, 96),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 24, 163),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 768, 169, 3072),
        ),
        (2_400_000_000, 99),
        (12, 1),
        Val(100e6, "dt", cite=f"{dts}:91"),
        (_rx_on_cpll(f"{dts}:52"), _link_clock_select("tx", f"{dts}:58")),
        (
            f"{dts}:186 the converter clock is channel 2; :76 SYSREF is at"
            " most 2 MHz",
            f"{dts}:42,47 the device clocks are channels 10 and 6;"
            f" {_DEFAULT}:126,147 both transceivers take channel 12",
            f"{_BD}:107 and library/jesd204/scripts/jesd204.tcl:426-451"
            " width of the transport layer",
            f"{params} JESD_MODE=8B10B, RX: M 8, L 2, S 1, TX: M 8, L 4, S 1",
            *_ZCU102_WIRING,
        ),
    )


_ZC706_TOP = "projects/ad9081_fmca_ebz/zc706/system_top.v"
_ZC706_DTS = "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-ad9081.dts"
_ZC706_NP12_DTS = "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-ad9081-np12.dts"
_ZC706_DTSI = "arch/arm/boot/dts/adi-ad9081-fmc-ebz.dtsi"

_ZC706_WIRING = (
    f"{_ZC706_TOP}:152-162,362-369 one transceiver reference and one SYSREF"
    " serve both links; :164-172,184-190 the device clocks",
    "projects/ad9081_fmca_ebz/zc706/system_constr.xdc:18-23,89-90 their"
    " pins: CLKIN10, CLKIN6, GBTCLK0, SYSREF2",
)


def _zc706_link(
    name: str,
    dts: str,
    line: int,
    framing: tuple[int, int, int, int],
    sample_rate: tuple[object, str],
    converter: Mapping[str, Val],
    lane_rate: Val,
    HD: int,
) -> RefLink:
    """Reference of one link on zc706. All trees share the transceivers.

    Args:
        name: Link name.
        dts: Device tree file that states the link.
        line: Line of its ``adi,link-mode``.
        framing: M, L, F and Np.
        sample_rate: Sample rate and the lines it follows from.
        converter: Expected values of the data path, from ``_adc`` or
            ``_dac``.
        lane_rate: Lane rate.
        HD: High density. Where the mode table has another value for the
            framing, the design states a deviation.

    Returns:
        RefLink: Expected values of the link.
    """
    pll, out = (155, 156) if name == "rx" else (176, 177)
    return _link(
        name,
        dts,
        line,
        framing,
        sample_rate,
        converter,
        lane_rate,
        Val("XCVR_QPLL", "dt", cite=f"{_ZC706_DTS}:{pll}"),
        Val(
            "XCVR_REFCLK",
            "dt",
            {"hdl": "XCVR_REFCLK_DIV2"},
            f"{_ZC706_DTS}:{out}",
        ),
        HD,
        fpga=_dividers(10e9, "250 MHz and 10 Gbps", n=40),
    )


_ZC706_OUT_CLOCKS = (
    _link_clock_select("rx", f"{_ZC706_DTS}:156"),
    _link_clock_select("tx", f"{_ZC706_DTS}:177"),
)


def _zc706_m8_l4_reference(
    project: str, evidence: tuple[str, ...]
) -> Reference:
    """Reference of M = 8, L = 4 on zc706, for the AD9081 and the AD9082.

    Args:
        project: ``system_project.tcl`` of the HDL project.
        evidence: Files and lines particular to the entry.

    Returns:
        Reference: Expected values with sources.
    """
    dts = _ZC706_DTSI
    links = (
        _zc706_link(
            "rx",
            dts,
            333,
            (8, 4, 4, 16),
            (250e6, "251,260,291 (ADC rate over both decimations)"),
            _adc(
                dts,
                (4e9, 251),
                (4, "260,266,272,278"),
                (4, "291,298,305,312"),
            ),
            Val(10e9, "hdl", cite=f"{project}:38 (RX_LANE_RATE)"),
            HD=0,
        ),
        _zc706_link(
            "tx",
            dts,
            228,
            (8, 4, 4, 16),
            (250e6, "156,162,189 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (12e9, 156),
                (6, 162),
                (8, 189),
                _crossbar(dts, "166,171,176,181"),
            ),
            Val(10e9, "hdl", cite=f"{project}:39 (TX_LANE_RATE)"),
            HD=0,
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 6),
        (
            _Out("CORE_CLK_RX", 0, (), 12, 71),
            _Out("DEV_REFCLK", 2, _DEVICE, 12, 78),
            _Out("DEV_SYSREF", 3, _SYSREF, 1536, 85, 1536),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 12, 93, 12),
            _Out("FPGA_REFCLK1", 8, (), 12, 100),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 12, 107, 12),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 12, 114),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 1536, 121, 1536),
        ),
        (3_000_000_000, 49),
        (15, 1),
        Val(100e6, "dt", cite=f"{dts}:43"),
        _ZC706_OUT_CLOCKS,
        (
            *evidence,
            f"{project}:37-50 defaults of the project: 8B10B, RX and TX M 8,"
            " L 4, S 1. The entry ships no make_parameters.txt, which a"
            " build with other values has",
            f"{dts}:137 the converter clock is channel 2; :28 SYSREF is at"
            " most 2 MHz",
            f"{_ZC706_DTS}:149,170 both transceivers take channel 12;"
            " :115,132 the device clocks are channels 10 and 6; :213"
            " includes the board file",
            *_ZC706_WIRING,
        ),
    )


def _zc706_np12_reference() -> Reference:
    """Reference of the 12-bit samples on zc706.

    Returns:
        Reference: Expected values with sources.
    """
    dts = _ZC706_NP12_DTS
    board = _ZC706_DTSI
    params = "zynq-zc706-adv7511-ad9081/np12/make_parameters.txt"
    rate = Fraction(500_000_000, 3)
    links = (
        _zc706_link(
            "rx",
            dts,
            306,
            (8, 2, 6, 12),
            (rate, "224,233,264 (ADC rate over both decimations)"),
            _adc(
                dts,
                (2e9, 224),
                (4, "233,239,245,251"),
                (3, "264,271,278,285"),
            ),
            Val(10e9, "hdl", cite=f"{params} RX_LANE_RATE=10"),
            HD=1,
        ),
        _zc706_link(
            "tx",
            dts,
            201,
            (8, 2, 6, 12),
            (rate, "129,135,162 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (6e9, 129),
                (6, 135),
                (6, 162),
                _crossbar(dts, "139,144,149,154"),
            ),
            Val(10e9, "hdl", cite=f"{params} TX_LANE_RATE=10"),
            HD=1,
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 3),
        (
            # The tree calls channels 0 and 10 the same; the suffix is ours
            _Out("CORE_CLK_RX_CH0", 0, (), 12, 71, dts=board),
            _Out("DEV_REFCLK", 2, _DEVICE, 12, 57),
            _Out("DEV_SYSREF", 3, _SYSREF, 576, 64, 576),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 18, 72, 18),
            _Out("FPGA_REFCLK1", 8, (), 12, 100, dts=board),
            _Out("CORE_CLK_RX", 10, _RX_CORE, 18, 79, 18),
            _Out("FPGA_REFCLK", 12, _FPGA_REF, 12, 86),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 576, 93, 576),
        ),
        (3_000_000_000, 35),
        (15, 1),
        Val(100e6, "dt", cite=f"{board}:43"),
        _ZC706_OUT_CLOCKS,
        (
            f"{dts}:13 includes the tree of the default variant, which"
            f" leaves channels 0 and 8 ({board}:69-71,98-100) and the VCXO",
            f"{dts}:110 the converter clock is channel 2; :29 SYSREF is at"
            " most 2 MHz",
            f"{_HMC7044}:2274-2276 the LMFC rate, 10 Gbps / (10 * 6 * 32), is"
            " 5208333333333 uHz in the driver. That is an odd number, so it"
            " is not halved and SYSREF stays above 2 MHz",
            f"{dts}:335,352 the device clocks are channels 10 and 6;"
            f" {_ZC706_DTS}:149,170 both transceivers take channel 12",
            f"{_BD}:107,130,274,341 and"
            " library/jesd204/scripts/jesd204.tcl:426-451 F = 6 makes the"
            " transport layer 6 octets wide. The link layer stays 4 octets"
            " wide (library/jesd204/jesd204_rx/jesd204_rx.v:17,"
            " library/jesd204/jesd204_tx/jesd204_tx.v:16), so the device"
            " clock is the link clock * 4 / 6",
            f"{params} RX and TX: M 8, L 2, S 1, NP 12",
            *_ZC706_WIRING,
        ),
    )


def _ad9082_m4_l8_reference() -> Reference:
    """Reference of the AD9082 on zcu102.

    The tree sets both device clocks to 250 MHz. The links need 375 MHz, and
    the drivers of the link cores set that.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9082-m4-l8.dts"
    project = "projects/ad9082_fmca_ebz/zcu102/system_project.tcl"
    links = (
        _link(
            "rx",
            dts,
            302,
            (4, 8, 1, 16),
            (1.5e9, "246,254,276 (ADC rate over both decimations)"),
            _adc(dts, (6e9, 246), (4, "254,261"), (1, "276,283"), M=4),
            Val(15e9, "hdl", cite=f"{project}:38 (RX_LANE_RATE)"),
            Val("XCVR_QPLL", "dt", cite=f"{dts}:19"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{dts}:20"),
            HD=1,
            fpga=_dividers(15e9, "750 MHz and 15 Gbps", n=20),
        ),
        _link(
            "tx",
            dts,
            221,
            (4, 8, 1, 16),
            (1.5e9, "172,178,195 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (12e9, 172),
                (8, 178),
                (1, 195),
                _crossbar_1x(dts, "181,186"),
            ),
            Val(15e9, "hdl", cite=f"{project}:39 (TX_LANE_RATE)"),
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:153"),
            Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DEFAULT}:154"),
            HD=1,
            fpga=_dividers(15e9, "750 MHz and 15 Gbps", n=20),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 6),
        (
            _Out("CORE_CLK_RX", 0, (), 12, 89),
            _Out("DEV_REFCLK", 2, _DEVICE, 12, 96),
            _Out("DEV_SYSREF", 3, _SYSREF, 1536, 102, 2048),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 12, 110, 8),
            _Out("FPGA_REFCLK1", 8, (), 6, 117),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 12, 123, 8),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 4, 130),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 1536, 136, 2048),
        ),
        (3_000_000_000, 67),
        (15, 1),
        Val(100e6, "dt", cite=f"{dts}:61"),
        (),
        (
            f"{dts}:148 the part; :153 the converter clock is channel 2; :43"
            " SYSREF is at most 2 MHz",
            f"{_DEFAULT}:126,147 both transceivers take channel 12;"
            " :92,109 the device clocks are channels 10 and 6",
            f"{project}:37-52 defaults of the project: 8B10B, RX and TX M 4,"
            " L 8, S 1. The entry ships no make_parameters.txt, which a build"
            " with other values has; :55 it uses the top level of the AD9081"
            " project",
            *_ZCU102_WIRING,
        ),
    )


_STINGRAY_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-stingray.dts"
_STINGRAY_VCXO100_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-stingray-vcxo100.dts"
_X_BAND = "projects/ad9081_fmca_ebz_x_band/zcu102"


def _stingray_reference(
    vcxo: Val,
    dividers: tuple[int, int],
    evidence: tuple[str, ...],
    converter_clock: str = "",
) -> Reference:
    """Reference of Stingray.

    Args:
        vcxo: Rate of the VCXO.
        dividers: N2 and R2 for it.
        evidence: Files and lines particular to the entry.
        converter_clock: Evidence line about the converter clock, of a tree
            that does not take it from the HMC7044.

    Returns:
        Reference: Expected values with sources.
    """
    project = f"{_X_BAND}/system_project.tcl"
    top = f"{_X_BAND}/system_top.v"
    return _m8_l4_reference(
        vcxo,
        dividers,
        (
            Val(10e9, "hdl", cite=f"{project}:37 (RX_LANE_RATE)"),
            Val(10e9, "hdl", cite=f"{project}:38 (TX_LANE_RATE)"),
        ),
        (f"{project}:52 (SHARED_DEVCLK)", f"{top}:242"),
        (
            *evidence,
            f"{_STINGRAY_DTS}:13 includes the TDD tree of the AD9081, which"
            " leaves the clocks and links of the m8_l4 tree. Stingray adds"
            " parts of the array and changes the VCXO and the PLL1"
            " references (:349-355)",
            f"{_STINGRAY_DTS}:333-346 the ADF4371 has its own reference and"
            " drives no node of the links",
            f"{project}:36-52 defaults of the project: 8B10B, RX and TX M 8,"
            " L 4, S 1, SHARED_DEVCLK 1. The entry ships no"
            " make_parameters.txt, which a build with other values has",
            f"{_X_BAND}/system_bd.tcl:54 the links are those of the AD9081"
            " project",
            f"{top}:202-212,464-471 one transceiver reference and one SYSREF"
            " serve both links; :214-222,234-242 the device clocks",
        ),
        converter_clock,
    )


_STINGRAY = _stingray_reference(
    Val(122.88e6, "dt", cite=f"{_STINGRAY_DTS}:351"), (3125, 256), ()
)
_STINGRAY_VCXO100 = _stingray_reference(
    Val(100e6, "dt", cite=f"{_STINGRAY_VCXO100_DTS}:26"),
    (15, 1),
    (
        f"{_STINGRAY_VCXO100_DTS}:13 includes the default tree; :25-26 the"
        " VCXO and the PLL1 references are all it changes",
    ),
)


def _stingray_direct_clock(
    dts: str,
    includes: str,
    vcxo: Val,
    dividers: tuple[int, int],
) -> Reference:
    """Reference of Stingray with the converter clock from outside.

    The tree replaces the clock of the converter and nothing else. Channel 2
    of the HMC7044, the reference of the on-chip PLL in the tree it includes,
    keeps its divider and has no consumer.

    Args:
        dts: Device tree file.
        includes: What the tree it includes changes against the default one.
        vcxo: Rate of the VCXO.
        dividers: N2 and R2 for it.

    Returns:
        Reference: Expected values with sources.
    """
    reference = _stingray_reference(
        vcxo,
        dividers,
        (
            f"{dts}:26-28 the clock of the converter is all the tree changes;"
            f" :13 {includes}",
            "include/linux/clk/clkscale.h:14-40 the driver multiplies the"
            f" rate of the clock by 10 ({_AD9081}:2537-2538)",
        ),
        f"{dts}:27-28 the converter clock is a fixed clock of 1.2 GHz times"
        " 10. The tree does not say what makes it",
    )
    clock = RefOut(
        "DIRECT_CLK_12000M",
        None,
        _DEVICE,
        Val(12e9, "dt", cite=f"{dts}:20,28 (1.2 GHz times 10)"),
        chip="direct_clk",
    )
    return dataclasses.replace(
        reference,
        outputs=(*reference.outputs, clock),
        converters={
            "mxfe": {
                "clocking_option": Val(
                    "direct",
                    "runtime",
                    # The clock is above the largest reference of the PLL
                    cite=f"{_AD9081_DEVICE}:593,630-636",
                )
            }
        },
    )


_STINGRAY_DIRECT = _stingray_direct_clock(
    f"{_ARM64}/zynqmp-zcu102-rev10-stingray-direct-clk.dts",
    "includes the default tree",
    Val(122.88e6, "dt", cite=f"{_STINGRAY_DTS}:351"),
    (3125, 256),
)
_STINGRAY_VCXO100_DIRECT = _stingray_direct_clock(
    f"{_ARM64}/zynqmp-zcu102-rev10-stingray-vcxo100-direct-clk.dts",
    f"includes the vcxo100 tree, which sets the VCXO"
    f" ({_STINGRAY_VCXO100_DTS}:25-26)",
    Val(100e6, "dt", cite=f"{_STINGRAY_VCXO100_DTS}:26"),
    (15, 1),
)


_JESD_EVIDENCE_204C = (
    f"{_AD9081}:4173-4211 the converter driver takes the JESD parameters"
    " from the device tree; :5036-5062 the sample rate is the converter"
    " rate over both decimations or interpolations, and version 2 is"
    " 64B66B",
    f"{_JESD_CORE}:229-260 lane rate; :315-338 link clock, lane rate / 66;"
    " :407-446 LEMC rate, lane rate * 8 / (66 * F * K)",
    f"{_BD}:70-78,107,130 and library/jesd204/scripts/jesd204.tcl:426-451"
    " the link layer is 8 octets wide. The transport layer is 12 where F is"
    " 3, 6 or 12, and 8 where F is 1",
    f"{_HMC7044}:436-453 the output divider for a rate the clock framework"
    " asks for",
    f"{_HMC7044}:1043-1062 the driver tries PLL2 with the reference doubler"
    " first, and turns the doubler off only when the rate comes closer"
    " without it. The rate is exact with it here",
)

_XCVR = "library/xilinx/scripts/versal_xcvr_subsystem.tcl"
_TPL_ADC = "library/jesd204/ad_ip_jesd204_tpl_adc/ad_ip_jesd204_tpl_adc.v"

_VERSAL_EVIDENCE = (
    f"{_XCVR}:73-81,90-97 the transceiver settings of both directions: the"
    " LCPLL, and the programmable divider at lane rate / 66 as output clock."
    " The script sets no fractional divider; the transceiver wizard works"
    " the dividers out",
    f"{_BD}:196-199,210-238 the project hands it the lane rates and"
    " REF_CLK_RATE and connects ref_clk_q0; :412,417,430,435 the link clocks"
    " are the output clocks of the transceivers; :418,436 the device clocks"
    " and :421,437 SYSREF come from the clock chip",
    *_JESD_EVIDENCE_204C,
)

_CARRIER_WIRING = {
    "vck190": (
        "projects/ad9081_fmca_ebz/vck190/system_top.v:150-159,343-350 one"
        " transceiver reference and one SYSREF serve both links;"
        " :161-169,181-187 the device clocks. The project has no"
        " SHARED_DEVCLK",
        "projects/ad9081_fmca_ebz/vck190/system_constr.xdc:18-23,89-90 their"
        " pins: CLKIN10, CLKIN6, GBTCLK0, SYSREF2",
        "projects/ad9081_fmca_ebz/vck190/system_bd.tcl:16-17 transceiver"
        " wizard, GTY",
    ),
    "vpk180": (
        "projects/ad9081_fmca_ebz/vpk180/system_top.v:175-185,391-399 one"
        " transceiver reference and one SYSREF serve both links;"
        " :187-195,207-213 the device clocks. The project has no"
        " SHARED_DEVCLK",
        "projects/ad9081_fmca_ebz/vpk180/system_constr.xdc:18-23,89-90 their"
        " pins: CLKIN10, CLKIN6, GBTCLK0, SYSREF2",
        "projects/ad9081_fmca_ebz/vpk180/system_bd.tcl:16-17 transceiver"
        " wizard, GTYP",
    ),
}


# VCO of the LCPLL by lane rate: lane rate * D * CLKOUT_RATE / 2, where
# D * CLKOUT_RATE is 1, 2, 4 and so on, and the VCO runs at 8 to 16.375 GHz.
# That leaves one rate for each:
# - 24.75 Gbps: 12.375 GHz at 1. 2 is 24.75 GHz;
# - 11.88 Gbps: 11.88 GHz at 2. 1 is 5.94 GHz and 4 is 23.76 GHz.
_LCPLL_VCO = {
    24.75e9: (12.375e9, "24.75 Gbps * 1 / 2; 24.75 GHz is over the range"),
    11.88e9: (
        11.88e9,
        "11.88 Gbps * 2 / 2; 5.94 GHz and 23.76 GHz are out of the range",
    ),
}


def _lcpll(
    lane_rate: Val,
    reference: tuple[float, int],
    built: tuple[float, int] | None = None,
) -> dict[str, Val]:
    """What follows for the LCPLL of a link from its rates.

    The dividers are not stated by any source: the transceiver wizard of
    Vivado works them out.

    Args:
        lane_rate: Lane rate.
        reference: Transceiver reference in hertz, and the whole number it
            takes to make the VCO.
        built: The same of the bitstream, where it is built for another
            reference.

    Returns:
        dict[str, Val]: VCO, and that the feedback divider has no fraction.

    Raises:
        ValueError: The whole number is not the one.
    """
    vco, how = _LCPLL_VCO[lane_rate.value]
    made = []
    for ref, n in (reference, built) if built else (reference,):
        if ref * n != vco:
            raise ValueError(f"{ref} Hz * {n} is not the VCO of {vco} Hz")
        made.append(f"{ref / 1e6:g} MHz * {n}")
    cite = made[0]
    if built:
        cite += f" with the device tree, {made[1]} as built"
    return {
        "vco": Val(vco, "derived", cite=how),
        "sdm_data": Val(0, "derived", cite=cite),
    }


def _versal_link(
    name: str,
    dts: str,
    line: int,
    framing: tuple[int, int, int, int],
    jesd204c: _Framing,
    sample_rate: tuple[object, str],
    converter: Mapping[str, Val],
    lane_rate: Val,
    HD: int,
    lines_apart: Mapping[str, int] = MappingProxyType(_COMPACT),
    reference: tuple[float, int] = (375e6, 33),
    built: tuple[float, int] | None = None,
) -> RefLink:
    """Reference of one link on a Versal carrier.

    Args:
        name: Link name.
        dts: Device tree file that states the link.
        line: Line of its ``adi,link-mode``.
        framing: M, L, F and Np.
        jesd204c: S, K and the subclass.
        sample_rate: Sample rate and the lines it follows from.
        converter: Expected values of the data path, from ``_adc`` or
            ``_dac``.
        lane_rate: Lane rate.
        HD: High density, see ``_link``.
        lines_apart: ``_SPACED`` or ``_COMPACT``.
        reference: Transceiver reference and the feedback divider that makes
            the VCO of it, see ``_lcpll``.
        built: The same of the bitstream, where it differs.

    Returns:
        RefLink: Expected values of the link.
    """
    pll, out = (81, "78,80") if name == "rx" else (97, "95-96")
    return _link(
        name,
        dts,
        line,
        framing,
        sample_rate,
        converter,
        lane_rate,
        Val("XCVR_LCPLL", "hdl", cite=f"{_XCVR}:{pll}"),
        Val("XCVR_PROGDIV_CLK", "hdl", cite=f"{_XCVR}:{out}"),
        HD,
        jesd204c,
        lines_apart,
        _lcpll(lane_rate, reference, built),
    )


def _built_with(
    reference: Reference, built: Mapping[str, tuple[int, str]]
) -> Reference:
    """Add the JESD parameters the HDL project states differently.

    Args:
        reference: The reference, with the values of the device tree.
        built: Value and place in the HDL project, by link name and
            parameter. Ex: ``{"rx.S": (2, "make_parameters.txt RX_JESD_S=2")}``.

    Returns:
        Reference: The reference with both values and a conflict for each.
    """
    conflicts, links = [], []
    for link in reference.links:
        jesd = dict(link.jesd)
        for key, value in link.jesd.items():
            path = f"{link.name}.{key}"
            if path not in built:
                continue
            found, cite = built[path]
            jesd[key] = Val(value.value, "dt", {"hdl": found}, value.cite)
            driver = (
                "drivers/iio/adc/cf_axi_adc_core.c:839-907"
                if link.name == "rx"
                else "drivers/iio/frequency/cf_axi_dds.c:1795-1854"
            )
            conflicts.append(
                Conflict(
                    path=f"{link.name}.jesd.{key}",
                    chosen="dt",
                    values={"dt": value.value, "hdl": found},
                    cites={"dt": value.cite, "hdl": cite},
                    note="The converter and the link core take the value of"
                    " the device tree. The transport layer of the bitstream"
                    " is built for the other one. Its driver compares the"
                    " two, logs a mismatch and goes on"
                    f" ({driver}). Lane rate and clocks are the same with"
                    " either.",
                )
            )
        links.append(dataclasses.replace(link, jesd=jesd))
    return dataclasses.replace(
        reference,
        links=tuple(links),
        conflicts=(*conflicts, *reference.conflicts),
    )


# HMC7044 channels of the trees with 24.75 Gbps lanes
_VERSAL_OUTPUTS = (
    # The tree calls channels 0 and 10 the same; the suffix is ours
    _Out("CORE_CLK_RX_CH0", 0, (), 8, 366),
    _Out("DEV_REFCLK", 2, _DEVICE, 8, 374),
    _Out("DEV_SYSREF", 3, _SYSREF, 768, 381, 1536),
    _Out("CORE_CLK_TX", 6, _TX_CORE, 12, 389, 12),
    _Out("FPGA_REFCLK1", 8, (), 4, 396),
    _Out("CORE_CLK_RX", 10, _RX_CORE, 12, 403, 12),
    _Out("FPGA_REFCLK", 12, _FPGA_REF, 8, 410),
    _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 768, 417, 1536),
)


def _versal_board(dts: str) -> tuple[str, ...]:
    """Evidence about the clocks of the trees with 24.75 Gbps lanes.

    Args:
        dts: Device tree file that states them.

    Returns:
        tuple[str, ...]: Files and lines.
    """
    return (
        f"{dts}:148,169 the device clocks are channels 10 and 6; :20-25 the"
        " lane and link clocks are fixed clocks. No node takes channel 12:"
        " it is the transceiver reference by its pin",
        f"{dts}:321 SYSREF is at most 2 MHz",
    )


def _defaults(project: str, lines: str, links: str) -> str:
    """Evidence line of an entry built with the defaults of its project.

    Args:
        project: ``system_project.tcl`` of the HDL project.
        lines: Lines of the parameters.
        links: What they say about the links.

    Returns:
        str: The line.
    """
    return (
        f"{project}:{lines} defaults of the project: 64B66B, REF_CLK_RATE"
        f" 375, {links}. The entry ships no make_parameters.txt, which a"
        " build with other values has"
    )


def _versal_ad9081_reference(carrier: str, part: str = "ad9081") -> Reference:
    """Reference of M = 8, L = 8 at 2 GSPS on vck190 and vpk180.

    Args:
        carrier: adijif carrier name. The trees of the two are the same but
            for the carrier they include.
        part: The part. The AD9082 tree on vpk180 changes the part only.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-{carrier}-reva-ad9081.dts"
    project = f"projects/{part}_fmca_ebz/{carrier}/system_project.tcl"
    # The parameter list starts one line earlier in the AD9082 projects
    rate = 40 if part == "ad9081" else 39
    links = (
        _versal_link(
            "rx",
            dts,
            634,
            (8, 8, 3, 12),
            _Framing(2, 256),
            (2e9, "554,562,595 (ADC rate over both decimations)"),
            _adc(
                dts,
                (2e9, 554),
                (1, "562,569,576,583"),
                (1, "595,602,609,616"),
            ),
            Val(24.75e9, "hdl", cite=f"{project}:{rate} (RX_LANE_RATE)"),
            HD=0,
        ),
        _versal_link(
            "tx",
            dts,
            532,
            (8, 8, 3, 12),
            _Framing(2, 256),
            (2e9, "459,464,494 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (4e9, 459),
                (2, 464),
                (1, 494),
                _crossbar_1x(dts, "467,473,479,485", 4),
            ),
            Val(24.75e9, "hdl", cite=f"{project}:{rate + 1} (TX_LANE_RATE)"),
            HD=0,
        ),
    )
    said = (
        _defaults(project, "39-51", "RX and TX M 8, L 8, S 2")
        if part == "ad9081"
        else _defaults(project, "38-50", "RX and TX M 4, L 8, S 4")
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 3, 8, 4),
        _VERSAL_OUTPUTS,
        (3_000_000_000, 344),
        (15, 1),
        Val(100e6, "dt", cite=f"{dts}:338"),
        (),
        (
            said,
            f"{dts}:434 the converter clock is channel 2",
            *_versal_board(dts),
            *_CARRIER_WIRING[carrier],
        ),
        _VERSAL_EVIDENCE,
    )


def _versal_ad9082_vpk180_reference() -> Reference:
    """Reference of the AD9082 on vpk180.

    The tree is the one of the AD9081 with another part. The HDL project
    states other links by default, with the same lanes.

    Returns:
        Reference: Expected values with sources.
    """
    project = "projects/ad9082_fmca_ebz/vpk180/system_project.tcl"
    reference = _versal_ad9081_reference("vpk180", "ad9082")
    dts = f"{_ARM64}/versal-vpk180-reva-ad9082.dts"
    reference = dataclasses.replace(
        reference,
        evidence=(
            f"{dts}:13 includes the AD9081 tree; :16 the part is all it"
            " changes",
            f"{project}:57-59 the project uses the top level and the pins of"
            " the AD9081 project",
            "projects/ad9082_fmca_ebz/vpk180/system_bd.tcl:10 it uses the block"
            " design of the AD9081 project",
            *reference.evidence,
        ),
    )
    return _built_with(
        reference,
        {
            "rx.M": (4, f"{project}:42 (RX_JESD_M)"),
            "rx.S": (4, f"{project}:44 (RX_JESD_S)"),
            "tx.M": (4, f"{project}:47 (TX_JESD_M)"),
            "tx.S": (4, f"{project}:49 (TX_JESD_S)"),
        },
    )


def _versal_ad9082_vck190_reference() -> Reference:
    """Reference of the AD9082 on vck190: M = 4, L = 8 at 4 GSPS.

    The tree includes the one of the AD9081 and states its nodes again,
    without deleting any. Nodes 2 and 3 of the DACs and ADCs, and the last
    two channelizer nodes of each side, stay from the AD9081. The link takes
    no converter from them, and the driver turns them on.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-vck190-reva-ad9082.dts"
    board = f"{_ARM64}/versal-vck190-reva-ad9081.dts"
    project = "projects/ad9082_fmca_ebz/vck190/system_project.tcl"
    links = (
        _versal_link(
            "rx",
            dts,
            156,
            (4, 8, 3, 12),
            _Framing(4, 256),
            (4e9, "106,114,133 (ADC rate over both decimations)"),
            _adc(
                dts,
                (4e9, 106),
                (1, f"114,121 and {board}:576,583"),
                (1, f"133,140 and {board}:609,616"),
            ),
            Val(24.75e9, "hdl", cite=f"{project}:39 (RX_LANE_RATE)"),
            HD=0,
        ),
        _versal_link(
            "tx",
            dts,
            84,
            (4, 8, 3, 12),
            _Framing(4, 256),
            (4e9, "35,40,58 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (4e9, 35),
                (1, 40),
                (1, 58),
                _crossbar_1x(dts, f"43,49 and {board}:479,485", 4),
            ),
            Val(24.75e9, "hdl", cite=f"{project}:40 (TX_LANE_RATE)"),
            HD=0,
        ),
    )
    return _reference(
        board,
        links,
        _OnChipPll(1, 3, 8, 4),
        _VERSAL_OUTPUTS,
        (3_000_000_000, 344),
        (15, 1),
        Val(100e6, "dt", cite=f"{board}:338"),
        (),
        (
            f"{dts}:27 includes the AD9081 tree; :30 the part",
            f"{_AD9081}:4618-4650,4664-4692 the driver turns on every receive"
            " path with a node; :4361-4398 it connects every DAC with a node",
            f"{dts}:152-154 the link takes its converters from channelizers"
            " 0 and 1",
            _defaults(project, "38-50", "RX and TX M 4, L 8, S 4"),
            f"{project}:57-59 the project uses the top level and the pins of"
            " the AD9081 project",
            "projects/ad9082_fmca_ebz/vck190/system_bd.tcl:10 it uses the block"
            " design of the AD9081 project",
            f"{board}:434 the converter clock is channel 2",
            *_versal_board(board),
            *_CARRIER_WIRING["vck190"],
        ),
        _VERSAL_EVIDENCE,
    )


def _versal_txmode23_rxmode25_reference() -> Reference:
    """Reference of M = 4, L = 4 at 2 GSPS on vck190.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-vck190-reva-ad9081-204c-txmode23-rxmode25.dts"
    board = f"{_ARM64}/versal-vck190-reva-ad9081.dts"
    params = (
        "versal-vck190-reva-ad9081-204c-txmode23-rxmode25/make_parameters.txt"
    )
    links = (
        _versal_link(
            "rx",
            dts,
            217,
            (4, 4, 3, 12),
            _Framing(2, 256),
            (2e9, "167,175,194 (ADC rate over both decimations)"),
            _adc(dts, (4e9, 167), (2, "175,182"), (1, "194,201"), M=4),
            Val(24.75e9, "hdl", cite=f"{params} RX_LANE_RATE=24.75"),
            HD=0,
        ),
        _versal_link(
            "tx",
            dts,
            145,
            (4, 4, 3, 12),
            _Framing(2, 256),
            (2e9, "96,101,119 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (12e9, 96),
                (6, 101),
                (1, 119),
                _crossbar_1x(dts, "104,110"),
            ),
            Val(24.75e9, "hdl", cite=f"{params} TX_LANE_RATE=24.75"),
            HD=0,
        ),
    )
    return _reference(
        board,
        links,
        _OnChipPll(1, 1, 8, 4),
        _VERSAL_OUTPUTS,
        (3_000_000_000, 344),
        (15, 1),
        Val(100e6, "dt", cite=f"{board}:338"),
        (),
        (
            f"{dts}:27 includes the default tree; :64 deletes its converter"
            " node and states a new one; :76 the converter clock is channel"
            " 2",
            f"{params} JESD_MODE=64B66B, REF_CLK_RATE=375, RX and TX: M 4,"
            " L 4, S 2, NP 12",
            *_versal_board(board),
            *_CARRIER_WIRING["vck190"],
        ),
        _VERSAL_EVIDENCE,
    )


def _versal_txmode22_rxmode23_reference(part: str) -> Reference:
    """Reference of M = 2, L = 2 at 960 MSPS on vck190, subclass 0.

    Args:
        part: ``"ad9081"`` or ``"ad9082"``. The tree of the second changes
            the part only. The two bitstreams differ in S of the RX link,
            and so in F.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-vck190-reva-ad9081-204c-txmode22-rxmode23.dts"
    board = f"{_ARM64}/versal-vck190-reva-ad9081.dts"
    params = (
        f"versal-vck190-reva-{part}-204c-txmode22-rxmode23/make_parameters.txt"
    )
    links = (
        _versal_link(
            "rx",
            dts,
            319,
            (2, 2, 6, 12),
            _Framing(4, 128, 0),
            (960e6, "279,287,299 (ADC rate over both decimations)"),
            _adc(dts, (3.84e9, 279), (4, "287"), (1, "299"), M=2),
            Val(11.88e9, "hdl", cite=f"{params} RX_LANE_RATE=11.88"),
            HD=0,
            lines_apart=_SPACED,
            reference=(360e6, 33),
            built=(180e6, 66),
        ),
        _versal_link(
            "tx",
            dts,
            256,
            (2, 2, 3, 12),
            _Framing(2, 256, 0),
            (960e6, "217,223,235 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (11.52e9, 217),
                (12, 223),
                (1, 235),
                _crossbar_1x(dts, "226", 1),
            ),
            Val(11.88e9, "hdl", cite=f"{params} TX_LANE_RATE=11.88"),
            HD=0,
            lines_apart=_SPACED,
            reference=(360e6, 33),
            built=(180e6, 66),
        ),
    )
    reference = _reference(
        dts,
        links,
        _OnChipPll(1, 1, 8, 2),
        (
            _Out("CORE_CLK_RX", 0, (), 48, 123),
            _Out("DEV_REFCLK", 2, _DEVICE, 4, 130),
            _Out("DEV_SYSREF", 3, (), 768, 137, enabled=False),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 24, 146, 24),
            _Out("FPGA_REFCLK1", 8, (), 64, 153, enabled=False),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 24, 161, 24),
            _Out(
                "FPGA_REFCLK2",
                12,
                _FPGA_REF,
                8,
                168,
                built=(
                    180e6,
                    f"{params} REF_CLK_RATE=180",
                    "The PLL of the bitstream makes 66 times its reference:"
                    " 180 MHz * 66 = 11.88 GHz, the VCO for 11.88 Gbps. From"
                    " the 360 MHz of the device tree that is 23.76 GHz, above"
                    " the 16.375 GHz of the LCPLL. So the two do not run"
                    " together as shipped. 360 MHz needs a ratio of 33, that"
                    " of a build with REF_CLK_RATE=360. Or the tree makes the"
                    " 180 MHz: 2.88 GHz over a divider of 16 in place of 8."
                    " 180 MHz is lane rate / 66, as the AD9081 project"
                    " describes the parameter (projects/ad9081_fmca_ebz/"
                    "vck190/system_project.tcl:27).",
                ),
            ),
            _Out("FPGA_SYSREF", 13, (), 768, 175, enabled=False),
        ),
        (2_880_000_000, 101),
        (72, 5),
        Val(100e6, "dt", cite=f"{dts}:95"),
        (),
        (
            *(
                (
                    f"{_ARM64}/versal-vck190-reva-ad9082-204c-txmode22-"
                    "rxmode23.dts:27 includes the AD9081 tree; :31 the part"
                    " is all it changes",
                    "projects/ad9082_fmca_ebz/vck190/system_project.tcl:57-59"
                    " the project uses the top level and the pins of the"
                    " AD9081 project",
                    "projects/ad9082_fmca_ebz/vck190/system_bd.tcl:10 it uses"
                    " the block design of the AD9081 project",
                )
                if part == "ad9082"
                else ()
            ),
            f"{dts}:27 includes the default tree; :66,184 deletes its clock"
            " chip and converter nodes and states new ones; :196 the"
            " converter clock is channel 2",
            f"{dts}:32-43 the lane clocks are fixed clocks of 11.88 GHz, in"
            " kHz",
            f"{dts}:140,155,178 channels 3, 8 and 13 are switched off. The"
            f" driver does not program them ({_HMC7044}:1288-1289,1809-1810)",
            f"{board}:148,169 the device clocks are channels 10 and 6. No"
            " node takes channel 12: it is the transceiver reference by its"
            " pin",
            f"{params} JESD_MODE=64B66B, RX and TX: M 2, L 2, NP 12, TX S 2,"
            f" RX S {2 if part == 'ad9081' else 4}",
            *_CARRIER_WIRING["vck190"],
        ),
        _VERSAL_EVIDENCE,
    )
    if part == "ad9081":
        reference = _built_with(
            reference,
            {
                # The core works F out: 2 * 12 * 2 / (8 * 2)
                "rx.F": (
                    3,
                    f"{_TPL_ADC}:116,192 with {params} RX_JESD_M=2,"
                    " RX_JESD_L=2, RX_JESD_S=2, RX_JESD_NP=12",
                ),
                "rx.S": (2, f"{params} RX_JESD_S=2"),
            },
        )
    return reference


def _versal_m1_l8_reference() -> Reference:
    """Reference of one real converter at 5.76 GSPS on vpk180.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-vpk180-reva-ad9082-m1-l8.dts"
    params = "versal-vpk180-reva-ad9082/m1_l8/make_parameters.txt"
    links = (
        _versal_link(
            "rx",
            dts,
            561,
            (1, 8, 1, 16),
            _Framing(4, 256),
            (5.76e9, "523,531,545 (ADC rate over both decimations)"),
            _adc(dts, (5.76e9, 523), (1, "531"), (1, "545"), M=1),
            Val(11.88e9, "hdl", cite=f"{params} RX_LANE_RATE=11.88"),
            HD=1,
            lines_apart=_SPACED,
            reference=(180e6, 66),
        ),
        _versal_link(
            "tx",
            dts,
            498,
            (1, 8, 1, 16),
            _Framing(4, 256),
            (5.76e9, "460,466,478 (DAC rate over both interpolations)"),
            _dac(
                dts,
                (5.76e9, 460),
                (1, 466),
                (1, 478),
                _crossbar_1x(dts, "469", 1),
            ),
            Val(11.88e9, "hdl", cite=f"{params} TX_LANE_RATE=11.88"),
            HD=1,
            lines_apart=_SPACED,
            reference=(180e6, 66),
        ),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 2, 8, 8),
        (
            # The tree calls channels 0 and 10 the same; the suffix is ours
            _Out("CORE_CLK_RX_CH0", 0, (), 16, 366),
            _Out("DEV_REFCLK", 2, _DEVICE, 16, 374),
            _Out("DEV_SYSREF", 3, _SYSREF, 768, 381, 2048),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 16, 389, 16),
            _Out("FPGA_REFCLK1", 8, (), 16, 396),
            _Out("CORE_CLK_RX", 10, _RX_CORE, 16, 403, 16),
            _Out("FPGA_REFCLK", 12, _FPGA_REF, 16, 410),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 768, 417, 2048),
        ),
        (2_880_000_000, 344),
        (72, 5),
        Val(100e6, "dt", cite=f"{dts}:338"),
        (),
        (
            f"{dts}:429 the part; :434 the converter clock is channel 2;"
            " :557 the link takes the I side of channelizer 0",
            *_versal_board(dts),
            f"{params} JESD_MODE=64B66B, REF_CLK_RATE=180, RX and TX: M 1,"
            " L 8, S 4, NP 16",
            "projects/ad9082_fmca_ebz/vpk180/system_project.tcl:57-59 the"
            " project uses the top level and the pins of the AD9081 project",
            "projects/ad9082_fmca_ebz/vpk180/system_bd.tcl:10 it uses the"
            " block design of the AD9081 project",
            *_CARRIER_WIRING["vpk180"],
        ),
        _VERSAL_EVIDENCE,
    )


def _versal_ad9209_reference() -> Reference:
    """Reference of the AD9209 on vck190: four ADCs and no transmit side.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/versal-vck190-reva-ad9209.dts"
    project = "projects/ad9209_fmca_ebz/vck190/system_project.tcl"
    top = "projects/ad9209_fmca_ebz/vck190/system_top.v"
    link = _versal_link(
        "rx",
        dts,
        434,
        (4, 8, 3, 12),
        _Framing(4, 256),
        (4e9, "383,391,410 (ADC rate over both decimations)"),
        _adc(dts, (4e9, 383), (1, "391,398"), (1, "410,417"), M=4),
        Val(24.75e9, "hdl", cite=f"{project}:37 (RX_LANE_RATE)"),
        HD=0,
    )
    return _reference(
        dts,
        (link,),
        _OnChipPll(1, 1, 8, 4, l=3),
        (
            # The tree calls channels 0 and 10 the same; the suffix is ours
            _Out("CORE_CLK_RX_CH0", 0, (), 8, 294),
            _Out("DEV_REFCLK", 2, _DEVICE, 8, 302),
            _Out("DEV_SYSREF", 3, ("rx.sysref",), 768, 309, 1536),
            _Out("FPGA_REFCLK1", 8, (), 8, 317),
            _Out("CORE_CLK_RX", 10, _RX_CORE, 12, 324, 12),
            _Out("FPGA_REFCLK", 12, ("rx.fpga-ref",), 8, 331),
            _Out("FPGA_SYSREF", 13, ("rx.fpga-sysref",), 768, 338, 1536),
        ),
        (3_000_000_000, 272),
        (15, 1),
        Val(100e6, "dt", cite=f"{dts}:266"),
        (),
        (
            f"{dts}:350 the part; :355 the converter clock is channel 2;"
            " :249 SYSREF is at most 2 MHz",
            f"{dts}:377 the transmit node states a DAC rate of 12 GHz and"
            " nothing else: it is the rate of the on-chip PLL, which the ADC"
            f" clock divides by 3 ({_AD9081_DEVICE}:638-660)",
            f"{dts}:107 the device clock is channel 10; :20-21 the lane and"
            " link clocks are fixed clocks. No node takes channel 12: it is"
            " the transceiver reference by its pin",
            _defaults(project, "36-42", "RX M 4, L 8, S 4"),
            "projects/ad9209_fmca_ebz/vck190/system_bd.tcl:7,18 only the"
            " receive side, with the block design of the AD9081 project",
            f"{top}:126-136,276-280 the transceiver reference and SYSREF;"
            " :138-141,148-150 the device clock",
            "projects/ad9209_fmca_ebz/vck190/system_constr.xdc:18-21,67-68"
            " their pins: CLKIN10, GBTCLK0, SYSREF2",
        ),
        _VERSAL_EVIDENCE,
    )


def _204c_txmode0_rxmode1_reference() -> Reference:
    """Reference of the JESD204C links on zcu102.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-ad9081-204c-txmode0-rxmode1.dts"
    params = (
        "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1/make_parameters.txt"
    )
    lines = f"{_JESD_CORE}:229-260"
    # The project states the lane rates with two decimals
    lanes = {
        "rx": (5.98125e9, 5.98e9, f"{params} RX_LANE_RATE=5.98"),
        "tx": (11.9625e9, 11.96e9, f"{params} TX_LANE_RATE=11.96"),
    }
    lane_rates = {
        link: Val(rate, "runtime", {"hdl": built}, lines)
        for link, (rate, built, _) in lanes.items()
    }
    select = "XCVR_PROGDIV_CLK"
    links = (
        _link(
            "rx",
            dts,
            398,
            (8, 1, 12, 12),
            (
                Fraction(181_250_000, 3),
                "305,314,353 (ADC rate over both decimations)",
            ),
            _adc(
                dts,
                (2.9e9, 305),
                (6, "314,322,330,338"),
                (8, "353,361,369,377"),
            ),
            lane_rates["rx"],
            Val("XCVR_QPLL", "dt", cite=f"{dts}:53"),
            Val(select, "dt", {"hdl": "XCVR_REFCLK_DIV2"}, f"{dts}:54"),
            HD=1,
            fpga=_dividers(11.9625e9, "181.25 MHz and 5.98125 Gbps", d=2, n=66),
            jesd204c=_Framing(1, 64),
        ),
        _link(
            "tx",
            dts,
            280,
            (8, 1, 12, 12),
            (
                Fraction(362_500_000, 3),
                "208,214,241 (DAC rate over both interpolations)",
            ),
            _dac(
                dts,
                (5.8e9, 208),
                (12, 214),
                (4, 241),
                _crossbar(dts, "218,223,228,233"),
            ),
            lane_rates["tx"],
            Val("XCVR_QPLL", "dt", cite=f"{_DEFAULT}:153"),
            Val(select, "dt", {"hdl": "XCVR_REFCLK_DIV2"}, f"{dts}:59"),
            HD=1,
            fpga=_dividers(11.9625e9, "181.25 MHz and 11.9625 Gbps", n=66),
            jesd204c=_Framing(1, 64),
        ),
    )
    conflicts = (
        *(
            Conflict(
                path=f"{link}.lane_rate_hz",
                chosen="runtime",
                values={"runtime": rate, "hdl": built},
                cites={"runtime": lines, "hdl": stated},
                note="The HDL project states the lane rate with two decimals."
                " The driver computes it from the framing and the converter"
                " rate of the device tree.",
            )
            for link, (rate, built, stated) in lanes.items()
        ),
        _link_clock_select("rx", f"{dts}:54", select),
        _link_clock_select("tx", f"{dts}:59", select),
    )
    return _reference(
        dts,
        links,
        _OnChipPll(1, 2, 8, 2),
        (
            _Out("CORE_CLK_RX", 0, (), 48, 122),
            _Out("DEV_REFCLK", 2, _DEVICE, 4, 129),
            _Out("DEV_SYSREF", 3, _SYSREF, 768, 136, 3072),
            _Out("CORE_CLK_TX", 6, _TX_CORE, 24, 144, 24),
            _Out("FPGA_REFCLK1", 8, (), 8, 151),
            _Out("CORE_CLK_RX_ALT", 10, _RX_CORE, 48, 158, 48),
            _Out("FPGA_REFCLK2", 12, _FPGA_REF, 16, 165),
            _Out("FPGA_SYSREF", 13, _FPGA_SYSREF, 768, 172, 3072),
        ),
        (2_900_000_000, 100),
        (29, 2),
        Val(100e6, "dt", cite=f"{dts}:92"),
        conflicts,
        (
            f"{dts}:189 the converter clock is channel 2; :77 SYSREF is at"
            " most 2 MHz",
            f"{dts}:43,48 the device clocks are channels 10 and 6;"
            f" {_DEFAULT}:126,147 both transceivers take channel 12",
            f"{dts}:58-59 the tree states the output clock of the TX"
            " transceiver twice, and the last one holds",
            f"{params} JESD_MODE=64B66B, RX and TX: M 8, L 1, S 1, NP 12."
            " SHARED_DEVCLK is not in the list and 0 by default"
            " (projects/ad9081_fmca_ebz/zcu102/system_project.tcl:50)",
            *_ZCU102_WIRING,
        ),
        (
            f"{_BD}:404,408 and projects/scripts/adi_board.tcl:395-401,563"
            " the link clock of each link is the output clock of its"
            " transceiver, which runs at twice the link clock on a GTH, over"
            " 2; the device clock comes from the clock chip",
            f"{_BD}:391-398 the transceiver reference goes to all PLLs;"
            " :262,330 only the TX instance has access to the QPLLs, so the"
            f" RX link uses what the TX instance programs ({_ADXCVR}:"
            "942-948). Its lanes run at half the rate of the TX ones, which"
            " its own output divider makes",
            f"{_FMC}:47-56 net list of the FMC connector: transceiver"
            " reference (GBTCLK0), SYSREF2 (CLK0), CLKIN6 (CLK1), CLKIN10"
            " (LA00)",
            *_JESD_EVIDENCE_204C,
        ),
    )


def _entry(
    arch: str,
    name: str,
    carrier: str,
    boot_dir: str,
    board: str,
    variant: str = "default",
    *,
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
    )


ENTRIES = (
    _entry(
        "zynqmp",
        "ad9081_m8_l4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4",
        "ad9081_fmca_ebz",
        "m8_l4",
        reference=_M8_L4,
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_vcxo122p88",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_vcxo122p88",
        "ad9081_fmca_ebz",
        "m8_l4_vcxo122p88",
        reference=_M8_L4_VCXO122P88,
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_tdd",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_tdd",
        "ad9081_fmca_ebz",
        "m8_l4_tdd",
        reference=_M8_L4_TDD,
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_qpllrx",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_qpllrx",
        "ad9081_fmca_ebz",
        "m8_l4_qpllrx",
        reference=_m8_l4_qpllrx_reference(),
    ),
    _entry(
        "zynqmp",
        "ad9081_m8_l4_overlay",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_overlay",
        "ad9081_fmca_ebz",
        "m8_l4_overlay",
        reference=_m8_l4_overlay_reference(),
    ),
    _entry(
        "zynqmp",
        "ad9081_m4_l8",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/m4_l8",
        "ad9081_fmca_ebz",
        "m4_l8",
        reference=_m4_l8_reference(),
    ),
    _entry(
        "zynqmp",
        "ad9081_204b_txmode9_rxmode4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4",
        "ad9081_fmca_ebz",
        "204b_txmode9_rxmode4",
        reference=_204b_txmode9_rxmode4_reference(),
    ),
    _entry(
        "zynqmp",
        "ad9081_204c_txmode0_rxmode1",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1",
        "ad9081_fmca_ebz",
        "204c_txmode0_rxmode1",
        reference=_204c_txmode0_rxmode1_reference(),
    ),
    _entry(
        "zynq",
        "ad9081",
        "zc706",
        "zynq-zc706-adv7511-ad9081",
        "ad9081_fmca_ebz",
        reference=_zc706_m8_l4_reference(
            "projects/ad9081_fmca_ebz/zc706/system_project.tcl", ()
        ),
    ),
    _entry(
        "zynq",
        "ad9081_np12",
        "zc706",
        "zynq-zc706-adv7511-ad9081/np12",
        "ad9081_fmca_ebz",
        "np12",
        reference=_zc706_np12_reference(),
    ),
    _entry(
        "versal",
        "ad9081",
        "vck190",
        "versal-vck190-reva-ad9081",
        "ad9081_fmca_ebz",
        "default",
        reference=_versal_ad9081_reference("vck190"),
    ),
    _entry(
        "versal",
        "ad9081_204c_txmode22_rxmode23",
        "vck190",
        "versal-vck190-reva-ad9081-204c-txmode22-rxmode23",
        "ad9081_fmca_ebz",
        "204c_txmode22_rxmode23",
        reference=_versal_txmode22_rxmode23_reference("ad9081"),
    ),
    _entry(
        "versal",
        "ad9081_204c_txmode23_rxmode25",
        "vck190",
        "versal-vck190-reva-ad9081-204c-txmode23-rxmode25",
        "ad9081_fmca_ebz",
        "204c_txmode23_rxmode25",
        reference=_versal_txmode23_rxmode25_reference(),
    ),
    _entry(
        "versal",
        "ad9081",
        "vpk180",
        "versal-vpk180-reva-ad9081",
        "ad9081_fmca_ebz",
        "default",
        reference=_versal_ad9081_reference("vpk180"),
    ),
    _entry(
        "zynqmp",
        "ad9082_m4_l8",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9082-m4-l8",
        "ad9082_fmca_ebz",
        "m4_l8",
        reference=_ad9082_m4_l8_reference(),
    ),
    _entry(
        "zynq",
        "ad9082",
        "zc706",
        "zynq-zc706-adv7511-ad9082",
        "ad9082_fmca_ebz",
        reference=_zc706_m8_l4_reference(
            "projects/ad9082_fmca_ebz/zc706/system_project.tcl",
            (
                "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-ad9082.dts:13"
                " includes the AD9081 tree; :16 the part is all it changes",
                "projects/ad9082_fmca_ebz/zc706/system_project.tcl:53 the"
                " project uses the top level of the AD9081 project",
            ),
        ),
    ),
    _entry(
        "versal",
        "ad9082",
        "vck190",
        "versal-vck190-reva-ad9082",
        "ad9082_fmca_ebz",
        "default",
        reference=_versal_ad9082_vck190_reference(),
    ),
    _entry(
        "versal",
        "ad9082_204c_txmode22_rxmode23",
        "vck190",
        "versal-vck190-reva-ad9082-204c-txmode22-rxmode23",
        "ad9082_fmca_ebz",
        "204c_txmode22_rxmode23",
        reference=_versal_txmode22_rxmode23_reference("ad9082"),
    ),
    _entry(
        "versal",
        "ad9082",
        "vpk180",
        "versal-vpk180-reva-ad9082",
        "ad9082_fmca_ebz",
        "default",
        reference=_versal_ad9082_vpk180_reference(),
    ),
    _entry(
        "versal",
        "ad9082_m1_l8",
        "vpk180",
        "versal-vpk180-reva-ad9082/m1_l8",
        "ad9082_fmca_ebz",
        "m1_l8",
        reference=_versal_m1_l8_reference(),
    ),
    _entry(
        "versal",
        "ad9209",
        "vck190",
        "versal-vck190-reva-ad9209",
        "ad9209_fmca_ebz",
        "default",
        reference=_versal_ad9209_reference(),
    ),
    _entry(
        "zynqmp",
        "stingray",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray",
        "stingray",
        reference=_STINGRAY,
    ),
    _entry(
        "zynqmp",
        "stingray_vcxo100",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/vcxo100",
        "stingray",
        "vcxo100",
        reference=_STINGRAY_VCXO100,
    ),
    _entry(
        "zynqmp",
        "stingray_direct_clk",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/direct-clk",
        "stingray",
        "direct_clk",
        reference=_STINGRAY_DIRECT,
    ),
    _entry(
        "zynqmp",
        "stingray_vcxo100_direct_clk",
        "zcu102",
        "zynqmp-zcu102-rev10-stingray/vcxo100-direct-clk",
        "stingray",
        "vcxo100_direct_clk",
        reference=_STINGRAY_VCXO100_DIRECT,
    ),
)
