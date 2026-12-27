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

On daq2 M4 L4 the lane rates are those the driver computes: the bitstream is
generated for 10 Gbps, and RX runs at 5 Gbps.

Which source wins on daq3:

- framing, clock dividers and transceiver selects: the device tree, with the
  mode table of the AD9144 driver, which is also that of the AD9152;
- AD9528 PLL2 dividers and every rate made from the M1 output: the driver,
  from ``adi,pll2-m1-frequency``. The tree states whole hertz, and the exact
  rates follow from the dividers;
- SYSREF: the driver, which sets the K divider of the SYSREF generator from
  the LMFC of the RX link when the links start (rule ``ad9528``);
- lane rate and transceiver PLL dividers: the driver. The HDL projects ask
  for other lane rates and reference clocks;
- S and the JESD class: the HDL project.

Derived from source, not observed on hardware.
"""

from fractions import Fraction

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
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_BD = "projects/daq2/common/daq2_bd.tcl"
_DOC = "docs/projects/daq2"


def _cpll(
    n1: int,
    n2: int,
    vco: float | Fraction,
    m: int = 1,
    rates: str = "500 MHz and 10 Gbps",
) -> dict[str, Val]:
    """CPLL dividers as the transceiver driver computes them.

    Args:
        n1: Feedback divider N1.
        n2: Feedback divider N2.
        vco: VCO rate in hertz.
        m: Reference divider M.
        rates: Reference and lane rate the driver searches for.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    cite = f"{_XCVR}:397-417 (first hit for {rates})"
    found = {"n1": n1, "n2": n2, "m": m, "d": 1}
    values = {
        key: Val(value, "runtime", cite=cite) for key, value in found.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


def _qpll(
    n: int,
    vco: float | Fraction,
    m: int = 1,
    rates: str = "500 MHz and 10 Gbps",
) -> dict[str, Val]:
    """QPLL dividers as the transceiver driver computes them.

    Args:
        n: Feedback divider N.
        vco: VCO rate in hertz.
        m: Reference divider M.
        rates: Reference and lane rate the driver searches for.

    Returns:
        dict[str, Val]: Expected values of the FPGA section of a link.
    """
    cite = f"{_XCVR}:535-564 (first hit for {rates})"
    found = {"n": n, "m": m, "d": 1}
    values = {
        key: Val(value, "runtime", cite=cite) for key, value in found.items()
    }
    values["vco"] = Val(vco, "derived")
    return values


def _daq2_clock(dtsi: str) -> dict[str, Val]:
    """AD9523-1 settings of daq2, the same for every framing.

    Args:
        dtsi: Path of the architecture's copy of ``adi-daq2.dtsi``.

    Returns:
        dict[str, Val]: Expected values of the clock chip.
    """
    pll2 = (
        f"{_AD9523}:798-871 (ad9523_calc_dividers, from adi,pll2-m1-freq);"
        f" the manual dividers at {dtsi}:45-48 are commented out"
    )
    return {
        "vcxo": Val(125e6, "dt", cite=f"{dtsi}:29"),
        "m1_out": Val(1e9, "dt", cite=f"{dtsi}:42"),
        "m1": Val(3, "runtime", cite=pll2),
        "n2": Val(24, "runtime", cite=pll2),
        "r2": Val(1, "runtime", cite=pll2),
        "vco": Val(3e9, "derived"),
    }


def _daq2_outputs(dtsi: str) -> tuple[RefOut, ...]:
    """AD9523-1 outputs of daq2, the same for every framing.

    Args:
        dtsi: Path of the architecture's copy of ``adi-daq2.dtsi``.

    Returns:
        tuple[RefOut, ...]: The eight outputs in use.
    """

    def out(
        label: str, channel: int, role: str, rate: float, div: int, line: int
    ) -> RefOut:
        cite = f"{dtsi}:{line} (M1 output at :42 over the channel divider)"
        return RefOut(
            label,
            channel,
            (role,),
            Val(rate, "dt", cite=cite),
            Val(div, "dt", cite=f"{dtsi}:{line}"),
            parent="m1_out",
        )

    return (
        out("DAC_CLK", 1, "dac.device-clock", 1e9, 1, 59),
        out("ADC_CLK_FMC", 4, "rx.fpga-ref", 500e6, 2, 67),
        out("ADC_SYSREF", 5, "rx.sysref", 7812500.0, 128, 75),
        out("CLKD_ADC_SYSREF", 6, "rx.fpga-sysref", 7812500.0, 128, 83),
        out("CLKD_DAC_SYSREF", 7, "tx.fpga-sysref", 7812500.0, 128, 91),
        out("DAC_SYSREF", 8, "tx.sysref", 7812500.0, 128, 99),
        out("FMC_DAC_REF_CLK", 9, "tx.fpga-ref", 500e6, 2, 107),
        out("ADC_CLK", 13, "adc.device-clock", 1e9, 1, 115),
    )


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
        clock=_daq2_clock(dtsi),
        outputs=_daq2_outputs(dtsi),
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


def _progdiv_conflict(
    link: str, cite: str, built: str, chosen: str, note: str
) -> Conflict:
    """Output clock select of the bitstream against that of the tree.

    Args:
        link: Link name.
        cite: File and line of the select in the device tree.
        built: Files and lines of the select in the HDL project.
        chosen: Lines of the block design that set no select.
        note: What the two selects give.

    Returns:
        Conflict: The conflict of ``<link>.out_clk``.
    """
    return Conflict(
        path=f"{link}.out_clk",
        chosen="dt",
        values={"dt": "XCVR_PROGDIV_CLK", "hdl": "XCVR_REFCLK_DIV2"},
        cites={"dt": cite, "hdl": built},
        note="The block design leaves OUT_CLK_SEL at its default"
        f" ({chosen} set no select) and the timing"
        " constraints assume it. The driver writes the select of"
        f" the device tree when it probes ({_ADXCVR}:910,"
        f" 1168-1170). {note}",
    )


_DAQ2_NO_SELECT = f"{_BD}:40-44,87-91"
_DAQ2_BUILT = {
    "rx": f"{_OUT_CLK_SEL}; {_ZCU102_XDC}:54-58",
    "tx": f"{_OUT_CLK_SEL}; {_ZCU102_XDC}:46-52",
}
_DAQ2_SAME_CLOCK = (
    "Both give the same link clock, 250 MHz:"
    " the 500 MHz reference over two, or the 5 GHz PLL clock"
    f" over the programmable divider 20 ({_ADXCVR}:649,679)."
)
_DAQ2_RX_PLL = Conflict(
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
)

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
            _progdiv_conflict(
                link,
                f"{_ZCU102_DTS}:{line}",
                _DAQ2_BUILT[link],
                _DAQ2_NO_SELECT,
                _DAQ2_SAME_CLOCK,
            )
            for link, line in (("rx", 139), ("tx", 158))
        ),
        _DAQ2_RX_PLL,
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

