"""find_extreme_rate and get_max_sample_rates against the FPGA PLL pins.

With a clock chain, find_extreme_rate solves a system built from copies of
the converter, the clock chip and the FPGA it is given. The pins of the
FPGA have to reach that system, and a pin the board cannot do has to be
reported as such, not as a mode without a solution.
"""

import warnings

import pytest

import adijif
from adijif.sys import Violation

from .common import skip_solver


def _parts(kit="zc706"):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name(kit)
    return adijif.ad9680(), adijif.hmc7044(), fpga


def _search(conv, clock, fpga, **kwargs):
    kwargs.setdefault("mode", "64")
    kwargs.setdefault("jesd_class", "jesd204b")
    return adijif.utils.find_extreme_rate(
        conv, fpga=fpga, clock=clock, vcxo=125e6, **kwargs
    )


def _fpga(result):
    return result["fpga_config"]["fpga_AD9680"]


# -- a pin keyed by the converter reaches the copied system ------------------


def test_clock_chain_search_without_pins_uses_the_qpll():
    skip_solver("CPLEX")
    result = _search(*_parts())

    assert result["bit_clock"] == 10.3125e9
    assert _fpga(result)["type"] == "qpll"


@pytest.mark.parametrize(
    "pin, value",
    [("force_cpll", True), ("sys_clk_select", "XCVR_CPLL")],
)
def test_clock_chain_search_honours_a_pin_keyed_by_the_converter(pin, value):
    # The GTXE2 CPLL stops at 6.6 Gbps. The dict used to be keyed by a
    # copy that was not the converter of the copied system.
    skip_solver("CPLEX")
    conv, clock, fpga = _parts()
    setattr(fpga, pin, {conv: value})

    result = _search(conv, clock, fpga)

    assert _fpga(result)["type"] == "cpll"
    assert result["bit_clock"] == 6.6e9
    plain = _parts()
    setattr(plain[2], pin, value)
    assert _search(*plain)["bit_clock"] == 6.6e9


def test_clock_chain_search_honours_out_clk_select_keyed_by_the_converter():
    skip_solver("CPLEX")
    conv, clock, fpga = _parts()
    fpga.ref_clock_constraint = "Unconstrained"
    fpga.out_clk_select = {conv: "XCVR_REFCLK_DIV2"}

    result = _search(conv, clock, fpga)

    assert _fpga(result)["out_clk_select"] == "XCVR_REFCLK_DIV2"


def test_clock_chain_search_leaves_the_parts_it_was_given_alone():
    skip_solver("CPLEX")
    conv, clock, fpga = _parts()
    pin = {conv: True}
    fpga.force_cpll = pin
    signature = fpga._configuration_signature()

    _search(conv, clock, fpga)

    assert fpga.force_cpll is pin and list(pin) == [conv]
    assert fpga._configuration_signature() == signature
    assert fpga._transceiver_models == {}
    assert conv._sample_clock == 1e9


# -- a pin that is wrong reaches the caller ----------------------------------


@pytest.mark.parametrize(
    "pins, message",
    [
        ({"sys_clk_select": "XCVR_QPLL1"}, "sys_clk_select.*GTXE2"),
        ({"qpll_clkout_rate": 2}, "qpll_clkout_rate 2.*GTXE2"),
        (
            {"force_cpll": True, "sys_clk_select": "XCVR_QPLL0"},
            "force_cpll.*contradicts sys_clk_select",
        ),
    ],
)
@pytest.mark.parametrize("mode", ["64", None])
def test_clock_chain_search_reports_a_pin_the_board_cannot_do(
    pins, message, mode
):
    # Used to come back as "No feasible JESD configuration found"
    conv, clock, fpga = _parts()
    for pin, value in pins.items():
        setattr(fpga, pin, value)

    with pytest.raises(ValueError, match=message):
        _search(conv, clock, fpga, mode=mode, jesd_class=None)


@pytest.mark.parametrize("pin", ["force_cpll", "sys_clk_select"])
def test_clock_chain_search_reports_a_pin_keyed_by_another_converter(pin):
    conv, clock, fpga = _parts()
    value = True if pin == "force_cpll" else "XCVR_CPLL"
    setattr(fpga, pin, {adijif.ad9680(): value})

    with pytest.raises(ValueError, match=f"{pin}.*another converter"):
        _search(conv, clock, fpga)


