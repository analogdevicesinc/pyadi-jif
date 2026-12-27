"""Test data of the dac_fmc family against Kuiper 2026_R1.

All entries are ready and have spot checks: values of the solved configuration
under ``pin="reference"``. The numbers of each entry are typed a second time,
from the device trees, the register file of the AD9516
(``ad9144_fmc_ebz_ad9516.stp``) and the mode table of the HDL project.
"""

import pytest

from adijif import boards
from adijif.sys import verification


def _ad9516_spots(part, m, lanes):
    """Spot checks of a zcu102 board with the 2 GHz on an AD9516."""
    clocks = "clock.output_clocks"
    return {
        "clock.vcxo": 2e9,
        # 0x1E1 = 01: the VCO divider is bypassed
        "clock.vco_divider": 1,
        # 0x191 = 80, 0x193 = BB, 0x197 = 80
        "clock.d0": 1,
        "clock.d1": 24,
        "clock.d2": 1,
        # 0x199 = 33 and 0x19B = 33: 3 + 3 + 2 cycles each
        "clock.d3_1": 8,
        "clock.d3_2": 8,
        # 0x19E = 33, and 0x1A1 = 20 bypasses the second stage
        "clock.d4_1": 8,
        "clock.d4_2": 1,
        f"{clocks}.{part}_ref_clk.output": "OUT1",
        f"{clocks}.{part}_ref_clk.divider": 1,
        f"{clocks}.{part}_ref_clk.rate": 2e9,
        f"{clocks}.{part}_sysref.output": "OUT6",
        f"{clocks}.{part}_sysref.divider": 64,
        f"{clocks}.{part}_sysref.rate": 31.25e6,
        f"{clocks}.zcu102_{part}_ref_clk.output": "OUT9",
        f"{clocks}.zcu102_{part}_ref_clk.divider": 8,
        f"{clocks}.zcu102_{part}_ref_clk.rate": 250e6,
        f"converter_{part}.clocking_option": "direct",
        f"converter_{part}.interpolation": 2,
        f"jesd_{part}.sample_clock": 1e9,
        f"jesd_{part}.converter_clock": 2e9,
        # 1 GSPS * M * 16 bits * 10 / 8 over the lanes, and 1 GHz / 32
        f"jesd_{part}.bit_clock": 10e9,
        f"jesd_{part}.multiframe_clock": 31.25e6,
        f"jesd_{part}.M": m,
        f"jesd_{part}.L": lanes,
        f"jesd_{part}.F": 1,
        f"jesd_{part}.S": 1,
        f"jesd_{part}.HD": 1,
        f"jesd_{part}.K": 32,
        f"jesd_{part}.Np": 16,
        f"fpga_{part}.type": "qpll",
        f"fpga_{part}.sys_clk_select": "XCVR_QPLL0",
        f"fpga_{part}.out_clk_select": "XCVR_REFCLK",
        # 250 MHz * 40, a VCO at the lane rate
        f"fpga_{part}.vco": 10e9,
        f"fpga_{part}.n": 40,
        f"fpga_{part}.m": 1,
        f"fpga_{part}.d": 1,
    }


_AD9144 = "zynqmp-zcu102-rev10-ad9144-fmc-ebz"
_AD9154 = "zynqmp-zcu102-rev10-ad9154-fmc-ebz"
_AD9172_ZCU102 = "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4"
_AD9172_ZC706 = "zynq-zc706-adv7511-ad9172-fmc-ebz"

_MODE4 = {
    "clock.vcxo": 122.88e6,
    "clock.vco": 2949.12e6,
    "clock.output_clocks.AD9172_ref_clk.rate": 368.64e6,
    "clock.output_clocks.AD9172_ref_clk.divider": 8,
    # LMFC 11.52 MHz, halved three times to get below 2 MHz
    "clock.output_clocks.AD9172_sysref.rate": 1.44e6,
    "clock.output_clocks.AD9172_sysref.divider": 2048,
    "converter_AD9172.clocking_option": "integrated_pll",
    # 368.64 MHz * 8 * 4
    "converter_AD9172.pll_config.m_div": 1,
    "converter_AD9172.pll_config.n_div": 4,
    "converter_AD9172.pll_config.vco_div": 1,
    # adi,channel-interpolation and adi,dac-interpolation
    "datapath_AD9172.channel_interpolation": 4,
    "datapath_AD9172.main_interpolation": 8,
    "jesd_AD9172.jesd_mode": "4",
    "jesd_AD9172.converter_clock": 11796480e3,
    "jesd_AD9172.sample_clock": 368.64e6,
    "jesd_AD9172.multiframe_clock": 11.52e6,
    # 368.64 MSPS * 4 * 16 bits * 10 / 8 over 4 lanes
    "jesd_AD9172.bit_clock": 7.3728e9,
    "jesd_AD9172.M": 4,
    "jesd_AD9172.L": 4,
    "jesd_AD9172.F": 2,
    "jesd_AD9172.S": 1,
    "jesd_AD9172.HD": 1,
    "jesd_AD9172.K": 32,
    "jesd_AD9172.Np": 16,
    "jesd_AD9172.CS": 0,
    "fpga_AD9172.type": "qpll",
    "fpga_AD9172.sys_clk_select": "XCVR_QPLL0",
    "fpga_AD9172.out_clk_select": "XCVR_REFCLK_DIV2",
}

