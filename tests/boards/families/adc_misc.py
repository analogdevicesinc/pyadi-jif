"""Test data of the adc_misc family against Kuiper 2026_R1.

Only ad9695_fmc can be solved yet, so it alone has spot checks: values of
the solved configuration under ``pin="reference"``. The checks below state the
key numbers of the four trees a second time, typed in from the decompiled
trees.
"""

from adijif import boards
from adijif.boards import roles
from adijif.boards.reference import gaps
from adijif.boards.sysref_policy import evaluate, source_hz

SPOT_CHECKS = {
    "zynqmp-zcu102-rev10-ad9695": {
        # The three clocks of the tree, without a divider: no clock chip
        "clock.output_clocks.AD9695_ref_clk.rate": 1.3e9,
        "clock.output_clocks.AD9695_sysref.rate": 5078125,
        "clock.output_clocks.zcu102_AD9695_ref_clk.rate": 325e6,
        "clock.output_clocks.zcu102_AD9695_device_clk.rate": 325e6,
        "converter_AD9695.clocking_option": "direct",
        "converter_AD9695.decimation": 1,
        "jesd_AD9695.sample_clock": 1.3e9,
        "jesd_AD9695.converter_clock": 1.3e9,
        # 1.3 GHz * 2 * 16 bits * 10 / 8 over 4 lanes
        "jesd_AD9695.bit_clock": 13e9,
        # 1.3 GHz / 32, eight times the SYSREF rate
        "jesd_AD9695.multiframe_clock": 40.625e6,
        "jesd_AD9695.M": 2,
        "jesd_AD9695.L": 4,
        "jesd_AD9695.F": 1,
        "jesd_AD9695.S": 1,
        "jesd_AD9695.HD": 1,
        "jesd_AD9695.K": 32,
        "jesd_AD9695.Np": 16,
        "jesd_AD9695.CS": 0,
        "fpga_AD9695.type": "qpll",
        "fpga_AD9695.sys_clk_select": "XCVR_QPLL0",
        "fpga_AD9695.out_clk_select": "XCVR_REFCLK",
        # 325 MHz * 40 (ad9695_fmc_bd.tcl:75-77)
        "fpga_AD9695.vco": 13e9,
        "fpga_AD9695.n": 40,
        "fpga_AD9695.m": 1,
        "fpga_AD9695.d": 1,
        "fpga_AD9695.clkout_rate": 2,
        "fpga_AD9695.link_clock_source": "device_clock",
    },
}

_AD9083 = "zynqmp-zcu102-rev10-ad9083-fmc-ebz"
_AD9695 = "zynqmp-zcu102-rev10-ad9695"
_AD6676 = "zynq-zc706-adv7511-ad6676-fmc"
_FMCOMMS11 = "zynq-zc706-adv7511-fmcomms11"


def _reference(boot_dir):
    return boards.from_kuiper(boot_dir).reference


def _outputs(boot_dir):
    return {
        output.label: (
            output.chip,
            output.channel,
            output.rate_hz.value,
            output.divider and output.divider.value,
            output.roles,
        )
        for output in _reference(boot_dir).outputs
    }


def _framing(link):
    keys = ("M", "L", "F", "S", "K", "Np", "subclass")
    return tuple(link.jesd[key].value for key in keys)


def check_ad9695_fmc_is_ready():
    preset = boards.from_kuiper(_AD9695)
    assert (preset.status, preset.blockers) == ("ready", ())
    # Nothing is taken out of the comparison to get there
    assert not preset.reference.waived
    assert not preset.reference.not_modelled


def check_ad9695_fmc_solves_with_only_the_topology():
    # The clocks are those of the bench. The dividers of the transceiver are
    # free, and any set of them that makes 13 GHz of the 325 MHz will do
    solution = boards.solve_preset(boards.from_kuiper(_AD9695), pin="topology")
    outputs = solution.config["clock"]["output_clocks"]
    assert outputs["AD9695_sysref"]["rate"] == 5078125
    found = solution.config["fpga_AD9695"]
    assert found["type"] == "qpll"
    assert 325e6 * found["n"] / found["m"] == found["vco"] == 13e9
    differs = {
        row.path for row in solution.report.rows if row.verdict == "differs"
    }
    assert differs <= {"rx.fpga.n", "rx.fpga.m"}


def check_the_other_adc_misc_entries_stay_blocked():
    for boot_dir in (_AD9083, _AD6676, _FMCOMMS11):
        preset = boards.from_kuiper(boot_dir)
        assert preset.status == "blocked"
        # Nothing is excused: what is missing is a blocker
        assert not preset.reference.waived
        assert not preset.reference.not_modelled