@pytest.mark.parametrize("mode", ["64", None])
@pytest.mark.parametrize("entry", ["REFCLK", ["XCVR_REFCLK", "REFCLK"], []])
def test_clock_chain_search_reports_a_misspelled_out_clk_select(entry, mode):
    # Changed in place, where the setter does not see it. Used to come back
    # as "No feasible JESD configuration found"
    conv, clock, fpga = _parts()
    fpga.out_clk_select = {conv: "XCVR_REFCLK"}
    fpga._out_clk_select[conv] = entry
    with pytest.raises(ValueError, match="out_clk_select"):
        _search(conv, clock, fpga, mode=mode, jesd_class=None)

    fpga.out_clk_select = ["XCVR_REFCLK"]
    fpga._out_clk_select[:] = entry if isinstance(entry, list) else [entry]
    with pytest.raises(ValueError, match="out_clk_select"):
        _search(conv, clock, fpga, mode=mode, jesd_class=None)


@pytest.mark.parametrize("kit", ["zc706", "zcu102"])
def test_clock_chain_search_reports_out_clk_select_of_another_converter(kit):
    # Found before a transceiver model is built. That of an UltraScale+
    # part fails in a search, and would hide it
    conv, clock, fpga = _parts(kit)
    fpga.out_clk_select = {adijif.ad9680(): "XCVR_REFCLK"}
    with pytest.raises(ValueError, match="out_clk_select.*AD9680"):
        _search(conv, clock, fpga)


def test_out_clk_select_setter_refuses_with_a_value_error():
    _, _, fpga = _parts()
    with pytest.raises(ValueError, match="must be of type converter"):
        fpga.out_clk_select = {"AD9680": "XCVR_REFCLK"}
    with pytest.raises(ValueError, match="REFCLK"):
        fpga.out_clk_select = "REFCLK"


def test_clock_chain_search_skips_a_mode_a_setting_does_not_fit(monkeypatch):
    # A setting can suit one framing and not another (a gearbox, a SYSREF
    # period), so a refusal is about the mode it was met in
    skip_solver("CPLEX")
    get_required_clocks = adijif.ad9680.get_required_clocks

    def refuse_four_lanes(self):
        if self.L == 4:
            raise ValueError("not with four lanes")
        return get_required_clocks(self)

    monkeypatch.setattr(adijif.ad9680, "get_required_clocks", refuse_four_lanes)
    with pytest.warns(
        UserWarning, match=r"\d+ are refused, the first.*with four lanes"
    ):
        result = _search(*_parts(), mode=None, jesd_class=None)
    assert result["L"] != 4
    assert result["bit_clock"] == 10.3125e9


def _said(**kwargs):
    """Result of a search with SYSREF from the FPGA, and its warnings."""
    conv, clock, fpga = _parts()
    conv.sysref_source = "fabric"
    fpga.ref_clock_constraint = "Unconstrained"
    fpga.sysref_period = kwargs.pop("period")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = _search(
            conv, clock, fpga, target="sample", sense="min", **kwargs
        )
    return result, [str(w.message) for w in caught if w.category is UserWarning]


def test_clock_chain_search_says_which_modes_a_setting_left_out():
    # The multiframe of six modes is 16 cycles of the device clock, and one
    # of these has the lowest sample rate
    skip_solver("CPLEX")
    best, said = _said(period=128, mode=None, jesd_class=None)
    assert best["sample_clock"] == 300e6 and said == []

    best, said = _said(period=8, mode=None, jesd_class=None)
    assert best["sample_clock"] == 312.5e6
    (text,) = said
    assert "of the 15 JESD modes of AD9680" in text
    assert "6 are refused, the first, mode '1' (jesd204b), because" in text
    assert "sysref_period" in text and "A multiple of 16" in text


# -- an error in the code of a model is no answer about the mode -------------


def _break_the_model(monkeypatch, lanes=None):
    """Make the converter model fail as one that needs a number does."""
    get_required_clocks = adijif.ad9680.get_required_clocks

    def fail(self):
        if lanes is None or self.L == lanes:
            raise TypeError("made up: not iterable")
        return get_required_clocks(self)

    monkeypatch.setattr(adijif.ad9680, "get_required_clocks", fail)


@pytest.mark.parametrize("mode, count", [("64", 1), (None, 9)])
def test_clock_chain_search_names_the_error_of_a_model(
    monkeypatch, mode, count
):
    # Used to come back as "No feasible JESD configuration found"
    skip_solver("CPLEX")
    _break_the_model(monkeypatch)
    with pytest.raises(RuntimeError) as error:
        _search(*_parts(), mode=mode, jesd_class=None)
    text = str(error.value)
    assert "TypeError: made up: not iterable" in text
    assert f"{count} stopped with an error in a model" in text
    assert "feasible" not in text
    assert isinstance(error.value.__cause__, TypeError)


