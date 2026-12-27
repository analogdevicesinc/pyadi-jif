"""Checks of the talise family against Kuiper 2026_R1.

Every entry is blocked, so there is no solved configuration to spot-check.
The checks state the key numbers of each reference a second time, typed in
from the device trees Kuiper ships (channels, dividers, framing, selects),
from the clock chip drivers (SYSREF once the links run) and from the HDL
projects (converters and lanes of the FPGA links).
"""

from adijif import boards
from adijif.boards import registry

SPOT_CHECKS = {}

_ZCU102 = "zynqmp-zcu102-rev10-"
_ZC706 = "zynq-zc706-adv7511-"
_A10 = "socfpga_arria10_socdk_fmcomms8"
_MODULE = "zynqmp-adrv9009-zu11eg-revb-adrv2crr-fmc-revb"
_PLUGGED = f"{_MODULE}-sync-fmcomms8"

_ADRV9008 = {
    f"{prefix}adrv9008-{part}": (
        f"{prefix}adrv9008-1-2/{prefix}adrv9008-{part}"
    )
    for prefix in (_ZCU102, _ZC706)
    for part in (1, 2)
}
_AD9528 = {
    f"{_ZCU102}adrv9009": ("rx", "orx", "tx"),
    f"{_ZC706}adrv9009": ("rx", "orx", "tx"),
    _ADRV9008[f"{_ZCU102}adrv9008-1"]: ("rx",),
    _ADRV9008[f"{_ZC706}adrv9008-1"]: ("rx",),
    _ADRV9008[f"{_ZCU102}adrv9008-2"]: ("orx", "tx"),
    _ADRV9008[f"{_ZC706}adrv9008-2"]: ("orx", "tx"),
}
_ALONE = {
    "default": _MODULE,
    "multisom_primary": f"{_MODULE}/{_MODULE}-sync-multisom-primary",
    "multisom_secondary": f"{_MODULE}/{_MODULE}-sync-multisom-secondary",
}
_WITH_FMCOMMS8 = {
    "default": _PLUGGED,
    "multisom_primary": f"{_PLUGGED}/{_PLUGGED}-multisom-primary",
    "multisom_secondary": f"{_PLUGGED}/{_PLUGGED}-multisom-secondary",
}
_ON_HMC7044 = (
    f"{_ZCU102}adrv9009-fmcomms8",
    _A10,
    *_ALONE.values(),
    *_WITH_FMCOMMS8.values(),
)


def _reference(boot_dir):
    return boards.from_kuiper(boot_dir).reference


def _links(boot_dir):
    return {link.name: link for link in _reference(boot_dir).links}


def _channels(boot_dir, chip=""):
    """Label, divider and rate in kHz of the channels of a chip."""
    return {
        out.channel: (out.label, out.divider.value, out.rate_hz.value / 1e3)
        for out in _reference(boot_dir).outputs
        if out.chip == chip
    }


def _in_the_tree(value):
    """What the device tree states where a driver sets something else."""
    return value.alt["dt"]


def check_every_entry_is_blocked():
    family = {
        entry.boot_dir
        for entry in registry.entries()
        if registry.family_of(entry) == "talise"
    }
    assert family == {*_AD9528, *_ON_HMC7044}
    assert len(family) == 14
    for boot_dir in family:
        assert boards.from_kuiper(boot_dir).status == "blocked", boot_dir


# --- ADRV9009, ADRV9008-1 and ADRV9008-2


def check_the_ad9528_channels():
    # Channel dividers 5 and 10 of 122.88 MHz * 10. The SYSREF channels
    # state the same divider, which has no effect: K = 512 of the tree
    # divides 61.44 MHz, and the driver changes it when the links start.
    for boot_dir, names in _AD9528.items():
        wide = "zcu102" in boot_dir
        k = 8 if wide else 16
        rate = 7680.0 if wide else 3840.0
        clock = (5, 245760.0) if wide else (10, 122880.0)
        assert _channels(boot_dir) == {
            13: ("DEV_CLK", *clock),
            1: ("FMC_CLK", *clock),
            12: ("DEV_SYSREF", k, rate),
            3: ("FMC_SYSREF", k, rate),
        }
        reference = _reference(boot_dir)
        for out in reference.outputs:
            if out.channel in (12, 3):
                assert out.parent.value == 61.44e6
                assert _in_the_tree(out.divider) == 512
                assert _in_the_tree(out.rate_hz) == 120e3
        chip = {key: item.value for key, item in reference.clock.items()}
        assert chip == {
            **{"vcxo": 122.88e6, "vco": 3686.4e6, "m1_out": 1228.8e6},
            **{"m1": 3, "n2": 10, "r1": 1},
        }
        assert tuple(link.name for link in reference.links) == names


