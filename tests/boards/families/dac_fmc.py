"""Test data of the dac_fmc family against Kuiper 2026_R1.

The two boards with an AD9516 are ready and have spot checks: values of the
solved configuration under ``pin="reference"``. Those with an AD9172 are
blocked. The numbers of each entry are typed a second time, from the device
trees, the register file of the AD9516 (``ad9144_fmc_ebz_ad9516.stp``) and the
mode table of the HDL project.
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

SPOT_CHECKS = {
    _AD9144: _ad9516_spots("AD9144", 2, 4),
    _AD9154: _ad9516_spots("AD9154", 4, 8),
}

_MISSING = {
    "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4": ("'ad9172'",),
    "zynq-zc706-adv7511-ad9172-fmc-ebz": ("'ad9172'",),
}

# N and M of the QPLL as the driver programs it, on a reference of 250 MHz
# (10 GHz) and 368.64 MHz (14.7456 GHz and 7.3728 GHz)
_DRIVER_QPLL = {
    "zynqmp-zcu102-rev10-ad9144-fmc-ebz": {"n": 40, "m": 1},
    "zynqmp-zcu102-rev10-ad9154-fmc-ebz": {"n": 40, "m": 1},
    "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4": {"n": 40, "m": 1},
    "zynq-zc706-adv7511-ad9172-fmc-ebz": {"n": 20, "m": 1},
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


def check_dac_fmc_ebz_boards_wait_for_their_parts():
    for boot_dir, parts in _MISSING.items():
        preset = boards.from_kuiper(boot_dir)
        assert preset.status == "blocked"
        assert preset.design is not None and preset.reference is not None
        for part in parts:
            assert any(part in text for text in preset.blockers)
        assert len(preset.blockers) == len(parts)
        (link,) = preset.design.links
        assert link.xcvr_pll_dividers == _DRIVER_QPLL[boot_dir]
        with pytest.raises(NotImplementedError):
            boards.build(preset.board.name, preset.carrier, preset.variant)


def check_ad9144_and_ad9154_are_ready():
    for boot_dir in (_AD9144, _AD9154):
        preset = boards.from_kuiper(boot_dir)
        assert (preset.status, preset.blockers) == ("ready", ())
        # Nothing is taken out of the comparison to get there
        assert not preset.reference.waived
        assert not preset.reference.not_modelled
        (link,) = preset.design.links
        assert link.xcvr_pll_dividers == _DRIVER_QPLL[boot_dir]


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
    zcu102 = boards.from_kuiper("zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4")
    zc706 = boards.from_kuiper("zynq-zc706-adv7511-ad9172-fmc-ebz")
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
        # No source of the release states K
        assert tx.jesd["K"].source == "derived"
        # 11796480 kHz over 8 * 4; the 2949.12 MSPS of the zcu102 base tree
        # is overridden
        assert _plain(tx.converter) == {
            "converter_clock": 11796480e3,
            "interpolation": 32,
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
