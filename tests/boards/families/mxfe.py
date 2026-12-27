"""Spot checks of the mxfe family against Kuiper 2026_R1.

Values of the solved configuration under ``pin="reference"``, typed in from
the device trees (dividers and rates of the HMC7044 channels, converter
rates, framing) and from the drivers (SYSREF).
"""

from adijif import boards

# zynqmp-zcu102-rev10-ad9081-m8-l4.dts: VCXO 100 MHz, PLL2 3 GHz, DAC 12 GHz
# over 8 and 6, ADC 4 GHz over 4 and 4, modes 9 and 10
_M8_L4 = {
    "clock.vcxo": 100e6,
    "clock.vco": 3e9,
    # Channel 2, DEV_REFCLK
    "clock.output_clocks.AD9081_ref_clk.rate": 250e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 12,
    # Channel 3, DEV_SYSREF. LMFC 10 Gbps / (10 * 4 * 32) = 7.8125 MHz, and
    # the driver halves it twice to get below 2 MHz
    "clock.output_clocks.adc_sysref.rate": 1953125.0,
    "clock.output_clocks.adc_sysref.divider": 1536,
    "clock.output_clocks.dac_sysref.rate": 1953125.0,
    "clock.output_clocks.dac_sysref.divider": 1536,
    # Channel 12, FPGA_REFCLK2
    "clock.output_clocks.zcu102_adc_ref_clk.rate": 500e6,
    "clock.output_clocks.zcu102_adc_ref_clk.divider": 6,
    "clock.output_clocks.zcu102_dac_ref_clk.rate": 500e6,
    "clock.output_clocks.zcu102_dac_ref_clk.divider": 6,
    # Channels 10 and 6, CORE_CLK_RX_ALT and CORE_CLK_TX
    "clock.output_clocks.zcu102_adc_device_clk.rate": 250e6,
    "clock.output_clocks.zcu102_adc_device_clk.divider": 12,
    "clock.output_clocks.zcu102_dac_device_clk.rate": 250e6,
    "clock.output_clocks.zcu102_dac_device_clk.divider": 12,
    "jesd_adc.converter_clock": 4e9,
    "jesd_dac.converter_clock": 12e9,
    "datapath_adc.cddc.decimations": [4, 4, 4, 4],
    "datapath_dac.cduc.interpolation": 8,
    "datapath_dac.fduc.interpolation": 6,
    "jesd_adc.jesd_mode": "10.0",
    "jesd_adc.bit_clock": 10e9,
    "jesd_adc.multiframe_clock": 7812500.0,
    "jesd_adc.sample_clock": 250e6,
    "jesd_adc.M": 8,
    "jesd_adc.L": 4,
    "jesd_adc.F": 4,
    "jesd_adc.S": 1,
    "jesd_adc.K": 32,
    "jesd_adc.Np": 16,
    "jesd_adc.HD": 0,
    "jesd_dac.jesd_mode": "9",
    "jesd_dac.bit_clock": 10e9,
    "jesd_dac.multiframe_clock": 7812500.0,
    "jesd_dac.sample_clock": 250e6,
    "jesd_dac.M": 8,
    "jesd_dac.L": 4,
    "jesd_dac.F": 4,
    "jesd_dac.S": 1,
    "jesd_dac.K": 32,
    "jesd_dac.Np": 16,
    "jesd_dac.HD": 0,
    "fpga_adc.type": "cpll",
    "fpga_adc.sys_clk_select": "XCVR_CPLL",
    "fpga_adc.out_clk_select": "XCVR_REFCLK_DIV2",
    "fpga_adc.vco": 5e9,
    "fpga_dac.type": "qpll",
    "fpga_dac.sys_clk_select": "XCVR_QPLL0",
    "fpga_dac.out_clk_select": "XCVR_REFCLK_DIV2",
    "fpga_dac.vco": 10e9,
}

SPOT_CHECKS = {"zynqmp-zcu102-rev10-ad9081/m8_l4": _M8_L4}


def check_the_first_zcu102_tree_is_the_default_variant():
    preset = boards.get_preset("ad9081_fmca_ebz", "zcu102")
    assert preset.variant == "m8_l4"
    assert preset.status == "ready"