SPOT_CHECKS = {
    _AD9144: _ad9516_spots("AD9144", 2, 4),
    _AD9154: _ad9516_spots("AD9154", 4, 8),
    _AD9172_ZCU102: {
        **_MODE4,
        "clock.output_clocks.zcu102_AD9172_ref_clk.rate": 368.64e6,
        "clock.output_clocks.zcu102_AD9172_ref_clk.divider": 8,
        # The output clock of the transceiver, its reference over 2
        "clock.output_clocks.zcu102_AD9172_device_clk.rate": 184.32e6,
        "fpga_AD9172.vco": 14.7456e9,
        "fpga_AD9172.n": 40,
        "fpga_AD9172.d": 2,
    },
    _AD9172_ZC706: {
        **_MODE4,
        "clock.output_clocks.zc706_AD9172_ref_clk.rate": 368.64e6,
        "clock.output_clocks.zc706_AD9172_ref_clk.divider": 8,
        "clock.output_clocks.zc706_AD9172_device_clk.rate": 184.32e6,
        "fpga_AD9172.vco": 7.3728e9,
        "fpga_AD9172.n": 20,
        "fpga_AD9172.d": 1,
    },
}

# N and M of the QPLL as the driver programs it, on a reference of 250 MHz
# (10 GHz) and 368.64 MHz (14.7456 GHz and 7.3728 GHz)
_DRIVER_QPLL = {
    _AD9144: {"n": 40, "m": 1},
    _AD9154: {"n": 40, "m": 1},
    _AD9172_ZCU102: {"n": 40, "m": 1},
    _AD9172_ZC706: {"n": 20, "m": 1},
}


def _plain(values):
    return {key: value.value for key, value in values.items()}


def _outputs(reference):
    """Channel, rate and divider of every output, by its name."""
    return {
        out.label: (out.channel, out.rate_hz.value, out.divider.value)
        for out in reference.outputs
    }


def _channels(reference):
    """Channel per role."""
    return {
        role: out.channel for out in reference.outputs for role in out.roles
    }


def check_the_qpll_dividers_are_those_of_the_driver():
    for boot_dir, dividers in _DRIVER_QPLL.items():
        (link,) = boards.from_kuiper(boot_dir).design.links
        assert link.xcvr_pll_dividers == dividers


def check_the_entries_are_ready():
    for boot_dir in SPOT_CHECKS:
        preset = boards.from_kuiper(boot_dir)
        assert (preset.status, preset.blockers) == ("ready", ())
        # Nothing is taken out of the comparison to get there
        assert not preset.reference.waived
        assert not preset.reference.not_modelled


def check_the_ad9172_entries_solve_with_only_the_topology():
    # Parts, connections, link and rates are held. The clock chip and the
    # transceiver are free, and so is the reference of the DAC
    for boot_dir in (_AD9172_ZCU102, _AD9172_ZC706):
        preset = boards.from_kuiper(boot_dir)
        solution = boards.solve_preset(preset, pin="topology")
        section = solution.config["converter_AD9172"]
        pll = section["pll_config"]
        outputs = solution.config["clock"]["output_clocks"]
        reference = outputs["AD9172_ref_clk"]["rate"]
        assert 8 * pll["n_div"] * reference == pytest.approx(
            11796480e3 * pll["m_div"] * pll["vco_div"]
        )
        differs = {
            row.path for row in solution.report.rows if row.verdict == "differs"
        }
        free = ("tx.fpga.", "clock.", "outputs.", "tx.xcvr_pll", "tx.out_clk")
        others = {path for path in differs if not path.startswith(free)}
        # Both follow from the reference: 184.32 MHz takes 1 and 8, or 2 and 16
        start = "converters.dac.pll_config."
        assert others <= {f"{start}m_div", f"{start}n_div"}


def check_the_k_of_the_ad9172_is_no_match():
    # The model and the reference have it from one data sheet
    for boot_dir in (_AD9172_ZCU102, _AD9172_ZC706):
        solution = boards.solve_preset(boards.from_kuiper(boot_dir))
        row = solution.report.row("tx.jesd.K")
        assert (row.verdict, row.source, row.actual) == ("design", "part", 32)