_M4_L4_DTS = "arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-fmcdaq2_m4_l4.dts"
_M4_L4_PARAMS = "zynqmp-zcu102-rev10-fmcdaq2_m4_l4/make_parameters.txt"


def _daq2_m4_l4_reference() -> Reference:
    """Reference of the zcu102 daq2 tree with four converters per link.

    The tree includes the full-rate one and overrides the framing and the
    data paths of both converters. Clock chip, transceiver selects and the
    remaining JESD parameters are those of the files it includes.

    Returns:
        Reference: Expected values with sources.
    """

    def dt(value: object, line: object, path: str = _M4_L4_DTS) -> Val:
        return Val(value, "dt", cite=f"{path}:{line}")

    def param(value: object, text: str) -> Val:
        return Val(value, "hdl", cite=f"{_M4_L4_PARAMS} {text}")

    def mode2(value: object) -> Val:
        cite = f"{_AD9144}:91 (mode 2, adi,jesd-link-mode at {_M4_L4_DTS}:23)"
        return Val(value, "runtime", cite=cite)

    framing = f"{_JESD_CORE}:219-262"
    rx_rate = (
        f"{framing} (M 4, 16 bits, 1 GHz over the decimation 4, 4 lanes;"
        f" the decimation is that of the converter,"
        f" {_AD9208}:844-860,1383-1384)"
    )
    tx_rate = f"{framing} (M 4, 16 bits, 1 GHz over the interpolation 2)"
    built = f"{_ZCU102_TCL}:51 (LANE_RATE; {_M4_L4_PARAMS} states none)"
    return Reference(
        links=(
            RefLink(
                "rx",
                jesd={
                    "M": dt(4, 30),
                    "F": dt(2, 31),
                    "L": dt(4, 194, _ZCU102_DTSI),
                    "K": dt(32, 196, _ZCU102_DTSI),
                    "N": dt(14, 197, _ZCU102_DTSI),
                    "Np": dt(16, 198, _ZCU102_DTSI),
                    "CS": dt(2, 199, _ZCU102_DTSI),
                    "subclass": dt(1, 200, _ZCU102_DTSI),
                    "S": param(1, "RX_JESD_S=1"),
                    "HD": Val(0, "derived"),
                    "jesd_class": Val("jesd204b", "hdl", cite=f"{_BD}:93"),
                },
                sample_rate_hz=Val(
                    250e6,
                    "dt",
                    cite=f"{_M4_L4_DTS}:37,45 (decimation 4 in both DDCs, of"
                    f" the 1 GHz at {_ZCU102_DTSI}:182)",
                ),
                lane_rate_hz=Val(5e9, "runtime", {"hdl": 10e9}, rx_rate),
                xcvr_pll=Val(
                    "XCVR_CPLL",
                    "dt",
                    {"hdl": "QPLL0"},
                    f"{_ZCU102_DTS}:138",
                ),
                out_clk=Val(
                    "XCVR_PROGDIV_CLK",
                    "dt",
                    {"hdl": "XCVR_REFCLK_DIV2"},
                    f"{_ZCU102_DTS}:139",
                ),
                converter={"decimation": dt(4, "37,45")},
                fpga=_cpll(5, 1, 2.5e9, rates="500 MHz and 5 Gbps"),
            ),
            RefLink(
                "tx",
                jesd={
                    "M": mode2(4),
                    "L": mode2(4),
                    "S": mode2(1),
                    "F": mode2(2),
                    "HD": mode2(0),
                    "N": mode2(16),
                    "Np": mode2(16),
                    # The driver leaves it at zero, and the mode has none
                    "CS": Val(0, "derived"),
                    "K": Val(32, "runtime", cite=f"{_AD9144}:1432"),
                    "subclass": dt(1, 150, _ZCU102_DTSI),
                    "jesd_class": Val("jesd204b", "hdl", cite=f"{_BD}:46"),
                },
                sample_rate_hz=Val(
                    500e6,
                    "dt",
                    cite=f"{_M4_L4_DTS}:24 (interpolation 2, of DAC_CLK at"
                    f" {_ZCU102_DTSI}:42,59)",
                ),
                lane_rate_hz=Val(10e9, "runtime", cite=tx_rate),
                xcvr_pll=Val("XCVR_QPLL", "dt", cite=f"{_ZCU102_DTS}:157"),
                out_clk=Val(
                    "XCVR_PROGDIV_CLK",
                    "dt",
                    {"hdl": "XCVR_REFCLK_DIV2"},
                    f"{_ZCU102_DTS}:158",
                ),
                converter={"interpolation": dt(2, 24)},
                fpga=_qpll(20, 10e9),
            ),
        ),
        clock=_daq2_clock(_ZCU102_DTSI),
        outputs=_daq2_outputs(_ZCU102_DTSI),
        # As on the full-rate entry: the link clocks are the output clocks
        # of the transceivers, and the FPGA takes a SYSREF per link
        model_only=("rx.fpga-link", "tx.fpga-link"),
        board_only=("CLKD_ADC_SYSREF", "CLKD_DAC_SYSREF"),
        conflicts=(
            Conflict(
                path="rx.lane_rate_hz",
                chosen="runtime",
                values={"runtime": 5e9, "hdl": 10e9},
                cites={"runtime": rx_rate, "hdl": built},
                note="The project is generated for 10 Gbps in both"
                " directions. The driver computes the lane rate from the"
                " framing and the converter rate of the device tree, and"
                " sets the CPLL for it over the reconfiguration port of the"
                f" transceiver ({_ADXCVR}:612-642).",
            ),
            _progdiv_conflict(
                "rx",
                f"{_ZCU102_DTS}:139",
                _DAQ2_BUILT["rx"],
                _DAQ2_NO_SELECT,
                "They do not give the same clock here. The programmable"
                f" divider 20 ({_ADXCVR}:649,679) makes the link clock,"
                " 125 MHz, from the 2.5 GHz CPLL clock; half of the"
                " reference would be 250 MHz.",
            ),
            _progdiv_conflict(
                "tx",
                f"{_ZCU102_DTS}:158",
                _DAQ2_BUILT["tx"],
                _DAQ2_NO_SELECT,
                _DAQ2_SAME_CLOCK,
            ),
            _DAQ2_RX_PLL,
        ),
        evidence=(
            f"{_M4_L4_DTS}:12 includes the full-rate tree, which includes"
            f" adi-daq2.dtsi ({_ZCU102_DTS}:185); :14-20 names the synthesis"
            " parameters, M 4, L 4, S 1 for both links",
            f"{_M4_L4_PARAMS} RX_JESD_M=4 RX_JESD_L=4 RX_JESD_S=1 TX_JESD_M=4"
            " TX_JESD_L=4 TX_JESD_S=1: the bitstream of the boot directory",
            f"{_M4_L4_DTS}:22-27 AD9144: link mode 2, interpolation 2;"
            " :29-50 AD9680: M 4, F 2, two DDCs that decimate by 4",
            f"{_ZCU102_DTS}:132,138-139 and :151,157-158 both transceivers:"
            " references channel 4 and 9, CPLL and QPLL, PROGDIV",
            f"{_BD}:162,190 the link clocks are the transceiver output"
            " clocks: 125 MHz for RX and 250 MHz for TX, lane rate / 40",
            f"{_AD9208}:1297-1298 the driver takes the high density bit from"
            " a property that no tree of this board has, and 0 without it."
            " F 2 with 16 bit samples needs none",
            f"{_ZCU102_DTSI}:75-99 SYSREF is 1 GHz / 128, 7.8125 MHz, as on"
            " the full-rate entry: the LMFC of RX (7.8125 MHz) and half"
            " that of TX (15.625 MHz)",
            f"{_AD9208}:744-745 the driver of the AD9680 never enables or"
            " re-rates the SYSREF output, and the AD9144 node names none"
            f" ({_ZCU102_DTSI}:127-128, {_AD9144}:425-427)",
            "library/xilinx/util_adxcvr/util_adxcvr_xcm.v:387,562"
            ' QPLL0CLKOUT_RATE is "HALF" (the design pins qpll_clkout_rate 2)',
        ),
    )


