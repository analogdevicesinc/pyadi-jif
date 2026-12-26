"""Spot checks of the daq family against Kuiper 2026_R1.

Values of the solved configuration under ``pin="reference"``. Clock
dividers and rates are those of ``adi-daq2.dtsi``; the transceiver PLL of
each link is the one the carrier's device tree selects.
"""

import pytest

from adijif import boards

_DAQ2_COMMON = {
    "clock.vcxo": 125e6,
    "clock.vco": 3e9,
    "clock.m1": 3,
    "clock.n2": 24,
    "clock.r2": 1,
    "clock.output_clocks.AD9680_ref_clk.divider": 1,
    "clock.output_clocks.AD9680_ref_clk.rate": 1e9,
    "clock.output_clocks.AD9144_ref_clk.divider": 1,
    "clock.output_clocks.AD9144_ref_clk.rate": 1e9,
    "clock.output_clocks.AD9680_sysref.divider": 128,
    "clock.output_clocks.AD9680_sysref.rate": 7812500.0,
    "clock.output_clocks.AD9144_sysref.divider": 128,
    "clock.output_clocks.AD9144_sysref.rate": 7812500.0,
    "jesd_AD9680.bit_clock": 10e9,
    "jesd_AD9680.multiframe_clock": 31.25e6,
    "jesd_AD9680.sample_clock": 1e9,
    "jesd_AD9680.M": 2,
    "jesd_AD9680.L": 4,
    "jesd_AD9680.F": 1,
    "jesd_AD9680.S": 1,
    "jesd_AD9680.K": 32,
    "jesd_AD9680.Np": 16,
    "jesd_AD9680.CS": 2,
    "jesd_AD9144.bit_clock": 10e9,
    "jesd_AD9144.multiframe_clock": 31.25e6,
    "jesd_AD9144.sample_clock": 1e9,
    "jesd_AD9144.M": 2,
    "jesd_AD9144.L": 4,
    "jesd_AD9144.F": 1,
    "jesd_AD9144.S": 1,
    "jesd_AD9144.K": 32,
    "jesd_AD9144.Np": 16,
}

SPOT_CHECKS = {
    "zynqmp-zcu102-rev10-fmcdaq2": {
        **_DAQ2_COMMON,
        "clock.output_clocks.zcu102_AD9680_ref_clk.divider": 2,
        "clock.output_clocks.zcu102_AD9680_ref_clk.rate": 500e6,
        "clock.output_clocks.zcu102_AD9144_ref_clk.divider": 2,
        "clock.output_clocks.zcu102_AD9144_ref_clk.rate": 500e6,
        "fpga_AD9680.type": "cpll",
        "fpga_AD9680.sys_clk_select": "XCVR_CPLL",
        "fpga_AD9680.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9680.vco": 5e9,
        "fpga_AD9680.progdiv": 40.0,
        "fpga_AD9144.type": "qpll",
        "fpga_AD9144.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9144.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9144.vco": 10e9,
        "fpga_AD9144.clkout_rate": 2,
        "fpga_AD9144.progdiv": 40.0,
    },
    "zynq-zc706-adv7511-fmcdaq2": {
        **_DAQ2_COMMON,
        "clock.output_clocks.zc706_AD9680_ref_clk.divider": 2,
        "clock.output_clocks.zc706_AD9680_ref_clk.rate": 500e6,
        "clock.output_clocks.zc706_AD9144_ref_clk.divider": 2,
        "clock.output_clocks.zc706_AD9144_ref_clk.rate": 500e6,
        "fpga_AD9680.type": "qpll",
        "fpga_AD9680.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9680.out_clk_select": "XCVR_REFCLK_DIV2",
        "fpga_AD9680.vco": 10e9,
        "fpga_AD9144.type": "qpll",
        "fpga_AD9144.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9144.out_clk_select": "XCVR_REFCLK_DIV2",
        "fpga_AD9144.vco": 10e9,
    },
}


def check_daq2_is_ready():
    for carrier in ("zcu102", "zc706"):
        preset = boards.get_preset("daq2", carrier)
        assert preset.status == "ready"
        assert preset.blockers == ()
        assert preset.variant == "default"
        assert not preset.provisional
        assert preset.reference is boards.reference("daq2", carrier)


def check_daq2_m4_l4_waits_for_its_rates():
    preset = boards.get_preset("daq2", "zcu102", "m4_l4")
    assert preset.status == "blocked"
    assert any("250 MSPS" in text for text in preset.blockers)
    with pytest.raises(boards.BoardNotBuildable) as info:
        boards.build("daq2", "zcu102", "m4_l4")
    assert info.value.name == "daq2/zcu102/m4_l4"
    assert any("250 MSPS" in text for text in info.value.blockers)


def check_daq3_waits_for_the_sysref_generator():
    for carrier in ("zcu102", "zc706"):
        preset = boards.get_preset("daq3", carrier)
        assert preset.status == "blocked"
        assert any("AD9528 SYSREF generator" in t for t in preset.blockers)
        assert any("no design is entered" in t for t in preset.blockers)
        assert any("designs/daq.py" in t for t in preset.blockers)
        with pytest.raises(NotImplementedError):
            boards.solve("daq3", carrier)
