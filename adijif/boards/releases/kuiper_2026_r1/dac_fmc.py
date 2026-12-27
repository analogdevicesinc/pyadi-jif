"""Kuiper 2026_R1: AD9144, AD9154 and AD9172 on FMC-EBZ.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line.

Which source wins on the AD9144 and AD9154 boards:

- framing: the mode table of the Linux driver, which serves both parts,
  selected by ``adi,jesd-link-mode``. The HDL project states the same mode;
- clocks: the rate on the CLK input is in the device tree, the dividers are
  in the register file the AD9516 driver loads, so their source is
  ``runtime``. No driver changes them later;
- lane rate: the DAC driver.

Which source wins on the AD9172 board:

- mode number, rates, clock dividers and transceiver selects: the device
  tree;
- framing of the mode: the HDL project. The Linux driver holds no table, it
  reads the framing back from the DAC. K is not in the HDL project, and no
  other file of the release has its number. The part fixes it (source
  ``part``), and the number is that of the data sheet;
- HMC7044 PLL2 dividers, dividers of the on-chip PLL, lane rate and
  transceiver PLL dividers: the drivers;
- SYSREF: the HMC7044 driver, which sets it from the LMFC when the link
  starts (rule ``hmc7044``).

Derived from source, not observed on hardware.
"""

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
_ARM = "arch/arm/boot/dts/xilinx"
_AD9144 = "drivers/iio/frequency/ad9144.c"
_AD9517 = "drivers/iio/frequency/ad9517.c"
_AD9172 = "drivers/iio/frequency/ad9172.c"
_AD917X = "drivers/iio/frequency/ad917x/ad917x_jesd_api.c"
_AD917X_API = "drivers/iio/frequency/ad917x/ad917x_api.c"
_HMC7044 = "drivers/iio/frequency/hmc7044.c"
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_XCVR = "drivers/iio/jesd204/xilinx_transceiver.c"
_STP = "firmware/ad9144_fmc_ebz_ad9516.stp"
_HDL = "projects/dac_fmc_ebz"
_BD = f"{_HDL}/common/dac_fmc_ebz_bd.tcl"
_CONFIG = f"{_HDL}/common/config.tcl"
_LINK_CORE = "library/jesd204/scripts/jesd204.tcl"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
# The board of the AD9136, which shares the clock chip and the HDL project
# with those of the AD9144 and the AD9154
_AD9136_DTSI = "arch/arm/boot/dts/adi-ad9136-fmc-ebz.dtsi"
_AD9136_LINK = "arch/arm/boot/dts/xilinx/adi-xilinx-dac-fmc-ebz.dtsi"
_AD9136_ZC706 = "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-ad9136-fmc-ebz.dts"
_OUT_CLK_SEL = "library/xilinx/axi_adxcvr/axi_adxcvr.v:60"


