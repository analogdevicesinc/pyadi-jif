"""Spot checks of the mxfe family against Kuiper 2026_R1.

Values of the solved configuration under ``pin="reference"``, typed in from
the device trees (dividers and rates of the HMC7044 channels, converter
rates, framing) and from the drivers (SYSREF, the dividers of PLL2).
"""

import pytest

import adijif
from adijif import boards

# hmc7044.c:1043-1062: the PLL2 rate over twice the VCXO rate, reduced.
# 3 GHz over 2 * 100 MHz is 15, and over 2 * 122.88 MHz it is 3125 / 256.
_VCXO_122P88 = {"clock.vcxo": 122.88e6, "clock.n2": 3125, "clock.r2": 256}

# adi_ad9081_adc.c:2578-2582: CDDC0 to FDDC0 and 2, CDDC1 to FDDC1 and 3,
# CDDC2 to FDDC4 and 6, CDDC3 to FDDC5 and 7. The trees connect transmit
# channelizer n to DAC n.
_CROSSBARS = {
    "datapath_adc.fddc.source": [1, 2, 1, 2, 3, 4, 3, 4],
    "datapath_dac.cduc.sources": [[1], [2], [3], [4]],
}

# zynqmp-zcu102-rev10-ad9081-m8-l4.dts: VCXO 100 MHz, PLL2 3 GHz, DAC 12 GHz
# over 8 and 6, ADC 4 GHz over 4 and 4, modes 9 and 10
_M8_L4 = {
    **_CROSSBARS,
    "clock.vcxo": 100e6,
    "clock.vco": 3e9,
    "clock.vcxo_doubler": 2,
    "clock.n2": 15,
    "clock.r2": 1,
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
    "datapath_adc.fddc.decimations": [4] * 8,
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

# zynqmp-zcu102-rev10-ad9081-m8-l4-qpllrx.dts: PLL2 2.875 GHz, DAC 6.9 GHz
# over 4 and 6, ADC 2.3 GHz over 2 and 4, both links on the QPLL
_M8_L4_QPLLRX = {
    **_M8_L4,
    "clock.vco": 2875e6,
    # 2875 / 200
    "clock.n2": 115,
    "clock.r2": 8,
    # The comments of the tree say 287.5 MHz (channels 2, 6 and 10) and
    # 575 MHz (channel 12)
    "clock.output_clocks.AD9081_ref_clk.rate": 287.5e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 10,
    # The tree says 1280 and "Recomputed by jesd204-fsm". LMFC 11.5 Gbps /
    # 1280 = 8.984375 MHz, halved three times to get below 2 MHz
    "clock.output_clocks.adc_sysref.rate": 1123046.875,
    "clock.output_clocks.adc_sysref.divider": 2560,
    "clock.output_clocks.dac_sysref.rate": 1123046.875,
    "clock.output_clocks.dac_sysref.divider": 2560,
    "clock.output_clocks.zcu102_adc_ref_clk.rate": 575e6,
    "clock.output_clocks.zcu102_adc_ref_clk.divider": 5,
    "clock.output_clocks.zcu102_dac_ref_clk.rate": 575e6,
    "clock.output_clocks.zcu102_dac_ref_clk.divider": 5,
    "clock.output_clocks.zcu102_adc_device_clk.rate": 287.5e6,
    "clock.output_clocks.zcu102_adc_device_clk.divider": 10,
    "clock.output_clocks.zcu102_dac_device_clk.rate": 287.5e6,
    "clock.output_clocks.zcu102_dac_device_clk.divider": 10,
    "jesd_adc.converter_clock": 2.3e9,
    "jesd_dac.converter_clock": 6.9e9,
    "datapath_adc.cddc.decimations": [2, 2, 2, 2],
    "datapath_dac.cduc.interpolation": 4,
    "jesd_adc.bit_clock": 11.5e9,
    "jesd_adc.multiframe_clock": 8984375.0,
    "jesd_adc.sample_clock": 287.5e6,
    "jesd_dac.bit_clock": 11.5e9,
    "jesd_dac.multiframe_clock": 8984375.0,
    "jesd_dac.sample_clock": 287.5e6,
    "fpga_adc.type": "qpll",
    "fpga_adc.sys_clk_select": "XCVR_QPLL0",
    "fpga_adc.vco": 11.5e9,
    "fpga_dac.vco": 11.5e9,
}

# zynqmp-zcu102-rev10-ad9081-m8-l4-overlay.dts: PLL2 2.88 GHz, DAC 6.912 GHz
# over 8 and 6, ADC 3.456 GHz over 3 and 8, both links on the QPLL
_M8_L4_OVERLAY = {
    **_M8_L4,
    "clock.vco": 2880e6,
    # 2880 / 200
    "clock.n2": 72,
    "clock.r2": 5,
    "clock.output_clocks.AD9081_ref_clk.rate": 288e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 10,
    # The tree says 1536. LMFC 5.76 Gbps / 1280 = 4.5 MHz, halved twice
    "clock.output_clocks.adc_sysref.rate": 1125000.0,
    "clock.output_clocks.adc_sysref.divider": 2560,
    "clock.output_clocks.dac_sysref.rate": 1125000.0,
    "clock.output_clocks.dac_sysref.divider": 2560,
    "clock.output_clocks.zcu102_adc_ref_clk.rate": 288e6,
    "clock.output_clocks.zcu102_adc_ref_clk.divider": 10,
    "clock.output_clocks.zcu102_dac_ref_clk.rate": 288e6,
    "clock.output_clocks.zcu102_dac_ref_clk.divider": 10,
    "clock.output_clocks.zcu102_adc_device_clk.rate": 144e6,
    "clock.output_clocks.zcu102_adc_device_clk.divider": 20,
    "clock.output_clocks.zcu102_dac_device_clk.rate": 144e6,
    "clock.output_clocks.zcu102_dac_device_clk.divider": 20,
    "jesd_adc.converter_clock": 3.456e9,
    "jesd_dac.converter_clock": 6.912e9,
    "datapath_adc.cddc.decimations": [3, 3, 3, 3],
    "datapath_adc.fddc.decimations": [8] * 8,
    "jesd_adc.bit_clock": 5.76e9,
    "jesd_adc.multiframe_clock": 4.5e6,
    "jesd_adc.sample_clock": 144e6,
    "jesd_dac.bit_clock": 5.76e9,
    "jesd_dac.multiframe_clock": 4.5e6,
    "jesd_dac.sample_clock": 144e6,
    "fpga_adc.type": "qpll",
    "fpga_adc.sys_clk_select": "XCVR_QPLL0",
    # QPLL0 of a GTHE4 starts at 9.8 GHz: the lanes run at half its rate
    "fpga_adc.vco": 11.52e9,
    "fpga_dac.vco": 11.52e9,
}

# adi-ad9081-fmc-ebz.dtsi and zynq-zc706-adv7511-ad9081.dts: PLL2 3 GHz, DAC
# 12 GHz over 6 and 8, ADC 4 GHz over 4 and 4, modes 9 and 10. Every channel
# but SYSREF is 250 MHz, and both links are on the QPLL.
_ZC706 = {
    **_CROSSBARS,
    "clock.vcxo": 100e6,
    "clock.vco": 3e9,
    "clock.vcxo_doubler": 2,
    "clock.n2": 15,
    "clock.r2": 1,
    "clock.output_clocks.AD9081_ref_clk.rate": 250e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 12,
    # LMFC 7.8125 MHz, halved twice; the tree says 1536 too
    "clock.output_clocks.adc_sysref.rate": 1953125.0,
    "clock.output_clocks.adc_sysref.divider": 1536,
    "clock.output_clocks.dac_sysref.rate": 1953125.0,
    "clock.output_clocks.dac_sysref.divider": 1536,
    "clock.output_clocks.zc706_adc_ref_clk.rate": 250e6,
    "clock.output_clocks.zc706_adc_ref_clk.divider": 12,
    "clock.output_clocks.zc706_dac_ref_clk.rate": 250e6,
    "clock.output_clocks.zc706_dac_ref_clk.divider": 12,
    "clock.output_clocks.zc706_adc_device_clk.rate": 250e6,
    "clock.output_clocks.zc706_adc_device_clk.divider": 12,
    "clock.output_clocks.zc706_dac_device_clk.rate": 250e6,
    "clock.output_clocks.zc706_dac_device_clk.divider": 12,
    "jesd_adc.converter_clock": 4e9,
    "jesd_dac.converter_clock": 12e9,
    "datapath_adc.cddc.decimations": [4, 4, 4, 4],
    "datapath_adc.fddc.decimations": [4] * 8,
    "datapath_dac.cduc.interpolation": 6,
    "datapath_dac.fduc.interpolation": 8,
    "jesd_adc.jesd_mode": "10.0",
    "jesd_adc.bit_clock": 10e9,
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
    "jesd_dac.sample_clock": 250e6,
    "jesd_dac.M": 8,
    "jesd_dac.L": 4,
    "jesd_dac.F": 4,
    "jesd_dac.S": 1,
    "jesd_dac.K": 32,
    "jesd_dac.Np": 16,
    "jesd_dac.HD": 0,
    "fpga_adc.type": "qpll",
    "fpga_adc.out_clk_select": "XCVR_REFCLK",
    "fpga_adc.vco": 10e9,
    "fpga_dac.type": "qpll",
    "fpga_dac.out_clk_select": "XCVR_REFCLK",
    "fpga_dac.vco": 10e9,
}

# zynqmp-zcu102-rev10-ad9081.dts: PLL2 3 GHz, DAC 12 GHz over 8, ADC 3 GHz
# over 2, modes 17 and 18 at 15 Gbps, both links on the QPLL. The mode table
# has HD = 1 for one octet per frame, and the tree sets 0.
_M4_L8 = {
    **_M8_L4,
    # Channel 2, divider 6
    "clock.output_clocks.AD9081_ref_clk.rate": 500e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 6,
    # The tree says 256. LMFC 15 Gbps / (10 * 32) = 46.875 MHz, halved five
    # times to get below 2 MHz
    "clock.output_clocks.adc_sysref.rate": 1464843.75,
    "clock.output_clocks.adc_sysref.divider": 2048,
    "clock.output_clocks.dac_sysref.rate": 1464843.75,
    "clock.output_clocks.dac_sysref.divider": 2048,
    # Channel 12, divider 4, and channels 10 and 6, divider 8
    "clock.output_clocks.zcu102_adc_ref_clk.rate": 750e6,
    "clock.output_clocks.zcu102_adc_ref_clk.divider": 4,
    "clock.output_clocks.zcu102_dac_ref_clk.rate": 750e6,
    "clock.output_clocks.zcu102_dac_ref_clk.divider": 4,
    "clock.output_clocks.zcu102_adc_device_clk.rate": 375e6,
    "clock.output_clocks.zcu102_adc_device_clk.divider": 8,
    "clock.output_clocks.zcu102_dac_device_clk.rate": 375e6,
    "clock.output_clocks.zcu102_dac_device_clk.divider": 8,
    "jesd_adc.converter_clock": 3e9,
    "datapath_adc.cddc.decimations": [2, 2, 2, 2],
    "datapath_adc.fddc.decimations": [1] * 8,
    "datapath_dac.fduc.interpolation": 1,
    # The tree has two DACs for M = 4
    "datapath_dac.cduc.sources": [[1], [2], [], []],
    "jesd_adc.jesd_mode": "18.0",
    "jesd_dac.jesd_mode": "17",
    **{
        f"jesd_{side}.{key}": value
        for side in ("adc", "dac")
        for key, value in {
            "bit_clock": 15e9,
            "multiframe_clock": 46875000.0,
            "sample_clock": 1.5e9,
            "M": 4,
            "L": 8,
            "F": 1,
            "HD": 0,
        }.items()
    },
    "fpga_adc.type": "qpll",
    "fpga_adc.sys_clk_select": "XCVR_QPLL0",
    "fpga_adc.vco": 15e9,
    "fpga_dac.vco": 15e9,
}

# zynqmp-zcu102-rev10-ad9082-m4-l8.dts: the ADC runs at 6 GHz over 4, channel
# 2 has divider 12, and HD is 1 as in the mode table
_AD9082_M4_L8 = {
    **_M4_L8,
    "clock.output_clocks.AD9081_ref_clk.rate": 250e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 12,
    "jesd_adc.converter_clock": 6e9,
    "datapath_adc.cddc.decimations": [4, 4, 4, 4],
    "jesd_adc.HD": 1,
    "jesd_dac.HD": 1,
}

# zynqmp-zcu102-rev10-ad9081-204b-txmode9-rxmode4.dts: PLL2 2.4 GHz, DAC 4.8
# GHz over 12 and 4, ADC 2.4 GHz over 6 and 16
_204B_TXMODE9_RXMODE4 = {
    **_M8_L4,
    "clock.vco": 2.4e9,
    # 2400 / 200
    "clock.n2": 12,
    # Channel 2, divider 4
    "clock.output_clocks.AD9081_ref_clk.rate": 600e6,
    "clock.output_clocks.AD9081_ref_clk.divider": 4,
    # The tree says 768. LMFC 2 Gbps / (10 * 8 * 32) = 781.25 kHz, and 4 Gbps
    # / (10 * 4 * 32) = 3.125 MHz for the transmit link
    "clock.output_clocks.adc_sysref.rate": 781250.0,
    "clock.output_clocks.adc_sysref.divider": 3072,
    "clock.output_clocks.dac_sysref.rate": 781250.0,
    "clock.output_clocks.dac_sysref.divider": 3072,
    # Channel 12, divider 24
    "clock.output_clocks.zcu102_adc_ref_clk.rate": 100e6,
    "clock.output_clocks.zcu102_adc_ref_clk.divider": 24,
    "clock.output_clocks.zcu102_dac_ref_clk.rate": 100e6,
    "clock.output_clocks.zcu102_dac_ref_clk.divider": 24,
    # Channel 10: 50 MHz in the tree, half of it on 8 octets. Channel 6
    "clock.output_clocks.zcu102_adc_device_clk.rate": 25e6,
    "clock.output_clocks.zcu102_adc_device_clk.divider": 96,
    "clock.output_clocks.zcu102_dac_device_clk.rate": 100e6,
    "clock.output_clocks.zcu102_dac_device_clk.divider": 24,
    "jesd_adc.converter_clock": 2.4e9,
    "jesd_dac.converter_clock": 4.8e9,
    "datapath_adc.cddc.decimations": [6, 6, 6, 6],
    "datapath_adc.fddc.decimations": [16] * 8,
    "datapath_dac.cduc.interpolation": 12,
    "datapath_dac.fduc.interpolation": 4,
    "jesd_adc.jesd_mode": "4.0",
    "jesd_adc.bit_clock": 2e9,
    "jesd_adc.multiframe_clock": 781250.0,
    "jesd_adc.sample_clock": 25e6,
    "jesd_adc.L": 2,
    "jesd_adc.F": 8,
    "jesd_adc.HD": 1,
    "jesd_dac.bit_clock": 4e9,
    "jesd_dac.multiframe_clock": 3125000.0,
    "jesd_dac.sample_clock": 100e6,
    "jesd_dac.HD": 1,
    "fpga_dac.out_clk_select": "XCVR_REFCLK",
    # 100 MHz * 5 * 4 is 2 GHz, and 100 MHz * 160 is 16 GHz
    "fpga_adc.vco": 2e9,
    "fpga_dac.vco": 16e9,
}

# zynq-zc706-adv7511-ad9081-np12.dts: DAC 6 GHz over 6 and 6, ADC 2 GHz over 4
# and 3, modes 4 and 5 with 12-bit samples at 10 Gbps
_ZC706_NP12 = {
    **_ZC706,
    # LMFC 10 Gbps / (10 * 6 * 32) = 5.2083 MHz: an odd number of
    # microhertz, which the driver does not halve
    "clock.output_clocks.adc_sysref.rate": 3e9 / 576,
    "clock.output_clocks.adc_sysref.divider": 576,
    "clock.output_clocks.dac_sysref.rate": 3e9 / 576,
    "clock.output_clocks.dac_sysref.divider": 576,
    # Channels 10 and 6, divider 18: 250 MHz * 4 / 6
    "clock.output_clocks.zc706_adc_device_clk.rate": 3e9 / 18,
    "clock.output_clocks.zc706_adc_device_clk.divider": 18,
    "clock.output_clocks.zc706_dac_device_clk.rate": 3e9 / 18,
    "clock.output_clocks.zc706_dac_device_clk.divider": 18,
    "jesd_adc.converter_clock": 2e9,
    "jesd_dac.converter_clock": 6e9,
    "datapath_adc.fddc.decimations": [3] * 8,
    "datapath_dac.fduc.interpolation": 6,
    "jesd_adc.jesd_mode": "5.0",
    "jesd_dac.jesd_mode": "4",
    **{
        f"jesd_{side}.{key}": value
        for side in ("adc", "dac")
        for key, value in {
            "sample_clock": 2e9 / 12,
            "L": 2,
            "F": 6,
            "Np": 12,
            "HD": 1,
        }.items()
    },
}

# A fixed clock of 1.2 GHz scaled by 10 clocks the converter. Channel 2 of the
# HMC7044 has no consumer, and the other channels are as they were.
_DIRECT_CLOCK = {
    **{
        key: value
        for key, value in _M8_L4.items()
        if not key.startswith("clock.output_clocks.AD9081_ref_clk.")
    },
    "clock_ext_pll_external_clock.output_clocks"
    ".AD9081_ref_clk_from_ext_pll.rate": 12e9,
    "converter.clocking_option": "direct",
}


def _outputs(**clocks):
    """Rate and divider of outputs of the clock chip, by name."""
    return {
        f"clock.output_clocks.{name}.{key}": value
        for name, values in clocks.items()
        for key, value in zip(("rate", "divider"), values, strict=True)
    }


def _framing_204c(link, mode, M, L, F, S, K, rate, lane_rate):
    """Framing and rates of a link with Np = 12 in 64B66B."""
    found = {"jesd_mode": mode, "M": M, "L": L, "F": F, "S": S, "K": K}
    found.update(Np=12, HD=0, sample_clock=rate, bit_clock=lane_rate)
    # 66 bits carry eight octets of the multiblocks a multiframe is made of
    found["multiframe_clock"] = lane_rate * 8 / (66 * F * K)
    return {f"jesd_{link}.{name}": value for name, value in found.items()}


def _versal_links(vco):
    """The transceivers, versal_xcvr_subsystem.tcl:78-81,95-97."""
    return {
        f"fpga_{link}.{name}": value
        for link in ("adc", "dac")
        for name, value in (
            ("type", "lcpll"),
            ("sys_clk_select", "XCVR_LCPLL"),
            ("out_clk_select", "XCVR_PROGDIV_CLK"),
            ("vco", vco),
        )
    }


def _versal_m8_l8(carrier):
    """versal-{vck190,vpk180}-reva-ad9081.dts.

    PLL2 is 3 GHz, the DAC runs at 4 GHz over 2 and 1 and the ADC at 2 GHz
    over 1 and 1, in modes 24 and 26. The tree has 3.90625 MHz on the SYSREF
    channels, which the driver halves once to get below 2 MHz.
    """
    sysref = (1953125.0, 1536)
    outputs = {
        # Channel 2, DEV_REFCLK. The AD9082 model has the same name for it
        "AD9081_ref_clk": (375e6, 8),
        # Channel 3, DEV_SYSREF
        "adc_sysref": sysref,
        "dac_sysref": sysref,
        # Channel 12, FPGA_REFCLK
        f"{carrier}_adc_ref_clk": (375e6, 8),
        f"{carrier}_dac_ref_clk": (375e6, 8),
        # Channels 10 and 6, CORE_CLK_RX and CORE_CLK_TX: "250 = LR/66*4/6"
        f"{carrier}_adc_device_clk": (250e6, 12),
        f"{carrier}_dac_device_clk": (250e6, 12),
    }
    return {
        **_CROSSBARS,
        "clock.vcxo": 100e6,
        "clock.vco": 3e9,
        "clock.vcxo_doubler": 2,
        "clock.n2": 15,
        "clock.r2": 1,
        **_outputs(**outputs),
        "jesd_adc.converter_clock": 2e9,
        "jesd_dac.converter_clock": 4e9,
        "datapath_adc.cddc.decimations": [1] * 4,
        "datapath_adc.fddc.decimations": [1] * 8,
        "datapath_dac.cduc.interpolation": 2,
        "datapath_dac.fduc.interpolation": 1,
        **_framing_204c("adc", "26.0", 8, 8, 3, 2, 256, 2e9, 24.75e9),
        **_framing_204c("dac", "24", 8, 8, 3, 2, 256, 2e9, 24.75e9),
        # 375 MHz * 33, half the lane rate
        **_versal_links(12.375e9),
    }


# versal-vck190-reva-ad9081-204c-txmode23-rxmode25.dts: the clocks of the
# tree it includes. DAC 12 GHz over 6 and 1, ADC 4 GHz over 2 and 1
_TXMODE23_RXMODE25 = {
    **_versal_m8_l8("vck190"),
    "datapath_dac.cduc.sources": [[1], [2], [], []],
    "jesd_adc.converter_clock": 4e9,
    "jesd_dac.converter_clock": 12e9,
    "datapath_adc.cddc.decimations": [2] * 4,
    "datapath_dac.cduc.interpolation": 6,
    **_framing_204c("adc", "25.0", 4, 4, 3, 2, 256, 2e9, 24.75e9),
    **_framing_204c("dac", "23", 4, 4, 3, 2, 256, 2e9, 24.75e9),
}

# versal-vck190-reva-ad9082.dts: the clocks of the AD9081 tree. Both
# converters at 4 GHz without decimation or interpolation. It changes the
# nodes of DAC 0 and 1 and keeps those of DAC 2 and 3, crossbar included
_VCK190_AD9082 = {
    **_versal_m8_l8("vck190"),
    "jesd_adc.converter_clock": 4e9,
    "jesd_dac.converter_clock": 4e9,
    "datapath_dac.cduc.interpolation": 1,
    **_framing_204c("adc", "27.0", 4, 8, 3, 4, 256, 4e9, 24.75e9),
    **_framing_204c("dac", "35", 4, 8, 3, 4, 256, 4e9, 24.75e9),
}


_VERSAL_PLL2_2P88 = {
    "clock.vcxo": 100e6,
    "clock.vco": 2.88e9,
    "clock.vcxo_doubler": 2,
    # 2880 / 200 is 72 / 5
    "clock.n2": 72,
    "clock.r2": 5,
}


def _txmode22_rxmode23():
    """versal-vck190-reva-ad9081-204c-txmode22-rxmode23.dts.

    PLL2 is 2.88 GHz, the DAC runs at 11.52 GHz over 12 and 1 and the ADC at
    3.84 GHz over 4 and 1. Subclass 0, with the SYSREF channels disabled.
    """
    outputs = {
        # Channel 2, DEV_REFCLK: "720 MHz"
        "AD9081_ref_clk": (720e6, 4),
        # Channel 12, FPGA_REFCLK2. make_parameters.txt has 180 MHz
        "vck190_adc_ref_clk": (360e6, 8),
        "vck190_dac_ref_clk": (360e6, 8),
        # Channels 10 and 6, CORE_CLK_RX_ALT and CORE_CLK_TX
        "vck190_adc_device_clk": (120e6, 24),
        "vck190_dac_device_clk": (120e6, 24),
    }
    return {
        **_VERSAL_PLL2_2P88,
        **_outputs(**outputs),
        "jesd_adc.converter_clock": 3.84e9,
        "jesd_dac.converter_clock": 11.52e9,
        "datapath_adc.cddc.decimations": [4] * 4,
        "datapath_adc.fddc.decimations": [1] * 8,
        "datapath_adc.fddc.source": _CROSSBARS["datapath_adc.fddc.source"],
        "datapath_dac.cduc.interpolation": 12,
        "datapath_dac.fduc.interpolation": 1,
        "datapath_dac.cduc.sources": [[1], [], [], []],
        **_framing_204c("adc", "23.1", 2, 2, 6, 4, 128, 960e6, 11.88e9),
        **_framing_204c("dac", "22", 2, 2, 3, 2, 256, 960e6, 11.88e9),
        # 360 MHz * 33
        **_versal_links(11.88e9),
    }


# versal-vpk180-reva-ad9082-m1-l8.dts: PLL2 is 2.88 GHz and both converters
# run at 5.76 GHz without decimation or interpolation, in modes 19 and 21.
# The tree has 3.75 MHz on the SYSREF channels. The LEMC is 5.625 MHz, which
# the driver halves twice to get below 2 MHz
_M1_L8 = {
    **_VERSAL_PLL2_2P88,
    **_outputs(
        # Channel 2, DEV_REFCLK
        AD9081_ref_clk=(180e6, 16),
        # Channel 3, DEV_SYSREF
        adc_sysref=(1.40625e6, 2048),
        dac_sysref=(1.40625e6, 2048),
        # Channel 12, FPGA_REFCLK
        vpk180_adc_ref_clk=(180e6, 16),
        vpk180_dac_ref_clk=(180e6, 16),
        # Channels 10 and 6: 11.88 Gbps / 66
        vpk180_adc_device_clk=(180e6, 16),
        vpk180_dac_device_clk=(180e6, 16),
    ),
    "jesd_adc.converter_clock": 5.76e9,
    "jesd_dac.converter_clock": 5.76e9,
    "datapath_adc.cddc.enabled": [True, False, False, False],
    "datapath_adc.cddc.decimations": [1] * 4,
    "datapath_adc.fddc.decimations": [1] * 8,
    "datapath_dac.cduc.interpolation": 1,
    "datapath_dac.fduc.interpolation": 1,
    "datapath_dac.cduc.sources": [[1], [], [], []],
    # adi_ad9081_device.c:422-462 takes the first set that fits: a VCO of
    # 5.76 GHz * 2, since one ends at 5.8 GHz, and 11.52 GHz / 180 MHz = 64,
    # which 5 and 7 do not divide
    "converter.pll_config.m_vco": 8,
    "converter.pll_config.n_vco": 8,
    "converter.pll_config.r": 1,
    "converter.pll_config.d": 2,
    # 5.76 GSPS * 16 bits * 66 / 64 / 8 lanes, one octet per frame
    **{
        f"jesd_{side}.{key}": value
        for side in ("adc", "dac")
        for key, value in {
            "M": 1,
            "L": 8,
            "F": 1,
            "S": 4,
            "K": 256,
            "Np": 16,
            "HD": 1,
            "sample_clock": 5.76e9,
            "bit_clock": 11.88e9,
            "multiframe_clock": 5.625e6,  # 180 MHz / 32 blocks
        }.items()
    },
    # 180 MHz * 66
    **_versal_links(11.88e9),
}


# versal-vck190-reva-ad9209.dts: PLL2 is 3 GHz, four ADCs at 4 GHz without
# decimation in mode 27, and no transmit side. The tree has 3.90625 MHz on
# the SYSREF channels, which the driver halves once
_AD9209 = {
    "clock.vcxo": 100e6,
    "clock.vco": 3e9,
    "clock.vcxo_doubler": 2,
    "clock.n2": 15,
    "clock.r2": 1,
    **_outputs(
        # Channels 2 and 3, DEV_REFCLK and DEV_SYSREF
        AD9209_ref_clk=(375e6, 8),
        AD9209_sysref=(1953125.0, 1536),
        # Channels 12 and 10, FPGA_REFCLK and CORE_CLK_RX
        vck190_AD9209_ref_clk=(375e6, 8),
        vck190_AD9209_device_clk=(250e6, 12),
    ),
    # adi,dac-frequency-hz is 12 GHz, three times the ADC clock and 32 times
    # the 375 MHz of DEV_REFCLK. 5 and 7 do not divide 32 and 8 does
    # (adi_ad9081_device.c:422-462,638-660)
    "converter_AD9209.clocking_option": "integrated_pll",
    "converter_AD9209.l": 3,
    "converter_AD9209.pll_config": {"m_vco": 8, "n_vco": 4, "r": 1, "d": 1},
    "datapath_AD9209.cddc.enabled": [True, True, False, False],
    "datapath_AD9209.cddc.decimations": [1] * 4,
    "datapath_AD9209.fddc.enabled": [True, True] + [False] * 6,
    "datapath_AD9209.fddc.decimations": [1] * 8,
    "datapath_AD9209.fddc.source": _CROSSBARS["datapath_adc.fddc.source"],
    "jesd_AD9209.converter_clock": 4e9,
    **_framing_204c("AD9209", "27.0", 4, 8, 3, 4, 256, 4e9, 24.75e9),
    "fpga_AD9209.type": "lcpll",
    "fpga_AD9209.sys_clk_select": "XCVR_LCPLL",
    "fpga_AD9209.out_clk_select": "XCVR_PROGDIV_CLK",
    # 375 MHz * 33, half the lane rate
    "fpga_AD9209.vco": 12.375e9,
}

# zynqmp-zcu102-rev10-ad9081-204c-txmode0-rxmode1.dts: PLL2 is 2.9 GHz, the
# DAC runs at 5.8 GHz over 12 and 4 and the ADC at 2.9 GHz over 6 and 8, one
# lane each way in modes 0 and 1. The LEMC of the receive link is 944 kHz:
# 5.98125 Gbps * 8 / (66 * 12 * 64), and the tree has 3.776 MHz on the SYSREF
# channels, which the driver halves until it divides both
_204C_TXMODE0_RXMODE1 = {
    **_CROSSBARS,
    "clock.vcxo": 100e6,
    "clock.vco": 2.9e9,
    "clock.vcxo_doubler": 2,
    # 2900 / 200 is 29 / 2
    "clock.n2": 29,
    "clock.r2": 2,
    **_outputs(
        # Channel 2, DEV_REFCLK
        AD9081_ref_clk=(725e6, 4),
        # Channel 3, DEV_SYSREF
        adc_sysref=(2.9e9 / 3072, 3072),
        dac_sysref=(2.9e9 / 3072, 3072),
        # Channel 12, FPGA_REFCLK2
        zcu102_adc_ref_clk=(181.25e6, 16),
        zcu102_dac_ref_clk=(181.25e6, 16),
        # Channels 10 and 6: a sample per clock, 2.9 GHz / 48 and / 24
        zcu102_adc_device_clk=(2.9e9 / 48, 48),
        zcu102_dac_device_clk=(2.9e9 / 24, 24),
    ),
    "jesd_adc.converter_clock": 2.9e9,
    "jesd_dac.converter_clock": 5.8e9,
    "datapath_adc.cddc.decimations": [6] * 4,
    "datapath_adc.fddc.decimations": [8] * 8,
    "datapath_dac.cduc.interpolation": 12,
    "datapath_dac.fduc.interpolation": 4,
    **_framing_204c("adc", "1.0", 8, 1, 12, 1, 64, 2.9e9 / 48, 5.98125e9),
    **_framing_204c("dac", "0", 8, 1, 12, 1, 64, 2.9e9 / 24, 11.9625e9),
    # adi,high-density of the tree. The mode table has 0
    "jesd_adc.HD": 1,
    "jesd_dac.HD": 1,
    # One lane rate is twice the other, and the part has one SERDES PLL
    "converter.pll_config.serdes_pll_div": 2,
    "fpga_adc.sys_clk_select": "XCVR_QPLL0",
    "fpga_dac.sys_clk_select": "XCVR_QPLL0",
    "fpga_adc.out_clk_select": "XCVR_PROGDIV_CLK",
    "fpga_dac.out_clk_select": "XCVR_PROGDIV_CLK",
    # 181.25 MHz * 66
    "fpga_adc.vco": 11.9625e9,
    "fpga_dac.vco": 11.9625e9,
}


SPOT_CHECKS = {
    "zynqmp-zcu102-rev10-ad9081/m8_l4": _M8_L4,
    # Boards with the 122.88 MHz VCXO
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_vcxo122p88": {
        **_M8_L4,
        **_VCXO_122P88,
    },
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_tdd": _M8_L4,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_qpllrx": _M8_L4_QPLLRX,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_overlay": _M8_L4_OVERLAY,
    "zynqmp-zcu102-rev10-ad9081/m4_l8": _M4_L8,
    "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4": _204B_TXMODE9_RXMODE4,
    "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1": _204C_TXMODE0_RXMODE1,
    "zynq-zc706-adv7511-ad9081": _ZC706,
    "zynq-zc706-adv7511-ad9081/np12": _ZC706_NP12,
    "zynqmp-zcu102-rev10-ad9082-m4-l8": _AD9082_M4_L8,
    # zynq-zc706-adv7511-ad9082.dts changes the part only
    "zynq-zc706-adv7511-ad9082": _ZC706,
    # Stingray includes the m8_l4_tdd tree and sets the VCXO
    "zynqmp-zcu102-rev10-stingray": {**_M8_L4, **_VCXO_122P88},
    "zynqmp-zcu102-rev10-stingray/vcxo100": _M8_L4,
    "zynqmp-zcu102-rev10-stingray/direct-clk": {
        **_DIRECT_CLOCK,
        **_VCXO_122P88,
    },
    "zynqmp-zcu102-rev10-stingray/vcxo100-direct-clk": _DIRECT_CLOCK,
    "versal-vck190-reva-ad9081": _versal_m8_l8("vck190"),
    "versal-vpk180-reva-ad9081": _versal_m8_l8("vpk180"),
    # versal-vpk180-reva-ad9082.dts changes the part only
    "versal-vpk180-reva-ad9082": _versal_m8_l8("vpk180"),
    "versal-vck190-reva-ad9081-204c-txmode22-rxmode23": _txmode22_rxmode23(),
    "versal-vck190-reva-ad9081-204c-txmode23-rxmode25": _TXMODE23_RXMODE25,
    "versal-vck190-reva-ad9082": _VCK190_AD9082,
    # versal-vck190-reva-ad9082-204c-txmode22-rxmode23.dts changes the part
    # only
    "versal-vck190-reva-ad9082-204c-txmode22-rxmode23": _txmode22_rxmode23(),
    "versal-vpk180-reva-ad9082/m1_l8": _M1_L8,
    "versal-vck190-reva-ad9209": _AD9209,
}