_DAQ2_M4_L4 = _daq2_m4_l4_reference()

_AD9528 = "drivers/iio/frequency/ad9528.c"
_DAQ3_BD = "projects/daq3/common/daq3_bd.tcl"
_DAQ3_FMC = "projects/daq3/common/daq3_fmc.txt"

# Every rate of daq3 is a fraction of the 3.7 GHz VCO. The device tree and
# the drivers keep whole hertz: 1233333333 Hz is a third of it.
_DAQ3_VCO = 3_700_000_000
_DAQ3_RATE = Fraction(_DAQ3_VCO, 3)
_DAQ3_REF = Fraction(_DAQ3_VCO, 6)
_DAQ3_LANE = Fraction(10 * _DAQ3_VCO, 3)
# The SYSREF generator divides VCXO / R1 / 2
_DAQ3_SYSREF_IN = Fraction(100_000_000, 6)


def _daq3_sysref(
    label: str, channel: int, role: str, dtsi: str, lines: str
) -> tuple[RefOut, tuple[Conflict, ...]]:
    """One AD9528 output that carries the SYSREF of the generator.

    Args:
        label: Name of the output in the device tree.
        channel: Channel number.
        role: Role the output serves.
        dtsi: Path of the architecture's copy of ``adi-daq3.dtsi``.
        lines: Lines of the channel divider and the signal source.

    Returns:
        tuple[RefOut, tuple[Conflict, ...]]: The output, and the conflicts
        between the device tree and the driver.
    """
    k_tree, k_run = 128, 16
    runtime = f"{_AD9528}:1245-1290,1311-1320,1397-1405"
    tree = f"{dtsi}:50 (adi,sysref-k-div)"
    values = {
        "rate_hz": (_DAQ3_SYSREF_IN / k_run, _DAQ3_SYSREF_IN / k_tree),
        "divider": (k_run, k_tree),
    }
    output = RefOut(
        label,
        channel,
        (role,),
        **{
            key: Val(run, "runtime", {"dt": probe}, runtime)
            for key, (run, probe) in values.items()
        },
        parent=Val(_DAQ3_SYSREF_IN, "derived"),
    )
    conflicts = tuple(
        Conflict(
            path=f"outputs.{label}.{key}",
            chosen="runtime",
            values={"runtime": run, "dt": probe},
            cites={"runtime": runtime, "dt": tree},
            note="The K divider of the device tree holds until the links"
            " start. The driver then takes the LMFC of the RX link, the one"
            " link that leads to the clock chip, reduces it to a rate the"
            " generator makes (LMFC / 37) and writes the K divider for it."
            " Channels with the SYSREF source bypass their channel divider"
            f" ({_AD9528}:550-554), so the one at {dtsi}:{lines} does"
            " not count.",
        )
        for key, (run, probe) in values.items()
    )
    return output, conflicts