def _qpll(n: int, d: int, vco: float, rates: str) -> dict[str, Val]:
    """QPLL dividers as the transceiver driver computes them.

    Args:
        n: Feedback divider N.
        d: Output divider D.
        vco: VCO rate in hertz.
        rates: Reference and lane rate the driver searches for.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    cite = f"{_XCVR}:535-564 (first hit for {rates})"
    found = {"n": n, "m": 1, "d": d}
    values = {
        key: Val(value, "runtime", cite=cite) for key, value in found.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


# The FPGA side of the zcu102 bitstreams
_ZCU102_HDL = (
    f"{_HDL}/zcu102/system_project.tcl:12-19 takes M, L, S and Np from"
    f" config.tcl; {_CONFIG}:29 one link",
    f"{_BD}:84-91 the transceiver reference; :101 the link clock is the"
    " transceiver output clock",
    "library/xilinx/util_adxcvr/util_adxcvr_xcm.v:387,562"
    ' QPLL0CLKOUT_RATE is "HALF" (the design pins qpll_clkout_rate 2)',
)


def _ad9516_reference(
    part: str,
    mode: tuple[int, int, int],
    converters: int,
    lanes: int,
    evidence: tuple[str, ...] = (),
) -> Reference:
    """Reference of a zcu102 board with an AD9516-1.

    The trees of the AD9144 and the AD9154 differ in the DAC and its link
    mode. All else is on the same lines, and both load the same register
    file into the clock chip.

    Args:
        part: Name of the DAC, in lower case.
        mode: ``adi,jesd-link-mode``, and the lines of the mode in the
            table of the driver and in that of the HDL project.
        converters: M of the mode.
        lanes: L of the mode.
        evidence: What else holds for this board.

    Returns:
        Reference: Expected values with sources.
    """
    dts = f"{_ARM64}/zynqmp-zcu102-rev10-{part}-fmc-ebz.dts"
    dtsi = f"{_ARM64}/adi-{part}-fmc-ebz.dtsi"
    number, line, built = mode
    in_table = f"{_AD9144}:{line} (mode {number}, {dtsi}:46)"

    def table(value: object) -> Val:
        return Val(value, "runtime", cite=in_table)

    def register(value: int, lines: str) -> Val:
        return Val(value, "runtime", cite=f"{_STP}:{lines}")

    def out(
        label: str,
        channel: int,
        roles: tuple[str, ...],
        rate: float,
        divider: int,
        registers: str,
    ) -> RefOut:
        cite = f"{_STP}:{registers}"
        return RefOut(
            label,
            channel,
            roles,
            Val(rate, "runtime", cite=f"{cite} (of the 2 GHz at {dtsi}:13)"),
            Val(divider, "runtime", cite=cite),
            parent="vcxo",
        )

    return Reference(
        links=(
            RefLink(
                "tx",
                jesd={
                    "M": table(converters),
                    "L": table(lanes),
                    "S": table(1),
                    "F": table(1),
                    "HD": Val(1, "runtime", {"dt": 0}, in_table),
                    "N": table(16),
                    "Np": table(16),
                    # The driver leaves it at zero, and the mode has none
                    "CS": Val(0, "derived"),
                    "K": Val(32, "dt", cite=f"{dts}:72"),
                    # The tree states none
                    "subclass": Val(
                        1, "runtime", cite=f"{_AD9144}:1114-1117 (the default)"
                    ),
                    "jesd_class": Val(
                        "jesd204b", "hdl", cite=f"{_BD}:34, {_LINK_CORE}:6"
                    ),
                },
                sample_rate_hz=Val(
                    1e9,
                    "dt",
                    cite=f"{dtsi}:49 (interpolation 2, of the 2 GHz at :13)",
                ),
                lane_rate_hz=Val(
                    10e9, "runtime", cite=f"{_AD9144}:382-392,1453-1456"
                ),
                xcvr_pll=Val("XCVR_QPLL", "dt", cite=f"{dts}:88"),
                out_clk=Val(
                    "XCVR_REFCLK",
                    "dt",
                    {"hdl": "XCVR_REFCLK_DIV2"},
                    f"{dts}:89",
                ),
                converter={"interpolation": Val(2, "dt", cite=f"{dtsi}:49")},
                fpga=_qpll(40, 1, 10e9, "250 MHz and 10 Gbps"),
            ),
        ),
        # The rate on the CLK input. The PLL and its VCO are not used
        clock={
            "vcxo": Val(2e9, "dt", cite=f"{dtsi}:13,30-31"),
            "vco_divider": register(1, "69 (0x1E1 = 01, bypassed)"),
            "d0": register(1, "49 (0x191 = 80, bypassed)"),
            # OUT2 to OUT5 are off, and the file has these all the same
            "d1": register(24, "51-52 (0x193 = BB, 0x194 = 00)"),
            "d2": register(1, "55 (0x197 = 80, bypassed)"),
            "d3_1": register(8, "57,60 (0x199 = 33, 0x19C = 00)"),
            "d3_2": register(8, "59-60 (0x19B = 33, 0x19C = 00)"),
            "d4_1": register(8, "62,65 (0x19E = 33, 0x1A1 = 20)"),
            "d4_2": register(1, "65 (0x1A1 = 20, bypassed)"),
        },
        outputs=(
            out("out0", 0, (), 2e9, 1, "38,49"),
            out("out1", 1, ("dac.device-clock",), 2e9, 1, "39,49"),
            out("out6", 6, ("tx.sysref",), 31.25e6, 64, "44,57-60"),
            out("out7", 7, ("tx.fpga-sysref",), 31.25e6, 64, "45,57-60"),
            out("out9", 9, ("tx.fpga-ref",), 250e6, 8, "47,62-65"),
        ),
        # The link clock is the output clock of the transceiver, which is
        # its reference
        model_only=("tx.fpga-link",),
        # The register file has both switched on and no node of the tree
        # takes them. OUT7 is the SYSREF of the FPGA, which the model does
        # not request; the tree of the AD9136 board names it. What OUT0
        # drives is not in the sources
        board_only=("out0", "out7"),
        conflicts=(
            Conflict(
                path="tx.jesd.HD",
                chosen="runtime",
                values={"runtime": 1, "dt": 0},
                cites={
                    "runtime": f"{in_table}; {_AD9144}:1435,317",
                    "dt": f"{dts}:71-75 has no adi,high-density, which"
                    f" {_JESD_TX}:410 takes as 0",
                },
                note="The DAC driver sets the DAC to HD 1, as the mode has"
                " it: F 1 with 16 bit samples needs it. The driver of the"
                " link layer in the FPGA takes HD from its own node and"
                " sends 0 in the ILAS"
                f" ({_JESD_TX}:1030-1031,862-882,311). No jesd204 node in"
                " the tree joins the two drivers, so neither takes the value"
                " of the other.",
            ),
            Conflict(
                path="tx.out_clk",
                chosen="dt",
                values={"dt": "XCVR_REFCLK", "hdl": "XCVR_REFCLK_DIV2"},
                cites={
                    "dt": f"{dts}:89",
                    "hdl": f"{_OUT_CLK_SEL} (OUT_CLK_SEL 4)",
                },
                note="The block design leaves OUT_CLK_SEL at its default"
                f" ({_BD}:27-31). The driver writes the select of the device"
                f" tree when it probes ({_ADXCVR}:910,1168-1170). They do"
                " not give the same clock: the link clock, 250 MHz, is the"
                " reference itself, and half of it would be 125 MHz.",
            ),
        ),
        evidence=(
            f"{dts}:85 transceiver reference = AD9516 output 9; :71-75 the"
            f" link layer: F 1, K 32, N 16, Np 16, M {converters}",
            f"{dtsi}:43-44 dac_clk = output 1, dac_sysref = output 6",
            "OUT7 is the FPGA SYSREF: this tree does not name it, the one of"
            f" the sister board AD9136-FMC-EBZ does. {_AD9136_DTSI}:57,69-70"
            " the same AD9516-1, with DAC clock, DAC SYSREF, FPGA clock and"
            f" FPGA SYSREF on outputs 1, 6, 9 and 7; {_AD9136_LINK}:25-26"
            " output 7 is the sysref_clk of the link layer in the FPGA;"
            f" {_AD9136_ZC706}:5,9 the same HDL project, on zc706",
            f"{_HDL}/zcu102/system_constr.xdc:12-13 and"
            f" {_HDL}/zc706/system_constr.xdc:30-31 the FPGA takes SYSREF on"
            " the same FMC pins, G06 and G07, on both carriers;"
            f" {_HDL}/zcu102/system_constr.xdc:22 names the AD9136, AD9144"
            " and AD9154 boards together",
            f"{_CONFIG}:{built} the mode in the HDL project: M {converters}"
            f" L {lanes} S 1 F 1 HD 1; {dts}:10-11 names it, and"
            f" {_HDL}/zcu102/README.md:29-55 gives the build of each tree",
            f"{dtsi}:28 the register file; {_AD9517}:1058-1073 the driver"
            " loads it, :952-963 channel n is OUTn, :439-488 the dividers",
            f"{_STP}:10,68-69 the PLL is off and the VCO divider is bypassed:"
            " the channel dividers take the CLK input"
            f" ({_AD9517}:708-712,1092-1102)",
            f"{_STP}:39-43 OUT1 to OUT5 are powered down, and :46 OUT8;"
            f" the driver switches OUT1 on for the DAC ({_AD9517}:789-794,"
            f" {_AD9144}:835)",
            f"{_STP}:49 divider 0 (OUT0, OUT1) is bypassed; :57-60 divider 3"
            " (OUT6, OUT7) is 8 * 8; :62-65 divider 4 (OUT8, OUT9) is 8 with"
            " its second stage bypassed",
            f"{_AD9144}:394-404,433-435,1445 the driver takes 31.25 MHz as"
            " SYSREF because it is the LMFC, and leaves it",
            *evidence,
            *_ZCU102_HDL,
        ),
    )


# Mode 4: M 2, L 4
_AD9144_ZCU102 = _ad9516_reference("ad9144", (4, 93, 57), 2, 4)
# Mode 0: M 4, L 8
_AD9154_ZCU102 = _ad9516_reference(
    "ad9154",
    (0, 89, 65),
    4,
    8,
    (
        "10 Gbps per lane assume 1.3 V +/- 2% for the supplies of the DAC:"
        " AD9154 data sheet, Rev. D, Table 4, has 10.96 Gbps for that and"
        " 9.65 Gbps for 1.2 V +/- 2%. No file of the release states the"
        f" supplies. The driver holds the part to 12.4 Gbps ({_AD9144}:893-895),"
        " the limit of the AD9144",
    ),
)


def _ad9172_reference(
    dtsi: str,
    lines: dict[str, str],
    out_clk: str,
    fpga: dict[str, Val],
    evidence: tuple[str, ...],
) -> Reference:
    """Reference of the AD9172 in link mode 4 on one carrier.

    Args:
        dtsi: Path of the architecture's copy of ``adi-ad9172-fmc-ebz.dtsi``.
            The two copies set the clock chip on the same lines.
        lines: Files and lines of the DAC settings (``rate``, ``mode``,
            ``subclass`` and ``interpolation``) and of the transceiver PLL
            (``pll``).
        out_clk: File and line of the output clock select.
        fpga: Transceiver PLL dividers.
        evidence: Further files and lines, specific to the carrier.

    Returns:
        Reference: Expected values with sources.
    """
    pll2 = f"{dtsi}:23"

    def mode4(value: object) -> Val:
        cite = f"{_CONFIG}:99 (mode 4, {lines['mode']})"
        return Val(value, "hdl", cite=cite)

    def out(label: str, channel: int, role: str, line: int) -> RefOut:
        return RefOut(
            label,
            channel,
            (role,),
            Val(368.64e6, "dt", cite=f"{dtsi}:{line} (of the rate at :23)"),
            Val(8, "dt", cite=f"{dtsi}:{line}"),
            parent="vco",
        )

    def on_chip(value: object, line: str) -> Val:
        return Val(value, "runtime", cite=f"{_AD917X_API}:{line}")

    # The two lines in a row: adi,dac-interpolation, adi,channel-interpolation
    source, _, numbers = lines["interpolation"].rpartition(":")
    main, channels = (f"{source}:{number}" for number in numbers.split("-"))
    run = {"rate_hz": 1.44e6, "divider": 2048}
    tree = {"rate_hz": 5.76e6, "divider": 512}
    driver = f"{_HMC7044}:810-822,2008-2044,2046-2099,2253-2299"

    def sysref(label: str, channel: int, role: str) -> RefOut:
        return RefOut(
            label,
            channel,
            (role,),
            **{
                key: Val(value, "runtime", {"dt": tree[key]}, driver)
                for key, value in run.items()
            },
            parent="vco",
        )

    return Reference(
        links=(
            RefLink(
                "tx",
                jesd={
                    "M": mode4(4),
                    "L": mode4(4),
                    "S": mode4(1),
                    "F": mode4(2),
                    "HD": mode4(1),
                    "N": mode4(16),
                    "Np": mode4(16),
                    "CS": Val(
                        0, "runtime", cite=f"{_AD917X}:35,241 (a constant)"
                    ),
                    # The DAC sets K with the mode, and the driver takes what
                    # it reads there. The number itself is in the data sheet,
                    # and no file of the release states it
                    "K": Val(
                        32,
                        "part",
                        cite=f"{_AD917X}:211-243, {_AD9172}:324 (register"
                        " 0x455 of the DAC, 32 in every mode: AD9172 data"
                        " sheet, Rev. C, tables 15 and 25)",
                    ),
                    "subclass": Val(1, "dt", cite=lines["subclass"]),
                    "jesd_class": Val(
                        "jesd204b", "hdl", cite=f"{_BD}:34, {_LINK_CORE}:6"
                    ),
                },
                sample_rate_hz=Val(
                    368.64e6,
                    "dt",
                    cite=f"{lines['interpolation']} (of {lines['rate']})",
                ),
                lane_rate_hz=Val(
                    7.3728e9,
                    "runtime",
                    cite=f"{_JESD_CORE}:219-262 (M 4, 16 bits, 4 lanes)",
                ),
                xcvr_pll=Val("XCVR_QPLL", "dt", cite=lines["pll"]),
                out_clk=Val("XCVR_REFCLK_DIV2", "dt", cite=out_clk),
                converter={
                    "converter_clock": Val(
                        11.79648e9, "dt", cite=lines["rate"]
                    ),
                    "channel_interpolation": Val(4, "dt", cite=channels),
                    "main_interpolation": Val(8, "dt", cite=main),
                },
                fpga=fpga,
            ),
        ),
        clock={
            "vcxo": Val(122.88e6, "dt", cite=f"{dtsi}:21"),
            "vco": Val(2949.12e6, "dt", cite=pll2),
            "vcxo_doubler": Val(
                2, "runtime", cite=f"{_HMC7044}:1043-1062,1175-1177"
            ),
            "n2": Val(12, "runtime", cite=f"{_HMC7044}:1043-1069,1166-1171"),
            "r2": Val(1, "runtime", cite=f"{_HMC7044}:1043-1069,1158-1163"),
        },
        outputs=(
            out("DAC_CLK", 2, "dac.device-clock", 49),
            sysref("DAC_SYSREF", 3, "tx.sysref"),
            out("FPGA_CLK", 12, "tx.fpga-ref", 62),
            sysref("FPGA_SYSREF", 13, "tx.fpga-sysref"),
        ),
        # 368.64 MHz * 8 * 4 / 1 / 1. In MHz and rounded, as the driver has it
        converters={
            "dac": {
                "clocking_option": Val(
                    "integrated_pll",
                    "runtime",
                    cite=f"{_AD9172}:274-286 ({dtsi} has no"
                    " adi,direct-clocking-enable)",
                ),
                "pll_config.m_div": on_chip(1, "565-573"),
                "pll_config.n_div": on_chip(4, "581-585"),
                "pll_config.vco_div": on_chip(1, "549-563"),
            }
        },
        # The link clock is the output clock of the transceiver
        model_only=("tx.fpga-link",),
        # The FPGA takes a SYSREF; the model requests none
        board_only=("FPGA_SYSREF",),
        conflicts=tuple(
            Conflict(
                path=f"outputs.{label}.{key}",
                chosen="runtime",
                values={"runtime": run[key], "dt": tree[key]},
                cites={"runtime": driver, "dt": f"{dtsi}:{line}"},
                note="The driver takes the LMFC of the link, 11.52 MHz, and"
                " halves it until it is not above the largest SYSREF rate of"
                f" the device tree, 2 MHz ({dtsi}:44). It sets both SYSREF"
                " channels to the result when the link starts.",
            )
            for label, line in (("DAC_SYSREF", 55), ("FPGA_SYSREF", 68))
            for key in run
        ),
        evidence=(
            f"{dtsi}:17-26 HMC7044: 122.88 MHz input and VCXO, PLL2"
            " 2949.12 MHz; :46-71 the four channels; :57,70 the two SYSREF"
            " channels the driver sets",
            f"{dtsi}:80-81 dac_clk = channel 2; :92 a continuous SYSREF",
            f"{_AD9172}:234-235 the interpolation is the product of both"
            " stages; :274-286 the PLL of the DAC runs at 32 times dac_clk;"
            " :938-939 one link; :1018-1030 class B, subclass, 8B10B",
            f"{_AD9172}:324 and {_AD917X}:223-237 the driver takes the"
            " framing from the registers of the DAC, which follow the mode"
            f" number; the values here are those of {_CONFIG}:99",
            f"{_BD}:27-31 leaves OUT_CLK_SEL at its default,"
            f" XCVR_REFCLK_DIV2 ({_OUT_CLK_SEL}), as the device tree has it:"
            " 184.32 MHz, lane rate / 40",
            *evidence,
        ),
    )


_AD9172_MODE4 = f"{_ARM64}/zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4.dts"
_AD9172_BASE = f"{_ARM64}/zynqmp-zcu102-rev10-ad9172-fmc-ebz.dts"
_AD9172_ZC706_DTS = f"{_ARM}/zynq-zc706-adv7511-ad9172-fmc-ebz.dts"
_AD9172_ZC706_DTSI = f"{_ARM}/adi-ad9172-fmc-ebz.dtsi"
_AD9172_SEARCH = "368.64 MHz and 7372800 kHz"

_AD9172_ZCU102 = _ad9172_reference(
    f"{_ARM64}/adi-ad9172-fmc-ebz.dtsi",
    {
        "rate": f"{_AD9172_MODE4}:20",
        "mode": f"{_AD9172_MODE4}:21",
        "subclass": f"{_AD9172_MODE4}:23",
        "interpolation": f"{_AD9172_MODE4}:24-25",
        "pll": f"{_AD9172_BASE}:89",
    },
    f"{_AD9172_MODE4}:31",
    _qpll(40, 2, 14.7456e9, _AD9172_SEARCH),
    (
        f"{_AD9172_MODE4}:15 includes zynqmp-zcu102-rev10-ad9172-fmc-ebz.dts"
        " and overrides its mode 10 at 2949.12 MSPS"
        f" ({_ARM64}/adi-ad9172-fmc-ebz.dtsi:83-89) and its XCVR_REFCLK"
        f" ({_AD9172_BASE}:90)",
        f"{_AD9172_BASE}:86 transceiver reference = channel 12; :99 the"
        " jesd204 path to the clock chip",
        f"{_HDL}/zcu102/README.md:29-39 the build of this tree is the default"
        " one, AD9172 in mode 04",
        f"{_HDL}/zcu102/system_constr.xdc:12-13,30-31 the FPGA SYSREF input"
        " and the transceiver reference",
        *_ZCU102_HDL,
    ),
)

_AD9172_ZC706 = _ad9172_reference(
    _AD9172_ZC706_DTSI,
    {
        "rate": f"{_AD9172_ZC706_DTSI}:83",
        "mode": f"{_AD9172_ZC706_DTSI}:84",
        "subclass": f"{_AD9172_ZC706_DTSI}:86",
        "interpolation": f"{_AD9172_ZC706_DTSI}:87-88",
        "pll": f"{_AD9172_ZC706_DTS}:79",
    },
    f"{_AD9172_ZC706_DTS}:80",
    _qpll(20, 1, 7.3728e9, _AD9172_SEARCH),
    (
        f"{_AD9172_ZC706_DTS}:76 transceiver reference = channel 12; :89 the"
        " jesd204 path to the clock chip; :99 includes"
        " adi-ad9172-fmc-ebz.dtsi",
        f"{_HDL}/zc706/README.md:29-37 the build of this tree is the default"
        " one, AD9172 in mode 04",
        f"{_HDL}/zc706/system_project.tcl:12-19 takes M, L, S and Np from"
        f" config.tcl; {_CONFIG}:29 one link",
        f"{_HDL}/zc706/system_constr.xdc:6-7,30-31 the transceiver reference"
        " and the FPGA SYSREF input",
        f"{_BD}:84-91 the transceiver reference; :101 the link clock is the"
        " transceiver output clock",
    ),
)


def _entry(
    arch: str,
    name: str,
    carrier: str,
    boot_dir: str,
    board: str,
    variant: str = "default",
    reference: Reference | None = None,
) -> KuiperEntry:
    """Entry of this family; the Kuiper and adijif carrier names agree.

    Args:
        arch: Kuiper architecture.
        name: Kuiper project name.
        carrier: Carrier name.
        boot_dir: Boot directory.
        board: Board name.
        variant: Variant name.
        reference: Expected values, when entered.

    Returns:
        KuiperEntry: The entry.
    """
    return KuiperEntry(
        RELEASE,
        arch,
        name,
        carrier,
        boot_dir,
        board,
        carrier,
        variant,
        reference,
    )


ENTRIES = (
    _entry(
        "zynqmp",
        "ad9144",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9144-fmc-ebz",
        "ad9144_fmc_ebz",
        reference=_AD9144_ZCU102,
    ),
    _entry(
        "zynqmp",
        "ad9154",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9154-fmc-ebz",
        "ad9154_fmc_ebz",
        reference=_AD9154_ZCU102,
    ),
    _entry(
        "zynqmp",
        "ad9172_mode4",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4",
        "ad9172_fmc_ebz",
        "mode4",
        _AD9172_ZCU102,
    ),
    _entry(
        "zynq",
        "ad9172_fmc",
        "zc706",
        "zynq-zc706-adv7511-ad9172-fmc-ebz",
        "ad9172_fmc_ebz",
        reference=_AD9172_ZC706,
    ),
)