def _dividers(link, d=1, **feedback):
    """Dividers of the PLL of one link. M is 1 on every board."""
    values = {"m": 1, "d": d, **feedback}
    return {f"fpga_{link}.{key}": value for key, value in values.items()}


def _both(**dividers):
    return {**_dividers("adc", **dividers), **_dividers("dac", **dividers)}


# What the transceiver driver programs (xilinx_transceiver.c:397-417 for a
# CPLL, N1 5 before 4 and N2 from 5 down, and :535-564 for a QPLL, N from the
# bottom of its table). The lane rate is VCO * 2 / D for a CPLL and VCO / D
# for a QPLL.
# 500 MHz * 5 * 2 = 5 GHz and 500 MHz * 20 = 10 GHz, both 10 Gbps
_CPLL_AND_QPLL = {**_dividers("adc", n1=5, n2=2), **_dividers("dac", n=20)}
_DRIVER_DIVIDERS = {
    "zynqmp-zcu102-rev10-ad9081/m8_l4": _CPLL_AND_QPLL,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_vcxo122p88": _CPLL_AND_QPLL,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_tdd": _CPLL_AND_QPLL,
    # 575 MHz * 20 = 11.5 GHz
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_qpllrx": _both(n=20),
    # 288 MHz * 40 / 2 = 5.76 Gbps
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_overlay": _both(n=40, d=2),
    # 750 MHz * 20 = 15 GHz
    "zynqmp-zcu102-rev10-ad9081/m4_l8": _both(n=20),
    # 100 MHz * 5 * 4 * 2 / 2 = 2 Gbps and 100 MHz * 160 / 4 = 4 Gbps
    "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4": {
        **_dividers("adc", n1=5, n2=4, d=2),
        **_dividers("dac", n=160, d=4),
    },
    # 181.25 MHz * 66 = 11.9625 GHz, and 5.98125 Gbps is half of it
    "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1": {
        **_dividers("adc", n=66, d=2),
        **_dividers("dac", n=66),
    },
    # 250 MHz * 40 = 10 GHz
    "zynq-zc706-adv7511-ad9081": _both(n=40),
    "zynq-zc706-adv7511-ad9081/np12": _both(n=40),
    "zynqmp-zcu102-rev10-ad9082-m4-l8": _both(n=20),
    "zynq-zc706-adv7511-ad9082": _both(n=40),
    "zynqmp-zcu102-rev10-stingray": _CPLL_AND_QPLL,
    "zynqmp-zcu102-rev10-stingray/vcxo100": _CPLL_AND_QPLL,
    "zynqmp-zcu102-rev10-stingray/direct-clk": _CPLL_AND_QPLL,
    "zynqmp-zcu102-rev10-stingray/vcxo100-direct-clk": _CPLL_AND_QPLL,
}