def _daq3_reference(
    dtsi: str,
    project: str,
    lane_rate: tuple[float, int],
    ref_clk: tuple[float, int],
    rx_pll: Val,
    tx_pll: Val,
    rx_out: Val,
    tx_out: Val,
    rx_fpga: dict[str, Val],
    tx_fpga: dict[str, Val],
    conflicts: tuple[Conflict, ...],
    evidence: tuple[str, ...],
) -> Reference:
    """Reference of daq3 on one carrier.

    Clock chip and converter settings are in ``adi-daq3.dtsi``. It has one
    copy per architecture, and the two are the same file.

    Args:
        dtsi: Path of the architecture's copy of ``adi-daq3.dtsi``.
        project: Path of the carrier's ``system_project.tcl``.
        lane_rate: Lane rate the HDL project is generated for, and the line
            that states it.
        ref_clk: Transceiver reference the HDL project is generated for, and
            the line that states it.
        rx_pll: Transceiver PLL of the RX link.
        tx_pll: Transceiver PLL of the TX link.
        rx_out: Output clock select of the RX link.
        tx_out: Output clock select of the TX link.
        rx_fpga: Transceiver PLL dividers of the RX link.
        tx_fpga: Transceiver PLL dividers of the TX link.
        conflicts: Further values the sources of the carrier state
            differently.
        evidence: Further files and lines, specific to the carrier.

    Returns:
        Reference: Expected values with sources.
    """

    def dt(value: object, line: object) -> Val:
        return Val(value, "dt", cite=f"{dtsi}:{line}")

    def mode4(value: object) -> Val:
        cite = f"{_AD9144}:93 (mode 4, adi,jesd-link-mode at {dtsi}:166)"
        return Val(value, "runtime", cite=cite)

    pll2 = (
        f"{_AD9528}:695-744 (ad9528_calc_dividers, from"
        f" adi,pll2-m1-frequency at {dtsi}:45)"
    )
    m1_out = f"{_AD9528}:1052-1071 (VCO over M1)"

    def from_m1(line: object) -> str:
        return f"{m1_out}; {dtsi}:{line}"

    def out(
        label: str,
        channel: int,
        role: str,
        div: int,
        line: int,
        alt: dict[str, float] | None = None,
    ) -> RefOut:
        cite = from_m1(f"{line} (the channel divider)")
        return RefOut(
            label,
            channel,
            (role,),
            Val(_DAQ3_RATE / div, "runtime", alt or {}, cite),
            dt(div, line),
            parent="m1_out",
        )

    sysref = [
        _daq3_sysref(label, channel, role, dtsi, lines)
        for label, channel, role, lines in (
            ("DAC_SYSREF", 5, "tx.sysref", "80-81"),
            ("CLKD_DAC_SYSREF", 6, "tx.fpga-sysref", "90-91"),
            ("CLKD_ADC_SYSREF", 7, "rx.fpga-sysref", "100-101"),
            ("ADC_SYSREF", 8, "rx.sysref", "110-111"),
        )
    ]
    adc_rate = from_m1("129,207 (ADC_CLK, input divider 1)")
    built_hz, built_line = lane_rate
    lane = f"{_JESD_CORE}:219-262 (M 2, 16 bits, 4 lanes)"
    built = f"{project}:{built_line} (LANE_RATE)"
    ref_hz, ref_line = ref_clk
    return Reference(
        links=(
            RefLink(
                "rx",
                jesd={
                    "M": dt(2, 217),
                    "L": dt(4, 218),
                    "F": dt(1, 219),
                    "K": dt(32, 220),
                    "N": dt(14, 221),
                    "Np": dt(16, 222),
                    "CS": dt(2, 223),
                    "subclass": dt(1, 224),
                    "S": Val(1, "hdl", cite=f"{project}:63"),
                    "HD": Val(1, "derived"),
                    "jesd_class": Val("jesd204b", "hdl", cite=f"{_DAQ3_BD}:98"),
                },
                sample_rate_hz=Val(
                    _DAQ3_RATE, "runtime", {"dt": 1233333333}, adc_rate
                ),
                lane_rate_hz=Val(
                    _DAQ3_LANE, "runtime", {"hdl": built_hz}, lane
                ),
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
                    "subclass": dt(1, 168),
                    "jesd_class": Val("jesd204b", "hdl", cite=f"{_DAQ3_BD}:51"),
                },
                sample_rate_hz=Val(
                    _DAQ3_RATE,
                    "runtime",
                    cite=from_m1("62,169 (DAC_CLK, interpolation 1)"),
                ),
                lane_rate_hz=Val(
                    _DAQ3_LANE, "runtime", {"hdl": built_hz}, lane
                ),
                xcvr_pll=tx_pll,
                out_clk=tx_out,
                fpga=tx_fpga,
            ),
        ),
        clock={
            "vcxo": dt(100e6, 28),
            "m1_out": Val(_DAQ3_RATE, "runtime", {"dt": 1233333333}, m1_out),
            "m1": Val(3, "runtime", cite=pll2),
            "n2": Val(37, "runtime", cite=pll2),
            "r1": Val(3, "runtime", cite=pll2),
            "vco": Val(float(_DAQ3_VCO), "derived"),
        },
        outputs=(
            out("DAC_CLK", 2, "dac.device-clock", 1, 62),
            out("DAC_CLK_FMC", 4, "tx.fpga-ref", 2, 71, {"hdl": ref_hz}),
            *(output for output, _ in sysref),
            out("ADC_CLK_FMC", 9, "rx.fpga-ref", 2, 120, {"hdl": ref_hz}),
            out("ADC_CLK", 13, "adc.device-clock", 1, 129),
        ),
        # As on daq2: the link clocks are the output clocks of the
        # transceivers, and the FPGA takes a SYSREF per link
        model_only=("rx.fpga-link", "tx.fpga-link"),
        board_only=("CLKD_ADC_SYSREF", "CLKD_DAC_SYSREF"),
        conflicts=(
            Conflict(
                path="clock.m1_out",
                chosen="runtime",
                values={"runtime": _DAQ3_RATE, "dt": 1233333333},
                cites={"runtime": m1_out, "dt": f"{dtsi}:45"},
                note="The device tree asks for a whole number of hertz. The"
                " driver programs dividers that make 37/3 of the VCXO, a"
                " third of a hertz more. The same holds for every rate made"
                " from this one: the four outputs that divide it and the"
                " sample rates.",
            ),
            Conflict(
                path="rx.sample_rate_hz",
                chosen="runtime",
                values={"runtime": _DAQ3_RATE, "dt": 1233333333},
                cites={"runtime": adc_rate, "dt": f"{dtsi}:206"},
                note="The sampling frequency of the device tree is in whole"
                " hertz. The AD9680 runs on ADC_CLK, the M1 output of the"
                " clock chip.",
            ),
            *(
                Conflict(
                    path=f"outputs.{label}.rate_hz",
                    chosen="runtime",
                    values={"runtime": _DAQ3_REF, "hdl": ref_hz},
                    cites={
                        "runtime": from_m1(f"{line} (the channel divider)"),
                        "hdl": f"{project}:{ref_line} (REF_CLK)",
                    },
                    note="REF_CLK is the transceiver reference the HDL"
                    " project asks for, together with its lane rate. The"
                    " clock chip gives another one. The driver reads that"
                    " rate back and computes the transceiver PLL dividers"
                    f" from it ({_ADXCVR}:938,950-952,612-642).",
                )
                for label, line in (("DAC_CLK_FMC", 71), ("ADC_CLK_FMC", 120))
            ),
            *(
                Conflict(
                    path=f"{link}.lane_rate_hz",
                    chosen="runtime",
                    values={"runtime": _DAQ3_LANE, "hdl": built_hz},
                    cites={"runtime": lane, "hdl": built},
                    note="The lane rate of the HDL project picks the"
                    " transceiver settings it is generated with. The driver"
                    " computes the lane rate from the framing and the"
                    " converter rate, and sets the transceiver PLL for it"
                    f" over its reconfiguration port ({_ADXCVR}:612-642).",
                )
                for link in ("rx", "tx")
            ),
            *(found for _, both in sysref for found in both),
            *conflicts,
        ),
        evidence=(
            f"{dtsi}:28-51 AD9528: vcxo, PLL1 bypass (:35), M1 output, the"
            " SYSREF generator with its own source (:49), continuous (:51);"
            " :57-131 the eight channels",
            f"{dtsi}:145,166-169 AD9152: dac_clk = channel 2, link mode 4,"
            " continuous SYSREF, subclass 1, interpolation 1",
            f"{dtsi}:194,206-228 AD9680: adc_clk = channel 13, sampling"
            " frequency, framing, full bandwidth mode (:228)",
            f"{_AD9144}:1351,1493 the driver of the AD9152 is that of the"
            " AD9144, with the same mode table (:86-103); :1432 K is always"
            " 32",
            f"{_AD9528}:1077 the generator divides VCO / (2 * M1 * N2),"
            " 16.67 MHz. The largest rate of it that is an integer part of"
            " the LMFC (38.54 MHz) is LMFC / 37, 1.0417 MHz; :1544-1549 the"
            " tree limits it no further",
            f"{_DAQ3_BD}:21,33 sample width 16; :104 converter resolution"
            " 14; :160-161 the transceiver references; :171,199 the link"
            " clocks are the transceiver output clocks, 308.33 MHz",
            f"{_DAQ3_FMC}:5-8,12-17 net list of the FMC connector:"
            " ADC_CLK_FMC and DAC_CLK_FMC are the transceiver references,"
            " CLKD_SYSREF_ADC (LA03) and CLKD_SYSREF_DAC (LA04) the FPGA"
            " SYSREF inputs",
            f"{_XCVR}:406,551 the driver compares whole kilohertz: 616667 is"
            " not 12333333 / 20, which is cut to 616666, so it passes over the"
            " dividers with M 1 and finds those with M 2 and twice the"
            f" feedback. {_ADXCVR}:950-952 it writes them when it probes, to"
            " the lane rate it reads back from the bitstream's own dividers",
            "docs/projects/daq3/index.rst:223-227 subclass 1; the rates"
            " there are those of a 12.33 Gbps lane rate",
            f"{_AD9208}:1297-1298 the driver takes the high density bit of"
            " the AD9680 from a property that no tree of this board has, and"
            " 0 without it. F 1 with 16 bit samples on four lanes needs 1",
            *evidence,
        ),
    )