def check_the_ad9516_reports_its_dividers_as_given():
    # The register file has them, so the solver finds the rates only
    stages = {"d0", "d1", "d2", "d3_1", "d3_2", "d4_1", "d4_2"}
    given = {"vco_divider", *stages}
    for boot_dir in (_AD9144, _AD9154):
        solution = boards.solve_preset(boards.from_kuiper(boot_dir))
        rows = {row.path: row for row in solution.report.rows}
        assert rows["clock.vcxo"].verdict == "match"
        assert {rows[f"clock.{n}"].verdict for n in given} == {"design"}
        for path in ("out1.dac.device-clock", "out6.tx.sysref"):
            assert rows[f"outputs.{path}.rate_hz"].verdict == "match"
            assert rows[f"outputs.{path}.divider"].verdict == "design"
        # OUT0 and OUT7 have the dividers of OUT1 and OUT6
        for label, rate, divider in (("out0", 2e9, 1), ("out7", 31.25e6, 64)):
            row = rows[f"outputs.{label}.rate_hz"]
            assert (row.verdict, row.actual) == ("rule", rate)
            row = rows[f"outputs.{label}.divider"]
            assert (row.verdict, row.actual) == ("rule", divider)


def check_ad9144_and_ad9154_run_past_two_limits_of_the_ad9516():
    for boot_dir in (_AD9144, _AD9154):
        preset = boards.from_kuiper(boot_dir)
        for pin in ("reference", "topology"):
            report = boards.solve_preset(preset, pin=pin).report
            found = {item.key: item.value for item in report.deviations}
            assert found == {
                "clock.channel_divider_max": 2e9,
                "clock.lvpecl_max": 2e9,
            }
        # Each one is needed: the data sheet has 1.6 GHz for both
        for name in ("channel_divider_max", "lvpecl_max"):
            system = boards.build(
                preset.board.name, preset.carrier, preset.variant
            )
            setattr(system.clock, name, 1.6e9)
            with pytest.raises(Exception, match=name):
                system.solve()


def check_ad9144_and_ad9154_solve_with_only_the_topology():
    # The clocks stay on their outputs. The dividers are free: any two
    # stages that make a rate which SYSREF can have will do
    for boot_dir, part in ((_AD9144, "AD9144"), (_AD9154, "AD9154")):
        solution = boards.solve_preset(
            boards.from_kuiper(boot_dir), pin="topology"
        )
        clock = solution.config["clock"]
        outputs = clock["output_clocks"]
        assert {
            name: outputs[name]["output"]
            for name in (
                f"{part}_ref_clk",
                f"{part}_sysref",
                f"zcu102_{part}_ref_clk",
            )
        } == {
            f"{part}_ref_clk": "OUT1",
            f"{part}_sysref": "OUT6",
            f"zcu102_{part}_ref_clk": "OUT9",
        }
        assert outputs[f"{part}_ref_clk"]["rate"] == 2e9
        assert outputs[f"{part}_sysref"]["divider"] % 64 == 0
        assert clock["d3_1"] * clock["d3_2"] * clock["vco_divider"] % 64 == 0
        assert solution.config[f"jesd_{part}"]["bit_clock"] == 10e9
        assert not verification.check_clock_chip_outputs(
            solution.system, solution.config
        )


