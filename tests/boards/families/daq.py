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
        # CPLL dividers the driver finds for 500 MHz and 10 Gbps
        # (xilinx_transceiver.c:397-417)
        "fpga_AD9680.n1": 5,
        "fpga_AD9680.n2": 2,
        "fpga_AD9680.m": 1,
        "fpga_AD9680.d": 1,
        # progdiv of the model is lane rate over link clock, 10 Gbps over
        # 250 MHz. It is not the divider in the transceiver: the driver
        # writes RX_PROGDIV_CFG and TX_PROGDIV_CFG 20 on this board, which
        # divides the 5 GHz PLL clock (axi_adxcvr.c:649,679). The link
        # clock is 250 MHz either way.
        "fpga_AD9680.progdiv": 40.0,
        "fpga_AD9144.type": "qpll",
        "fpga_AD9144.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9144.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9144.vco": 10e9,
        "fpga_AD9144.clkout_rate": 2,
        # QPLL dividers (xilinx_transceiver.c:535-564)
        "fpga_AD9144.n": 20,
        "fpga_AD9144.m": 1,
        "fpga_AD9144.d": 1,
        "fpga_AD9144.progdiv": 40.0,
        # The link clock, lane rate / 40. On the board it is the output
        # clock of the transceiver; the model asks the clock chip for it.
        "clock.output_clocks.zcu102_AD9680_device_clk.rate": 250e6,
        "clock.output_clocks.zcu102_AD9144_device_clk.rate": 250e6,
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
        # One QPLL for both directions (xilinx_transceiver.c:535-564)
        "fpga_AD9680.n": 20,
        "fpga_AD9680.m": 1,
        "fpga_AD9680.d": 1,
        "fpga_AD9144.n": 20,
        "fpga_AD9144.m": 1,
        "fpga_AD9144.d": 1,
        "clock.output_clocks.zc706_AD9680_device_clk.rate": 250e6,
        "clock.output_clocks.zc706_AD9144_device_clk.rate": 250e6,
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


def _plain(values):
    return {key: value.value for key, value in values.items()}


def check_daq2_reference_states_what_bring_up_needs():
    zcu102 = boards.reference("daq2", "zcu102")
    zc706 = boards.reference("daq2", "zc706")
    for reference in (zcu102, zc706):
        rx, tx = reference.links
        # Mode 4 of the AD9144 driver table is on line 93; 92 is mode 3
        for key in ("M", "L", "S", "F", "HD", "N", "Np"):
            assert "ad9144.c:93 (mode 4" in tx.jesd[key].cite, key
        text = " ".join(reference.evidence)
        assert "ad9144.c:86-103 mode table" in text
        # The FPGA SYSREF inputs are in the net list of the FMC connector
        assert "projects/daq2/common/daq2_fmc.txt:5-8,12-17" in text
        assert "not from a net list" not in text
        # The link clock, M2 and the SYSREF mode of both converters
        assert "250 MHz" in text and "index.rst:200" in text
        assert "ad9523.c:825-833" in text and "M2" in text
        assert "continuous" in text and ":149" in text and ":188" in text
        # ad9208.c returns before it looks the SYSREF clock up
        assert "ad9208.c:744-745" in text
    # The transceiver PLL dividers the driver computes
    rx, tx = zcu102.links
    assert _plain(rx.fpga) == {"n1": 5, "n2": 2, "m": 1, "d": 1, "vco": 5e9}
    assert _plain(tx.fpga) == {"n": 20, "m": 1, "d": 1, "vco": 10e9}
    for link in zc706.links:
        assert _plain(link.fpga) == {"n": 20, "m": 1, "d": 1, "vco": 10e9}
    # zcu102: the HDL builds the transceivers with another output clock
    # select than the device tree asks for
    conflicts = {conflict.path: conflict for conflict in zcu102.conflicts}
    for link in zcu102.links:
        assert link.out_clk.value == "XCVR_PROGDIV_CLK"
        assert dict(link.out_clk.alt) == {"hdl": "XCVR_REFCLK_DIV2"}
        conflict = conflicts[f"{link.name}.out_clk"]
        assert conflict.chosen == "dt"
        assert "axi_adxcvr.v:60" in conflict.cites["hdl"]
        assert "250 MHz" in conflict.note
    for link in zc706.links:
        assert not link.out_clk.alt
    # zc706: the RX instance cannot program the QPLL
    (conflict,) = zc706.conflicts
    assert "axi_adxcvr.c:942-947" in conflict.note
    assert "daq2_bd.tcl:89" in conflict.note