_DAQ3_ZCU102_DTS = "arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-fmcdaq3.dts"
_DAQ3_ZCU102_TCL = "projects/daq3/zcu102/system_project.tcl"
_DAQ3_ZCU102_XDC = "projects/daq3/zcu102/system_constr.xdc"
_DAQ3_ZC706_DTS = "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-fmcdaq3.dts"
_DAQ3_ZC706_REVC = (
    "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-fmcdaq3-revC.dts"
)
_DAQ3_ZC706_TCL = "projects/daq3/zc706/system_project.tcl"
_DAQ3_SEARCH = "616667 kHz and 12333333 kHz"
_DAQ3_NO_SELECT = f"{_DAQ3_BD}:46-49,93-96"

_DAQ3_ZCU102 = _daq3_reference(
    "arch/arm64/boot/dts/xilinx/adi-daq3.dtsi",
    _DAQ3_ZCU102_TCL,
    (12.33e9, 50),
    (616.5e6, 51),
    rx_pll=Val("XCVR_CPLL", "dt", {"hdl": "QPLL0"}, f"{_DAQ3_ZCU102_DTS}:111"),
    tx_pll=Val("XCVR_QPLL", "dt", cite=f"{_DAQ3_ZCU102_DTS}:149"),
    rx_out=Val(
        "XCVR_PROGDIV_CLK",
        "dt",
        {"hdl": "XCVR_REFCLK_DIV2"},
        f"{_DAQ3_ZCU102_DTS}:112",
    ),
    tx_out=Val(
        "XCVR_PROGDIV_CLK",
        "dt",
        {"hdl": "XCVR_REFCLK_DIV2"},
        f"{_DAQ3_ZCU102_DTS}:150",
    ),
    rx_fpga=_cpll(5, 4, _DAQ3_LANE / 2, 2, _DAQ3_SEARCH),
    tx_fpga=_qpll(40, _DAQ3_LANE, 2, _DAQ3_SEARCH),
    conflicts=(
        *(
            _progdiv_conflict(
                link,
                f"{_DAQ3_ZCU102_DTS}:{line}",
                f"{_OUT_CLK_SEL}; {_DAQ3_ZCU102_XDC}:{constraint}",
                _DAQ3_NO_SELECT,
                "Both give the same link clock, 308.33 MHz: the 616.67 MHz"
                " reference over two, or the 6.17 GHz PLL clock over the"
                f" programmable divider 20 ({_ADXCVR}:649,679).",
            )
            for link, line, constraint in (
                ("rx", 112, "61-65"),
                ("tx", 150, "55-59"),
            )
        ),
        Conflict(
            path="rx.xcvr_pll",
            chosen="dt",
            values={"dt": "XCVR_CPLL", "hdl": "QPLL0"},
            cites={
                "dt": f"{_DAQ3_ZCU102_DTS}:111",
                "hdl": f"{_DAQ3_ZCU102_TCL}:52 (PLL_TYPE)",
            },
            note="PLL_TYPE picks the transceiver settings the project is"
            " generated with. The block design itself builds the RX"
            f" transceiver without a QPLL ({_DAQ3_BD}:95) and feeds its"
            f" reference to the CPLL ({_DAQ3_BD}:161), and the driver"
            " programs the PLL the device tree selects.",
        ),
    ),
    evidence=(
        f"{_DAQ3_ZCU102_DTS}:104-122 RX transceiver: reference = channel 9"
        " (:108), CPLL, PROGDIV, and the one jesd204 path to the clock chip"
        " (:121)",
        f"{_DAQ3_ZCU102_DTS}:142-159 TX transceiver: reference = channel 4"
        " (:146), QPLL, PROGDIV, no path to the clock chip",
        f"{_DAQ3_ZCU102_DTS}:174 includes adi-daq3.dtsi",
        f"{_DAQ3_ZCU102_XDC}:11-12,16-17 the FPGA SYSREF inputs",
        "library/xilinx/util_adxcvr/util_adxcvr_xcm.v:387,562"
        ' QPLL0CLKOUT_RATE is "HALF" (the design pins qpll_clkout_rate 2)',
    ),
)