def check_the_clock_generators_in_the_fabric():
    # One per link, at lane rate / 40: 9830.4 Mbps of RX on zcu102 is
    # 245.76 MHz, the other links have half its lane rate, and zc706 has
    # half of zcu102
    for boot_dir, names in _AD9528.items():
        reference = _reference(boot_dir)
        assert reference.model_only == ()
        made = {
            out.label: (out.roles, out.rate_hz.value / 1e3)
            for out in reference.outputs
            if out.chip == "fpga"
        }
        full = 245760.0 if "zcu102" in boot_dir else 122880.0
        generator = {
            "rx": ("axi_adrv9009_rx_clkgen", full),
            "orx": ("axi_adrv9009_rx_os_clkgen", full / 2),
            "tx": ("axi_adrv9009_tx_clkgen", full / 2),
        }
        assert made == {
            generator[name][0]: ((f"{name}.fpga-link",), generator[name][1])
            for name in names
        }


def check_no_entry_waits_for_the_transceiver_reference():
    # Twice the link clock on TX and ORX, which get it on another path
    for boot_dir in (*_AD9528, *_ON_HMC7044):
        preset = boards.from_kuiper(boot_dir)
        assert not any("XCVR_REFCLK" in text for text in preset.blockers)


def check_no_entry_waits_for_the_sysref_generator():
    # 1228.8 MHz / 3.84 MHz is 320 on zc706, more than a channel divider
    # has. The generator of the AD9528 makes it, and a system uses that.
    for boot_dir in (*_AD9528, *_ON_HMC7044):
        preset = boards.from_kuiper(boot_dir)
        assert preset.status == "blocked"
        assert not any("SYSREF" in text for text in preset.blockers), boot_dir


def check_the_links_of_the_single_chip_boards():
    # M, L, F, S, decimation and lane rate in Mbps
    zcu102 = {
        "rx": (4, 2, 4, 1, 8, 9830.4),
        "orx": (2, 2, 2, 1, 8, 4915.2),
        "tx": (4, 4, 2, 1, 8, 4915.2),
    }
    zc706 = {
        "rx": (4, 2, 4, 1, 16, 4915.2),
        "orx": (2, 2, 2, 1, 16, 2457.6),
        "tx": (4, 4, 2, 1, 16, 2457.6),
    }
    for boot_dir, names in _AD9528.items():
        wide = "zcu102" in boot_dir
        links = _links(boot_dir)
        for name in names:
            link = links[name]
            assert _numbers(link) == (zcu102 if wide else zc706)[name]
            assert link.sample_rate_hz.value == (245.76e6 if wide else 122.88e6)
            assert link.fpga_jesd == {}


def _numbers(link):
    jesd = {key: value.value for key, value in link.jesd.items()}
    # The driver sends whole 16 bit samples on every board
    assert (jesd["N"], jesd["CS"], jesd["Np"], jesd["K"]) == (16, 0, 16, 32)
    assert (jesd["HD"], jesd["subclass"]) == (0, 1)
    assert jesd["jesd_class"] == "jesd204b"
    (factor,) = (
        value.value
        for key, value in link.converter.items()
        if key != "converter_clock"
    )
    assert link.converter["converter_clock"].value == 1966.08e6
    return (
        *(jesd[key] for key in ("M", "L", "F", "S")),
        factor,
        link.lane_rate_hz.value / 1e6,
    )


