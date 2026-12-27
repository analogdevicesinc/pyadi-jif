"""Kuiper 2026_R1: AD9084-FMCA-EBZ (Apollo).

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped.

Which source wins:

- framing, converter rates, decimation, interpolation, the crossbars of the
  data paths and the lane rate: the device profile the device tree names. The
  driver takes them from the binary ``.bin`` file; the lines cited are those
  of the ``.json`` file next to it, which states the same numbers by name;
- the JESD204 subclass: the device tree. The AD9084 driver writes it over
  the one of the profile;
- the clocks of the HMC7044: the device tree. No channel is marked as a
  SYSREF channel, so its driver leaves them alone;
- the dividers and the doubler of PLL2 of the HMC7044, and those of the
  ADF4382 and the ADF4030: their drivers, which work them out from the rates
  of the device tree;
- SYSREF: the ADF4030 driver, which sets it to the LEMC rate of the links;
- the device clocks of the FPGA: the driver of the JESD204 link core, which
  sets them when the links start;
- the transceivers: the HDL project. A Versal carrier has no driver for them.

Derived from source, not observed on hardware.

``_GAPS`` holds the reasons that keep an entry ``blocked`` and that the
registry cannot find by itself. The one about the PLL of vpk180 follows from
the names ``sys_clk_select`` takes. The others were seen in a solve of the
entry with its blockers taken away, for one side of the converter; vck190
with GTYP transceivers stood in for vpk180. With the high density bit left
out of the mode check and the transceiver PLL not pinned, every value of the
three references came out as stated, and only the fraction of the
transceiver PLL was wrong. vck190 was solved again with both sides
(``converter.instances``), and the M and L of its FPGA links came out as
stated too. The transmit crossbar (``cduc.sources``) was stated after the
first solve. The solver does not work it out: the model repeats what the
design sets. When the model changes, test them again and remove what no
longer holds.

The boot directories of this family are below ``versal_apollo``, which has
its own kernel image.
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

_GAPS: dict[str, str] = {
    "bug-ad9084-hd-in-mode-check": (
        "The AD9084 model refuses the links of this board. The device profile"
        " clears the high density bit of the links, every mode in the tables"
        " of the model has it set, and the check that the JESD204 settings"
        " are a mode of the part compares it"
    ),
    "bug-versal-lcpll-frac-one": (
        "The release states no dividers of the LCPLL: the transceiver wizard"
        " of Vivado works them out from the lane rate and the reference. The"
        " ones adijif finds instead cannot be programmed, because it can add"
        " a fraction of 65536 / 65536 to a whole feedback divider, and the"
        " fraction has to be below 1"
    ),
    # For vpk180 only. The registry finds it on a carrier adijif has, so it
    # goes when the carrier is added.
    "fpga-vpk180-lcpll-pin": (
        "Both links run on the LCPLL of the Versal transceivers, and no"
        " Xilinx FPGA model of adijif can be pinned to it (sys_clk_select"
        " takes XCVR_CPLL, XCVR_QPLL0 and XCVR_QPLL1)"
    ),
}

_ARM64 = "arch/arm64/boot/dts/xilinx"
_HMC7044 = "drivers/iio/frequency/hmc7044.c"
_ADF4030 = "drivers/iio/frequency/adf4030.c"
_ADF4382 = "drivers/iio/frequency/adf4382.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
_AD9088 = "drivers/iio/trx-rf/ad9088"
_TYPES = f"{_AD9088}/public/inc/apollo_cpu_device_profile_types.h"
_XCVR = "library/xilinx/scripts/versal_xcvr_subsystem.tcl"
_BD = "projects/ad9084_ebz/common/ad9084_ebz_bd.tcl"

_FPGA_REF = ("rx.fpga-ref", "tx.fpga-ref")


class _Tree(NamedTuple):
    """Lines of one device tree and of the HDL project of its carrier."""

    dts: str
    """File of the clock chips and the converter."""

    macros: dict[str, int]
    """Lines of the values the tree states as preprocessor macros."""

    clkin: int
    """Rate of the fixed 125 MHz clock."""

    subclass: str
    """Lines of the macro and of ``adi,subclass``."""

    vcxo: int
    pll2: str
    dividers: dict[int, int]
    """Line of ``adi,divider`` by HMC7044 channel."""

    adf4382: str
    """Reference, power-up rate, and the clock of the converter."""

    refin: int
    """Reference of the ADF4030: channel 1 of the HMC7044."""

    aion: str
    """VCO and BSYNC rate of the ADF4030."""

    channels: dict[int, int]
    """Line of ``adi,output-en`` by ADF4030 channel."""

    link_ids: int
    project: str
    """Directory of the HDL project."""

    parameters: dict[str, int]
    """Line of each parameter in its ``system_project.tcl``."""

    tops: tuple[str, ...]
    """Lines of ``system_top.v``: the B clocks tied off, and SYSREF."""


class _Profile(NamedTuple):
    """Numbers of a device profile that differ between the two in use."""

    file: str
    fine: int
    """Decimation and interpolation of the fine stage."""

    L: int
    F: int
    K: int
    total: int
    """``link_total_ratio``."""


_VCK190 = _Tree(
    dts=f"{_ARM64}/versal-vck190-reva-ad9084.dts",
    macros={"rx_lane": 39, "tx_lane": 48, "sysref": 57},
    clkin=72,
    subclass="62,747",
    vcxo=505,
    pll2="28,509",
    dividers={1: 534, 3: 541, 8: 548, 9: 555, 10: 562, 11: 569, 12: 576},
    adf4382="477,480,692",
    refin=593,
    aion="613-614",
    channels={1: 637, 5: 654, 8: 665, 9: 674},
    link_ids=715,
    project="projects/ad9084_ebz/vck190",
    parameters={
        "REF_CLK_RATE": 46,
        "RX_LANE_RATE": 49,
        "TX_LANE_RATE": 50,
        "RX_JESD_M": 51,
        "RX_JESD_L": 52,
        "RX_NUM_LINKS": 55,
        "TX_JESD_M": 56,
        "TX_JESD_L": 57,
        "TX_NUM_LINKS": 60,
    },
    tops=("410-415", "201-204,437-440"),
)

_VPK180 = _Tree(
    dts=f"{_ARM64}/versal-vpk180-reva-ad9084.dts",
    macros={"rx_lane": 27, "tx_lane": 31, "sysref": 35},
    clkin=49,
    subclass="39,685",
    vcxo=439,
    pll2="443",
    dividers={1: 468, 3: 475, 8: 482, 9: 489, 10: 496, 11: 503, 12: 510},
    adf4382="622,625,640",
    refin=527,
    aion="547-548",
    channels={1: 571, 5: 588, 8: 599, 9: 608},
    link_ids=660,
    project="projects/ad9084_ebz/vpk180",
    parameters={
        "REF_CLK_RATE": 45,
        "RX_LANE_RATE": 47,
        "TX_LANE_RATE": 48,
        "RX_JESD_M": 49,
        "RX_JESD_L": 50,
        "RX_NUM_LINKS": 53,
        "TX_JESD_M": 54,
        "TX_JESD_L": 55,
        "TX_NUM_LINKS": 58,
    },
    tops=("454-459", "224-227,481-484"),
)

_M4_L4 = _Profile("firmware/204C_M4_L4_NP16_20p0_4x4.json", 4, 4, 2, 128, 16)
_M4_L1 = _Profile("firmware/204C_M4_L1_NP16_20p0_4x16.json", 16, 1, 8, 32, 64)

# Lines of the two links of side A, the same in both profiles. Side B states
# the same values: lines 3831-3869 and 4152-4190.
_LINES = {
    "rx": {
        "subclass": 3677,
        "lane_rate": 3680,
        "E": 3685,
        "L": 3689,
        "F": 3690,
        "M": 3691,
        "S": 3692,
        "HD": 3693,
        "K": 3694,
        "N": 3695,
        "Np": 3696,
        "CS": 3698,
        "total": 3708,
    },
    "tx": {
        "subclass": 3993,
        "lane_rate": 3996,
        "E": 4001,
        "L": 4005,
        "F": 4006,
        "M": 4007,
        "S": 4008,
        "HD": 4009,
        "K": 4010,
        "N": 4011,
        "Np": 4012,
        "CS": 4014,
        "total": 4021,
    },
}


def _converter(name: str, profile: _Profile) -> dict[str, Val]:
    """Data path of side A in one direction, and the converter rate.

    Args:
        name: Link name.
        profile: The profile.

    Returns:
        dict[str, Val]: Expected values. The model has a switch and a factor
        for every path of the chip; a path of the other side is off.
    """
    file = profile.file
    off = (False,) * 4
    if name == "rx":
        return {
            "converter_clock": Val(20e9, "profile", cite=f"{file}:21,4331"),
            "cddc.enabled": Val(
                (True, True, False, False), "profile", cite=f"{file}:1889,1943"
            ),
            # The profile holds an enumeration: 3 is a factor of 4
            "cddc.decimations": Val(
                (4,) * 4, "profile", cite=f"{file}:1927,1981 ({_TYPES}:550)"
            ),
            "fddc.enabled": Val(
                (True, False, True, False, *off),
                "profile",
                cite=f"{file}:1999,2059,2119,2179",
            ),
            "fddc.decimations": Val(
                (profile.fine,) * 8,
                "profile",
                cite=f"{file}:2045,2105,2165,2225 ({_TYPES}:574-580)",
            ),
            # Coarse path, from 1, that feeds each fine path
            "fddc.source": Val(
                (1, 1, 2, 2, 3, 3, 4, 4),
                "profile",
                cite=f"{file}:2342,3236 ({_TYPES}:1400-1451)",
            ),
        }
    return {
        "converter_clock": Val(20e9, "profile", cite=f"{file}:21,4317"),
        "cduc.enabled": Val(
            (True, True, False, False), "profile", cite=f"{file}:97,140"
        ),
        "cduc.interpolation": Val(4, "profile", cite=f"{file}:135,178"),
        "fduc.enabled": Val(
            (True, True, False, False, *off),
            "profile",
            cite=f"{file}:185,238,291,344",
        ),
        "fduc.interpolation": Val(
            profile.fine, "profile", cite=f"{file}:231,284,337,390"
        ),
        # Coarse paths, from 1, that feed each DAC. The part has two DACs a
        # side (is_8t8r is false), and those of side B take nothing here.
        "cduc.sources": Val(
            ((1,), (2,), (), ()),
            "profile",
            cite=f"{file}:9,501-502 ({_TYPES}:1083,1114-1115)",
        ),
    }


def _link(
    name: str, tree: _Tree, profile: _Profile, built: str = ""
) -> tuple[RefLink, Conflict]:
    """Reference of one link of side A, and its subclass conflict.

    Args:
        name: Link name.
        tree: The device tree.
        profile: The profile.
        built: File with the parameters the bitstream was built with, when
            they are not the defaults of the project.

    Returns:
        tuple[RefLink, Conflict]: Expected values, and the subclass, which
        the profile and the device tree state differently.
    """
    file = profile.file
    lines = _LINES[name]
    values = {
        "M": 4,
        "L": profile.L,
        "F": profile.F,
        "S": 1,
        "K": profile.K,
        "N": 16,
        "Np": 16,
        "CS": 0,
        "HD": 0,
        "E": 1,
    }
    jesd = {
        key: Val(value, "profile", cite=f"{file}:{lines[key]}")
        for key, value in values.items()
    }
    jesd["jesd_class"] = Val(
        "jesd204c", "profile", cite=f"{file}:{lines['subclass'] - 1}"
    )
    in_tree = f"{tree.dts}:{tree.subclass}"
    jesd["subclass"] = Val(1, "dt", {"profile": 0}, in_tree)
    side = name.upper()
    project = f"{tree.project}/system_project.tcl"

    def of_project(key: str, value: int) -> str:
        line = tree.parameters[f"{side}_{key}"]
        stated = (
            f"{built} {side}_{key}={value}" if built else f"{project}:{line}"
        )
        # The parameter file does not list the number of links
        return (
            f"{stated} times two links,"
            f" {project}:{tree.parameters[f'{side}_NUM_LINKS']}"
        )

    # The FPGA has one link over the two sides of the converter
    fpga = {
        "M": Val(8, "hdl", cite=of_project("JESD_M", 4)),
        "L": Val(2 * profile.L, "hdl", cite=of_project("JESD_L", profile.L)),
    }
    pll, out = (81, "78,80") if name == "rx" else (97, "95-96")
    rate = 20_000_000_000 / profile.total
    adc = 4331 if name == "rx" else 4317
    link = RefLink(
        name,
        jesd=jesd,
        sample_rate_hz=Val(
            rate, "profile", cite=f"{file}:{adc} over {lines['total']}"
        ),
        lane_rate_hz=Val(
            20.625e9,
            "profile",
            cite=f"{file}:{lines['lane_rate']} (the device tree states the"
            f" same at {tree.dts}:{tree.macros[name + '_lane']}, the HDL"
            f" project at {project}:{tree.parameters[side + '_LANE_RATE']})",
        ),
        xcvr_pll=Val("XCVR_LCPLL", "hdl", cite=f"{_XCVR}:{pll}"),
        out_clk=Val("XCVR_PROGDIV_CLK", "hdl", cite=f"{_XCVR}:{out}"),
        converter=_converter(name, profile),
        fpga_jesd=fpga,
    )
    conflict = Conflict(
        path=f"{name}.jesd.subclass",
        chosen="dt",
        values={"dt": 1, "profile": 0},
        cites={"dt": in_tree, "profile": f"{file}:{lines['subclass']}"},
        note="The driver writes the subclass of the device tree over the one"
        " of the profile, for all links, before it loads the profile"
        f" ({_AD9088}/ad9088_dt.c:237-249).",
    )
    return link, conflict


def _reference(
    tree: _Tree,
    profile: _Profile,
    built: str = "",
    evidence: tuple[str, ...] = (),
) -> Reference:
    """Reference of one device tree with one device profile.

    Args:
        tree: The device tree and the HDL project of the carrier.
        profile: The device profile.
        built: File with the parameters the bitstream was built with, when
            they are not the defaults of the project.
        evidence: Files and lines of the entry beyond those of its carrier.

    Returns:
        Reference: Expected values with sources.
    """
    dts = tree.dts
    pairs = [_link(name, tree, profile, built) for name in ("rx", "tx")]

    def out(
        label: str,
        channel: int,
        roles: tuple[str, ...],
        rate: float,
        divider: int,
        driver: str = "",
    ) -> RefOut:
        where = f"{dts}:{tree.dividers[channel]}"
        source, cite = "dt", where
        if driver:
            source = "runtime"
            cite = f"{driver} (the device tree states the same at {where})"
        return RefOut(
            label,
            channel,
            roles,
            Val(rate, source, cite=cite),
            Val(divider, source, cite=cite),
            parent="vco",
        )

    bsync = (
        f"{_ADF4030}:274-318,1153-1185 (the device tree states the same rate"
        f" at {dts}:{tree.macros['sysref']})"
    )

    def sync(label: str, channel: int, roles: tuple[str, ...]) -> RefOut:
        cite = f"{bsync}; {dts}:{tree.channels[channel]} turns it on"
        return RefOut(
            label,
            channel,
            roles,
            Val(9_765_625.0, "runtime", cite=cite),
            Val(256, "runtime", cite=cite),
            parent="vco",
            chip="adf4030",
        )

    core = {
        "tx": f"{_JESD_TX}:107-115,615-617",
        "rx": f"{_JESD_RX}:135-143,854-856",
    }
    ref_clk = f"{dts}:{tree.adf4382} (the reference, {dts}:{tree.clkin})"
    return Reference(
        links=tuple(link for link, _ in pairs),
        clock={
            "vcxo": Val(125e6, "dt", cite=f"{dts}:{tree.vcxo}"),
            "vco": Val(2.5e9, "dt", cite=f"{dts}:{tree.pll2}"),
            "vcxo_doubler": Val(
                2, "runtime", cite=f"{_HMC7044}:1043-1062,1175-1177"
            ),
            "n2": Val(10, "runtime", cite=f"{_HMC7044}:1043-1069,1166-1171"),
            "r2": Val(1, "runtime", cite=f"{_HMC7044}:1043-1069,1158-1163"),
        },
        plls={
            "adf4382": {
                "d": Val(1, "runtime", cite=f"{_ADF4382}:1873-1874"),
                "r": Val(1, "runtime", cite=f"{_ADF4382}:432,1864-1869"),
                "n": Val(160, "runtime", cite=f"{_ADF4382}:772-786,836-861"),
                "o": Val(1, "runtime", cite=f"{_ADF4382}:888-895"),
                "vco": Val(20e9, "runtime", cite=f"{_ADF4382}:888-895"),
            },
            "adf4030": {
                "r": Val(8, "runtime", cite=f"{_ADF4030}:247-272,1332"),
                "n": Val(160, "runtime", cite=f"{_ADF4030}:247-272,1332"),
                "o": Val(256, "runtime", cite=bsync),
                "vco": Val(2.5e9, "dt", cite=f"{dts}:{tree.aion}"),
            },
        },
        outputs=(
            out("ADF4030_REFIN", 1, ("adf4030.ref",), 125e6, 20),
            out("ADF4030_BSYNC0", 3, ("adf4030.bsync",), 9_765_625.0, 256),
            out("CORE_CLK_TX", 8, ("tx.fpga-link",), 312.5e6, 8, core["tx"]),
            out("CORE_CLK_RX", 9, ("rx.fpga-link",), 312.5e6, 8, core["rx"]),
            out("FPGA_REFCLK", 10, _FPGA_REF, 312.5e6, 8),
            out("CORE_CLK_RX_B", 11, (), 312.5e6, 8),
            out("CORE_CLK_TX_B", 12, (), 312.5e6, 8),
            RefOut(
                "adf4382_out_clk",
                None,
                ("apollo.device-clock",),
                Val(
                    20e9,
                    "runtime",
                    cite=f"{_AD9088}/ad9088.c:5137-5139 ({ref_clk} states"
                    " the same)",
                ),
                Val(1, "runtime", cite=f"{_ADF4382}:888-895"),
                parent="vco",
                chip="adf4382",
            ),
            sync("BSYNC1_DEBUG", 1, ()),
            sync("APOLLO_SYSREF", 5, ("rx.sysref", "tx.sysref")),
            sync("SYSREF_IN_F", 8, ("rx.fpga-sysref", "tx.fpga-sysref")),
            sync("SYSREF_OUT_FMC", 9, ()),
        ),
        # The clocks of side B: the project ties them off unless the two
        # sides differ. The preset leaves fpga.request_sysref off.
        board_only=(
            "CORE_CLK_RX_B",
            "CORE_CLK_TX_B",
            "BSYNC1_DEBUG",
            "SYSREF_IN_F",
            "SYSREF_OUT_FMC",
        ),
        conflicts=tuple(conflict for _, conflict in pairs),
        evidence=(
            *evidence,
            f"{dts}:{tree.link_ids} (links of side A and of side B)",
            f"{dts}:{tree.refin} (reference of the ADF4030)",
            f"{tree.project}/system_project.tcl:"
            f"{tree.parameters['REF_CLK_RATE']} (transceiver reference)",
            f"{tree.project}/system_top.v:{tree.tops[0]} (clocks of side B"
            " take those of side A)",
            f"{tree.project}/system_top.v:{tree.tops[1]} (SYSREF of the FPGA)",
            f"{_BD}:81-82,107-108,381-383,460-461,693,700-704",
            # The model has the setting (fduc_source) and does not report it
            f"{profile.file}:500 ({_TYPES}:1069-1070,1135-1137: fine transmit"
            " path n of a side feeds its coarse path n)",
            f"{_AD9088}/ad9088_jesd204_fsm.c:42-106 (link parameters)",
            f"{_AD9088}/ad9088_jesd204_fsm.c:199-215 (SYSREF for the"
            " synchronization of the converter)",
        ),
    )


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
        "versal",
        "ad9084",
        "vck190",
        "versal_apollo/versal-vck190-reva-ad9084",
        "ad9084_ebz",
        "default",
        "bug-ad9084-hd-in-mode-check",
        "bug-versal-lcpll-frac-one",
        reference=_reference(
            _VCK190,
            _M4_L4,
            evidence=(f"{_VCK190.dts}:24,739 (device profile)",),
        ),
    ),
    _entry(
        "versal",
        "ad9084",
        "vpk180",
        "versal_apollo/versal-vpk180-reva-ad9084",
        "ad9084_ebz",
        "default",
        "bug-ad9084-hd-in-mode-check",
        "bug-versal-lcpll-frac-one",
        "fpga-vpk180-lcpll-pin",
        reference=_reference(
            _VPK180,
            _M4_L4,
            evidence=(f"{_VPK180.dts}:23,673 (device profile)",),
        ),
    ),
    _entry(
        "versal",
        "ad9084_m4_l1",
        "vpk180",
        "versal_apollo/versal-vpk180-reva-ad9084/m4_l1",
        "ad9084_ebz",
        "m4_l1",
        "bug-ad9084-hd-in-mode-check",
        "bug-versal-lcpll-frac-one",
        "fpga-vpk180-lcpll-pin",
        reference=_reference(
            _VPK180,
            _M4_L1,
            built="make_parameters.txt",
            evidence=(
                f"{_ARM64}/versal-vpk180-reva-ad9084-204C-M4-L1-NP16-20p0"
                "-4x16.dts:13,15 (device profile, and the tree it includes)",
            ),
        ),
    ),
)
