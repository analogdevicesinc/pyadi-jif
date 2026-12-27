"""Checks of the mykonos family against Kuiper 2026_R1.

The numbers are typed in from the decompiled device trees of the four boot
directories, and from the drivers where they replace a value of the tree.
All entries are blocked, so nothing is solved here: ``SPOT_CHECKS`` stays
empty until one is ready.
"""

from adijif import boards

SPOT_CHECKS = {}

_ZCU102 = "zynqmp-zcu102-rev10-adrv937x/zynqmp-zcu102-rev10"
_ZC706 = "zynq-zc706-adv7511-adrv937x/zynq-zc706-adv7511"
_ENTRIES = {
    f"{_ZCU102}-adrv9371": "ad9371",
    f"{_ZCU102}-adrv9375": "ad9375",
    f"{_ZC706}-adrv9371": "ad9371",
    f"{_ZC706}-adrv9375": "ad9375",
}


def check_the_links():
    # M, L, F, S, K, Np, HD; sample rate; converter clock; its factor;
    # adi,sys-clk-select 0 is the CPLL and 3 the QPLL
    expected = {
        "rx": (
            (4, 2, 4, 1, 32, 16, 0),
            122.88e6,
            1228.8e6,
            {"decimation": 10},
            "XCVR_CPLL",
        ),
        "orx": (
            (2, 2, 2, 1, 32, 16, 0),
            245.76e6,
            1228.8e6,
            {"decimation": 5},
            "XCVR_CPLL",
        ),
        # The DAC runs at 9830.4 MHz / 2 / 4 / 2.5
        "tx": (
            (4, 4, 2, 1, 32, 16, 0),
            245.76e6,
            491.52e6,
            {"interpolation": 2},
            "XCVR_QPLL",
        ),
    }
    for boot_dir in _ENTRIES:
        links = {
            link.name: link
            for link in boards.from_kuiper(boot_dir).reference.links
        }
        assert set(links) == set(expected)
        for name, (framing, rate, clock, factor, pll) in expected.items():
            link = links[name]
            keys = ("M", "L", "F", "S", "K", "Np", "HD")
            assert tuple(link.jesd[key].value for key in keys) == framing
            assert link.jesd["HD"].source == "runtime"
            assert link.jesd["jesd_class"].value == "jesd204b"
            assert link.jesd["subclass"].value == 1
            assert link.sample_rate_hz.value == rate
            # 122.88 MHz * 4 * 16 * 1.25 / 2, and so on
            assert link.lane_rate_hz.value == 4915.2e6
            assert link.xcvr_pll.value == pll
            assert link.out_clk.value == "XCVR_REFCLK"
            found = {key: value.value for key, value in link.converter.items()}
            assert found == {"converter_clock": clock, **factor}


def check_the_bits_of_a_sample():
    # MYKONOS_setupJesd204bFramer and ...ObsRxFramer: CS = 0, N = 0x0F.
    # MYKONOS_setupJesd204bDeframer: CS = 2, N = 0x0D. N is less one.
    chip = {"rx": (16, 0), "orx": (16, 0), "tx": (14, 2)}
    for boot_dir, part in _ENTRIES.items():
        preset = boards.from_kuiper(boot_dir)
        reference = preset.reference
        designed = {link.name: link for link in preset.design.links}
        conflicts = {
            item.path: dict(item.values) for item in reference.conflicts
        }
        for link in reference.links:
            N, CS = link.jesd["N"], link.jesd["CS"]
            if part == "ad9375" or link.name == "tx":
                assert (N.value, CS.value) == chip[link.name]
                assert (N.source, CS.source) == ("runtime", "runtime")
            else:
                # The AD9371 model has only 14 and 2. They are not asserted,
                # and what the chip has is kept next to them.
                assert (N.value, CS.value) == (14, 2)
                assert not (N.asserted or CS.asserted)
                assert (N.alt["runtime"], CS.alt["runtime"]) == chip[link.name]
                for key, value in (("N", 16), ("CS", 0)):
                    path = f"{link.name}.jesd.{key}"
                    assert conflicts[path]["runtime"] == value
            design = designed[link.name]
            assert (design.N, design.CS) == (N.value, CS.value)
            assert design.HD == 0
        # TX_SAMPLE_WIDTH 16 ; # N/NP
        assert conflicts["tx.jesd.N"] == {"runtime": 14, "hdl": 16}
        about = any("N = 16 and CS = 0" in text for text in preset.blockers)
        assert about == (part == "ad9371")


