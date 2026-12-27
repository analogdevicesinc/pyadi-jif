"""Spot checks of the daq family against Kuiper 2026_R1.

Values of the solved configuration under ``pin="reference"``. Clock
dividers and rates are those of ``adi-daq2.dtsi``; the transceiver PLL of
each link is the one the carrier's device tree selects.
"""

from fractions import Fraction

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

# A third of the 3.7 GHz VCO of the AD9528 (adi-daq3.dtsi, VCXO 100 MHz * 37
# / 3 * M1 3), and what follows from it
_DAQ3_MSPS = 3.7e9 / 3


def _daq3_common(carrier):
    """Values both daq3 carriers have."""
    found = {
        "clock.vcxo": 100e6,
        "clock.vco": 3.7e9,
        "clock.m1": 3,
        "clock.n2": 37,
        "clock.r1": 3,
        # 100 MHz over R1 3, the fixed 2 and K 16: the LMFC over 37
        "clock.k": 16,
        "clock.sysref": 3.125e6 / 3,
    }
    for part in ("AD9680", "AD9152"):
        found.update(
            {
                f"clock.output_clocks.{part}_ref_clk.divider": 1,
                f"clock.output_clocks.{part}_ref_clk.rate": _DAQ3_MSPS,
                f"clock.output_clocks.{part}_sysref.k_divider": 16,
                f"clock.output_clocks.{part}_sysref.rate": 3.125e6 / 3,
                f"clock.output_clocks.{carrier}_{part}_ref_clk.divider": 2,
                f"clock.output_clocks.{carrier}_{part}_ref_clk.rate": (
                    _DAQ3_MSPS / 2
                ),
                # The link clock, lane rate / 40
                f"clock.output_clocks.{carrier}_{part}_device_clk.rate": (
                    _DAQ3_MSPS / 4
                ),
                f"jesd_{part}.bit_clock": 10 * _DAQ3_MSPS,
                f"jesd_{part}.multiframe_clock": _DAQ3_MSPS / 32,
                f"jesd_{part}.sample_clock": _DAQ3_MSPS,
                f"jesd_{part}.M": 2,
                f"jesd_{part}.L": 4,
                f"jesd_{part}.F": 1,
                f"jesd_{part}.S": 1,
                f"jesd_{part}.K": 32,
                f"jesd_{part}.Np": 16,
                f"fpga_{part}.m": 2,
                f"fpga_{part}.d": 1,
            }
        )
    return found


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
    # The clock chip is that of the full-rate entry. The AD9680 gives M 4 at
    # 1 GSPS over 4 and the AD9144 takes M 4 at 1 GSPS over 2: 20 bits on
    # each lane per sample
    "zynqmp-zcu102-rev10-fmcdaq2_m4_l4": {
        **{
            key: value
            for key, value in _DAQ2_COMMON.items()
            if key.startswith("clock.")
        },
        "converter_AD9680.decimation": 4,
        "converter_AD9144.interpolation": 2,
        **{
            f"jesd_{part}.{key}": value
            for part, rate, cs in (("AD9680", 250e6, 2), ("AD9144", 500e6, 0))
            for key, value in {
                "sample_clock": rate,
                "converter_clock": 1e9,
                "bit_clock": 20 * rate,
                # S 1 and K 32. SYSREF is this, and half of this
                "multiframe_clock": rate / 32,
                "M": 4,
                "L": 4,
                "F": 2,
                "S": 1,
                "K": 32,
                "Np": 16,
                "CS": cs,
                "HD": 0,
            }.items()
        },
        "clock.output_clocks.zcu102_AD9680_ref_clk.divider": 2,
        "clock.output_clocks.zcu102_AD9680_ref_clk.rate": 500e6,
        "clock.output_clocks.zcu102_AD9144_ref_clk.divider": 2,
        "clock.output_clocks.zcu102_AD9144_ref_clk.rate": 500e6,
        # Lane rate / 40
        "clock.output_clocks.zcu102_AD9680_device_clk.rate": 125e6,
        "clock.output_clocks.zcu102_AD9144_device_clk.rate": 250e6,
        "fpga_AD9680.sys_clk_select": "XCVR_CPLL",
        "fpga_AD9680.out_clk_select": "XCVR_PROGDIV_CLK",
        # 500 MHz * 5 * 1, twice that per lane (xilinx_transceiver.c:397-417)
        "fpga_AD9680.n1": 5,
        "fpga_AD9680.n2": 1,
        "fpga_AD9680.m": 1,
        "fpga_AD9680.d": 1,
        "fpga_AD9680.vco": 2.5e9,
        "fpga_AD9144.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9144.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9144.clkout_rate": 2,
        "fpga_AD9144.n": 20,
        "fpga_AD9144.m": 1,
        "fpga_AD9144.d": 1,
        "fpga_AD9144.vco": 10e9,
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
    # Transceiver dividers of daq3 (xilinx_transceiver.c:397-417,535-564):
    # M 1 fails the driver's comparison in whole kHz, 616667 is not 616666
    "zynqmp-zcu102-rev10-fmcdaq3": {
        **_daq3_common("zcu102"),
        "fpga_AD9680.sys_clk_select": "XCVR_CPLL",
        "fpga_AD9680.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9680.progdiv": 40,
        "fpga_AD9680.n1": 5,
        "fpga_AD9680.n2": 4,
        # 616.67 MHz * 5 * 4 / 2
        "fpga_AD9680.vco": 5 * _DAQ3_MSPS,
        "fpga_AD9152.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9152.out_clk_select": "XCVR_PROGDIV_CLK",
        "fpga_AD9152.progdiv": 40,
        "fpga_AD9152.clkout_rate": 2,
        "fpga_AD9152.n": 40,
        # 616.67 MHz * 40 / 2
        "fpga_AD9152.vco": 10 * _DAQ3_MSPS,
    },
    "zynq-zc706-adv7511-fmcdaq3-revC": {
        **_daq3_common("zc706"),
        **{
            f"fpga_{part}.{key}": value
            for part in ("AD9680", "AD9152")
            for key, value in {
                "sys_clk_select": "XCVR_QPLL0",
                "out_clk_select": "XCVR_REFCLK_DIV2",
                "n": 40,
                "vco": 10 * _DAQ3_MSPS,
            }.items()
        },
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


def check_daq2_m4_l4_is_ready():
    preset = boards.get_preset("daq2", "zcu102", "m4_l4")
    assert (preset.status, preset.blockers) == ("ready", ())
    # Nothing is taken out of the comparison to get there
    assert not preset.reference.waived
    assert not preset.reference.not_modelled


def check_daq2_m4_l4_solves_with_only_the_topology():
    # The VCXO and the framing are given: 20 bits on each lane per sample of
    # 250 MSPS and of 500 MSPS, and an ADC and a DAC clock of 1 GHz
    preset = boards.get_preset("daq2", "zcu102", "m4_l4")
    config = boards.solve_preset(preset, pin="topology").config
    outputs = config["clock"]["output_clocks"]
    for part, rate in (("AD9680", 5e9), ("AD9144", 10e9)):
        assert outputs[f"{part}_ref_clk"]["rate"] == 1e9
        assert config[f"jesd_{part}"]["bit_clock"] == rate
        # The link clock, lane rate / 40
        link_clock = outputs[f"zcu102_{part}_device_clk"]["rate"]
        assert link_clock == rate / 40


def _outputs(reference):
    """Channel, rate and divider of every output, by its name."""
    return {
        out.label: (out.channel, out.rate_hz.value, out.divider.value)
        for out in reference.outputs
    }


def _plain(values):
    return {key: value.value for key, value in values.items()}


def check_daq2_m4_l4_states_the_shipped_numbers():
    """Typed from the tree and the build parameters of the boot directory."""
    preset = boards.get_preset("daq2", "zcu102", "m4_l4")
    reference = preset.reference
    assert reference is boards.reference("daq2", "zcu102", "m4_l4")
    rx, tx = reference.links
    assert _plain(rx.jesd) == {
        "M": 4,
        "L": 4,
        "F": 2,
        "S": 1,
        "K": 32,
        "N": 14,
        "Np": 16,
        "CS": 2,
        "HD": 0,
        "subclass": 1,
        "jesd_class": "jesd204b",
    }
    assert _plain(tx.jesd) == {**_plain(rx.jesd), "N": 16, "CS": 0}
    # 1 GSPS over a decimation of 4 and an interpolation of 2
    assert _plain(rx.converter) == {"decimation": 4}
    assert _plain(tx.converter) == {"interpolation": 2}
    assert (rx.sample_rate_hz.value, tx.sample_rate_hz.value) == (250e6, 500e6)
    # The bitstream is generated for 10 Gbps in both directions
    assert (rx.lane_rate_hz.value, tx.lane_rate_hz.value) == (5e9, 10e9)
    assert dict(rx.lane_rate_hz.alt) == {"hdl": 10e9}
    assert (rx.xcvr_pll.value, tx.xcvr_pll.value) == ("XCVR_CPLL", "XCVR_QPLL")
    for link in reference.links:
        assert link.out_clk.value == "XCVR_PROGDIV_CLK"
    assert _plain(rx.fpga) == {"n1": 5, "n2": 1, "m": 1, "d": 1, "vco": 2.5e9}
    assert _plain(tx.fpga) == {"n": 20, "m": 1, "d": 1, "vco": 10e9}
    # The clock chip is set as on the full-rate entry
    assert _outputs(reference) == {
        "DAC_CLK": (1, 1e9, 1),
        "ADC_CLK_FMC": (4, 500e6, 2),
        "ADC_SYSREF": (5, 7812500.0, 128),
        "CLKD_ADC_SYSREF": (6, 7812500.0, 128),
        "CLKD_DAC_SYSREF": (7, 7812500.0, 128),
        "DAC_SYSREF": (8, 7812500.0, 128),
        "FMC_DAC_REF_CLK": (9, 500e6, 2),
        "ADC_CLK": (13, 1e9, 1),
    }
    assert _plain(reference.clock) == {
        "vcxo": 125e6,
        "vco": 3e9,
        "m1": 3,
        "n2": 24,
        "r2": 1,
        "m1_out": 1e9,
    }


def check_daq3_is_ready():
    for carrier in ("zcu102", "zc706"):
        preset = boards.get_preset("daq3", carrier)
        assert preset.status == "ready"
        assert preset.blockers == ()
        # Nothing is taken out of the comparison to get there
        assert not preset.reference.waived
        assert not preset.reference.not_modelled
    # The device tree of the zc706 raises the limit of the driver to just
    # what 616667 kHz * 40 / 2 takes: 12333340 kHz, the end of the band
    # of a -2 part being 10312500
    preset = boards.get_preset("daq3", "zc706")
    text = " ".join(preset.reference.evidence)
    assert "adi,vco1-max-khz" in text and "12.33334 GHz" in text
    # M alone is not enough: N1 and N2, or N, are as free
    links = boards.get_preset("daq3", "zcu102").design.links
    assert [link.xcvr_pll_dividers for link in links] == [
        {"m": 2, "n1": 5, "n2": 4},
        {"m": 2, "n": 40},
    ]


def check_daq3_states_the_shipped_numbers():
    """Typed from adi-daq3.dtsi and the two carrier trees."""
    # A third of the 3.7 GHz VCO, the tree cuts it to whole hertz
    rate = Fraction(3_700_000_000, 3)
    # VCXO 100 MHz over R1 3 and 2, over K 16
    sysref = Fraction(3_125_000, 3)
    assert int(rate) == 1233333333 and int(sysref) == 1041666
    for carrier in ("zcu102", "zc706"):
        reference = boards.reference("daq3", carrier)
        rx, tx = reference.links
        assert _plain(rx.jesd) == {
            "M": 2,
            "L": 4,
            "F": 1,
            "S": 1,
            "K": 32,
            "N": 14,
            "Np": 16,
            "CS": 2,
            "HD": 1,
            "subclass": 1,
            "jesd_class": "jesd204b",
        }
        assert _plain(tx.jesd) == {**_plain(rx.jesd), "N": 16, "CS": 0}
        for link in reference.links:
            assert link.sample_rate_hz.value == rate
            assert link.sample_rate_hz.source == "runtime"
            assert link.lane_rate_hz.value == 10 * rate
        assert dict(rx.sample_rate_hz.alt) == {"dt": 1233333333}
        assert _plain(reference.clock) == {
            "vcxo": 100e6,
            "vco": 3.7e9,
            "m1": 3,
            "n2": 37,
            "r1": 3,
            "m1_out": rate,
        }
        assert _outputs(reference) == {
            "DAC_CLK": (2, rate, 1),
            "DAC_CLK_FMC": (4, rate / 2, 2),
            "DAC_SYSREF": (5, sysref, 16),
            "CLKD_DAC_SYSREF": (6, sysref, 16),
            "CLKD_ADC_SYSREF": (7, sysref, 16),
            "ADC_SYSREF": (8, sysref, 16),
            "ADC_CLK_FMC": (9, rate / 2, 2),
            "ADC_CLK": (13, rate, 1),
        }
        # The output rates follow from the PLL the driver programs. The HDL
        # project asks for another transceiver reference
        ref_clk = {"zcu102": 616.5e6, "zc706": 500e6}[carrier]
        conflicts = {
            conflict.path: conflict for conflict in reference.conflicts
        }
        for out in reference.outputs:
            assert out.rate_hz.source == "runtime"
            if out.label in ("DAC_CLK_FMC", "ADC_CLK_FMC"):
                assert dict(out.rate_hz.alt) == {"hdl": ref_clk}
                conflict = conflicts[f"outputs.{out.label}.rate_hz"]
                assert conflict.chosen == "runtime"
                assert "system_project.tcl:51" in conflict.cites["hdl"]
        # The tree starts with K 128, the driver replaces it
        for out in reference.outputs:
            if out.label.endswith("SYSREF"):
                assert out.divider.source == "runtime"
                assert dict(out.divider.alt) == {"dt": 128}
                assert dict(out.rate_hz.alt) == {"dt": sysref / 8}
                assert out.parent.value == 16 * sysref
    # zcu102: CPLL for RX, QPLL for TX
    rx, tx = boards.reference("daq3", "zcu102").links
    assert (rx.xcvr_pll.value, tx.xcvr_pll.value) == ("XCVR_CPLL", "XCVR_QPLL")
    for link in (rx, tx):
        assert link.out_clk.value == "XCVR_PROGDIV_CLK"
        assert dict(link.lane_rate_hz.alt) == {"hdl": 12.33e9}
    assert _plain(rx.fpga) == {
        "n1": 5,
        "n2": 4,
        "m": 2,
        "d": 1,
        "vco": 5 * rate,
    }
    assert _plain(tx.fpga) == {"n": 40, "m": 2, "d": 1, "vco": 10 * rate}
    # zc706: the one QPLL for both, above the band of a -2 part
    for link in boards.reference("daq3", "zc706").links:
        assert link.xcvr_pll.value == "XCVR_QPLL"
        assert link.out_clk.value == "XCVR_REFCLK_DIV2"
        assert dict(link.lane_rate_hz.alt) == {"hdl": 10e9}
        assert _plain(link.fpga) == {
            "n": 40,
            "m": 2,
            "d": 1,
            "vco": 10 * rate,
        }
    design = boards.get_preset("daq3", "zc706").design
    found = {item.key: item.value for item in design.deviations}
    assert found["fpga.speed_grade"] == -3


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