_DAQ3_ZC706 = _daq3_reference(
    "arch/arm/boot/dts/xilinx/adi-daq3.dtsi",
    _DAQ3_ZC706_TCL,
    (10e9, 50),
    (500e6, 51),
    rx_pll=Val("XCVR_QPLL", "dt", cite=f"{_DAQ3_ZC706_DTS}:127"),
    tx_pll=Val("XCVR_QPLL", "dt", cite=f"{_DAQ3_ZC706_DTS}:150"),
    rx_out=Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DAQ3_ZC706_DTS}:128"),
    tx_out=Val("XCVR_REFCLK_DIV2", "dt", cite=f"{_DAQ3_ZC706_DTS}:151"),
    rx_fpga=_qpll(40, _DAQ3_LANE, 2, _DAQ3_SEARCH),
    tx_fpga=_qpll(40, _DAQ3_LANE, 2, _DAQ3_SEARCH),
    conflicts=(
        Conflict(
            path="outputs.ADC_CLK_FMC.rx.fpga-ref",
            chosen="dt",
            values={
                "dt": "AD9528 channel 9 (ADC_CLK_FMC)",
                "hdl": "tx_ref_clk_0, the reference of the one QPLL",
            },
            cites={
                "dt": f"{_DAQ3_ZC706_DTS}:121",
                "hdl": f"{_DAQ3_BD}:160-161 with {_DAQ3_ZC706_DTS}:127",
            },
            note="With the RX on the QPLL its reference is the QPLL's,"
            " which the block design takes from tx_ref_clk_0; rx_ref_clk_0"
            " feeds the unused CPLLs. Both clocks are 616.67 MHz /2 outputs,"
            " so the rate is the same. The model keeps one reference per"
            " link, as the device tree states it. The RX transceiver is"
            f" built without access to the QPLL ({_DAQ3_BD}:95), so its"
            " driver instance leaves the lane rate to the TX instance"
            f" ({_ADXCVR}:942-947), which programs the QPLL for both"
            " directions.",
        ),
    ),
    evidence=(
        f"{_DAQ3_ZC706_REVC}:11 the tree of this entry is"
        " zynq-zc706-adv7511-fmcdaq3.dts as it stands",
        f"{_DAQ3_ZC706_DTS}:115-136 RX transceiver: reference = channel 9"
        " (:121), QPLL, REFCLK_DIV2, and the one jesd204 path to the clock"
        " chip (:135)",
        f"{_DAQ3_ZC706_DTS}:138-157 TX transceiver: reference = channel 4"
        " (:144), QPLL, REFCLK_DIV2, no path to the clock chip",
        f"{_DAQ3_ZC706_DTS}:166 includes adi-daq3.dtsi",
        "projects/daq3/zc706/system_constr.xdc:18-19,33-34 the FPGA SYSREF"
        " inputs",
        f"{_XCVR}:339-340 the driver ends the upper QPLL band of a -2 part"
        f" at 10.3125 GHz; {_DAQ3_ZC706_DTS}:129,152 (adi,vco1-max-khz)"
        " raises that to 12.33334 GHz, which this lane rate needs;"
        f" {_DAQ3_ZC706_TCL}:79-80 implements the design for a -3 part",
        f"{_DAQ3_ZC706_TCL}:49 calls adi_xcvr_projec, which no script of"
        " the HDL repository defines (it is adi_xcvr_project,"
        " projects/scripts/adi_project_xilinx.tcl:355). What the shipped"
        " bitstream was generated with is not known from the source",
    ),
)