def _on_chip(r, d, m_vco, n_vco):
    """Dividers of the on-chip PLL of a converter with both sides."""
    found = {"r": r, "d": d, "m_vco": m_vco, "n_vco": n_vco}
    return {f"converter.pll_config.{key}": found[key] for key in found}


# What the converter driver programs (adi_ad9081_device.c:426-462): R from 1
# up, then D from 1 up with a VCO of 5.8 to 12 GHz, then the first of 5, 7, 8
# and 11 that divides VCO / device clock.
# 250 MHz * 48 = 12 GHz
_250M_TO_12G = _on_chip(1, 1, 8, 6)
# 375 MHz * 32 = 12 GHz, three times the DAC clock of 4 GHz. With 1 and 2 the
# VCO is at 4 and 8 GHz: 4 is too low, and 8 GHz is not a whole multiple
_375M_TO_4G = _on_chip(1, 3, 8, 4)
_ON_CHIP_DIVIDERS = {
    "zynqmp-zcu102-rev10-ad9081/m8_l4": _250M_TO_12G,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_vcxo122p88": _250M_TO_12G,
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_tdd": _250M_TO_12G,
    # 287.5 MHz * 24 = 6.9 GHz
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_qpllrx": _on_chip(1, 1, 8, 3),
    # 288 MHz * 24 = 6.912 GHz
    "zynqmp-zcu102-rev10-ad9081/m8_l4/m8_l4_overlay": _on_chip(1, 1, 8, 3),
    # 500 MHz * 24 = 12 GHz
    "zynqmp-zcu102-rev10-ad9081/m4_l8": _on_chip(1, 1, 8, 3),
    # 600 MHz * 16 = 9.6 GHz, twice 4.8 GHz
    "zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4": _on_chip(1, 2, 8, 2),
    # 725 MHz * 16 = 11.6 GHz, twice 5.8 GHz. 5.8 GHz itself is in the range,
    # and 8 times the device clock, which leaves a second factor of 1
    "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1": _on_chip(1, 2, 8, 2),
    "zynq-zc706-adv7511-ad9081": _250M_TO_12G,
    # 250 MHz * 24 = 6 GHz. Twice that fits as well and comes later
    "zynq-zc706-adv7511-ad9081/np12": _on_chip(1, 1, 8, 3),
    "zynqmp-zcu102-rev10-ad9082-m4-l8": _250M_TO_12G,
    "zynq-zc706-adv7511-ad9082": _250M_TO_12G,
    "zynqmp-zcu102-rev10-stingray": _250M_TO_12G,
    "zynqmp-zcu102-rev10-stingray/vcxo100": _250M_TO_12G,
    "versal-vck190-reva-ad9081": _375M_TO_4G,
    "versal-vpk180-reva-ad9081": _375M_TO_4G,
    "versal-vpk180-reva-ad9082": _375M_TO_4G,
    "versal-vck190-reva-ad9082": _375M_TO_4G,
    # 720 MHz * 16 = 11.52 GHz
    "versal-vck190-reva-ad9081-204c-txmode22-rxmode23": _on_chip(1, 1, 8, 2),
    "versal-vck190-reva-ad9082-204c-txmode22-rxmode23": _on_chip(1, 1, 8, 2),
    # 375 MHz * 32 = 12 GHz
    "versal-vck190-reva-ad9081-204c-txmode23-rxmode25": _on_chip(1, 1, 8, 4),
}

