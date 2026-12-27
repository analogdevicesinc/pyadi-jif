"""Test data of the dac_fmc family against Kuiper 2026_R1.

Every entry is blocked, so nothing is solved here. The numbers of each entry
are typed a second time, from the device trees, the register file of the
AD9516 (``ad9144_fmc_ebz_ad9516.stp``) and the mode table of the HDL project.
"""

import pytest

from adijif import boards

SPOT_CHECKS = {}

_MISSING = {
    "zynqmp-zcu102-rev10-ad9144-fmc-ebz": ("'ad9516'",),
    "zynqmp-zcu102-rev10-ad9154-fmc-ebz": ("'ad9154'", "'ad9516'"),
    "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4": ("'ad9172'",),
    "zynq-zc706-adv7511-ad9172-fmc-ebz": ("'ad9172'",),
}

# Reference, N and M of the QPLL as the driver programs it
_DRIVER_QPLL = {
    "zynqmp-zcu102-rev10-ad9144-fmc-ebz": "250 MHz * 40 / 1",
    "zynqmp-zcu102-rev10-ad9154-fmc-ebz": "250 MHz * 40 / 1",
    "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4": "368.64 MHz * 40 / 1",
    "zynq-zc706-adv7511-ad9172-fmc-ebz": "368.64 MHz * 20 / 1",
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
        # adijif has no rule for M; the driver takes the smallest one
        (text,) = (t for t in preset.blockers if "reference divider M" in t)
        assert "no rule" in text and _DRIVER_QPLL[boot_dir] in text
        with pytest.raises(NotImplementedError):
            boards.build(preset.board.name, preset.carrier, preset.variant)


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
        assert _plain(reference.clock) == {"vcxo": 2e9}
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