_AD9680_MIN = (
    "the AD9680 model rejects the 250 MSPS output rate of this entry: it"
    " applies the 300 MSPS minimum of the converter clock to the decimated"
    " rate ('sample clock too slow for device')"
)
# The SYSREF rate is in the reference of both daq3 trees. Each of the first
# three sentences names one part that has no solution for it on its own:
# with two of them out of the way the third still has none.
_AD9680_SYSREF = (
    "the AD9680 model allows a SYSREF only at LMFC / n^2, and the SYSREF of"
    " this board is at LMFC / 37 (1041666.67 Hz)"
)
_AD9152_SYSREF = (
    "the AD9152 model allows a SYSREF only at LMFC / n with n up to 20, and"
    " the SYSREF of this board is at LMFC / 37 (1041666.67 Hz)"
)
_AD9528_SYSREF = (
    "the SYSREF of this board comes from the AD9528 SYSREF generator (K"
    " divider, adi-daq3.dtsi:49-50), which a system does not use: it"
    " requests SYSREF as a channel divider output, and the divider would be"
    " 1184"
)
# xilinx_transceiver.c:397-417,535-564 against the solver, which has no
# objective for M. Both sets give the same PLL and lane rate.
_DAQ3_XCVR_M = (
    "the transceiver model leaves the reference divider M of the PLL free"
    " and solves with M 1 on both links, where the Linux driver programs M 2"
    " and twice the feedback divider; a design has no setting for it"
)
_DAQ3_BLOCKERS = (
    _AD9680_SYSREF,
    _AD9152_SYSREF,
    _AD9528_SYSREF,
    _DAQ3_XCVR_M,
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
        reference=_DAQ2_M4_L4,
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
        reference=_DAQ3_ZCU102,
        blockers=_DAQ3_BLOCKERS,
    ),
    _entry(
        "zynq",
        "daq3",
        "zc706",
        "zynq-zc706-adv7511-fmcdaq3-revC",
        "daq3",
        reference=_DAQ3_ZC706,
        blockers=_DAQ3_BLOCKERS,
    ),
)