def check_fmcomms11_waits_for_three_models():
    preset = boards.from_kuiper(_FMCOMMS11)
    assert preset.status == "blocked"
    for part in ("ad9625", "ad9162", "adf4355"):
        assert any(repr(part) in text for text in preset.blockers), part


def check_the_boards_without_a_clock_chip_give_their_rates():
    # What the source is asked for, and what it gives: the rates of the tree
    for boot_dir, vcxo, rates in (
        (
            _AD9695,
            None,
            {
                "adc.device-clock": 1.3e9,
                "rx.sysref": 5078125,
                "rx.fpga-ref": 325e6,
                "rx.fpga-link": 325e6,
            },
        ),
        # The FPGA makes the device clock and SYSREF
        (_AD6676, 200e6, {"adc.device-clock": 200e6, "rx.fpga-ref": 200e6}),
        # The PLL clocks both converters, and the ADC the transceivers
        (_FMCOMMS11, 122.88e6, {}),
    ):
        preset = boards.from_kuiper(boot_dir)
        clock = preset.board.clock
        assert clock.part == "fixed_clock", boot_dir
        assert (clock.vcxo_hz, dict(clock.outputs)) == (vcxo, rates), boot_dir
        asked = roles.clocks_asked(preset)
        if boot_dir == _FMCOMMS11:
            assert asked == ["rx.fpga-ref", "tx.fpga-ref"]
        else:
            assert set(asked) == set(rates), boot_dir
        for text in preset.blockers:
            assert "fixed" not in text and "vcxo" not in text, boot_dir


def check_the_adc_misc_subclasses():
    for boot_dir in (_AD9083, _AD9695, _AD6676, _FMCOMMS11):
        preset = boards.from_kuiper(boot_dir)
        # adi,subclass of the two trees with subclass 0
        subclass0 = boot_dir in (_AD9083, _FMCOMMS11)
        for link in preset.design.links:
            assert (link.subclass == 0) == subclass0, boot_dir
        # A link can go without SYSREF, so none is blocked by that
        assert not any("SYSREF" in text for text in preset.blockers), boot_dir


def check_the_ad9083_sysref_is_compared_with_the_driver_rule():
    preset = boards.from_kuiper(_AD9083)
    # The dividers of the QPLL are not entered: the entry is blocked
    assert set(gaps(preset)) == {"rx.fpga.m", "rx.fpga.n"}
    # LMFC 125 MHz / 32 = 3.90625 MHz. It has 781.25 kHz in common with the
    # 100 MHz / 2 of the generator, and half of that is within the 400 kHz
    # of the device tree: 50 MHz / 128
    policy, links = preset.design.sysref, preset.design.links
    assert evaluate(policy, links) == 390625
    assert source_hz(policy) / evaluate(policy, links) == 128


def check_what_makes_the_device_clocks():
    # device_clk of the link core: a transceiver output on the two boards
    # with an oscillator, a clock chip output on the other two
    for boot_dir, inside in (
        (_AD9083, False),
        (_AD9695, False),
        (_AD6676, True),
        (_FMCOMMS11, True),
    ):
        preset = boards.from_kuiper(boot_dir)
        for link in preset.design.links:
            assert link.device_clock == (
                "link_clock" if inside else "external"
            ), boot_dir
        # No clock is asked of the clock chip that the board does not have
        assert preset.reference.model_only == (), boot_dir


def check_the_fmcomms11_receive_resolution():
    # The project has one width of 16 for N and Np, the driver 12 bits
    reference = _reference(_FMCOMMS11)
    rx = reference.links[0].jesd
    assert (rx["N"].value, rx["N"].source) == (16, "hdl")
    assert dict(rx["N"].alt) == {"runtime": 12}
    assert (rx["CS"].value, rx["CS"].source) == (0, "derived")
    (conflict,) = reference.conflicts
    assert conflict.path == "rx.jesd.N"


