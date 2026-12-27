"""Test data of the apollo family against Kuiper 2026_R1.

No entry of the family can be solved yet, so none has spot checks. The
checks below state the key numbers of the three trees a second time, typed
in from the decompiled trees and the device profiles.
"""

from adijif import boards
from adijif.boards.jesd_modes import resolve_mode
from adijif.converters.ad9084 import ad9084

SPOT_CHECKS = {}

_TREES = {
    "versal_apollo/versal-vck190-reva-ad9084": ("vck190", "default"),
    "versal_apollo/versal-vpk180-reva-ad9084": ("vpk180", "default"),
    "versal_apollo/versal-vpk180-reva-ad9084/m4_l1": ("vpk180", "m4_l1"),
}


def _outputs(reference):
    # By chip and channel: the HMC7044 and the ADF4030 count from 0 each
    return {
        (output.chip, output.channel): (
            output.label,
            output.rate_hz.value,
            output.divider.value,
            output.roles,
        )
        for output in reference.outputs
    }


def check_the_apollo_entries_stay_blocked():
    for boot_dir, (carrier, variant) in _TREES.items():
        preset = boards.from_kuiper(boot_dir)
        assert (preset.board.name, preset.carrier) == ("ad9084_ebz", carrier)
        assert preset.variant == variant
        assert preset.status == "blocked"
        # Nothing is excused: what is missing is a blocker
        assert not preset.reference.waived
        assert not preset.reference.not_modelled
        for text in (
            "high density",
            "no dividers of the LCPLL",
            "65536",
            "XCVR_LCPLL",
        ):
            assert any(text in item for item in preset.blockers), text
        assert not any("instances" in item for item in preset.blockers)


def check_the_apollo_clock_tree():
    core = 312.5e6
    refs = ("rx.fpga-ref", "tx.fpga-ref")
    expected = {
        # adi,extended-name, PLL2 rate over adi,divider, adi,divider
        ("", 1): ("ADF4030_REFIN", 125e6, 20, ("adf4030.ref",)),
        ("", 3): ("ADF4030_BSYNC0", 9765625.0, 256, ("adf4030.bsync",)),
        ("", 8): ("CORE_CLK_TX", core, 8, ("tx.fpga-link",)),
        ("", 9): ("CORE_CLK_RX", core, 8, ("rx.fpga-link",)),
        ("", 10): ("FPGA_REFCLK", core, 8, refs),
        ("", 11): ("CORE_CLK_RX_B", core, 8, ()),
        ("", 12): ("CORE_CLK_TX_B", core, 8, ()),
        # The converter clock, 20 GHz
        ("adf4382", None): (
            "adf4382_out_clk",
            20e9,
            1,
            ("apollo.device-clock",),
        ),
        # The channels with adi,output-en, at adi,bsync-frequency-hz
        ("adf4030", 1): ("BSYNC1_DEBUG", 9765625.0, 256, ()),
        ("adf4030", 5): (
            "APOLLO_SYSREF",
            9765625.0,
            256,
            ("rx.sysref", "tx.sysref"),
        ),
        ("adf4030", 8): (
            "SYSREF_IN_F",
            9765625.0,
            256,
            ("rx.fpga-sysref", "tx.fpga-sysref"),
        ),
        ("adf4030", 9): ("SYSREF_OUT_FMC", 9765625.0, 256, ()),
    }
    for boot_dir in _TREES:
        reference = boards.from_kuiper(boot_dir).reference
        assert _outputs(reference) == expected, boot_dir
        clock = {key: val.value for key, val in reference.clock.items()}
        assert clock == {
            "vcxo": 125e6,
            "vco": 2.5e9,
            "vcxo_doubler": 2,
            "n2": 10,
            "r2": 1,
        }
        # 125 MHz times 160, and 125 MHz / 8 times 160
        found = {
            name: {key: val.value for key, val in values.items()}
            for name, values in reference.plls.items()
        }
        assert found == {
            "adf4382": {"d": 1, "r": 1, "n": 160, "o": 1, "vco": 20e9},
            "adf4030": {"r": 8, "n": 160, "o": 256, "vco": 2.5e9},
        }


def check_the_apollo_crossbars():
    # Paths count from 1 and DACs from 0. The profiles have, for each side:
    # mux2_fddc_input_sel [0, 0, 4, 4], the coarse path of a fine one;
    # fduc_cduc_summer [1, 2, 0, 0], a mask of fine paths by coarse path;
    # mux1_sel 0 and mux0_sel [0, 1, ...], coarse path n on DAC n
    for boot_dir in _TREES:
        preset = boards.from_kuiper(boot_dir)
        rx, tx = preset.reference.links
        fine, coarse = rx.converter["fddc.source"], tx.converter["cduc.sources"]
        assert fine.value == (1, 1, 2, 2, 3, 3, 4, 4)
        assert coarse.value == ((1,), (2,), (), ())
        assert fine.source == coarse.source == "profile"
        # The design states them too, and nothing is left to the model
        rx, tx = (dict(link.datapath) for link in preset.design.links)
        assert list(rx["fddc_source"]) == [1, 1, 2, 2, 3, 3, 4, 4]
        assert [list(paths) for paths in tx["cduc_sources"]] == [
            [1],
            [2],
            [],
            [],
        ]
        assert list(tx["fduc_source"])[:2] == [1, 2]
        # Every coarse path that is on feeds a DAC, and no other one does
        on = {n + 1 for n, on in enumerate(tx["cduc_enabled"]) if on}
        assert {n for paths in tx["cduc_sources"] for n in paths} == on


def check_the_apollo_profiles():
    # L, F, K, sample rate, fine factor and quick_mode_id of each profile
    for boot_dir, L, F, K, rate, fine, mode in (
        ("versal_apollo/versal-vck190-reva-ad9084", 4, 2, 128, 1.25e9, 4, "26"),
        ("versal_apollo/versal-vpk180-reva-ad9084", 4, 2, 128, 1.25e9, 4, "26"),
        (
            "versal_apollo/versal-vpk180-reva-ad9084/m4_l1",
            1,
            8,
            32,
            312.5e6,
            16,
            "4",
        ),
    ):
        preset = boards.from_kuiper(boot_dir)
        framing = {"M": 4, "L": L, "F": F, "S": 1, "K": K, "N": 16, "Np": 16}
        framing |= {"CS": 0, "HD": 0, "E": 1}
        for link in preset.reference.links:
            jesd = {key: val.value for key, val in link.jesd.items()}
            assert jesd.pop("jesd_class") == "jesd204c"
            # The tree has subclass 1 and the profile 0
            assert jesd.pop("subclass") == 1
            assert dict(link.jesd["subclass"].alt) == {"profile": 0}
            assert jesd == framing, boot_dir
            assert link.sample_rate_hz.value == rate
            assert link.lane_rate_hz.value == 20.625e9
            # The FPGA link is over both sides of the converter
            fpga = {key: val.value for key, val in link.fpga_jesd.items()}
            assert fpga == {"M": 8, "L": 2 * L}
        rx, tx = preset.reference.links
        assert rx.converter["cddc.decimations"].value == (4,) * 4
        assert rx.converter["fddc.decimations"].value == (fine,) * 8
        assert tx.converter["cduc.interpolation"].value == 4
        assert tx.converter["fduc.interpolation"].value == fine
        # Both directions are the mode the profile names. The table of the
        # model has HD = 1 for it, so HD takes no part in the lookup.
        framing.pop("HD")
        for part in (ad9084().adc, ad9084().dac):
            assert resolve_mode(part, "jesd204c", framing) == mode
