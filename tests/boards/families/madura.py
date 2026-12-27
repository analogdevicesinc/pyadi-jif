"""Checks of the madura family against Kuiper 2026_R1.

The numbers are typed in from the decompiled device trees of the three boot
directories, from the profiles those name, and from the drivers where they
replace a value of the tree. All entries are blocked, so nothing is solved
here: ``SPOT_CHECKS`` stays empty until one is ready.
"""

from adijif import boards

SPOT_CHECKS = {}

_DEFAULT = "zynqmp-zcu102-rev10-adrv9025"
_NLS = f"{_DEFAULT}/nls"
_JESD204C = f"{_DEFAULT}/jesd204c"


def _reference(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    assert preset.status == "blocked"
    return preset.reference


def check_the_links():
    # M, L, F, S, K, Np, N, CS; sample rate; decimation or interpolation;
    # adi,sys-clk-select 0 is the CPLL and 3 the QPLL
    tx = ((8, 4, 4, 1, 32, 16, 16, 0), 245.76e6, 8, "XCVR_QPLL")
    for boot_dir, lane_rate, jesd_class, links in (
        (
            _DEFAULT,
            9830.4e6,
            "jesd204b",
            {
                "rx": ((8, 4, 4, 1, 32, 16, 16, 0), 245.76e6, 20, "XCVR_CPLL"),
                "tx": tx,
            },
        ),
        (
            _NLS,
            9830.4e6,
            "jesd204b",
            {
                "rx": ((8, 2, 8, 1, 32, 16, 16, 0), 122.88e6, 40, "XCVR_CPLL"),
                "orx": (
                    (4, 2, 4, 1, 32, 16, 16, 0),
                    245.76e6,
                    20,
                    "XCVR_CPLL",
                ),
                "tx": tx,
            },
        ),
        (
            _JESD204C,
            16220.16e6,
            "jesd204c",
            {
                "rx": ((8, 2, 8, 1, 32, 16, 16, 0), 245.76e6, 20, "XCVR_QPLL"),
                "orx": (
                    (4, 2, 4, 1, 64, 16, 16, 0),
                    491.52e6,
                    10,
                    "XCVR_QPLL",
                ),
                "tx": ((8, 4, 4, 1, 64, 16, 16, 0), 491.52e6, 4, "XCVR_QPLL"),
            },
        ),
    ):
        reference = _reference(boot_dir)
        found = {link.name: link for link in reference.links}
        assert set(found) == set(links), boot_dir
        for name, (framing, rate, factor, pll) in links.items():
            link = found[name]
            keys = ("M", "L", "F", "S", "K", "Np", "N", "CS")
            assert tuple(link.jesd[key].value for key in keys) == framing
            assert link.jesd["jesd_class"].value == jesd_class
            assert link.jesd["subclass"].value == 1
            if jesd_class == "jesd204c":
                assert link.jesd["E"].value == 1
            assert link.sample_rate_hz.value == rate
            assert link.lane_rate_hz.value == lane_rate
            assert link.xcvr_pll.value == pll
            assert link.out_clk.value == "XCVR_REFCLK"
            (value,) = link.converter.values()
            assert value.value == factor
            # Every profile has the same rate before the decimation, and the
            # same after the interpolation
            clock = 1966.08e6 if name == "tx" else 4915.2e6
            assert rate * factor == clock


def check_the_clocks():
    for boot_dir, reference_clock in (
        (_DEFAULT, (245.76e6, 4)),
        (_NLS, (245.76e6, 4)),
        (_JESD204C, (491.52e6, 2)),
    ):
        reference = _reference(boot_dir)
        found = {key: value.value for key, value in reference.clock.items()}
        # The doubler is on: 122.88 MHz * 2 * 16
        assert found == {
            "vcxo": 122.88e6,
            "m1": 4,
            "n2": 4,
            "r1": 1,
            "vco": 3932.16e6,
            "m1_out": 983.04e6,
        }
        outputs = {
            out.channel: (out.label, out.rate_hz.value, out.divider.value)
            for out in reference.outputs
            if not out.chip
        }
        # SYSREF: K = 245.76 MHz / 2 / 1.92 MHz
        assert outputs == {
            0: ("DEV_SYSREF", 1.92e6, 64),
            1: ("DEV_CLK", 245.76e6, 4),
            3: ("CORE_CLK", 245.76e6, 4),
            12: ("FMC_SYSREF", 1.92e6, 64),
            13: ("FMC_CLK", *reference_clock),
        }
        # What the tree states: 122.88 MHz / 512
        for out in reference.outputs:
            if out.channel in (0, 12):
                assert dict(out.rate_hz.alt) == {"dt": 240e3}
                assert dict(out.divider.alt) == {"dt": 512}


def check_what_each_clock_feeds():
    for boot_dir, links in (
        (_DEFAULT, ("rx", "tx")),
        (_NLS, ("rx", "orx", "tx")),
        (_JESD204C, ("rx", "orx", "tx")),
    ):
        reference = _reference(boot_dir)
        roles = {out.label: set(out.roles) for out in reference.outputs}
        assert roles["DEV_CLK"] == {"trx.device-clock"}
        assert roles["DEV_SYSREF"] == {f"{name}.sysref" for name in links}
        assert roles["FMC_SYSREF"] == {f"{name}.fpga-sysref" for name in links}
        assert roles["FMC_CLK"] == {f"{name}.fpga-ref" for name in links}
        core = {f"{name}.fpga-link" for name in links}
        if boot_dir == _NLS:
            # 4 octets of the link layer to 8 of the transport layer: half
            # the link clock, made in the FPGA
            core.remove("rx.fpga-link")
            assert roles["axi_rx_clkgen"] == {"rx.fpga-link"}
            (made,) = [out for out in reference.outputs if out.chip]
            assert (made.channel, made.rate_hz.value) == (None, 122.88e6)
        else:
            assert "axi_rx_clkgen" not in roles
        assert roles["CORE_CLK"] == core


def check_what_the_hdl_parameters_state_differently():
    for boot_dir, rate, plls in (
        (_DEFAULT, 9.83e9, set()),
        (_NLS, 9.83e9, set()),
        (_JESD204C, 16.22e9, {"rx", "orx"}),
    ):
        links = _reference(boot_dir).links
        for link in links:
            assert dict(link.lane_rate_hz.alt) == {"hdl": rate}
        other = {link.name: dict(link.xcvr_pll.alt) for link in links}
        assert {name for name, alt in other.items() if alt} == plls
        for name in plls:
            assert other[name] == {"hdl": "XCVR_CPLL"}


def check_the_profiles_and_the_blockers():
    for boot_dir, profile, texts in (
        (_DEFAULT, "ActiveUseCase.profile", ()),
        (_NLS, "ActiveUseCase_NLS.profile", ()),
        (_JESD204C, "ActiveUseCase_204C.profile", ("GTH",)),
    ):
        preset = boards.from_kuiper(boot_dir)
        assert preset.design.profile.name == profile
        for text in ("'adrv9025'", *texts):
            assert any(text in blocker for blocker in preset.blockers), text
        # What a clock generator of the FPGA makes is in the FPGA model
        assert not any("clkgen" in blocker for blocker in preset.blockers)