def check_the_transceiver_selects():
    # adi,sys-clk-select, 0 is the CPLL and 3 the QPLL. adi,out-clk-select
    # is 3 everywhere, the reference clock.
    for boot_dir in (*_AD9528, *_ON_HMC7044):
        quad = boot_dir == f"{_ZC706}adrv9009"
        for name, link in _links(boot_dir).items():
            if boot_dir == _A10:
                assert link.xcvr_pll is link.out_clk is None
                continue
            cpll = name != "tx" and not quad
            expected = "XCVR_CPLL" if cpll else "XCVR_QPLL"
            assert link.xcvr_pll.value == expected, (boot_dir, name)
            assert link.out_clk.value == "XCVR_REFCLK"


def check_what_the_link_core_nodes_state_differently():
    # Octets per frame of ORX: 2 in the profile and 4 in the node of the
    # link core on the AD9528 boards, the other way round on Arria 10
    for boot_dir, names in _AD9528.items():
        if "orx" in names:
            octets = _links(boot_dir)["orx"].jesd["F"]
            assert (octets.value, _in_the_tree(octets)) == (2, 4)
    for boot_dir in _ON_HMC7044:
        octets = _links(boot_dir)["orx"].jesd["F"]
        assert octets.value == 4
        assert octets.alt == ({"dt": 2} if boot_dir == _A10 else {})
    # Converter resolution 14 and two control bits in the TX node
    split = {
        *(_ZCU102 + name for name in ("adrv9009", "adrv9009-fmcomms8")),
        *(item for name, item in _ADRV9008.items() if name[-1] == "2"),
        *_ALONE.values(),
    }
    for boot_dir in (*_AD9528, *_ON_HMC7044):
        link = _links(boot_dir).get("tx")
        if link is None:
            continue
        expected = (14, 2) if boot_dir in split else (None, None)
        found = tuple(link.jesd[key].alt.get("dt") for key in ("N", "CS"))
        assert found == expected, boot_dir


# --- FMCOMMS8 and the ADRV9009-ZU11EG module


def _ten_channels(pair, sysref, core):
    """Channels of the HMC7044 next to a pair of transceivers.

    Args:
        pair: Letters of the transceivers.
        sysref: Channels of the FPGA SYSREF, TX and ORX first.
        core: Channels of the device clocks, TX and ORX first.
    """
    a, b = pair
    return {
        **_six_channels(pair),
        sysref[0]: (f"FPGA_SYSREF_TX_OBS_{a}{b}", 768, 3840.0),
        sysref[1]: (f"FPGA_SYSREF_RX_{a}{b}", 768, 3840.0),
        core[0]: (f"CORE_CLK_TX_OBS_{a}{b}", 24, 122880.0),
        core[1]: (f"CORE_CLK_RX_{a}{b}", 12, 245760.0),
    }


def _six_channels(pair):
    a, b = pair
    return {
        0: (f"DEV_REFCLK_{a}", 12, 245760.0),
        1: (f"DEV_SYSREF_{a}", 768, 3840.0),
        2: (f"DEV_REFCLK_{b}", 12, 245760.0),
        3: (f"DEV_SYSREF_{b}", 768, 3840.0),
        4: (f"JESD_REFCLK_TX_OBS_{a}{b}", 12, 245760.0),
        5: (f"JESD_REFCLK_RX_{a}{b}", 12, 245760.0),
    }


def check_the_hmc7044_channels():
    # On Arria 10 channels 6 to 9 are the other way round than on zcu102
    zcu102 = _ten_channels("CD", sysref=(6, 7), core=(8, 9))
    arria10 = _ten_channels("CD", sysref=(8, 9), core=(6, 7))
    module = _ten_channels("AB", sysref=(8, 9), core=(6, 7))
    assert _channels(f"{_ZCU102}adrv9009-fmcomms8") == zcu102
    assert _channels(_A10) == arria10
    for boot_dir in (*_ALONE.values(), *_WITH_FMCOMMS8.values()):
        assert _channels(boot_dir) == module
    for boot_dir in _ON_HMC7044:
        reference = _reference(boot_dir)
        chip = {key: item.value for key, item in reference.clock.items()}
        assert chip == {
            **{"vcxo": 122.88e6, "vco": 2949.12e6},
            **{"vcxo_doubler": 2, "n2": 12, "r2": 1},
        }
        for out in reference.outputs:
            if "SYSREF" in out.label:
                assert _in_the_tree(out.divider) == 3840
                assert _in_the_tree(out.rate_hz) == 768e3