SPOT_CHECKS = {
    boot_dir: {
        **values,
        # No driver and no HDL file has the dividers of a Versal transceiver
        **({} if boot_dir.startswith("versal") else _DRIVER_DIVIDERS[boot_dir]),
        **_ON_CHIP_DIVIDERS.get(boot_dir, {}),
    }
    for boot_dir, values in SPOT_CHECKS.items()
}
assert set(SPOT_CHECKS) - set(_ON_CHIP_DIVIDERS) == {
    # Without the PLL
    "zynqmp-zcu102-rev10-stingray/direct-clk",
    "zynqmp-zcu102-rev10-stingray/vcxo100-direct-clk",
    # Typed with their other values
    "versal-vpk180-reva-ad9082/m1_l8",
    "versal-vck190-reva-ad9209",
}


def check_the_first_zcu102_tree_is_the_default_variant():
    preset = boards.get_preset("ad9081_fmca_ebz", "zcu102")
    assert preset.variant == "m8_l4"
    assert preset.status == "ready"


def check_a_bitstream_at_another_lane_rate_says_so():
    # The five m8_l4 trees share one BOOT.BIN, built for 10 Gbps
    for variant, rate in (("m8_l4_qpllrx", 11.5e9), ("m8_l4_overlay", 5.76e9)):
        reference = boards.reference("ad9081_fmca_ebz", "zcu102", variant)
        conflicts = {item.path: item for item in reference.conflicts}
        for link in reference.links:
            assert link.lane_rate_hz.value == rate
            assert dict(link.lane_rate_hz.alt) == {"hdl": 10e9}
            assert conflicts[f"{link.name}.lane_rate_hz"].chosen == "runtime"