def test_clock_chain_search_goes_on_after_an_error_of_a_model(monkeypatch):
    skip_solver("CPLEX")
    _break_the_model(monkeypatch, lanes=4)
    with pytest.warns(
        UserWarning, match="stopped with an error in a model.*TypeError"
    ):
        result = _search(*_parts(), mode=None, jesd_class=None)
    assert result["L"] != 4
    assert result["bit_clock"] == 10.3125e9


def test_clock_chain_search_names_the_error_of_a_mode_change(monkeypatch):
    skip_solver("CPLEX")

    def fail(self, mode, jesd_class):
        raise KeyError("made up")

    conv, clock, fpga = _parts()
    monkeypatch.setattr(adijif.ad9680, "set_quick_configuration_mode", fail)
    for kwargs in ({"clock": clock, "vcxo": 125e6}, {}):
        with pytest.raises(RuntimeError, match="KeyError: 'made up'"):
            adijif.utils.find_extreme_rate(
                conv, fpga=fpga, mode="64", jesd_class="jesd204b", **kwargs
            )


# -- a gearbox in the link layer ---------------------------------------------


@pytest.mark.parametrize("mode, octets", [("2", 8), ("24", 3)])
def test_clock_chain_search_checks_a_sysref_of_the_fpga_behind_a_gearbox(
    mode, octets
):
    # The samples per device clock were still a solver expression in the
    # check of the solved mode, which ended the search with a TypeError
    skip_solver("CPLEX")
    conv, clock, fpga = adijif.adrv9009_rx(), *_parts()[1:]
    conv.sysref_source = "fabric"
    fpga.ref_clock_constraint = "Unconstrained"
    fpga.sysref_period = 192 if octets == 3 else 128
    result = adijif.utils.find_extreme_rate(
        conv,
        target="sample",
        mode=mode,
        jesd_class="jesd204b",
        clock=clock,
        fpga=fpga,
        vcxo=125e6,
    )
    assert result["F"] == octets
    config = result["fpga_config"]["fpga_ADRV9009_RX"]
    assert config["use_gearbox"]
    # 8 * L * width of the transport layer / (M * Np), F octets or 2 * F
    width = {8: 8, 3: 6}[octets]
    samples = 8 * result["L"] * width / (result["M"] * result["Np"])
    assert config["transport_samples_per_clock"] == samples
    device_clock = result["sample_clock"] / samples
    assert config["sysref_rate"] == pytest.approx(
        device_clock / fpga.sysref_period
    )


# -- a mode the solver cannot solve is still skipped -------------------------


def test_clock_chain_search_with_no_solvable_mode_says_so():
    # The reference cannot be the link clock and twice the link clock
    skip_solver("CPLEX")
    conv, clock, fpga = _parts()
    fpga.out_clk_select = "XCVR_REFCLK_DIV2"

    with pytest.raises(Exception, match="No feasible JESD configuration"):
        _search(conv, clock, fpga, mode=None, jesd_class=None)


def test_clock_chain_search_skips_a_mode_the_solver_cannot_solve(monkeypatch):
    skip_solver("CPLEX")
    solve = adijif.system._solve_cplex
    refused = []

    def no_solution_at_four_lanes(self):
        if self.converter.L == 4:
            refused.append(self.converter.L)
            raise Exception("No solution found")
        return solve(self)

    monkeypatch.setattr(
        adijif.system, "_solve_cplex", no_solution_at_four_lanes
    )

    result = _search(*_parts(), mode=None, jesd_class=None)

    assert refused
    assert result["L"] != 4
    assert result["bit_clock"] == 10.3125e9


# -- the result is checked like any solve ------------------------------------


def test_clock_chain_search_verifies_the_result_it_returns(monkeypatch):
    skip_solver("CPLEX")
    checked = []
    verify = adijif.system.verify_solution

    def spy(self, config):
        checked.append(config)
        return verify(self, config)

    monkeypatch.setattr(adijif.system, "verify_solution", spy)

    result = _search(*_parts())

    assert len(checked) == 1
    assert checked[0]["clock"] == result["clock_config"]
    assert checked[0]["fpga_AD9680"] == _fpga(result)
    assert checked[0]["jesd_AD9680"]["bit_clock"] == result["bit_clock"]


def test_clock_chain_search_raises_when_the_result_breaks_a_clock_rule(
    monkeypatch,
):
    skip_solver("CPLEX")
    broken = Violation("zc706_AD9680_ref_clk", 1.0, 2.0, "made up")

    def check(system, config):
        return [broken]

    system_init = adijif.system.__init__

    def init(self, *args, **kwargs):
        system_init(self, *args, **kwargs)
        self.solution_checks = [check]

    monkeypatch.setattr(adijif.system, "__init__", init)

    with pytest.raises(adijif.SolutionVerificationError) as error:
        _search(*_parts(), mode=None, jesd_class=None)

    assert error.value.violations[0] is broken


