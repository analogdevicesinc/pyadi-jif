"""Kuiper 2026_R1: AD-FMCDAQ2-EBZ and AD-FMCDAQ3-EBZ.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line.

Which source wins on daq2:

- framing, rates, clock dividers and transceiver selects: the device tree;
- AD9144 framing: the driver's mode table, selected by the device tree's
  ``adi,jesd-link-mode``;
- AD9523-1 PLL2 dividers: the driver computes them from
  ``adi,pll2-m1-freq``; the manual values in the tree are commented out;
- SYSREF: the device tree divider. No driver on this board changes a
  SYSREF rate when the links start (see ``sysref_policy``, rule
  ``dt_divider``);
- S, the lane rate and the JESD class: the HDL project.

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

_AD9523 = "drivers/iio/frequency/ad9523.c"
_AD9144 = "drivers/iio/frequency/ad9144.c"
_AD9208 = "drivers/iio/adc/ad9208.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_XCVR = "drivers/iio/jesd204/xilinx_transceiver.c"
_BD = "projects/daq2/common/daq2_bd.tcl"
_DOC = "docs/projects/daq2"


def _cpll(n1: int, n2: int, vco: float) -> dict[str, Val]:
    """CPLL dividers as the transceiver driver computes them.

    Args:
        n1: Feedback divider N1.
        n2: Feedback divider N2.
        vco: VCO rate in hertz.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    cite = f"{_XCVR}:397-417 (first hit for 500 MHz and 10 Gbps)"
    found = {"n1": n1, "n2": n2, "m": 1, "d": 1}
    values = {
        key: Val(value, "runtime", cite=cite) for key, value in found.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


def _qpll(n: int, vco: float) -> dict[str, Val]:
    """QPLL dividers as the transceiver driver computes them.

    Args:
        n: Feedback divider N.
        vco: VCO rate in hertz.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    cite = f"{_XCVR}:535-564 (first hit for 500 MHz and 10 Gbps)"
    found = {"n": n, "m": 1, "d": 1}
    values = {
        key: Val(value, "runtime", cite=cite) for key, value in found.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


def _daq2_reference(
    dts: str,
    dtsi: str,
    project: str,
    rx_pll: Val,
    tx_pll: Val,
    rx_out: Val,
    tx_out: Val,
    rx_fpga: dict[str, Val],
    tx_fpga: dict[str, Val],
    conflicts: tuple[Conflict, ...],
    evidence: tuple[str, ...],
) -> Reference:
    """Reference of full-rate daq2 on one carrier.

    The converter and clock chip settings are in ``adi-daq2.dtsi``, which
    has one copy per architecture. The two copies state the same values on
    the same lines; they differ only in the clocks of the AD9680 node.

    Args:
        dts: Path of the carrier's device tree.
        dtsi: Path of the architecture's copy of ``adi-daq2.dtsi``.
        project: Path of the carrier's ``system_project.tcl``.
        rx_pll: Transceiver PLL of the RX link.
        tx_pll: Transceiver PLL of the TX link.
        rx_out: Output clock select of the RX link.
        tx_out: Output clock select of the TX link.
        rx_fpga: Transceiver PLL dividers of the RX link.
        tx_fpga: Transceiver PLL dividers of the TX link.
        conflicts: Values the sources state differently.
        evidence: Further files and lines, specific to the carrier.

    Returns:
        Reference: Expected values with sources.
    """

    def dt(value: object, line: object) -> Val:
        return Val(value, "dt", cite=f"{dtsi}:{line}")

    def hdl(value: object, line: object, path: str = project) -> Val:
        return Val(value, "hdl", cite=f"{path}:{line}")

    def mode4(value: object) -> Val:
        cite = f"{_AD9144}:93 (mode 4, adi,jesd-link-mode at {dtsi}:148)"
        return Val(value, "runtime", cite=cite)

    def out(
        label: str, channel: int, role: str, rate: float, div: int, line: int
    ) -> RefOut:
        cite = f"{dtsi}:{line} (M1 output at :42 over the channel divider)"
        return RefOut(
            label,
            channel,
            (role,),
            Val(rate, "dt", cite=cite),
            dt(div, line),
            parent="m1_out",
        )

    pll2 = (
        f"{_AD9523}:798-871 (ad9523_calc_dividers, from adi,pll2-m1-freq);"
        f" the manual dividers at {dtsi}:45-48 are commented out"
    )
    return Reference(
        links=(
            RefLink(
                "rx",
                jesd={
                    "M": dt(2, 193),
                    "L": dt(4, 194),
                    "F": dt(1, 195),
                    "K": dt(32, 196),
                    "N": dt(14, 197),
                    "Np": dt(16, 198),
                    "CS": dt(2, 199),
                    "subclass": dt(1, 200),
                    "S": hdl(1, 64),
                    "HD": Val(1, "derived"),
                    "jesd_class": hdl("jesd204b", 93, _BD),
                },
                sample_rate_hz=dt(1e9, 182),
                lane_rate_hz=hdl(10e9, 51),
                xcvr_pll=rx_pll,
                out_clk=rx_out,
                fpga=rx_fpga,
            ),
            RefLink(
                "tx",
                jesd={
                    "M": mode4(2),
                    "L": mode4(4),
                    "S": mode4(1),
                    "F": mode4(1),
                    "HD": mode4(1),
                    "N": mode4(16),
                    "Np": mode4(16),
                    # The driver leaves it at zero, and the mode has none
                    "CS": Val(0, "derived"),
                    "K": Val(32, "runtime", cite=f"{_AD9144}:1432"),
                    "subclass": dt(1, 150),
                    "jesd_class": hdl("jesd204b", 46, _BD),
                },
                sample_rate_hz=dt(1e9, "42,59,151 (DAC_CLK, interpolation 1)"),
                lane_rate_hz=hdl(10e9, 51),
                xcvr_pll=tx_pll,
                out_clk=tx_out,
                fpga=tx_fpga,
            ),
        ),
        clock={
            "vcxo": dt(125e6, 29),
            "m1_out": dt(1e9, 42),
            "m1": Val(3, "runtime", cite=pll2),
            "n2": Val(24, "runtime", cite=pll2),
            "r2": Val(1, "runtime", cite=pll2),
            "vco": Val(3e9, "derived"),
        },
        outputs=(
            out("DAC_CLK", 1, "dac.device-clock", 1e9, 1, 59),
            out("ADC_CLK_FMC", 4, "rx.fpga-ref", 500e6, 2, 67),
            out("ADC_SYSREF", 5, "rx.sysref", 7812500.0, 128, 75),
            out("CLKD_ADC_SYSREF", 6, "rx.fpga-sysref", 7812500.0, 128, 83),
            out("CLKD_DAC_SYSREF", 7, "tx.fpga-sysref", 7812500.0, 128, 91),
            out("DAC_SYSREF", 8, "tx.sysref", 7812500.0, 128, 99),
            out("FMC_DAC_REF_CLK", 9, "tx.fpga-ref", 500e6, 2, 107),
            out("ADC_CLK", 13, "adc.device-clock", 1e9, 1, 115),
        ),
        # The model asks the clock chip for a link clock per link. On the
        # board the link clock is the transceiver's own output clock.
        model_only=("rx.fpga-link", "tx.fpga-link"),
        # The FPGA takes a SYSREF per link; the model requests none.
        board_only=("CLKD_ADC_SYSREF", "CLKD_DAC_SYSREF"),
        conflicts=conflicts,
        evidence=(
            f"{dtsi}:16-116 AD9523-1: vcxo, PLL1 bypass (:31), M1 output"
            " and the eight channels",
            f"{dtsi}:122-151 AD9144: dac_clk = channel 1 (:127), link mode 4,"
            " subclass 1, interpolation 1",
            f"{dtsi}:165-204 AD9680: adc_clk = channel 13 (:170), sampling"
            " frequency, framing, full bandwidth mode (:204)",
            f"{_AD9144}:86-103 mode table; :1432 K is always 32",
            f"{project}:51-53 LANE_RATE 10, REF_CLK 500, PLL_TYPE;"
            " :62-67 M 2, L 4, S 1 for both links",
            f"{_BD}:22,30 sample width 16; :99 converter resolution 14;"
            " :162,190 the link clocks are the transceiver output clocks",
            f"{_DOC}/index.rst:200 the link clock of both links is 250 MHz,"
            " lane rate / 40. The reference has no output for it"
            " (model_only): the model asks the clock chip for a link clock"
            " per link, which the board does not have",
            "projects/daq2/zcu102/system_constr.xdc:10-15 and"
            " projects/daq2/zc706/system_constr.xdc:20-36 the FPGA SYSREF"
            " inputs (FMC LA03, LA04)",
            "projects/daq2/common/daq2_fmc.txt:5-8,12-17 net list of the"
            " FMC connector: ADC_CLK_FMC and DAC_CLK_FMC are the"
            " transceiver references, CLKD_SYSREF_ADC (LA03) and"
            " CLKD_SYSREF_DAC (LA04) the FPGA SYSREF inputs",
            f"{_DOC}/daq2_evb_block_diagram.svg the eight outputs of the"
            f" AD9523-1 and what each drives; {_DOC}/index.rst:173-183 the"
            " same rates and dividers",
            f"{_AD9523}:825-833 the driver sets the M2 divider to 3: only"
            " adi,pll2-m1-freq is given. :842-856 no doubler, PFD 125 MHz",
            f"{dtsi}:149 and :188 both converters take a continuous SYSREF",
            f"{_AD9208}:744-745 the AD9680 node is a jesd204 device"
            f" ({dtsi}:174), so the driver (which binds adi,ad9680, :1678)"
            " returns before it looks an adc_sysref clock up; it never"
            " enables or re-rates the SYSREF output",
            *evidence,
        ),
    )


_ZCU102_DTS = "arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-fmcdaq2.dts"
_ZCU102_DTSI = "arch/arm64/boot/dts/xilinx/adi-daq2.dtsi"
_ZCU102_TCL = "projects/daq2/zcu102/system_project.tcl"
_ZCU102_XDC = "projects/daq2/zcu102/system_constr.xdc"
_OUT_CLK_SEL = "library/xilinx/axi_adxcvr/axi_adxcvr.v:60 (OUT_CLK_SEL 4)"
_ZC706_DTS = "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-fmcdaq2.dts"
_ZC706_DTSI = "arch/arm/boot/dts/adi-daq2.dtsi"
_ZC706_TCL = "projects/daq2/zc706/system_project.tcl"

_DAQ2_ZCU102 = _daq2_reference(
    _ZCU102_DTS,
    _ZCU102_DTSI,
    _ZCU102_TCL,
    rx_pll=Val("XCVR_CPLL", "dt", {"hdl": "QPLL0"}, f"{_ZCU102_DTS}:138"),
    tx_pll=Val("XCVR_QPLL", "dt", cite=f"{_ZCU102_DTS}:157"),
    rx_out=Val(
        "XCVR_PROGDIV_CLK",
        "dt",
        {"hdl": "XCVR_REFCLK_DIV2"},
        f"{_ZCU102_DTS}:139",
    ),
    tx_out=Val(
        "XCVR_PROGDIV_CLK",
        "dt",
        {"hdl": "XCVR_REFCLK_DIV2"},
        f"{_ZCU102_DTS}:158",
    ),
    rx_fpga=_cpll(5, 2, 5e9),
    tx_fpga=_qpll(20, 10e9),
    conflicts=(
        *(
            Conflict(
                path=f"{link}.out_clk",
                chosen="dt",
                values={"dt": "XCVR_PROGDIV_CLK", "hdl": "XCVR_REFCLK_DIV2"},
                cites={
                    "dt": f"{_ZCU102_DTS}:{line}",
                    "hdl": f"{_OUT_CLK_SEL}; {_ZCU102_XDC}:{constraint}",
                },
                note="The block design leaves OUT_CLK_SEL at its default"
                f" ({_BD}:40-44,87-91 set no select) and the timing"
                " constraints assume it. The driver writes the select of"
                f" the device tree when it probes ({_ADXCVR}:910,"
                " 1168-1170). Both give the same link clock, 250 MHz:"
                " the 500 MHz reference over two, or the 5 GHz PLL clock"
                f" over the programmable divider 20 ({_ADXCVR}:649,679).",
            )
            for link, line, constraint in (
                ("rx", 139, "54-58"),
                ("tx", 158, "46-52"),
            )
        ),
        Conflict(
            path="rx.xcvr_pll",
            chosen="dt",
            values={"dt": "XCVR_CPLL", "hdl": "QPLL0"},
            cites={
                "dt": f"{_ZCU102_DTS}:138",
                "hdl": f"{_ZCU102_TCL}:53 (PLL_TYPE)",
            },
            note="PLL_TYPE picks the transceiver settings the project is"
            " generated with. The block design itself builds the RX"
            f" transceiver without a QPLL ({_BD}:89) and feeds its"
            f" reference to the CPLL ({_BD}:155), and the driver programs"
            " the PLL the device tree selects.",
        ),
    ),
    evidence=(
        f"{_ZCU102_DTS}:128-140 RX transceiver: reference = channel 4"
        " (:132), CPLL, PROGDIV",
        f"{_ZCU102_DTS}:147-158 TX transceiver: reference = channel 9"
        " (:151), QPLL, PROGDIV",
        f"{_ZCU102_DTS}:185 includes adi-daq2.dtsi",
        f"{_ZCU102_DTSI}:170-171 the AD9680 node names an adc_sysref"
        " clock, channel 5. The driver does not look it up (see above)",
        "library/xilinx/util_adxcvr/util_adxcvr_xcm.v:387,562"
        ' QPLL0CLKOUT_RATE is "HALF" (the design pins qpll_clkout_rate 2)',
    ),
)

_DAQ2_ZC706 = _daq2_reference(
    _ZC706_DTS,
    _ZC706_DTSI,
    _ZC706_TCL,
    rx_pll=Val("XCVR_QPLL", "dt", cite=f"{_ZC706_DTS}:129"),
    tx_pll=Val("XCVR_QPLL", "dt", cite=f"{_ZC706_DTS}:148"),
    rx_out=Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_ZC706_DTS}:130"),
    tx_out=Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_ZC706_DTS}:149"),
    rx_fpga=_qpll(20, 10e9),
    tx_fpga=_qpll(20, 10e9),
    conflicts=(
        Conflict(
            path="outputs.ADC_CLK_FMC.rx.fpga-ref",
            chosen="dt",
            values={
                "dt": "AD9523-1 channel 4 (ADC_CLK_FMC)",
                "hdl": "tx_ref_clk_0, the reference of the one QPLL",
            },
            cites={
                "dt": f"{_ZC706_DTS}:123",
                "hdl": f"{_BD}:154-155 with {_ZC706_DTS}:129",
            },
            note="With the RX on the QPLL its reference is the QPLL's,"
            " which the block design takes from tx_ref_clk_0; rx_ref_clk_0"
            " feeds the unused CPLLs. Both clocks are 500 MHz /2 outputs,"
            " so the rate is the same. The model keeps one reference per"
            " link, as the device tree states it. The RX transceiver is"
            f" built without access to the QPLL ({_BD}:89), so its driver"
            " instance leaves the lane rate to the TX instance"
            f" ({_ADXCVR}:942-947), which programs the QPLL for both"
            " directions.",
        ),
    ),
    evidence=(
        f"{_ZC706_DTS}:119-130 RX transceiver: reference = channel 4"
        " (:123), QPLL, REFCLK_DIV2",
        f"{_ZC706_DTS}:138-149 TX transceiver: reference = channel 9"
        " (:142), QPLL, REFCLK_DIV2",
        f"{_ZC706_DTS}:107-108 RX link layer: F 1, K 32",
        f"{_ZC706_DTS}:164 includes ../adi-daq2.dtsi",
        f"{_ZC706_DTSI}:170-171 the AD9680 node names no adc_sysref clock"
        " in this copy; the SYSREF output keeps its divider either way",
    ),
)

_AD9680_MIN = (
    "the AD9680 model rejects the 250 MSPS output rate of this entry: it"
    " applies the 300 MSPS minimum of the converter clock to the decimated"
    " rate ('sample clock too slow for device')"
)
# ad9528.c:1245-1414 with the inputs of adi-daq3.dtsi, as repeated by the SYSREF
# rule "ad9528". Read the inputs again when the reference is entered.
_AD9680_SYSREF = (
    "the AD9680 model allows a SYSREF only at LMFC / n^2, and the SYSREF of"
    " this board is at LMFC / 37 (1041666.67 Hz)"
)
_AD9528_SYSREF = (
    "the SYSREF of this board comes from the AD9528 SYSREF generator (K"
    " divider, adi-daq3.dtsi:49-50), which a system does not use: it"
    " requests SYSREF as a channel divider output"
)
_ZC706_12G = (
    "the zc706 carrier entry (speed grade -2) has no solution for the"
    " 12.33 Gbps lanes of this entry"
)


def _entry(
    arch: str,
    name: str,
    carrier: str,
    boot_dir: str,
    board: str,
    variant: str = "default",
    reference: Reference | None = None,
    blockers: tuple[str, ...] = (),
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
        blockers: What stops adijif from reproducing the entry.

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
        blockers,
    )


ENTRIES = (
    _entry(
        "zynqmp",
        "daq2",
        "zcu102",
        "zynqmp-zcu102-rev10-fmcdaq2",
        "daq2",
        reference=_DAQ2_ZCU102,
    ),
    _entry(
        "zynqmp",
        "daq2_m4_l4",
        "zcu102",
        "zynqmp-zcu102-rev10-fmcdaq2_m4_l4",
        "daq2",
        "m4_l4",
        blockers=(_AD9680_MIN,),
    ),
    _entry(
        "zynq",
        "daq2",
        "zc706",
        "zynq-zc706-adv7511-fmcdaq2",
        "daq2",
        reference=_DAQ2_ZC706,
    ),
    _entry(
        "zynqmp",
        "daq3",
        "zcu102",
        "zynqmp-zcu102-rev10-fmcdaq3",
        "daq3",
        blockers=(_AD9680_SYSREF, _AD9528_SYSREF),
    ),
    _entry(
        "zynq",
        "daq3",
        "zc706",
        "zynq-zc706-adv7511-fmcdaq3-revC",
        "daq3",
        blockers=(_AD9680_SYSREF, _AD9528_SYSREF, _ZC706_12G),
    ),
)