def check_sysref_is_the_rate_the_driver_leaves():
    # Dividers of DEV_SYSREF and FPGA_SYSREF in the tree
    for variant, in_tree in (("m8_l4_qpllrx", 1280), ("m8_l4_overlay", 1536)):
        reference = boards.reference("ad9081_fmca_ebz", "zcu102", variant)
        outputs = {output.label: output for output in reference.outputs}
        for label in ("DEV_SYSREF", "FPGA_SYSREF"):
            divider = outputs[label].divider
            assert divider.source == "runtime"
            assert divider.value == 2560
            assert dict(divider.alt) == {"dt": in_tree}


def check_hd_is_what_the_trees_set():
    # adi,high-density of the TX and of the RX link, and what the mode table
    # has for the framing: 1 for one octet per frame, else 0
    for board, carrier, variant, tree, table, ready in (
        ("ad9081_fmca_ebz", "zcu102", "m4_l8", 0, 1, True),
        ("ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4", 1, 0, True),
        ("ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1", 1, 0, True),
        ("ad9081_fmca_ebz", "zc706", "np12", 1, 0, True),
        ("ad9082_fmca_ebz", "zcu102", "m4_l8", 1, 1, True),
        ("ad9082_fmca_ebz", "vpk180", "m1_l8", 1, 1, True),
        ("ad9081_fmca_ebz", "zcu102", "m8_l4", 0, 0, True),
    ):
        preset = boards.get_preset(board, carrier, variant)
        assert (preset.status == "ready") == ready
        assert not any("(HD)" in text for text in preset.blockers)
        for link in preset.reference.links:
            hd = link.jesd["HD"]
            assert (hd.value, hd.source) == (tree, "dt"), variant
        found = {
            item.key: item.value
            for item in preset.design.deviations
            if item.key.endswith(".jesd.HD")
        }
        differs = {"rx.jesd.HD": tree, "tx.jesd.HD": tree}
        assert found == (differs if tree != table else {}), variant