# -- the lane rate ceiling of the helpers without a clock chain --------------
#
# get_max_sample_rates and find_extreme_rate without a clock take one
# ceiling from the FPGA: the highest lane rate of QPLL0. qpll_clkout_rate
# given for every link moves it; the pins that choose a PLL do not.


def _ceiling(fpga):
    """Highest lane rate of an AD9081 TX (limit 24.75 Gbps) on the FPGA."""
    results = adijif.utils.get_max_sample_rates(adijif.ad9081_tx(), fpga)
    return max(entry["bit_clock"] for entry in results)


def _kit(kit, **pins):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name(kit)
    for pin, value in pins.items():
        setattr(fpga, pin, value)
    return fpga


@pytest.mark.parametrize(
    "rate, expected",
    [
        (None, 24.75e9),
        # HALF: lane rate = VCO / D, and the QPLL0 VCO stops at 16.375 GHz.
        # Used to be credited with the FULL rate ceiling.
        (2, 16.375e9),
        ([2], 16.375e9),
        (1, 24.75e9),
        ([1, 2], 24.75e9),
    ],
)
def test_max_sample_rates_on_gty_follow_qpll_clkout_rate(rate, expected):
    assert _ceiling(_kit("vcu118", qpll_clkout_rate=rate)) == expected


def test_max_sample_rates_on_gth_are_the_same_pinned_to_half():
    assert _ceiling(_kit("zcu102")) == 16.375e9
    assert _ceiling(_kit("zcu102", qpll_clkout_rate=2)) == 16.375e9


def test_extreme_rate_without_clock_follows_qpll_clkout_rate():
    skip_solver("CPLEX")
    conv = adijif.ad9081_tx()

    pinned = adijif.utils.find_extreme_rate(
        conv, fpga=_kit("vcu118", qpll_clkout_rate=2)
    )
    free = adijif.utils.find_extreme_rate(conv, fpga=_kit("vcu118"))

    # The sample clock is an integer variable: the nearest rate below
    assert pinned["bit_clock"] <= 16.375e9
    assert pinned["bit_clock"] == pytest.approx(16.375e9, rel=1e-9)
    assert free["bit_clock"] == pytest.approx(24.75e9, rel=1e-9)


def test_max_sample_rates_pinned_to_half_are_rates_the_pinned_fpga_accepts():
    fpga = _kit("vcu118", qpll_clkout_rate=2)
    conv = adijif.ad9081_tx()

    results = adijif.utils.get_max_sample_rates(conv, fpga)

    assert results
    for entry in results:
        assert entry["bit_clock"] <= 16.375e9


@pytest.mark.parametrize(
    "kit, rate, message",
    [
        ("zcu102", 1, "qpll_clkout_rate 1.*GTHE4.*2 \\(HALF\\)"),
        ("zc706", 2, "qpll_clkout_rate 2.*GTXE2 has no QPLL output rate"),
    ],
)
def test_max_sample_rates_report_a_rate_the_transceiver_lacks(
    kit, rate, message
):
    # As a solve of the same FPGA does
    fpga = _kit(kit, qpll_clkout_rate=rate)

    with pytest.raises(ValueError, match=message):
        adijif.utils.get_max_sample_rates(adijif.ad9081_tx(), fpga)
    with pytest.raises(ValueError, match=message):
        adijif.utils.find_extreme_rate(adijif.ad9081_tx(), fpga=fpga)


@pytest.mark.parametrize(
    "kit, pins",
    [
        # The CPLL of a GTY stops at 12.5 Gbps; the helpers do not look
        ("vcu118", {"sys_clk_select": "XCVR_CPLL"}),
        ("vcu118", {"force_cpll": True}),
        ("vcu118", {"force_qpll1": True}),
        ("vcu118", {"disable_qpll1": True}),
        ("vcu118", {"out_clk_select": "XCVR_REFCLK"}),
        ("zc706", {"sys_clk_select": "XCVR_CPLL"}),
    ],
)
def test_max_sample_rates_do_not_take_the_other_pins_into_account(kit, pins):
    # Documented in get_max_sample_rates and find_extreme_rate
    assert _ceiling(_kit(kit, **pins)) == _ceiling(_kit(kit))


def test_max_sample_rates_do_not_take_a_per_link_rate_into_account():
    conv = adijif.ad9081_tx()
    fpga = _kit("vcu118", qpll_clkout_rate={conv: 2})

    results = adijif.utils.get_max_sample_rates(conv, fpga)

    assert max(entry["bit_clock"] for entry in results) == 24.75e9
