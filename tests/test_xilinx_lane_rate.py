"""Per-transceiver-type maximum lane (line) rate enforcement."""

import math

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
        # DS957 and DS959: F_GTYMAX, and F_GTYPMAX of the fastest grade
        ("GTYE5", 28.21e9),
        ("GTYP", 32.75e9),
    ):
        fpga.transceiver_type = trx
        assert fpga.max_lane_rate == expected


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