def check_the_crossbars_and_the_pll2_dividers():
    # For the entries that are not solved too, which have no spot checks
    #
    # adi_ad9081_adc.c:2578-2582: CDDC0 to FDDC0 and 2, CDDC1 to FDDC1 and
    # 3, CDDC2 to FDDC4 and 6, CDDC3 to FDDC5 and 7. The trees connect
    # transmit channelizer n to DAC n and have two DACs for M = 4, and one
    # for M = 2 and 1. The AD9082 tree on vck190 has M = 4 and keeps the
    # four DACs of the AD9081 tree it includes.
    # hmc7044.c:1043-1062: N2 / R2 is the PLL2 rate over twice the VCXO rate.
    four, two = ((1,), (2,), (3,), (4,)), ((1,), (2,), (), ())
    one = ((1,), (), (), ())
    for place, sources, n2, r2 in (
        (("ad9081_fmca_ebz", "zcu102", "m8_l4"), four, 15, 1),
        (("ad9081_fmca_ebz", "zcu102", "m8_l4_tdd"), four, 15, 1),
        (("ad9081_fmca_ebz", "zcu102", "m8_l4_vcxo122p88"), four, 3125, 256),
        (("ad9081_fmca_ebz", "zcu102", "m8_l4_qpllrx"), four, 115, 8),
        (("ad9081_fmca_ebz", "zcu102", "m8_l4_overlay"), four, 72, 5),
        (("ad9081_fmca_ebz", "zcu102", "m4_l8"), two, 15, 1),
        (("ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4"), four, 12, 1),
        (("ad9081_fmca_ebz", "zc706", "default"), four, 15, 1),
        (("ad9081_fmca_ebz", "zc706", "np12"), four, 15, 1),
        (("ad9082_fmca_ebz", "zcu102", "m4_l8"), two, 15, 1),
        (("ad9082_fmca_ebz", "zc706", "default"), four, 15, 1),
        (("stingray", "zcu102", "default"), four, 3125, 256),
        (("stingray", "zcu102", "vcxo100"), four, 15, 1),
        (("stingray", "zcu102", "direct_clk"), four, 3125, 256),
        (("stingray", "zcu102", "vcxo100_direct_clk"), four, 15, 1),
        # 2900 / 200, 3000 / 200 and 2880 / 200
        (("ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1"), four, 29, 2),
        (("ad9081_fmca_ebz", "vck190", "default"), four, 15, 1),
        (("ad9081_fmca_ebz", "vck190", "204c_txmode22_rxmode23"), one, 72, 5),
        (("ad9081_fmca_ebz", "vck190", "204c_txmode23_rxmode25"), two, 15, 1),
        (("ad9081_fmca_ebz", "vpk180", "default"), four, 15, 1),
        (("ad9082_fmca_ebz", "vck190", "default"), four, 15, 1),
        (("ad9082_fmca_ebz", "vck190", "204c_txmode22_rxmode23"), one, 72, 5),
        (("ad9082_fmca_ebz", "vpk180", "default"), four, 15, 1),
        (("ad9082_fmca_ebz", "vpk180", "m1_l8"), one, 72, 5),
        (("ad9209_fmca_ebz", "vck190", "default"), None, 15, 1),
    ):
        reference = boards.reference(*place)
        by_name = {link.name: link.converter for link in reference.links}
        rx = by_name.pop("rx")
        assert rx["fddc.source"].value == (1, 2, 1, 2, 3, 4, 3, 4), place
        if sources is None:
            # The AD9209 has no transmit side
            assert not by_name, place
        else:
            assert by_name["tx"]["cduc.sources"].value == sources, place
        clock = {key: value.value for key, value in reference.clock.items()}
        found = (clock["vcxo_doubler"], clock["n2"], clock["r2"])
        assert found == (2, n2, r2), place


def check_the_factors_of_the_other_entries():
    # No spot check covers an entry that is not solved. Main data paths,
    # then channelizers, as the trees have them.
    for board, carrier, variant, rx, tx in (
        ("ad9081_fmca_ebz", "zcu102", "m4_l8", (2, 1), (8, 1)),
        ("ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4", (6, 16), (12, 4)),
        ("ad9081_fmca_ebz", "zc706", "np12", (4, 3), (6, 6)),
        ("ad9082_fmca_ebz", "zcu102", "m4_l8", (4, 1), (8, 1)),
        ("ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1", (6, 8), (12, 4)),
        ("ad9081_fmca_ebz", "vck190", "default", (1, 1), (2, 1)),
        (
            "ad9081_fmca_ebz",
            "vck190",
            "204c_txmode22_rxmode23",
            (4, 1),
            (12, 1),
        ),
        ("ad9081_fmca_ebz", "vck190", "204c_txmode23_rxmode25", (2, 1), (6, 1)),
        ("ad9081_fmca_ebz", "vpk180", "default", (1, 1), (2, 1)),
        ("ad9082_fmca_ebz", "vck190", "default", (1, 1), (1, 1)),
        (
            "ad9082_fmca_ebz",
            "vck190",
            "204c_txmode22_rxmode23",
            (4, 1),
            (12, 1),
        ),
        ("ad9082_fmca_ebz", "vpk180", "default", (1, 1), (2, 1)),
        ("ad9082_fmca_ebz", "vpk180", "m1_l8", (1, 1), (1, 1)),
        ("ad9209_fmca_ebz", "vck190", "default", (1, 1), None),
        ("stingray", "zcu102", "direct_clk", (4, 4), (8, 6)),
        ("stingray", "zcu102", "vcxo100_direct_clk", (4, 4), (8, 6)),
    ):
        preset = boards.get_preset(board, carrier, variant)
        by_name = {link.name: link.datapath for link in preset.design.links}
        assert by_name["rx"]["cddc_decimations"] == (rx[0],) * 4
        assert by_name["rx"]["fddc_decimations"] == (rx[1],) * 8
        if tx is None:
            assert "tx" not in by_name
            continue
        assert by_name["tx"]["cduc_interpolation"] == tx[0]
        assert by_name["tx"]["fduc_interpolation"] == tx[1]