def check_the_hmc7044_of_fmcomms8_on_the_module():
    # No device clock and no FPGA SYSREF: those come from the module
    for boot_dir in _WITH_FMCOMMS8.values():
        assert _channels(boot_dir, "hmc7044_fmc") == _six_channels("CD")
    for boot_dir in _ALONE.values():
        assert _channels(boot_dir, "hmc7044_fmc") == {}


def check_the_clock_chips_of_the_carrier():
    for variants in (_ALONE, _WITH_FMCOMMS8):
        for variant, boot_dir in variants.items():
            assert _channels(boot_dir, "hmc7044_car") == {
                0: ("CAR_REFCLK_OUT0", 96, 30720.0),
                2: ("CAR_REFCLK_OUT2", 96, 30720.0),
                5: ("CAR_SYNC_OUT1", 768, 3840.0),
                6: ("CAR_SYNC_OUT2", 768, 3840.0),
                8: ("CAR_REFCLK_OUT3", 96, 30720.0),
                9: ("CAR_REFCLK_OUT4", 96, 30720.0),
                10: ("CAR_REFCLK_QSFP", 96, 30720.0),
                11: ("CAR_REFCLK_SFP", 24, 122880.0),
            }
            # The chip for the outside keeps the divider of the tree unless
            # it starts SYSREF, and the secondary trees switch it off
            sync = {
                "default": (3840, 768.0),
                "multisom_primary": (768, 3840.0),
            }.get(variant)
            assert _channels(boot_dir, "hmc7044_ext") == (
                {
                    4: ("EXT_SYNC_OUT1", *sync),
                    5: ("EXT_REFCLK_OUT0", 96, 30720.0),
                    6: ("EXT_SYNC_OUT2", *sync),
                    12: ("EXT_REFCLK_OUT2", 96, 30720.0),
                }
                if sync
                else {}
            )
            present = "hmc7044_ext" in _reference(boot_dir).upstream
            assert present == (sync is not None)


def check_the_links_over_several_transceivers():
    # M and L of the FPGA link: system_project.tcl, and fmcomms8_qsys.tcl
    two = {"rx": (8, 4), "orx": (4, 4), "tx": (8, 8)}
    four = {"rx": (16, 8), "orx": (8, 8), "tx": (16, 16)}
    # M, L, F, S, decimation and lane rate in Mbps of one transceiver
    one = {
        "rx": (4, 2, 4, 1, 8, 9830.4),
        "orx": (2, 2, 4, 2, 8, 4915.2),
        "tx": (4, 4, 2, 1, 8, 4915.2),
    }
    for boot_dir in _ON_HMC7044:
        chips = 4 if boot_dir in _WITH_FMCOMMS8.values() else 2
        (slot,) = boards.from_kuiper(boot_dir).converters
        assert (slot.part, slot.instances) == ("adrv9009", chips)
        for name, link in _links(boot_dir).items():
            assert _numbers(link) == one[name]
            assert link.sample_rate_hz.value == 245.76e6
            over_all = tuple(link.fpga_jesd[key].value for key in ("M", "L"))
            assert over_all == (two if chips == 2 else four)[name]


def check_which_sysref_the_arria10_links_take():
    # system_top.v:407-419 connects all three links to sysref_c, channel 8
    roles = {
        out.channel: set(out.roles)
        for out in _reference(_A10).outputs
        if out.channel in (8, 9)
    }
    assert roles == {
        8: {"rx.fpga-sysref", "orx.fpga-sysref", "tx.fpga-sysref"},
        9: set(),
    }


def check_the_arria10_entry_waits_for_its_carrier():
    preset = boards.from_kuiper(_A10)
    assert preset.entry.arch == "arria10"
    assert preset.entry.kuiper_carrier == "socdk"
    assert preset.carrier == "a10soc"
    assert any("a10soc" in text for text in preset.blockers)
