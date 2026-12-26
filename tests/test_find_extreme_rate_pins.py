"""find_extreme_rate and get_max_sample_rates against the FPGA PLL pins.

With a clock chain, find_extreme_rate solves a system built from copies of
the converter, the clock chip and the FPGA it is given. The pins of the
FPGA have to reach that system, and a pin the board cannot do has to be
reported as such, not as a mode without a solution.
"""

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
