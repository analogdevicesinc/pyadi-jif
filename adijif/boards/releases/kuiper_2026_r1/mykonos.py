"""Kuiper 2026_R1: ADRV9371 and ADRV9375.

Every value of a reference was read at the pinned commits (Linux
``4b2e305bc496``, HDL ``4840c81f2``) and carries the file and line. It was
compared with the device tree of the entry as it shipped.

Which source wins:

- the converter rates and their factors, the clock dividers and the
  transceiver selects: the device tree;
- the framing: the AD9371 driver. The device tree does not set it, so the
  defaults of the driver hold; what the nodes of the link cores state agrees;
- N, CS and HD: what the driver programs the two framers and the deframer of
  the transceiver with. The receivers have N = 16 and CS = 0, the
  transmitter N = 14 and CS = 2. What the driver tells the JESD204 core, 14
  and 2 for every link, reaches the hardware of the transmit link only;
- S: the HDL project;
- SYSREF: the AD9528 driver. It replaces the K divider of the device tree
  when the links start (see ``sysref_policy``, rule ``ad9528``);
- the lane rate: the JESD204 core driver. The HDL project is built for a
  round 5 Gbps.

The shipped trees are the ``jesd204-fsm`` ones. The two products of a
carrier share one BOOT.BIN, and their trees differ only in the compatible
string and the predistortion settings of the transceiver.

The AD9371 model has N = 14 and CS = 2 for all links. A design of a part
with a model has to have a mode, and a reference has to agree with its
design, so the ADRV9371 entries hold 14 and 2 for the receivers as
``derived``: shown, never compared. The conflicts of these entries give what
the chip has, and a blocker says so. The ADRV9375 entries assert it.

Derived from source, not observed on hardware.

``_GAPS`` holds the reasons that keep an entry ``blocked`` and that the
registry cannot find by itself. ``conv-ad9371-rx-framing`` was seen in the
mode tables of the model, the others in a solve of the ADRV9371 entries with
their blockers taken away. When the model changes, test them again and
remove what no longer holds. A model of the AD9375 has to be looked at in
the same way once there is one.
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

_AD9371 = "drivers/iio/adc/ad9371.c"
_MYKONOS = "drivers/iio/adc/mykonos"
_AD9528 = "drivers/iio/frequency/ad9528.c"
_JESD_CORE = "drivers/jesd204/jesd204-core.c"
_JESD_RX = "drivers/iio/jesd204/axi_jesd204_rx.c"
_JESD_TX = "drivers/iio/jesd204/axi_jesd204_tx.c"
_ADXCVR = "drivers/iio/jesd204/axi_adxcvr.c"
_CLKGEN = "drivers/clk/clk-axi-clkgen.c"
_BD = "projects/adrv9371x/common/adrv9371x_bd.tcl"
_TPL = "library/jesd204/scripts/jesd204.tcl"

_VCXO_HZ = 122.88e6
_M1_HZ = 1228.8e6
_CLK_HZ = 122.88e6
_LANE_HZ = 4.9152e9
_SYSREF_SOURCE = Val(61.44e6, "derived")
"""Rate the K divider of the AD9528 divides: half the VCXO."""


class _Programmed(NamedTuple):
    """What the driver programs the framer or deframer of one link with."""

    N: int
    CS: int
    lines: str
    """Lines of ``mykonos.c`` with N and CS, and where they are written."""

    hd: str
    """Lines of ``mykonos.c`` with HD, and where it is written."""

    core: str
    """Lines of ``ad9371.c`` with what the JESD204 core is told: N = 14 and
    CS = 2 on every link."""

    hdl: str
    """Lines of the HDL project with the N of the transport layer, 16 on
    every link."""

    tpl: int
    """Line of the HDL library that takes it as the converter resolution."""


_CHIP = {
    "rx": _Programmed(
        16, 0, "9254-9255,9340", "9259,9346", "4337-4338", "30,142-145", 351
    ),
    "orx": _Programmed(
        16, 0, "9719-9720,9785", "9725,9791", "4337-4338", "39,192-195", 351
    ),
    "tx": _Programmed(
        14, 2, "10231-10232,10314", "10237,10320", "4351-4352", "21,87-90", 219
    ),
}


class _Carrier(NamedTuple):
    """Where the files of one carrier state what both carriers have."""

    hdl: str
    """Directory of the carrier in the HDL project."""

    dts: str
    """Main device tree: the FPGA side of the links."""

    dtsi: str
    """Copy of ``adi-adrv9371.dtsi`` of the architecture."""

    shift: int
    """Lines the copy has more than the one for arm64."""

    jesd: dict[str, int]
    """Line of ``adi,octets-per-frame`` in the link core of each link. The
    frames per multiframe are on the next one."""

    pll: dict[str, int]
    """Line of ``adi,sys-clk-select`` in the transceiver of each link. The
    output clock select is on the next one."""

    reference: str
    """Lines of the transceiver references in the top level."""

    sysref: str
    """Lines of the SYSREF inputs in the top level."""

    pins: str
    """Lines of the clock and SYSREF pins in the constraints."""

    nodes: str
    """Lines of the clock generators in the main device tree."""


_ZCU102 = _Carrier(
    hdl="projects/adrv9371x/zcu102",
    dts="arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-adrv9371.dts",
    dtsi="arch/arm64/boot/dts/xilinx/adi-adrv9371.dtsi",
    shift=0,
    jesd={"rx": 118, "orx": 154, "tx": 134},
    pll={"rx": 197, "orx": 214, "tx": 231},
    reference="125-134,215-216,237,240",
    sysref="151-154,219-220,239",
    pins="15-16,81-82",
    nodes="158-183",
)
_ZC706 = _Carrier(
    hdl="projects/adrv9371x/zc706",
    dts="arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-adrv9371.dts",
    dtsi="arch/arm/boot/dts/adi-adrv9371.dtsi",
    shift=2,
    jesd={"rx": 106, "orx": 142, "tx": 122},
    pll={"rx": 187, "orx": 204, "tx": 221},
    reference="171-180,305-306,341,344",
    sysref="197-200,309-310,343",
    pins="10-11,34-35",
    nodes="146-173",
)


def _reference(
    at: _Carrier,
    part: str,
    fsm: str,
    line: int,
    evidence: tuple[str, ...] = (),
) -> Reference:
    """Reference of one entry. The four differ in where a value is stated.

    Args:
        at: Files and lines of the carrier.
        part: Transceiver.
        fsm: Device tree of the entry, which includes the others.
        line: Its line with ``jesd204-link-ids``.
        evidence: Further files and lines of the entry.

    Returns:
        Reference: Expected values with sources.
    """

    def dtsi(value: object, *lines: int, note: str = "") -> Val:
        listed = ",".join(str(item + at.shift) for item in lines)
        return Val(value, "dt", cite=f"{at.dtsi}:{listed}{note}")

    def same(tree: int) -> str:
        if not tree:
            return ""
        return f" (the device tree states the same at {at.dts}:{tree})"

    def driver(value: object, lines: str, tree: int = 0) -> Val:
        return Val(value, "runtime", cite=f"{_AD9371}:{lines}{same(tree)}")

    # The receive links whose N and CS the model of the part does not have
    unlike = ("rx", "orx") if part == "ad9371" else ()

    def told_by(name: str) -> dict[str, str]:
        """Where each source states N and CS of one link.

        Args:
            name: Link name.

        Returns:
            dict[str, str]: Files and lines by source.
        """
        chip = _CHIP[name]
        return {
            "runtime": f"{_MYKONOS}/mykonos.c:{chip.lines}",
            "hdl": f"{_BD}:{chip.hdl} and {_TPL}:{chip.tpl}",
            "derived": "the mode tables of the AD9371 model, and"
            f" {_AD9371}:{chip.core}",
        }

    def bits(name: str) -> dict[str, Val]:
        """N, CS and HD of one link.

        Args:
            name: Link name.

        Returns:
            dict[str, Val]: The values.
        """
        chip = _CHIP[name]
        # The transmit link core repeats N and CS
        n_line, cs_line = (
            (at.jesd[name] + 2, at.jesd[name] + 5) if name == "tx" else (0, 0)
        )
        source = told_by(name)["runtime"]
        found = {
            "N": Val(
                chip.N,
                "runtime",
                {} if chip.N == 16 else {"hdl": 16},
                f"{source}{same(n_line)}",
            ),
            "CS": Val(chip.CS, "runtime", cite=f"{source}{same(cs_line)}"),
            "HD": Val(0, "runtime", cite=f"{_MYKONOS}/mykonos.c:{chip.hd}"),
        }
        if name in unlike:
            told = told_by(name)["derived"]
            found["N"] = Val(
                14, "derived", {"runtime": chip.N, "hdl": 16}, told
            )
            found["CS"] = Val(2, "derived", {"runtime": chip.CS}, told)
        return found

    def link(
        name: str,
        framing: tuple[int, int, int],
        cites: tuple[str, str, str],
        init: tuple[int, int],
        rate: Val,
        path: dict[str, Val],
        samples: int,
        pll: str,
    ) -> RefLink:
        """One link.

        Args:
            name: Link name.
            framing: M, L and F.
            cites: Lines of the defaults of M, K and the lanes.
            init: Lines of F and of the bits per sample in the function
                that hands the link to the JESD204 core. The other lines
                have a fixed distance to them.
            rate: Sample rate.
            path: Values of the converter.
            samples: Line of S in the project.
            pll: Transceiver PLL.

        Returns:
            RefLink: The link.
        """
        M, L, F = framing
        octets, size = init
        tree = at.jesd[name]
        select = at.pll[name]
        # The transmit link core repeats more of the framing
        tx = name == "tx"
        return RefLink(
            name,
            jesd={
                "M": driver(M, cites[0], tree + 4 if tx else 0),
                "L": driver(L, f"{cites[2]},{octets - 1}"),
                "F": driver(F, str(octets), tree),
                "S": Val(
                    1, "hdl", cite=f"{at.hdl}/system_project.tcl:{samples}"
                ),
                "K": driver(32, cites[1], tree + 1),
                "Np": driver(16, str(size), tree + 3 if tx else 0),
                **bits(name),
                "jesd_class": driver("jesd204b", str(size + 3)),
                "subclass": driver(1, f"{int(cites[1]) + 2},{size + 4}"),
            },
            sample_rate_hz=rate,
            lane_rate_hz=Val(
                _LANE_HZ, "runtime", {"hdl": 5e9}, f"{_JESD_CORE}:219-263"
            ),
            xcvr_pll=Val(pll, "dt", cite=f"{at.dts}:{select}"),
            out_clk=Val("XCVR_REFCLK", "dt", cite=f"{at.dts}:{select + 1}"),
            converter=path,
        )

    def clock(
        label: str, channel: int, roles: tuple[str, ...], at_line: int
    ) -> RefOut:
        """One output that divides the M1 output by 10.

        Args:
            label: Name of the output.
            channel: Its channel.
            roles: Its roles.
            at_line: Line of the divider.

        Returns:
            RefOut: The output.
        """
        return RefOut(
            label,
            channel,
            roles,
            dtsi(
                _CLK_HZ,
                at_line,
                note=" (divider of the M1 output, see clock.m1_out)",
            ),
            dtsi(10, at_line),
            parent="m1_out",
        )

    generator = f"{_AD9528}:1077,1245-1290,1292-1331,1371-1414"
    k_line = f"{at.dtsi}:{40 + at.shift}"

    def sysref(label: str, channel: int, roles: tuple[str, ...]) -> RefOut:
        """One output of the SYSREF generator.

        Args:
            label: Name of the output.
            channel: Its channel.
            roles: Its roles.

        Returns:
            RefOut: The output.
        """
        return RefOut(
            label,
            channel,
            roles,
            Val(60e3, "runtime", {"dt": 120e3}, generator),
            Val(1024, "runtime", {"dt": 512}, generator),
            parent=_SYSREF_SOURCE,
        )

    pll2 = f"{_AD9528}:1022,1052-1054"
    adc_clock = (109, 111, 112)
    return Reference(
        links=(
            link(
                "rx",
                (4, 2, 4),
                ("3189", "3190", "3193"),
                (4331, 4336),
                dtsi(122.88e6, 118),
                {
                    "converter_clock": dtsi(_M1_HZ, *adc_clock, 116),
                    "decimation": dtsi(10, 120, 122, 123),
                },
                68,
                "XCVR_CPLL",
            ),
            link(
                "orx",
                (2, 2, 2),
                ("3208", "3209", "3212"),
                (4331, 4336),
                dtsi(245.76e6, 133),
                {
                    "converter_clock": dtsi(_M1_HZ, *adc_clock, 131),
                    "decimation": dtsi(5, 135, 137, 138),
                },
                71,
                "XCVR_CPLL",
            ),
            link(
                "tx",
                (4, 4, 2),
                ("3227", "3228", "3231"),
                (4345, 4350),
                dtsi(245.76e6, 148),
                {
                    "converter_clock": dtsi(
                        491.52e6,
                        *adc_clock,
                        147,
                        note=f" (1 stands for 2.5: {_MYKONOS}/t_mykonos.h"
                        ":686-689)",
                    ),
                    "interpolation": dtsi(2, 151, 152, 155, 156),
                },
                65,
                "XCVR_QPLL",
            ),
        ),
        clock={
            "vcxo": dtsi(_VCXO_HZ, 19),
            "m1": dtsi(3, 32),
            "n2": dtsi(10, 33),
            "r1": dtsi(1, 34),
            "vco": Val(3686.4e6, "runtime", cite=pll2),
            "m1_out": Val(_M1_HZ, "runtime", cite=f"{_AD9528}:1069-1073"),
        },
        outputs=(
            clock(
                "FMC_CLK",
                1,
                ("rx.fpga-ref", "orx.fpga-ref", "tx.fpga-ref"),
                66,
            ),
            sysref(
                "FMC_SYSREF",
                3,
                ("rx.fpga-sysref", "orx.fpga-sysref", "tx.fpga-sysref"),
            ),
            sysref(
                "DEV_SYSREF",
                12,
                ("rx.sysref", "orx.sysref", "tx.sysref"),
            ),
            clock("DEV_CLK", 13, ("trx.device-clock",), 57),
            *(
                RefOut(
                    f"axi_{node}_clkgen",
                    None,
                    (f"{name}.fpga-link",),
                    Val(
                        _LANE_HZ / 40,
                        "runtime",
                        cite=f"{core} (link clock, lane rate / 40)",
                    ),
                    chip="fpga",
                )
                for name, node, core in (
                    ("rx", "rx", f"{_JESD_RX}:135-143,854-856"),
                    ("orx", "rx_os", f"{_JESD_RX}:135-143,854-856"),
                    ("tx", "tx", f"{_JESD_TX}:107-115,615-617"),
                )
            ),
        ),
        # The model requests no SYSREF for the FPGA
        board_only=("FMC_SYSREF",),
        conflicts=(
            *(
                Conflict(
                    path=f"{name}.lane_rate_hz",
                    chosen="runtime",
                    values={"runtime": _LANE_HZ, "hdl": 5e9},
                    cites={
                        "runtime": f"{_JESD_CORE}:219-263",
                        "hdl": f"{at.hdl}/system_project.tcl:51",
                    },
                    note="The lane rate of the HDL project, with a reference"
                    " of 125 MHz (:52), picks the transceiver settings it is"
                    " generated with. The driver computes the lane rate from"
                    " the framing and the sample rate, and sets the"
                    " transceiver PLL for it over its reconfiguration port"
                    f" ({_ADXCVR}:612-642).",
                )
                for name in ("rx", "orx", "tx")
            ),
            Conflict(
                path="tx.jesd.N",
                chosen="runtime",
                values={"runtime": 14, "hdl": 16},
                cites={
                    source: told_by("tx")[source]
                    for source in ("runtime", "hdl")
                },
                note="The HDL project has one number for N and Np. The"
                " deframer of the transceiver takes the 16 bits of a sample"
                " as 14 bits and 2 control bits. That is also what the"
                f" transmit link core announces ({_AD9371}:"
                f"{_CHIP['tx'].core}, {_JESD_TX}:303-304).",
            ),
            *(
                Conflict(
                    path=f"{name}.jesd.{key}",
                    chosen="derived",
                    values=values,
                    cites={source: told_by(name)[source] for source in values},
                    note="The runtime value is the right one: the driver"
                    " programs the framer with N = 16 and CS = 0. The model"
                    " has no mode with them, so the design cannot state them"
                    " and the entry is blocked. The 14 and 2 the driver"
                    " tells the JESD204 core reach no hardware: the driver"
                    " of the receive link core does not read them.",
                )
                for name in unlike
                for key, values in (
                    ("N", {"derived": 14, "runtime": 16, "hdl": 16}),
                    ("CS", {"derived": 2, "runtime": 0}),
                )
            ),
            *(
                Conflict(
                    path=f"outputs.{label}.{key}",
                    chosen="runtime",
                    values={"runtime": now, "dt": then},
                    cites={"runtime": generator, "dt": k_line},
                    note="When the links start, the driver takes the"
                    " multiframe rate the links have in common, 3.84 MHz,"
                    " and halves it until it is not above"
                    " adi,jesd204-max-sysref-frequency-hz, 78125 Hz"
                    f" ({fsm}:{line + 66}). The K divider of the device tree"
                    " holds from the probe of the driver until then"
                    f" ({_AD9528}:1079-1080,1160-1161). One generator feeds"
                    " all SYSREF outputs; it does not go through the channel"
                    " dividers.",
                )
                for label in ("FMC_SYSREF", "DEV_SYSREF")
                for key, now, then in (
                    ("rate_hz", 60e3, 120e3),
                    ("divider", 1024, 512),
                )
            ),
        ),
        evidence=(
            f"{fsm}:{line} the links start in the order transmit, receive,"
            f" observation; :{line + 57}-{line + 69} the AD9528 provides"
            " SYSREF, in bursts of 4 pulses",
            f"{at.dtsi}:{52 + at.shift}-{86 + at.shift} the four channels in"
            f" use; :{99 + at.shift}-{104 + at.shift} what the transceiver"
            " takes: channel 13 as its device clock, 12 as its SYSREF",
            f"{_AD9371}:4283-4359 what the driver hands to the JESD204 core;"
            " :4397-4400 it asks for a device clock of"
            f" adi,clocks-device-clock_khz ({at.dtsi}:{110 + at.shift}),"
            " which is what channel 13 has",
            f"{_MYKONOS}/mykonos.c:1516,1537,1552 the driver sets up the"
            " framer of the receiver, that of the observation receiver and"
            f" the deframer. {_AD9371}:4337-4338 tells the JESD204 core N = 14"
            " and CS = 2 for both receivers, where the framers have 16 and"
            f" 0. Of the link cores only the transmit one ({_JESD_TX}:"
            "271-272,303-304) uses the two",
            f"{_MYKONOS}/mykonos.c:215 the clock of the ADC is the sample"
            " rate times the three decimations",
            f"{at.dts}:{at.nodes} channel 1 is the input of the three clock"
            f" generators; {_BD}:61-66,118-123,168-173 which multiply and"
            " divide by 8, and :237-239,244-246,254-256 make the device clock"
            " of each link. The drivers of the link cores set the rate of"
            f" the generator and not that of its input ({_CLKGEN}:634)",
            f"{fsm}:{line + 37}-{line + 54} and {at.hdl}/system_top.v:"
            f"{at.reference} channel 1 is also the reference of all"
            " transceivers",
            f"{at.hdl}/system_top.v:{at.sysref} and"
            f" {at.hdl}/system_constr.xdc:{at.pins} one SYSREF input for the"
            " three links",
            f"{_BD}:72-73,129-130,179-180 the transceiver selects of the HDL"
            " project, which are those of the device tree",
            "docs/projects/adrv9371x/index.rst:66-92 the same rates, and"
            " N = 16 on every link, which only the receivers have. It"
            " states F = 4 for the transmitter, where M = 4, L = 4, S = 1"
            " and Np = 16 of the same line give 2",
            *evidence,
        ),
    )


_FSM = "adrv937{}-jesd204-fsm.dts"
_ZCU102_FSM = f"arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-{_FSM}"
_ZC706_FSM = f"arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-{_FSM}"

_GAPS: dict[str, str] = {
    "conv-ad9371-rx-framing": (
        "The board runs the receiver and the observation receiver with N = 16"
        " and CS = 0. The AD9371 model has only N = 14 and CS = 2 for them,"
        " so the entry holds those until the model has both"
    ),
    "conv-ad9371-rate-factors": (
        "The AD9371 model does not report its decimation and interpolation,"
        " so they cannot be compared with those of the device tree"
    ),
    "conv-ad9371-max-sysref": (
        "The AD9371 model reports the SYSREF limit of 78125 Hz but does not"
        " apply it: without the pins of the reference the solver may pick a"
        " higher rate, up to the 3.84 MHz the links have in common"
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
        "adrv9371",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv937x/zynqmp-zcu102-rev10-adrv9371",
        "adrv9371x",
        "adrv9371",
        "conv-ad9371-rate-factors",
        "conv-ad9371-max-sysref",
        "conv-ad9371-rx-framing",
        reference=_reference(_ZCU102, "ad9371", _ZCU102_FSM.format(1), 19),
    ),
    _entry(
        "zynqmp",
        "adrv9375",
        "zcu102",
        "zynqmp-zcu102-rev10-adrv937x/zynqmp-zcu102-rev10-adrv9375",
        "adrv9371x",
        "adrv9375",
        reference=_reference(
            _ZCU102,
            "ad9375",
            _ZCU102_FSM.format(5),
            19,
            (
                "arch/arm64/boot/dts/xilinx/zynqmp-zcu102-rev10-adrv9375.dts"
                ":12-58 includes the tree of the ADRV9371 and changes the"
                " part and its predistortion settings only",
            ),
        ),
    ),
    _entry(
        "zynq",
        "adrv9371",
        "zc706",
        "zynq-zc706-adv7511-adrv937x/zynq-zc706-adv7511-adrv9371",
        "adrv9371x",
        "adrv9371",
        "conv-ad9371-rate-factors",
        "conv-ad9371-max-sysref",
        "conv-ad9371-rx-framing",
        reference=_reference(_ZC706, "ad9371", _ZC706_FSM.format(1), 20),
    ),
    _entry(
        "zynq",
        "adrv9375",
        "zc706",
        "zynq-zc706-adv7511-adrv937x/zynq-zc706-adv7511-adrv9375",
        "adrv9371x",
        "adrv9375",
        reference=_reference(
            _ZC706,
            "ad9375",
            _ZC706_FSM.format(5),
            20,
            (
                "arch/arm/boot/dts/xilinx/zynq-zc706-adv7511-adrv9375.dts"
                ":12-58 includes the tree of the ADRV9371 and changes the"
                " part and its predistortion settings only",
            ),
        ),
    ),
)
