"""FPGA carrier boards (dev kits) and their transceiver limits.

This table is the single source for the carriers adijif knows. The FPGA
models' ``setup_by_dev_kit_name`` and the frequency planner's ``DEV_KITS``
are derived from it, filtered by vendor.

The module must stay free of imports from the FPGA models so they can
import it without a cycle.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Carrier:
    """One FPGA carrier board.

    Attributes:
        name: Dev kit name, lower case. Ex: ``"zcu102"``.
        vendor: FPGA vendor, lower case. Ex: ``"xilinx"``.
        fpga_model: Registry name of the FPGA class that models the
            carrier. Ex: ``"xilinx"``.
        transceiver_type: Transceiver primitive. Ex: ``"GTHE4"``.
        fpga_family: Device family. Ex: ``"Zynq"``.
        fpga_package: Package code. Ex: ``"FF"``.
        speed_grade: Speed grade. Ex: ``-2``.
        ref_clock_min: Lowest transceiver reference clock in Hz.
        ref_clock_max: Highest transceiver reference clock in Hz.
        max_serdes_lanes: Transceiver lanes the board can use for JESD.
        out_clk_exclude: ``out_clk_select`` options the board cannot use.
        kuiper_names: Names Kuiper Linux uses for the carrier.
        verified: False when a limit above still needs to be confirmed.
        notes: Part number and remarks on the values.
    """

    name: str
    vendor: str
    fpga_model: str
    transceiver_type: str
    fpga_family: str
    fpga_package: str
    speed_grade: int
    ref_clock_min: int
    ref_clock_max: int
    max_serdes_lanes: int
    out_clk_exclude: tuple[str, ...] = ()
    kuiper_names: tuple[str, ...] = ()
    verified: bool = True
    notes: str = ""

    def apply(self, fpga: Any) -> None:
        """Configure an FPGA object for this carrier.

        Output clock capabilities start from the defaults of the FPGA
        object's class on every call, so a restriction of one carrier does
        not leak into a repeated setup or a later selection of another one.

        Args:
            fpga: FPGA model instance to configure. Ex: ``adijif.xilinx()``.
        """
        out_clk_selections = list(type(fpga)._out_clk_selections)
        out_clk_select = list(type(fpga)._out_clk_select)
        if self.out_clk_exclude:
            for selection in self.out_clk_exclude:
                out_clk_selections.remove(selection)
            # A restricted board selects every option that is left
            out_clk_select = out_clk_selections
        fpga._out_clk_selections = out_clk_selections
        fpga._out_clk_select = out_clk_select

        fpga.transceiver_type = self.transceiver_type
        fpga.fpga_family = self.fpga_family
        fpga.fpga_package = self.fpga_package
        fpga.speed_grade = self.speed_grade
        fpga.ref_clock_min = self.ref_clock_min
        fpga.ref_clock_max = self.ref_clock_max
        fpga.max_serdes_lanes = self.max_serdes_lanes
        fpga.name = self.name


CARRIERS: tuple[Carrier, ...] = (
    Carrier(
        name="zcu102",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTHE4",
        fpga_family="Zynq",
        fpga_package="FF",
        speed_grade=-2,
        ref_clock_min=60000000,
        ref_clock_max=820000000,
        max_serdes_lanes=8,
    ),
    Carrier(
        name="zc706",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTXE2",
        fpga_family="Zynq",
        fpga_package="FF",
        speed_grade=-2,
        ref_clock_min=60000000,
        ref_clock_max=670000000,
        max_serdes_lanes=8,
        out_clk_exclude=("XCVR_PROGDIV_CLK",),
        notes="default PROGDIV not available",
    ),
    Carrier(
        name="vcu118",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTYE4",
        fpga_family="Virtex",
        fpga_package="FL",
        speed_grade=-2,
        ref_clock_min=60000000,
        ref_clock_max=820000000,
        max_serdes_lanes=24,
        notes="XCVU9P-L2FLGA2104",
    ),
    Carrier(
        name="adsy1100",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTYE4",
        fpga_family="Virtex",
        fpga_package="FL",
        speed_grade=-2,
        ref_clock_min=60000000,
        ref_clock_max=820000000,
        max_serdes_lanes=24,
        verified=False,
        notes=(
            "ADI VPX Module. VU11P: xcvu11p-flgb2104-2-i. "
            "ref_clock_min and ref_clock_max: NEED TO VERIFY. "
            "max_serdes_lanes: connected to AD9084."
        ),
    ),
    Carrier(
        name="vck190",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTYE5",
        fpga_family="Versal",
        fpga_package="SV",
        speed_grade=-2,
        ref_clock_min=60000000,
        ref_clock_max=875000000,
        max_serdes_lanes=12,
        notes=(
            "XCVC1902-2VSVA2197E (Versal Premium). "
            "fpga_package: VSVA package. "
            "ref_clock_max: higher than Gen 4's 820 MHz. "
            "max_serdes_lanes: limited by pinout on eval board."
        ),
    ),
)
"""Known carriers, in the order dev kit lists show them."""


def get_carrier(name: str) -> Carrier:
    """Look up a carrier by name.

    Args:
        name: Name of dev kit, in any case. Ex: zc706, ZCU102

    Returns:
        The carrier's table entry.

    Raises:
        ValueError: No carrier with that name is in the table.
    """
    carrier_name = name.lower()
    for carrier in CARRIERS:
        if carrier.name == carrier_name:
            return carrier
    raise ValueError(f"No boardname found in library for {name}")


def list_carriers(vendor: str | None = None) -> list[str]:
    """Names of the known carriers, in table order.

    Args:
        vendor: Only list carriers of this FPGA vendor. Ex: ``"xilinx"``.
            All carriers are listed when omitted.

    Returns:
        A new list of carrier names.
    """
    if vendor is None:
        return [carrier.name for carrier in CARRIERS]
    vendor_name = vendor.lower()
    return [
        carrier.name for carrier in CARRIERS if carrier.vendor == vendor_name
    ]
