"""Kuiper 2026_R1: AD9083, AD9695, AD6676 and AD-FMCOMMS11-EBZ.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped.

Which source wins:

- framing, converter rates and transceiver selects: the device tree. What a
  tree does not state comes from the driver that sets it, or from the HDL
  project;
- ad9083_evb: the driver of the AD9528, which works out the dividers of its
  PLL2 from the M1 output rate and sets the K divider of SYSREF when the
  links start. The driver of the JESD204 link core sets the device clock;
- ad9695_fmc: the device tree for all clocks. No node of it is a
  ``jesd204-device``, so no driver sets a clock when the links start;
- ad6676evb: the HDL project for SYSREF, a counter in the FPGA;
- fmcomms11: the driver of the ADF4355-2 for its dividers, and that of the
  ADC for the clock it divides down for the FPGA. The kernel holds the
  outputs of the ADF4355-2 and of the HMC361 at half their rate
  (``clock-scales``). The reference states the real rates.

Derived from source, not observed on hardware.

``_GAPS`` holds the reasons that keep an entry ``blocked`` and that the
registry cannot find by itself. They were seen in a solve with a stand-in
for the converter that adijif lacks, a model of the AD9680 with the framing
of the board. When the model changes, test them again and remove what no
longer holds.

With a stand-in for what is missing, the clocks and links of ad9083_evb and
ad6676evb came out as their references state them. The 200 MHz of ad6676evb
have a solution only with the device clock taken from the transceivers, as
the design says. The same was seen for the transmit link of fmcomms11,
solved on its own with ``XCVR_REFCLK_DIV2``.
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

_GAPS: dict[str, str] = {
    "fpga-outclk-pma": (
        "The link clocks come from the transceivers at lane rate / 40"
        " (XCVR_OUTCLK_PMA), and the Xilinx FPGA models of adijif do not have"
        " that output clock select. The receive link needs it: its link"
        " clock is a quarter of the reference"
    ),
}

_AD9528 = "drivers/iio/frequency/ad9528.c"
_ADF5355 = "drivers/iio/frequency/adf5355.c"
_AD9083 = "drivers/iio/adc/ad9083.c"
_AD9208 = "drivers/iio/adc/ad9208.c"
_AD6676 = "drivers/iio/adc/ad6676.c"
_AD9467 = "drivers/iio/adc/ad9467.c"
_AD9162 = "drivers/iio/frequency/ad9162.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_XCVR = "drivers/iio/jesd204/xilinx_transceiver.c"

_ARM = "arch/arm/boot/dts/xilinx"
_ARM64 = "arch/arm64/boot/dts/xilinx"


def _dt(file: str, **values: tuple[object, object]) -> dict[str, Val]:
    """Values of one device tree file.

    Args:
        file: File of the device tree.
        values: Value and line, by name.

    Returns:
        dict[str, Val]: Expected values.
    """
    return {
        key: Val(value, "dt", cite=f"{file}:{line}")
        for key, (value, line) in values.items()
    }


# --- ad9083_evb on zcu102

_AD9083_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-ad9083-fmc-ebz.dts"
_AD9083_DTSI = f"{_ARM64}/adi-ad9083-fmc-ebz.dtsi"
_AD9083_HDL = "projects/ad9083_evb"
_AD9083_DOC = "docs/projects/ad9083_evb/index.rst"

# LMFC 3.90625 MHz and the 50 MHz of the generator have 781.25 kHz in
# common, which is halved once to stay below the 400 kHz of
# adi,jesd204-max-sysref-frequency-hz (adi-ad9083-fmc-ebz.dtsi:45)
_AD9083_K = f"{_AD9528}:1077-1080,1245-1268,1311-1321,1386-1405"
_AD9083_SYSREF = {
    "rate_hz": (390_625.0, 195_312.5),
    "divider": (128, 256),
}


def _ad9083_out(
    label: str,
    channel: int,
    role: str,
    rate: float,
    divider: int,
    line: int,
    driver: str = "",
) -> RefOut:
    """Output of the AD9528 that divides its M1 output.

    Args:
        label: Name in the device tree.
        channel: Channel number.
        role: The clock it serves.
        rate: Rate in hertz.
        divider: Channel divider.
        line: Line of ``adi,channel-divider``.
        driver: Lines of the driver that sets the rate when the links start.

    Returns:
        RefOut: The output.
    """
    source, cite = "dt", f"{_AD9083_DTSI}:{line} (M1 rate at :60)"
    if driver:
        source = "runtime"
        cite = f"{driver} (the device tree states the same at {cite})"
    return RefOut(
        label,
        channel,
        (role,),
        Val(rate, source, cite=cite),
        Val(divider, source, cite=cite),
        parent="m1_out",
    )


def _ad9083_sysref(label: str, channel: int, role: str, line: int) -> RefOut:
    """Output of the SYSREF generator of the AD9528.

    Args:
        label: Name in the device tree.
        channel: Channel number.
        role: What it is wired to. The FPGA takes FMC_SYSREF
            (projects/ad9083_evb/zcu102/system_top.v:138-141,167 at HDL
            4840c81f2).
        line: Line of the signal source of the channel.

    Returns:
        RefOut: The output. The link is subclass 0, so the model asks for
        neither. The channel divider of the device tree (5) does not
        divide it.
    """
    cite = f"{_AD9083_K}; {_AD9083_DTSI}:{line} selects the generator"
    values = {
        key: Val(set_, "runtime", {"dt": stated}, cite)
        for key, (set_, stated) in _AD9083_SYSREF.items()
    }
    return RefOut(
        label,
        channel,
        (role,),
        values["rate_hz"],
        values["divider"],
        parent=Val(50_000_000, "derived"),
    )


_AD9083_ZCU102 = Reference(
    links=(
        RefLink(
            "rx",
            jesd={
                **_dt(
                    _AD9083_DTSI,
                    M=(16, 153),
                    L=(4, 155),
                    F=(8, 149),
                    K=(32, 150),
                    N=(16, 151),
                    Np=(16, 152),
                    CS=(0, 154),
                ),
                "S": Val(1, "runtime", cite=f"{_AD9083}:877"),
                "HD": Val(1, "runtime", cite=f"{_AD9083}:878"),
                "jesd_class": Val("jesd204b", "runtime", cite=f"{_AD9083}:303"),
                "subclass": Val(0, "dt", {"hdl": 1}, f"{_AD9083_DTSI}:156"),
            },
            sample_rate_hz=Val(
                125e6, "dt", cite=f"{_AD9083_DTSI}:129 over 141-142"
            ),
            lane_rate_hz=Val(10e9, "hdl", cite=f"{_AD9083_DOC}:101"),
            **_dt(
                _AD9083_DTS,
                xcvr_pll=("XCVR_QPLL", 85),
                out_clk=("XCVR_REFCLK_DIV2", 86),
            ),
            converter=_dt(
                _AD9083_DTSI,
                converter_clock=(2e9, 129),
                decimation=(16, "141-142,145"),
            ),
        ),
    ),
    clock={
        "vcxo": Val(100e6, "dt", cite=f"{_AD9083_DTSI}:32"),
        "vco": Val(4e9, "runtime", cite=f"{_AD9528}:1052-1054"),
        "r1": Val(1, "runtime", cite=f"{_AD9528}:714-741"),
        "n2": Val(10, "runtime", cite=f"{_AD9528}:714-741"),
        "m1": Val(4, "runtime", cite=f"{_AD9528}:705-709,741"),
        "m1_out": Val(1e9, "dt", cite=f"{_AD9083_DTSI}:60"),
    },
    outputs=(
        _ad9083_out(
            "FPGA_GLBL_CLK",
            1,
            "rx.fpga-link",
            125e6,
            8,
            75,
            f"{_JESD_RX}:135-143,854-856",
        ),
        _ad9083_out("FPGA_REF_CLK", 3, "rx.fpga-ref", 500e6, 2, 84),
        _ad9083_out("ADC_REF_CLK", 13, "adc.device-clock", 250e6, 4, 93),
        _ad9083_sysref("DEV_SYSREF", 12, "rx.sysref", 103),
        _ad9083_sysref("FMC_SYSREF", 0, "rx.fpga-sysref", 112),
    ),
    board_only=("DEV_SYSREF", "FMC_SYSREF"),
    conflicts=(
        Conflict(
            path="rx.jesd.subclass",
            chosen="dt",
            values={"dt": 0, "hdl": 1},
            cites={
                "dt": f"{_AD9083_DTSI}:156",
                "hdl": f"{_AD9083_DOC}:20-21,53-55",
            },
            note="The documentation of the HDL project says that the design"
            " supports only subclass 1. The converter driver takes the"
            f" subclass of the device tree ({_AD9083}:935-936) and hands it"
            " to the link core with the rest of the link.",
        ),
        *(
            Conflict(
                path=f"outputs.{label}.{key}",
                chosen="runtime",
                values={"runtime": set_, "dt": stated},
                cites={"runtime": _AD9083_K, "dt": f"{_AD9083_DTSI}:42"},
                note="The AD9528 driver loads the K divider of the device"
                " tree when it probes and replaces it when the links start.",
            )
            for label in ("DEV_SYSREF", "FMC_SYSREF")
            for key, (set_, stated) in _AD9083_SYSREF.items()
        ),
    ),
    evidence=(
        f"{_AD9083_DTS}:62,79 (device clock and transceiver reference)",
        f"{_AD9083_DTS}:22 (link clock of 250 MHz, from the transceivers)",
        f"{_AD9083_DTSI}:127 (reference of the converter)",
        f"{_AD9083_HDL}/zcu102/system_project.tcl:21-23 (L, M and S)",
        f"{_AD9083_HDL}/common/ad9083_evb_bd.tcl:12,63-73,111-115"
        " (N and Np, QPLL, clocks of the link)",
        f"{_AD9083_HDL}/common/ad9083_evb_bd.tcl:15,34 (a data path of 8"
        " octets: the device clock is half the link clock)",
        f"{_AD9083_HDL}/zcu102/system_top.v:102-116,138-141,164-167"
        " (reference, device clock and SYSREF pins)",
    ),
)

# --- ad9695_fmc on zcu102

_AD9695_DTS = f"{_ARM64}/zynqmp-zcu102-rev10-ad9695.dts"
_AD9695_HDL = "projects/ad9695_fmc"
_AD9695_DOC = "docs/projects/ad9695_fmc/index.rst"

_AD9695_ZCU102 = Reference(
    links=(
        RefLink(
            "rx",
            jesd={
                **_dt(
                    _AD9695_DTS,
                    M=(2, 158),
                    L=(4, 160),
                    F=(1, 154),
                    K=(32, 155),
                    N=(16, 156),
                    Np=(16, 157),
                    CS=(0, 159),
                    subclass=(1, 161),
                ),
                "S": Val(
                    1, "hdl", cite=f"{_AD9695_HDL}/zcu102/system_project.tcl:26"
                ),
                "jesd_class": Val("jesd204b", "hdl", cite=f"{_AD9695_DOC}:77"),
                # A sample of 16 bits does not fit in the one octet a lane
                # has per frame, so the link has HD = 1. The tree does not
                # state the bit. The driver then holds 0 for it
                # (ad9208.c:1297-1298) and does not write it to the converter
                # (ad9208_jesd_api.c:164-288).
                "HD": Val(1, "derived"),
            },
            sample_rate_hz=Val(1300e6, "dt", cite=f"{_AD9695_DTS}:139"),
            lane_rate_hz=Val(
                13e9,
                "runtime",
                cite="drivers/iio/adc/ad9208/ad9208_jesd_api.c:191-193",
            ),
            **_dt(
                _AD9695_DTS,
                xcvr_pll=("XCVR_QPLL", 104),
                out_clk=("XCVR_REFCLK", 105),
            ),
            fpga={
                **{
                    key: Val(
                        value,
                        "runtime",
                        cite=f"{_XCVR}:535-564 (first hit for 325 MHz and 13"
                        f" Gbps; {_AD9695_HDL}/common/ad9695_fmc_bd.tcl:"
                        "75-77 states the same)",
                    )
                    for key, value in (("n", 40), ("m", 1), ("d", 1))
                },
                "vco": Val(13e9, "derived"),
            },
            converter={
                "converter_clock": Val(
                    1300e6, "dt", cite=f"{_AD9695_DTS}:38,139-140"
                ),
                "decimation": Val(
                    1, "runtime", cite=f"{_AD9208}:844-845,1255-1257"
                ),
            },
        ),
    ),
    # Outputs of the Synchrona. Its connectors have numbers, but no source
    # says which channels of its HMC7044 they are.
    outputs=(
        RefOut(
            "ad9695_clk",
            None,
            ("adc.device-clock",),
            Val(1300e6, "dt", cite=f"{_AD9695_DTS}:38"),
        ),
        RefOut(
            "dev_clk",
            None,
            ("rx.fpga-ref", "rx.fpga-link"),
            Val(325e6, "dt", cite=f"{_AD9695_DTS}:45"),
        ),
        RefOut(
            "adc_sysref",
            None,
            ("rx.sysref",),
            Val(5_078_125.0, "dt", cite=f"{_AD9695_DTS}:52"),
        ),
    ),
    evidence=(
        f"{_AD9695_DTS}:86,101,134 (consumers of the three clocks)",
        f"{_AD9695_DOC}:98-111 (connectors: CH9_P is the ADC clock, CH10_P"
        " the reference, CH1_P the SYSREF of the ADC, CH2 that of the FPGA,"
        " whose rate no source states)",
        f"{_AD9695_HDL}/common/ad9695_fmc_bd.tcl:10,68-78 (Np, QPLL)",
        f"{_AD9695_HDL}/zcu102/system_top.v:106-136 (one pin is the"
        " transceiver reference and the device clock)",
    ),
)

# --- ad6676evb on zc706

_AD6676_DTS = f"{_ARM}/zynq-zc706-adv7511-ad6676-fmc.dts"
_AD6676_HDL = "projects/ad6676evb"
_AD6676_DOC = "docs/projects/ad6676evb/index.rst"
_SYSREF_GEN = "library/common/ad_sysref_gen.v"

_AD6676_ZC706 = Reference(
    links=(
        RefLink(
            "rx",
            jesd={
                **_dt(_AD6676_DTS, L=(2, 58), F=(2, 119), K=(16, "59,120")),
                "M": Val(2, "runtime", cite=f"{_AD6676}:433"),
                "S": Val(1, "runtime", cite=f"{_AD6676}:434"),
                "N": Val(16, "hdl", cite=f"{_AD6676_DOC}:119"),
                "Np": Val(16, "hdl", cite=f"{_AD6676_DOC}:119"),
                "jesd_class": Val("jesd204b", "hdl", cite=f"{_AD6676_DOC}:113"),
                # The device tree does not state it
                "subclass": Val(1, "runtime", cite=f"{_JESD_RX}:603-609"),
                "CS": Val(0, "derived"),
                "HD": Val(0, "derived"),
            },
            sample_rate_hz=Val(200e6, "dt", cite=f"{_AD6676_DTS}:40 over 51"),
            lane_rate_hz=Val(4e9, "hdl", cite=f"{_AD6676_DOC}:115"),
            **_dt(
                _AD6676_DTS,
                xcvr_pll=("XCVR_CPLL", 133),
                out_clk=("XCVR_REFCLK_DIV2", 134),
            ),
            converter=_dt(
                _AD6676_DTS, converter_clock=(3.2e9, 40), decimation=(16, 51)
            ),
        ),
    ),
    clock={"vcxo": Val(200e6, "dt", cite=f"{_AD6676_DTS}:23")},
    outputs=(
        RefOut(
            "clkin",
            None,
            ("adc.device-clock", "rx.fpga-ref"),
            Val(200e6, "dt", cite=f"{_AD6676_DTS}:23"),
        ),
        # The output clock of the transceivers, by the name of the tree
        RefOut(
            "rx_out_clk",
            None,
            ("rx.fpga-link",),
            Val(
                100e6,
                "hdl",
                cite=f"{_AD6676_DOC}:128 (lane rate / 40;"
                f" {_AD6676_HDL}/common/ad6676evb_bd.tcl:84 and"
                f" {_AD6676_DTS}:113 what it runs)",
            ),
            chip="fpga",
        ),
        # A counter in the FPGA, on the link clock
        RefOut(
            "sysref_gen",
            None,
            ("rx.sysref", "rx.fpga-sysref"),
            Val(
                781_250.0,
                "hdl",
                cite=f"{_SYSREF_GEN}:48,64-82 at the device clock of"
                f" {_AD6676_DOC}:128",
            ),
            Val(128, "hdl", cite=f"{_SYSREF_GEN}:48"),
            parent=Val(100e6, "hdl", cite=f"{_AD6676_DOC}:128"),
            chip="fpga",
        ),
    ),
    evidence=(
        f"{_AD6676_DTS}:37,127 (the oscillator clocks the converter and the"
        " transceivers)",
        f"{_AD6676_DTS}:113 (the device clock is a transceiver output)",
        f"{_AD6676_DTS}:138-144 (turns SYSREF on)",
        f"{_AD6676_HDL}/zc706/system_project.tcl:23 (L)",
        f"{_AD6676_HDL}/common/ad6676evb_bd.tcl:13-15,83-85 (M, S, N and Np;"
        " clock of the link)",
        f"{_AD6676_HDL}/zc706/system_top.v:132-135,172-175,215 (SYSREF of the"
        " converter and of the link core)",
    ),
)

# --- fmcomms11 on zc706

_FMCOMMS11_DTS = f"{_ARM}/zynq-zc706-adv7511-fmcomms11.dts"
_FMCOMMS11_DTSI = f"{_ARM}/adi-fmcomms11.dtsi"
_FMCOMMS11_HDL = "projects/fmcomms11"
_FMCOMMS11_DOC = "docs/projects/fmcomms11/index.rst"

_FMCOMMS11_ZC706 = Reference(
    links=(
        RefLink(
            "rx",
            jesd={
                **_dt(
                    _FMCOMMS11_DTS, F=(1, 111), K=(32, 112), subclass=(0, 113)
                ),
                "M": Val(1, "hdl", cite=f"{_FMCOMMS11_DOC}:170"),
                "L": Val(8, "hdl", cite=f"{_FMCOMMS11_DOC}:169"),
                "S": Val(4, "hdl", cite=f"{_FMCOMMS11_DOC}:172"),
                "N": Val(16, "hdl", {"runtime": 12}, f"{_FMCOMMS11_DOC}:174"),
                "Np": Val(16, "hdl", cite=f"{_FMCOMMS11_DOC}:174"),
                "jesd_class": Val(
                    "jesd204b", "hdl", cite=f"{_FMCOMMS11_DOC}:168"
                ),
                # No source states them. N = 16 leaves no bit of Np = 16 for
                # CS; see the conflict about N.
                "CS": Val(0, "derived"),
                "HD": Val(1, "derived"),
            },
            sample_rate_hz=Val(
                1966.08e6, "dt", cite=f"{_FMCOMMS11_DTSI}:60 over 18"
            ),
            lane_rate_hz=Val(4.9152e9, "runtime", cite=f"{_AD9467}:955-956"),
            **_dt(
                _FMCOMMS11_DTS,
                xcvr_pll=("XCVR_CPLL", 129),
                out_clk=("XCVR_OUTCLK_PMA", 130),
            ),
            converter={
                "converter_clock": Val(
                    1966.08e6, "dt", cite=f"{_FMCOMMS11_DTSI}:60 over 18"
                ),
                "decimation": Val(1, "derived"),
            },
        ),
        RefLink(
            "tx",
            jesd={
                **_dt(
                    _FMCOMMS11_DTSI,
                    M=(2, 88),
                    L=(8, 94),
                    F=(1, 89),
                    S=(2, 95),
                    K=(32, 90),
                    N=(16, 91),
                    Np=(16, 92),
                    CS=(0, 93),
                    subclass=(0, 86),
                    jesd_class=("jesd204b", 87),
                ),
                "HD": Val(1, "runtime", cite=f"{_AD9162}:286-287"),
            },
            sample_rate_hz=Val(
                1966.08e6, "dt", cite=f"{_FMCOMMS11_DTSI}:60 over 97"
            ),
            lane_rate_hz=Val(9.8304e9, "hdl", cite=f"{_FMCOMMS11_DOC}:53-54"),
            **_dt(
                _FMCOMMS11_DTS,
                xcvr_pll=("XCVR_QPLL", 143),
                out_clk=("XCVR_OUTCLK_PMA", 144),
            ),
            converter=_dt(
                _FMCOMMS11_DTSI,
                converter_clock=(3932.16e6, 60),
                interpolation=(2, 97),
            ),
        ),
    ),
    clock={"vcxo": Val(122.88e6, "dt", cite=f"{_FMCOMMS11_DTSI}:10")},
    plls={
        "adf4355": {
            "r": Val(2, "runtime", cite=f"{_ADF5355}:164,389-394"),
            "int": Val(64, "runtime", cite=f"{_ADF5355}:336-341,483-485"),
            "frac1": Val(0, "runtime", cite=f"{_ADF5355}:336-341,483-485"),
            "frac2": Val(0, "runtime", cite=f"{_ADF5355}:336-341,483-485"),
            "rf_div": Val(1, "runtime", cite=f"{_ADF5355}:152,469-474"),
            "vco": Val(3932.16e6, "runtime", cite=f"{_ADF5355}:152,469-474"),
        }
    },
    outputs=(
        RefOut(
            "adf4355_pll",
            None,
            ("dac.device-clock",),
            Val(3932.16e6, "dt", cite=f"{_FMCOMMS11_DTSI}:60,74"),
            Val(1, "runtime", cite=f"{_ADF5355}:152,469-474"),
            parent="vco",
            chip="adf4355",
        ),
        RefOut(
            "hmc361",
            None,
            ("adc.device-clock",),
            Val(1966.08e6, "dt", cite=f"{_FMCOMMS11_DTSI}:18,20,60,108"),
            Val(2, "dt", cite=f"{_FMCOMMS11_DTSI}:18"),
            parent=Val(3932.16e6, "derived"),
            chip="hmc361",
        ),
        # The tree has a fixed divider for the receive side and the clock of
        # the converter driver for the transmit side. Both are this pin.
        RefOut(
            "div_clk",
            None,
            ("rx.fpga-ref", "tx.fpga-ref"),
            Val(
                491.52e6,
                "runtime",
                cite=f"{_AD9467}:943-944 ({_FMCOMMS11_DTSI}:28,30 states a"
                " divider of 2, from the halved rate of the HMC361)",
            ),
            Val(
                4,
                "runtime",
                cite=f"{_AD9467}:943-944 ({_FMCOMMS11_DTSI}:28,30 states a"
                " divider of 2, from the halved rate of the HMC361)",
            ),
            parent=Val(1966.08e6, "derived"),
            chip="adc",
        ),
        # The output clocks of the transceivers, by the names of the tree
        *(
            RefOut(
                f"{name}_out_clk",
                None,
                (f"{name}.fpga-link",),
                Val(
                    rate,
                    "hdl",
                    cite=f"{_FMCOMMS11_DOC}:{line} (lane rate / 40;"
                    f" {_FMCOMMS11_HDL}/common/fmcomms11_bd.tcl:{net} and"
                    f" {_FMCOMMS11_DTS}:{node} what it runs)",
                ),
                chip="fpga",
            )
            for name, rate, line, net, node in (
                ("rx", 122.88e6, 202, 183, 108),
                ("tx", 245.76e6, 203, 154, 83),
            )
        ),
    ),
    conflicts=(
        Conflict(
            path="rx.jesd.N",
            chosen="hdl",
            values={"hdl": 16, "runtime": 12},
            cites={
                "hdl": f"{_FMCOMMS11_DOC}:174 and"
                f" {_FMCOMMS11_HDL}/common/fmcomms11_bd.tcl:22",
                "runtime": f"{_AD9467}:714-728,794",
            },
            note="The HDL project states one width for N and Np. The driver"
            " gives the samples 12 bits, the resolution of the AD9625, and"
            f" its setup states no N or CS for the link ({_AD9467}:895-984)."
            " A model of the AD9625 has to settle both with the mode table"
            " of the part.",
        ),
    ),
    evidence=(
        f"{_FMCOMMS11_DTSI}:61-62 and {_ADF5355}:524-528,698-704 (outputs A"
        " and B of the PLL are both on and share one frequency; the kernel"
        " has one clock for them, adf4355_pll)",
        f"{_FMCOMMS11_DTSI}:48,76,110 (the kernel holds the outputs of the"
        " PLL and of the HMC361 at half their rate)",
        f"{_FMCOMMS11_DTS}:83,108 (the device clocks are transceiver outputs)",
        f"{_FMCOMMS11_DTS}:123,137 (transceiver references)",
        f"{_FMCOMMS11_HDL}/common/fmcomms11_fmc.txt:7 (DIVCLK of the ADC is"
        " on the reference pin)",
        f"{_FMCOMMS11_HDL}/common/fmcomms11_bd.tcl:10-13,19-22,143-144,"
        "153-154,182-183 (framing and clocks of the links)",
        f"{_FMCOMMS11_HDL}/zc706/system_top.v:152-156,271-273,312-314 (one"
        " reference for both links, no SYSREF)",
        f"{_FMCOMMS11_DOC}:118,138-160 (oscillator, and the default clocks of"
        " the PLL, the DAC and the ADC)",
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
        "zynqmp",
        "ad9083",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9083-fmc-ebz",
        "ad9083_evb",
        reference=_AD9083_ZCU102,
    ),
    # SYSREF is LMFC / 8, which a link takes from a fixed_clock: any whole
    # number up to 1024 divides the LMFC there.
    _entry(
        "zynqmp",
        "ad9695",
        "zcu102",
        "zynqmp-zcu102-rev10-ad9695",
        "ad9695_fmc",
        reference=_AD9695_ZCU102,
    ),
    _entry(
        "zynq",
        "ad6676evb",
        "zc706",
        "zynq-zc706-adv7511-ad6676-fmc",
        "ad6676evb",
        reference=_AD6676_ZC706,
    ),
    _entry(
        "zynq",
        "fmcomms11",
        "zc706",
        "zynq-zc706-adv7511-fmcomms11",
        "fmcomms11",
        "default",
        "fpga-outclk-pma",
        reference=_FMCOMMS11_ZC706,
    ),
)