def check_ad9144_and_ad9154_state_the_shipped_numbers():
    # Mode 4 has M 2 L 4, mode 0 has M 4 L 8: both 10 Gbps at 1 GSPS
    for part, m, lanes in (("ad9144", 2, 4), ("ad9154", 4, 8)):
        preset = boards.from_kuiper(f"zynqmp-zcu102-rev10-{part}-fmc-ebz")
        reference = preset.reference
        (tx,) = reference.links
        assert _plain(tx.jesd) == {
            "M": m,
            "L": lanes,
            "F": 1,
            "S": 1,
            "K": 32,
            "N": 16,
            "Np": 16,
            "CS": 0,
            "HD": 1,
            "subclass": 1,
            "jesd_class": "jesd204b",
        }
        # The DAC runs on the 2 GHz input, interpolation 2
        assert tx.sample_rate_hz.value == 1e9
        assert _plain(tx.converter) == {"interpolation": 2}
        assert tx.lane_rate_hz.value == 10e9
        assert tx.xcvr_pll.value == "XCVR_QPLL"
        assert tx.out_clk.value == "XCVR_REFCLK"
        assert _plain(tx.fpga) == {"n": 40, "m": 1, "d": 1, "vco": 10e9}
        # The rate on CLK, and the dividers of the register file. 0xBB has
        # 11 + 11 + 2 cycles
        assert _plain(reference.clock) == {
            "vcxo": 2e9,
            "vco_divider": 1,
            "d0": 1,
            "d1": 24,
            "d2": 1,
            "d3_1": 8,
            "d3_2": 8,
            "d4_1": 8,
            "d4_2": 1,
        }
        # Registers 0x191 = 80 (bypass), 0x199 and 0x19B = 33 (8 * 8),
        # 0x19E = 33 with the second stage bypassed (8)
        assert _outputs(reference) == {
            "out0": (0, 2e9, 1),
            "out1": (1, 2e9, 1),
            "out6": (6, 31.25e6, 64),
            "out7": (7, 31.25e6, 64),
            "out9": (9, 250e6, 8),
        }
        assert _channels(reference) == {
            "dac.device-clock": 1,
            "tx.sysref": 6,
            "tx.fpga-ref": 9,
            "tx.fpga-sysref": 7,
        }
        # The model requests no FPGA SYSREF. What OUT0 drives is not in the
        # sources; the tree of the AD9136 board names OUT7
        assert reference.board_only == ("out0", "out7")
        (sister,) = (t for t in reference.evidence if "sister board" in t)
        assert "adi-ad9136-fmc-ebz.dtsi:57,69-70" in sister
        # The link layer node has no adi,high-density, so the FPGA side has
        # HD 0. The reference itself is the link clock, not half of it
        assert dict(tx.jesd["HD"].alt) == {"dt": 0}
        assert {item.path: item.chosen for item in reference.conflicts} == {
            "tx.jesd.HD": "runtime",
            "tx.out_clk": "dt",
        }


def check_ad9172_mode4_states_the_shipped_numbers():
    zcu102 = boards.from_kuiper(_AD9172_ZCU102)
    zc706 = boards.from_kuiper(_AD9172_ZC706)
    for preset in (zcu102, zc706):
        reference = preset.reference
        (tx,) = reference.links
        assert _plain(tx.jesd) == {
            "M": 4,
            "L": 4,
            "F": 2,
            "S": 1,
            "K": 32,
            "N": 16,
            "Np": 16,
            "CS": 0,
            "HD": 1,
            "subclass": 1,
            "jesd_class": "jesd204b",
        }
        # The driver reads K back from the DAC, as it does the framing. No
        # file of the release has the number
        assert tx.jesd["K"].source == "part"
        assert "ad917x_jesd_api.c" in tx.jesd["K"].cite
        # 11796480 kHz over 8 * 4; the 2949.12 MSPS of the zcu102 base tree
        # is overridden
        assert _plain(tx.converter) == {
            "converter_clock": 11796480e3,
            "channel_interpolation": 4,
            "main_interpolation": 8,
        }
        assert _plain(reference.converters["dac"]) == {
            "clocking_option": "integrated_pll",
            "pll_config.m_div": 1,
            "pll_config.n_div": 4,
            "pll_config.vco_div": 1,
        }
        assert tx.sample_rate_hz.value == 368.64e6
        assert tx.lane_rate_hz.value == 7.3728e9
        assert tx.xcvr_pll.value == "XCVR_QPLL"
        assert tx.out_clk.value == "XCVR_REFCLK_DIV2"
        assert _plain(reference.clock) == {
            "vcxo": 122.88e6,
            "vco": 2949.12e6,
            "vcxo_doubler": 2,
            "n2": 12,
            "r2": 1,
        }
        # SYSREF: 512 in the tree, 5.76 MHz. The driver halves the LMFC,
        # 11.52 MHz, until it is not above 2 MHz
        assert _outputs(reference) == {
            "DAC_CLK": (2, 368.64e6, 8),
            "DAC_SYSREF": (3, 1.44e6, 2048),
            "FPGA_CLK": (12, 368.64e6, 8),
            "FPGA_SYSREF": (13, 1.44e6, 2048),
        }
        for out in reference.outputs:
            if out.label.endswith("SYSREF"):
                assert dict(out.divider.alt) == {"dt": 512}
                assert dict(out.rate_hz.alt) == {"dt": 5.76e6}
        assert _channels(reference) == {
            "dac.device-clock": 2,
            "tx.sysref": 3,
            "tx.fpga-ref": 12,
            "tx.fpga-sysref": 13,
        }
    (tx,) = zcu102.reference.links
    assert _plain(tx.fpga) == {"n": 40, "m": 1, "d": 2, "vco": 14.7456e9}
    (tx,) = zc706.reference.links
    assert _plain(tx.fpga) == {"n": 20, "m": 1, "d": 1, "vco": 7.3728e9}