def check_the_links_of_the_204c_entries():
    # M, L, F, S, K, Np of the trees, the sample rate and the lane rate
    m8 = (8, 8, 3, 2, 256, 12)
    m4 = (4, 8, 3, 4, 256, 12)
    m1 = (1, 8, 1, 4, 256, 16)
    one_lane = (8, 1, 12, 1, 64, 12)
    m4_l4 = (4, 4, 3, 2, 256, 12)
    m2 = {"rx": (2, 2, 6, 4, 128, 12), "tx": (2, 2, 3, 2, 256, 12)}
    for boot_dir, framing, rate, lane_rate in (
        ("versal-vck190-reva-ad9081", m8, 2e9, 24.75e9),
        ("versal-vpk180-reva-ad9081", m8, 2e9, 24.75e9),
        ("versal-vpk180-reva-ad9082", m8, 2e9, 24.75e9),
        ("versal-vck190-reva-ad9082", m4, 4e9, 24.75e9),
        ("versal-vck190-reva-ad9209", m4, 4e9, 24.75e9),
        (
            "versal-vck190-reva-ad9081-204c-txmode23-rxmode25",
            m4_l4,
            2e9,
            24.75e9,
        ),
        (
            "versal-vck190-reva-ad9081-204c-txmode22-rxmode23",
            m2,
            960e6,
            11.88e9,
        ),
        (
            "versal-vck190-reva-ad9082-204c-txmode22-rxmode23",
            m2,
            960e6,
            11.88e9,
        ),
        ("versal-vpk180-reva-ad9082/m1_l8", m1, 5.76e9, 11.88e9),
        (
            "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1",
            one_lane,
            # 2.9 GHz / 48, and 5.8 GHz / 48
            {"rx": 2.9e9 / 48, "tx": 5.8e9 / 48},
            {"rx": 5.98125e9, "tx": 11.9625e9},
        ),
    ):
        preset = boards.from_kuiper(boot_dir)
        for link in preset.reference.links:

            def of(value, name=link.name):
                return value[name] if isinstance(value, dict) else value

            found = tuple(
                link.jesd[key].value for key in ("M", "L", "F", "S", "K", "Np")
            )
            assert found == of(framing), (boot_dir, link.name)
            assert link.jesd["N"].value == found[-1]
            assert link.jesd["CS"].value == 0
            assert link.jesd["jesd_class"].value == "jesd204c"
            assert abs(link.sample_rate_hz.value - of(rate)) < 1
            assert link.lane_rate_hz.value == of(lane_rate)


def check_the_dividers_of_the_204c_entry_on_zcu102():
    # 181.25 MHz * 66 = 11.9625 GHz: the transmit lane rate, and twice that
    # of the receive link
    preset = boards.get_preset(
        "ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1"
    )
    for link, d in (("rx", 2), ("tx", 1)):
        (ref,) = (r for r in preset.reference.links if r.name == link)
        (design,) = (r for r in preset.design.links if r.name == link)
        found = {name: value.value for name, value in ref.fpga.items()}
        assert found == {"m": 1, "n": 66, "d": d, "vco": 11.9625e9}
        assert design.xcvr_pll_dividers == {"m": 1, "n": 66}


def check_only_the_entry_that_needs_it_goes_below_6_gbps():
    # The data sheet of the part starts JESD204C at 6 Gbps
    found = {}
    for entry in boards.kuiper_entries():
        design = boards.from_kuiper(entry.boot_dir).design
        for item in design.deviations if design else ():
            if item.key.endswith(".bit_clock_min"):
                found[entry.boot_dir, item.key] = item.value
    boot_dir = "zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1"
    assert found == {(boot_dir, "rx.bit_clock_min"): 5.98125e9}
    system = boards.build_preset(boards.from_kuiper(boot_dir))
    part = system.converter
    assert part.adc.bit_clock_min == 5.98125e9
    for other in (part.dac, adijif.ad9081_rx, adijif.ad9081().adc):
        assert other.bit_clock_min_available["jesd204c"] == 6e9


def check_the_clocks_of_the_204c_entries():
    # Divider by HMC7044 channel, as the driver leaves it. SYSREF: 24.75 Gbps
    # * 8 / (66 * 3 * 256) = 3.90625 MHz, halved once; 11.88 Gbps * 8 / (66
    # * 256) = 5.625 MHz, halved twice; 5.98125 Gbps * 8 / (66 * 12 * 64) =
    # 944 kHz.
    default = {0: 8, 2: 8, 3: 1536, 6: 12, 8: 4, 10: 12, 12: 8, 13: 1536}
    subclass0 = {0: 48, 2: 4, 3: 768, 6: 24, 8: 64, 10: 24, 12: 8, 13: 768}
    ad9209 = {0: 8, 2: 8, 3: 1536, 8: 8, 10: 12, 12: 8, 13: 1536}
    m1_l8 = {0: 16, 2: 16, 3: 2048, 6: 16, 8: 16, 10: 16, 12: 16, 13: 2048}
    zcu102 = {0: 48, 2: 4, 3: 3072, 6: 24, 8: 8, 10: 48, 12: 16, 13: 3072}
    vck190 = "versal-vck190-reva"
    for boot_dir, pll2, dividers in (
        (f"{vck190}-ad9081", 3e9, default),
        (f"{vck190}-ad9082", 3e9, default),
        (f"{vck190}-ad9081-204c-txmode23-rxmode25", 3e9, default),
        ("versal-vpk180-reva-ad9081", 3e9, default),
        ("versal-vpk180-reva-ad9082", 3e9, default),
        (f"{vck190}-ad9081-204c-txmode22-rxmode23", 2.88e9, subclass0),
        (f"{vck190}-ad9082-204c-txmode22-rxmode23", 2.88e9, subclass0),
        (f"{vck190}-ad9209", 3e9, ad9209),
        ("versal-vpk180-reva-ad9082/m1_l8", 2.88e9, m1_l8),
        ("zynqmp-zcu102-rev10-ad9081/204c_txmode0_rxmode1", 2.9e9, zcu102),
    ):
        reference = boards.from_kuiper(boot_dir).reference
        assert reference.clock["vco"].value == pll2
        assert reference.clock["vcxo"].value == 100e6
        found = {out.channel: out.divider.value for out in reference.outputs}
        assert found == dividers, boot_dir
        # adi,disable
        off = {out.channel for out in reference.outputs if not out.enabled}
        assert off == ({3, 8, 13} if dividers is subclass0 else set())
        # No output of an entry in subclass 0 is a SYSREF of the model
        roles = {role for out in reference.outputs for role in out.roles}
        sysref = any(role.endswith("sysref") for role in roles)
        assert sysref == (dividers is not subclass0)


def check_a_reference_the_bitstream_cannot_use_says_so():
    # The bitstream of txmode22-rxmode23 has N / M = 66: 180 MHz * 66 is the
    # VCO for 11.88 Gbps. 360 MHz * 66 is 23.76 GHz, and the LCPLL ends at
    # 16.375 GHz
    for part in ("ad9081", "ad9082"):
        solution = boards.solve(
            f"{part}_fmca_ebz", "vck190", "204c_txmode22_rxmode23"
        )
        path = "outputs.FPGA_REFCLK2.rate_hz"
        (note,) = (
            item.note for item in solution.report.conflicts if item.path == path
        )
        for number in ("180 MHz * 66", "23.76 GHz", "16.375 GHz"):
            assert number in note
        assert "do not run together" in note
        # Either side can end it: 2.88 GHz / 16 = 180 MHz
        assert "REF_CLK_RATE=360" in note and "divider of 16" in note
        # The note is about the release and holds at both pin levels
        assert "preset" not in note
        for name in ("rx", "tx"):
            row = solution.report.row(f"{name}.fpga.n")
            assert (row.actual, row.verdict) == (33, "not_stated")
            assert "n / m is 66 in its bitstream" in row.expected
        lines = str(solution.report).splitlines()
        assert f"conflict     {path}: dt 360000000.0, hdl 180000000.0" in [
            line.partition(". Used")[0] for line in lines
        ]
        # What the solve does with the 360 MHz of the tree
        for link in solution.system.board.preset.reference.links:
            cite = link.fpga["sdm_data"].cite
            assert "360 MHz * 33" in cite and "180 MHz * 66" in cite