def check_the_clocks():
    for boot_dir in _ENTRIES:
        reference = boards.from_kuiper(boot_dir).reference
        found = {key: value.value for key, value in reference.clock.items()}
        assert found == {
            "vcxo": 122.88e6,
            "m1": 3,
            "n2": 10,
            "r1": 1,
            "vco": 3686.4e6,
            "m1_out": 1228.8e6,
        }
        outputs = {
            out.channel: (out.label, out.rate_hz.value, out.divider.value)
            for out in reference.outputs
            if out.chip != "fpga"
        }
        # SYSREF: the multiframe rates 7.68 and 3.84 MHz have 3.84 MHz in
        # common. Halved six times that is 60 kHz, the first rate not above
        # 78125 Hz. K = 122.88 MHz / 2 / 60 kHz.
        assert outputs == {
            1: ("FMC_CLK", 122.88e6, 10),
            3: ("FMC_SYSREF", 60e3, 1024),
            12: ("DEV_SYSREF", 60e3, 1024),
            13: ("DEV_CLK", 122.88e6, 10),
        }
        # What the tree states: 61.44 MHz / 512
        for out in reference.outputs:
            if out.channel in (3, 12):
                assert dict(out.rate_hz.alt) == {"dt": 120e3}
                assert dict(out.divider.alt) == {"dt": 512}


def check_what_each_clock_feeds():
    for boot_dir in _ENTRIES:
        reference = boards.from_kuiper(boot_dir).reference
        roles = {
            out.channel: set(out.roles)
            for out in reference.outputs
            if out.chip != "fpga"
        }
        links = ("rx", "orx", "tx")
        assert roles[13] == {"trx.device-clock"}
        assert roles[12] == {f"{name}.sysref" for name in links}
        assert roles[3] == {f"{name}.fpga-sysref" for name in links}
        assert roles[1] == {f"{name}.fpga-ref" for name in links}
        # A clock generator per link makes the device clock from it:
        # adrv9371x_bd.tcl:237-239,244-246,254-256. 4.9152 Gbps / 40
        made = {
            out.label: (out.roles, out.rate_hz.value)
            for out in reference.outputs
            if out.chip == "fpga"
        }
        assert made == {
            "axi_rx_clkgen": (("rx.fpga-link",), 122.88e6),
            "axi_rx_os_clkgen": (("orx.fpga-link",), 122.88e6),
            "axi_tx_clkgen": (("tx.fpga-link",), 122.88e6),
        }


def check_the_part_and_the_blockers():
    for boot_dir, part in _ENTRIES.items():
        preset = boards.from_kuiper(boot_dir)
        assert preset.status == "blocked"
        assert [slot.part for slot in preset.converters] == [part]
        # The AD9528 makes the 60 kHz with its generator, and so does adijif
        assert not any("60 kHz" in text for text in preset.blockers)
        missing = f"adijif has no converter model '{part}'"
        assert (missing in preset.blockers) == (part == "ad9375")
        # The model leaves the limit out, and the AD9528 makes the highest
        # rate the links have in common, 122.88 MHz / 2 / 16
        limit = [text for text in preset.blockers if "78125 Hz" in text]
        assert len(limit) == (part == "ad9371")
        assert all("takes the 3.84 MHz" in text for text in limit)
        # What the AD9371 model lacks is no reason on a board without one
        about = any("AD9371 model" in text for text in preset.blockers)
        assert about == (part == "ad9371")
