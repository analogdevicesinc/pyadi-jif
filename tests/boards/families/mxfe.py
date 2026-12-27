"""Spot checks of the mxfe family against Kuiper 2026_R1.

Values of the solved configuration under ``pin="reference"``, typed in from
the device trees (dividers and rates of the HMC7044 channels, converter
rates, framing) and from the drivers (SYSREF, the dividers of PLL2).
"""

from adijif import boards

# hmc7044.c:1043-1062: the PLL2 rate over twice the VCXO rate, reduced.
# 3 GHz over 2 * 100 MHz is 15, and over 2 * 122.88 MHz it is 3125 / 256.
_VCXO_122P88 = {"clock.vcxo": 122.88e6, "clock.n2": 3125, "clock.r2": 256}

# zynqmp-zcu102-rev10-ad9081-m8-l4.dts: VCXO 100 MHz, PLL2 3 GHz, DAC 12 GHz
# over 8 and 6, ADC 4 GHz over 4 and 4, modes 9 and 10
_M8_L4 = {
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
    "zynq-zc706-adv7511-ad9081": _ZC706,
    # zynq-zc706-adv7511-ad9082.dts changes the part only
    "zynq-zc706-adv7511-ad9082": _ZC706,
    # Stingray includes the m8_l4_tdd tree and sets the VCXO
    "zynqmp-zcu102-rev10-stingray": {**_M8_L4, **_VCXO_122P88},
    "zynqmp-zcu102-rev10-stingray/vcxo100": _M8_L4,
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


def check_an_unstated_hd_blocks_the_entry():
    # The tree and the model disagree about HD of some links. The value is
    # not entered there, so the entry has to say it and may not be ready.
    # A link of the same entry they agree about states it.
    for board, carrier, variant, stated in (
        ("ad9081_fmca_ebz", "zcu102", "m4_l8", {"tx": 0}),
        ("ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4", {}),
        ("ad9081_fmca_ebz", "zc706", "np12", {}),
        ("ad9082_fmca_ebz", "zcu102", "m4_l8", {"rx": 1}),
    ):
        preset = boards.get_preset(board, carrier, variant)
        reference = boards.reference(board, carrier, variant)
        assert preset.status == "blocked"
        assert ["(HD)" in text for text in preset.blockers] == [True]
        assert any("HD is" in text for text in reference.evidence)
        found = {
            link.name: link.jesd["HD"].value
            for link in reference.links
            if "HD" in link.jesd
        }
        assert found == stated


def check_the_crossbars_and_the_pll2_dividers():
    # Compared exactly: a spot check takes a count that is off by one, and
    # takes no nested list. The pinned solve compares the solved values with
    # these ones of the reference, exactly too.
    #
    # adi_ad9081_adc.c:2578-2582: CDDC0 to FDDC0 and 2, CDDC1 to FDDC1 and
    # 3, CDDC2 to FDDC4 and 6, CDDC3 to FDDC5 and 7. The trees connect
    # transmit channelizer n to DAC n and have two DACs for M = 4.
    # hmc7044.c:1043-1062: N2 / R2 is the PLL2 rate over twice the VCXO rate.
    four, two = ((1,), (2,), (3,), (4,)), ((1,), (2,), (), ())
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
    ):
        reference = boards.reference(*place)
        rx, tx = (link.converter for link in reference.links)
        assert rx["fddc.source"].value == (1, 2, 1, 2, 3, 4, 3, 4), place
        assert tx["cduc.sources"].value == sources, place
        clock = {key: value.value for key, value in reference.clock.items()}
        found = (clock["vcxo_doubler"], clock["n2"], clock["r2"])
        assert found == (2, n2, r2), place


def check_the_factors_of_the_blocked_entries():
    # No spot check covers an entry that is not solved. Main data paths,
    # then channelizers, as the trees have them.
    for board, carrier, variant, rx, tx in (
        ("ad9081_fmca_ebz", "zcu102", "m4_l8", (2, 1), (8, 1)),
        ("ad9081_fmca_ebz", "zcu102", "204b_txmode9_rxmode4", (6, 16), (12, 4)),
        ("ad9081_fmca_ebz", "zc706", "np12", (4, 3), (6, 6)),
        ("ad9082_fmca_ebz", "zcu102", "m4_l8", (4, 1), (8, 1)),
    ):
        preset = boards.get_preset(board, carrier, variant)
        by_name = {link.name: link.datapath for link in preset.design.links}
        assert by_name["rx"]["cddc_decimations"] == (rx[0],) * 4
        assert by_name["rx"]["fddc_decimations"] == (rx[1],) * 8
        assert by_name["tx"]["cduc_interpolation"] == tx[0]
        assert by_name["tx"]["fduc_interpolation"] == tx[1]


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


def check_stingray_with_an_external_converter_clock_is_blocked():
    # dev_clk is a fixed clock of 12 GHz there, not HMC7044 channel 2
    for variant in ("direct_clk", "vcxo100_direct_clk"):
        preset = boards.get_preset("stingray", "zcu102", variant)
        assert preset.status == "blocked"
        assert preset.design is None
        assert any("external clock" in text for text in preset.blockers)
