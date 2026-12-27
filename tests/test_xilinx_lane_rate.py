"""Per-transceiver-type maximum lane (line) rate enforcement."""

import math
from types import SimpleNamespace

import pytest

import adijif

from .common import skip_solver


def _ad9081_zcu102(mode_tx: str, mode_rx: str):
    cddc, fddc = 6, 4
    sys = adijif.system("ad9081", "hmc7044", "xilinx", 100e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zcu102")
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.fpga.sys_clk_select = "XCVR_QPLL0"
    sys.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    sys.converter.clocking_option = "integrated_pll"
    sys.converter.adc.sample_clock = 2900000000 / (cddc * fddc)
    sys.converter.dac.sample_clock = 5800000000 / (cddc * fddc)
    sys.converter.adc.datapath.cddc_decimations = [cddc] * 4
    sys.converter.adc.datapath.fddc_decimations = [fddc] * 8
    sys.converter.adc.datapath.fddc_enabled = [True] * 8
    sys.converter.dac.datapath.cduc_interpolation = cddc
    sys.converter.dac.datapath.fduc_interpolation = fddc
    sys.converter.dac.datapath.fduc_enabled = [True] * 8
    sys.converter.dac.set_quick_configuration_mode(mode_tx, "jesd204c")
    sys.converter.adc.set_quick_configuration_mode(mode_rx, "jesd204c")
    return sys


def test_max_lane_rate_per_transceiver_type():
    fpga = adijif.xilinx()
    for trx, expected in (
        ("GTXE2", 12.5e9),
        ("GTHE3", 16.375e9),
        ("GTHE4", 16.375e9),
        ("GTYE3", 30.5e9),
        ("GTYE4", 32.75e9),
        # DS957 and DS959: F_GTYMAX and F_GTYPMAX of the grade -2, which is
        # the default
        ("GTYE5", 28.21e9),
        ("GTYP", 32e9),
    ):
        fpga.transceiver_type = trx
        assert fpga.max_lane_rate == expected


@pytest.mark.parametrize(
    "transceiver, speed_grade, highest",
    [
        # DS957, F_GTYMAX, and DS959, F_GTYPMAX, both at 0.80 V. The grade is
        # written as a number or as in a part number
        ("GTYE5", -1, 26.5625e9),
        ("GTYE5", "-2", 28.21e9),
        ("GTYP", "-1", 26.5625e9),
        ("GTYP", -2, 32e9),
        ("GTYP", "-2MP", 32e9),
        ("GTYP", -3, 32.75e9),
        ("GTYP", "-3E", 32.75e9),
        # The table of the other families has the fastest grade only
        ("GTYE4", -1, 32.75e9),
    ],
)
def test_the_max_lane_rate_of_a_versal_part_follows_its_speed_grade(
    transceiver, speed_grade, highest
):
    fpga = adijif.xilinx()
    fpga.transceiver_type = transceiver
    fpga.speed_grade = speed_grade
    assert fpga.max_lane_rate == highest


def test_a_speed_grade_no_versal_part_has_is_refused():
    fpga = adijif.xilinx()
    fpga.transceiver_type = "GTYP"
    fpga.speed_grade = -4
    with pytest.raises(ValueError, match="-4.*GTYP.*-1, -2, -3"):
        _ = fpga.max_lane_rate


def test_the_min_lane_rate_is_the_one_of_the_data_sheets():
    fpga = adijif.xilinx()
    # DS957, F_GTYMIN, and DS959, F_GTYPMIN: 1.2 Gb/s in every column
    for transceiver, lowest in (
        ("GTYE5", 1.2e9),
        ("GTYP", 1.2e9),
        ("GTHE4", 0),
    ):
        fpga.transceiver_type = transceiver
        assert fpga.min_lane_rate == lowest


def _adrv9042_rx(kit, mode, jesd_class, sample_clock):
    sys = adijif.system(
        "adrv9042_rx", "hmc7044", "xilinx", 122.88e6, solver="CPLEX"
    )
    sys.fpga.setup_by_dev_kit_name(kit)
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.converter.sample_clock = sample_clock
    sys.converter.reference_clock = sample_clock
    sys.converter.set_quick_configuration_mode(mode, jesd_class)
    return sys


def test_the_vpk180_ends_at_the_lane_rate_of_its_grade():
    """32.44 Gbps is a rate the -3 reaches. The kit has a -2MP part."""
    skip_solver("CPLEX")
    sys = _adrv9042_rx("vpk180", "M16L4Np16S2", "jesd204c", 491.52e6)
    # 491.52 MSPS * 16 converters * 16 bit * 66 / 64 / 4 lanes
    assert sys.converter.bit_clock == 32.44032e9
    with pytest.raises(Exception, match="32.4403 Gbps.*GTYP.*of 32.0 Gbps"):
        sys.solve()

    sys.fpga.speed_grade = -3
    link = sys.solve()["fpga_ADRV9042_RX"]
    assert link["vco"] == pytest.approx(16.22016e9)


@pytest.mark.parametrize("kit", ["vck190", "vpk180"])
def test_a_lane_rate_below_the_transceiver_is_refused(kit):
    skip_solver("CPLEX")
    sys = _adrv9042_rx(kit, "M2L8Np16S4", "jesd204b", 122.88e6)
    # 122.88 MSPS * 2 converters * 16 bit * 10 / 8 / 8 lanes
    assert sys.converter.bit_clock == 614.4e6
    with pytest.raises(Exception, match="0.6144 Gbps.*below.*of 1.2 Gbps"):
        sys.solve()


@pytest.mark.parametrize(
    "sense, chosen", [("minimize", 1_250_000_000), ("maximize", 25_000_000_000)]
)
def test_a_lane_rate_the_solver_chooses_stays_in_the_limits(
    monkeypatch, sense, chosen
):
    skip_solver("CPLEX")
    fpga = adijif.xilinx(solver="CPLEX")
    fpga.setup_by_dev_kit_name("vck190")
    rate = fpga.model.integer_var(
        domain=(625_000_000, 1_250_000_000, 25_000_000_000, 30_000_000_000),
        name="rate",
    )

    class Done(Exception):
        pass

    def stop(*args):
        raise Done

    # The limits of the lane rate come first, and only they are of interest
    monkeypatch.setattr(fpga, "_check_given_ref_clock", stop)
    with pytest.raises(Done):
        fpga._setup_quad_tile(SimpleNamespace(bit_clock=rate), 125e6)
    fpga.model.add(getattr(fpga.model, sense)(rate))

    assert fpga.model.solve(LogVerbosity="Quiet")[rate] == chosen


def test_unknown_transceiver_type_max_lane_rate_raises():
    fpga = adijif.xilinx()
    fpga.transceiver_type = "GTFAKE9"
    with pytest.raises(Exception, match="[Uu]nknown"):
        _ = fpga.max_lane_rate


def test_out_of_range_lane_rate_rejected_on_gthe4():
    """AD9081 TX mode 0 solves to 23.925 Gbps: beyond GTHE4's 16.375."""
    skip_solver("CPLEX")
    sys = _ad9081_zcu102(mode_tx="0", mode_rx="1.0")
    with pytest.raises(Exception, match="exceeds.*GTHE4.*16\\.375"):
        sys.solve()


def test_in_range_lane_rate_still_solves_on_gthe4():
    """TX mode 4 / RX mode 1.0 (11.9625 Gbps) stays solvable."""
    skip_solver("CPLEX")
    sys = _ad9081_zcu102(mode_tx="4", mode_rx="1.0")
    cfg = sys.solve()
    assert cfg["jesd_dac"]["bit_clock"] == pytest.approx(11.9625e9)
    assert cfg["jesd_adc"]["bit_clock"] == pytest.approx(11.9625e9)


@pytest.mark.parametrize(
    "lane_rate, refused",
    [(math.nextafter(12.5e9, 13e9), False), (12.51e9, True)],
)
def test_a_lane_rate_a_float_step_above_the_ceiling_is_at_it(
    lane_rate, refused
):
    # The ceiling of a GTXE2 is 12.5 Gbps
    sys = adijif.system("ad9081_rx", "hmc7044", "xilinx", 100e6, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zc706")
    sys.converter.clocking_option = "integrated_pll"
    sys.converter.datapath.cddc_decimations = [2] * 4
    sys.converter.datapath.fddc_decimations = [1] * 8
    sys.converter.set_quick_configuration_mode("18.0", "jesd204b")
    sys.converter.sample_clock = lane_rate / 10
    assert sys.converter.bit_clock == lane_rate > 12.5e9
    if not refused:
        sys.initialize()
        return
    with pytest.raises(Exception, match="12.5100 Gbps.*GTXE2.*12.5 Gbps"):
        sys.initialize()