def check_the_adc_misc_links():
    # M, L, F, S, K, Np, subclass; sample rate; lane rate; PLL; out clock
    expected = {
        (_AD9083, "rx"): (
            (16, 4, 8, 1, 32, 16, 0),
            2e9 / 16,
            10e9,
            "XCVR_QPLL",
            "XCVR_REFCLK_DIV2",
        ),
        (_AD9695, "rx"): (
            (2, 4, 1, 1, 32, 16, 1),
            1.3e9,
            13e9,
            "XCVR_QPLL",
            "XCVR_REFCLK",
        ),
        (_AD6676, "rx"): (
            (2, 2, 2, 1, 16, 16, 1),
            3.2e9 / 16,
            4e9,
            "XCVR_CPLL",
            "XCVR_REFCLK_DIV2",
        ),
        (_FMCOMMS11, "rx"): (
            (1, 8, 1, 4, 32, 16, 0),
            1966.08e6,
            4915.2e6,
            "XCVR_CPLL",
            "XCVR_OUTCLK_PMA",
        ),
        (_FMCOMMS11, "tx"): (
            (2, 8, 1, 2, 32, 16, 0),
            1966.08e6,
            9830.4e6,
            "XCVR_QPLL",
            "XCVR_OUTCLK_PMA",
        ),
    }
    found = {
        (boot_dir, link.name): (
            _framing(link),
            link.sample_rate_hz.value,
            link.lane_rate_hz.value,
            link.xcvr_pll.value,
            link.out_clk.value,
        )
        for boot_dir in (_AD9083, _AD9695, _AD6676, _FMCOMMS11)
        for link in _reference(boot_dir).links
    }
    assert found == expected


def check_the_ad9083_clock_tree():
    # adi,extended-name: reg, M1 output rate over adi,channel-divider
    assert _outputs(_AD9083) == {
        "FPGA_GLBL_CLK": ("", 1, 125e6, 8, ("rx.fpga-link",)),
        "FPGA_REF_CLK": ("", 3, 500e6, 2, ("rx.fpga-ref",)),
        "ADC_REF_CLK": ("", 13, 250e6, 4, ("adc.device-clock",)),
        # The generator: 50 MHz over the K the driver sets
        "DEV_SYSREF": ("", 12, 390625.0, 128, ("rx.sysref",)),
        "FMC_SYSREF": ("", 0, 390625.0, 128, ("rx.fpga-sysref",)),
    }
    clock = {k: v.value for k, v in _reference(_AD9083).clock.items()}
    assert clock == {
        "vcxo": 100e6,
        "vco": 4e9,
        "r1": 1,
        "n2": 10,
        "m1": 4,
        "m1_out": 1e9,
    }


def check_the_ad9695_clocks():
    # No channel is known, and the tree has no driver that sets a rate
    assert _outputs(_AD9695) == {
        "ad9695_clk": ("", None, 1.3e9, None, ("adc.device-clock",)),
        "dev_clk": ("", None, 325e6, None, ("rx.fpga-ref", "rx.fpga-link")),
        "adc_sysref": ("", None, 5078125.0, None, ("rx.sysref",)),
    }
    for output in _reference(_AD9695).outputs:
        assert output.rate_hz.source == "dt"


def check_the_ad6676_clocks():
    assert _outputs(_AD6676) == {
        "clkin": ("", None, 200e6, None, ("adc.device-clock", "rx.fpga-ref")),
        # 4 Gbps / 40
        "rx_out_clk": ("fpga", None, 100e6, None, ("rx.fpga-link",)),
        "sysref_gen": (
            "fpga",
            None,
            781250.0,
            128,
            ("rx.sysref", "rx.fpga-sysref"),
        ),
    }


def check_the_fpga_makes_the_sysref_of_the_ad6676():
    preset = boards.from_kuiper(_AD6676)
    (link,) = preset.design.links
    # 100 MHz / 128, 16 periods of the LMFC of 200 MHz / 16
    assert (link.sysref_period, link.device_clock) == (128, "link_clock")
    assert 100e6 / 128 == 200e6 / 16 / 16 == 781250.0
    assert not any("sysref_gen" in text for text in preset.blockers)


def check_the_fmcomms11_clock_tree():
    # The real rates: the kernel holds the first two at half of them
    assert _outputs(_FMCOMMS11) == {
        "adf4355_pll": (
            "adf4355",
            None,
            3932.16e6,
            1,
            ("dac.device-clock",),
        ),
        "hmc361": ("hmc361", None, 1966.08e6, 2, ("adc.device-clock",)),
        "div_clk": (
            "adc",
            None,
            491.52e6,
            4,
            ("rx.fpga-ref", "tx.fpga-ref"),
        ),
        # 4.9152 Gbps / 40 and 9.8304 Gbps / 40
        "rx_out_clk": ("fpga", None, 122.88e6, None, ("rx.fpga-link",)),
        "tx_out_clk": ("fpga", None, 245.76e6, None, ("tx.fpga-link",)),
    }
    reference = _reference(_FMCOMMS11)
    assert reference.clock["vcxo"].value == 122.88e6
    pll = {k: v.value for k, v in reference.plls["adf4355"].items()}
    assert 122.88e6 / pll["r"] * pll["int"] == pll["vco"] == 3932.16e6
    assert (pll["frac1"], pll["frac2"], pll["rf_div"]) == (0, 0, 1)