def check_a_lane_rate_below_the_data_sheet_is_in_the_report():
    # 5.98125 Gbps, and the AD9081 has 6 Gbps as lowest rate of JESD204C
    for pin in ("reference", "topology"):
        report = boards.solve(
            "ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1", pin=pin
        ).report
        reasons = {item.key: item for item in report.deviations}
        assert reasons["rx.bit_clock_min"].value == 5.98125e9
        assert "deviation    rx.bit_clock_min = 5981250000: " in str(report)
    # The same links at 3 GSPS run at 6.1875 Gbps, which the part is made for
    preset = boards.get_preset(
        "ad9081_fmca_ebz", "zcu102", "204c_txmode0_rxmode1"
    )
    rates = {
        f"{link.name}.sample_rate": link.sample_rate_hz * 3 / 2.9
        for link in preset.design.links
    }
    report = boards.solve_preset(preset, pin="topology", overrides=rates).report
    assert report.row("rx.lane_rate_hz").actual == pytest.approx(6.1875e9)
    assert "rx.bit_clock_min" not in {item.key for item in report.deviations}


def check_the_report_lists_the_deviations_of_the_solution():
    def solve(name, overrides):
        """Report of a free solve, and the keys of its deviations."""
        report = boards.solve(*name, pin="topology", overrides=overrides).report
        return report, {item.key for item in report.deviations}

    # The release has HD = 0 and the mode table 1
    name, key = ("ad9081_fmca_ebz", "zcu102", "m4_l8"), "rx.jesd.HD"
    for override, listed in (
        ({}, True),
        ({"HD": 0}, True),
        ({"M": 4}, True),
        ({"HD": 1}, False),
        ({"HD": None}, False),
    ):
        overrides = {"rx.jesd": override} if override else {}
        report, found = solve(name, overrides)
        assert (key in found) is listed, override
        verdict = "design" if listed else "overridden"
        assert report.row(key).verdict == verdict

    # The rule is off, whoever says so
    name = ("ad9081_fmca_ebz", "vck190", "204c_txmode22_rxmode23")
    key = "fpga.ref_clock_constraint"
    for overrides in ({}, {key: "Unconstrained"}):
        assert key in solve(name, overrides)[1]
    name = ("daq2", "zcu102")
    assert key in solve(name, {})[1]
    assert key not in solve(name, {key: "CORE_CLOCK"})[1]


def check_what_a_bitstream_states_differently():
    # make_parameters.txt, or the defaults of the project without one
    for boot_dir, expected in (
        (
            "versal-vck190-reva-ad9081-204c-txmode22-rxmode23",
            {
                "rx.jesd.F": (6, 3),
                "rx.jesd.S": (4, 2),
                "outputs.FPGA_REFCLK2.rate_hz": (360e6, 180e6),
            },
        ),
        (
            "versal-vck190-reva-ad9082-204c-txmode22-rxmode23",
            {"outputs.FPGA_REFCLK2.rate_hz": (360e6, 180e6)},
        ),
        (
            "versal-vpk180-reva-ad9082",
            {
                "rx.jesd.M": (8, 4),
                "rx.jesd.S": (2, 4),
                "tx.jesd.M": (8, 4),
                "tx.jesd.S": (2, 4),
            },
        ),
        ("versal-vck190-reva-ad9081", {}),
        ("versal-vck190-reva-ad9081-204c-txmode23-rxmode25", {}),
        ("versal-vck190-reva-ad9082", {}),
        ("versal-vck190-reva-ad9209", {}),
        ("versal-vpk180-reva-ad9081", {}),
        ("versal-vpk180-reva-ad9082/m1_l8", {}),
    ):
        reference = boards.from_kuiper(boot_dir).reference
        found = {
            item.path: (item.values["dt"], item.values["hdl"])
            for item in reference.conflicts
            if item.chosen == "dt"
        }
        assert found == expected, boot_dir


def check_the_links_of_a_versal_entry_are_pinned_to_the_lcpll():
    # versal_xcvr_subsystem.tcl:78-81,95-97: one PLL and one output clock for
    # every project, whatever the lane rate
    found = {"vck190": 0, "vpk180": 0}
    for entry in boards.kuiper_entries():
        if entry.arch != "versal" or entry.board not in (
            "ad9081_fmca_ebz",
            "ad9082_fmca_ebz",
            "ad9209_fmca_ebz",
        ):
            continue
        preset = boards.from_kuiper(entry.boot_dir)
        for link in preset.reference.links:
            assert link.xcvr_pll.value == "XCVR_LCPLL", entry.boot_dir
            assert link.out_clk.value == "XCVR_PROGDIV_CLK", entry.boot_dir
        for link in preset.design.links:
            assert link.xcvr_pll == "XCVR_LCPLL", entry.boot_dir
            assert link.xcvr_pll_dividers is None, entry.boot_dir
        assert not any("sys_clk_select" in text for text in preset.blockers)
        found[entry.carrier] += 1
    assert found == {"vck190": 6, "vpk180": 3}


def check_every_blocked_entry_has_a_design_and_a_reference():
    for entry in boards.kuiper_entries():
        if entry.board not in (
            "ad9081_fmca_ebz",
            "ad9082_fmca_ebz",
            "ad9209_fmca_ebz",
            "stingray",
        ):
            continue
        preset = boards.from_kuiper(entry.boot_dir)
        assert preset.design is not None, entry.boot_dir
        assert preset.reference is not None, entry.boot_dir


def check_a_device_clock_the_driver_changes():
    # The tree, the driver of the link core, and its divider
    for board, variant, label, tree, driver, divider in (
        # F = 8 makes the transport layer 8 octets wide: half the link clock
        ("ad9081_fmca_ebz", "204b_txmode9_rxmode4", "RX_ALT", 50e6, 25e6, 96),
        ("ad9082_fmca_ebz", "m4_l8", "RX_ALT", 250e6, 375e6, 8),
        ("ad9082_fmca_ebz", "m4_l8", "TX", 250e6, 375e6, 8),
    ):
        reference = boards.reference(board, "zcu102", variant)
        outputs = {output.label: output for output in reference.outputs}
        clock = outputs[f"CORE_CLK_{label}"]
        assert (clock.rate_hz.value, clock.divider.value) == (driver, divider)
        assert dict(clock.rate_hz.alt) == {"dt": tree}
    # The driver sets the other clock of 204b_txmode9_rxmode4 to what the
    # tree states
    reference = boards.reference(
        "ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4"
    )
    outputs = {output.label: output for output in reference.outputs}
    clock = outputs["CORE_CLK_TX"]
    assert (clock.rate_hz.value, clock.divider.value) == (100e6, 24)
    assert clock.rate_hz.source == "runtime"
    assert not clock.rate_hz.alt


def check_stingray_with_an_external_converter_clock():
    # dev_clk is a fixed clock of 1.2 GHz, scaled by 10, and not HMC7044
    # channel 2. That channel keeps its divider and has no consumer.
    for variant in ("direct_clk", "vcxo100_direct_clk"):
        preset = boards.get_preset("stingray", "zcu102", variant)
        assert (preset.status, preset.blockers) == ("ready", ())
        outputs = {out.label: out for out in preset.reference.outputs}
        clock = outputs["DIRECT_CLK_12000M"]
        assert (clock.rate_hz.value, clock.channel) == (12e9, None)
        assert clock.roles == ("mxfe.device-clock",)
        channel = outputs["DEV_REFCLK"]
        assert (channel.channel, channel.divider.value) == (2, 12)
        assert channel.roles == ()
        assert "DEV_REFCLK" in preset.reference.board_only
        (slot,) = preset.converters
        assert slot.attrs["clocking_option"] == "direct"
        solved = boards.solve_preset(preset)
        config = solved.config
        # The rate goes in with the design, so the report does not call it
        # a result
        row = solved.report.row(
            "outputs.DIRECT_CLK_12000M.mxfe.device-clock.rate_hz"
        )
        assert (row.actual, row.verdict) == (12e9, "design")
        assert "AD9081_ref_clk" not in config["clock"]["output_clocks"]
        assert len(config["clock"]["out_dividers"]) == 6
    # The other two take the clock from the HMC7044
    for variant in ("default", "vcxo100"):
        preset = boards.get_preset("stingray", "zcu102", variant)
        (slot,) = preset.converters
        assert slot.attrs["clocking_option"] == "integrated_pll"
        assert preset.status == "ready"
