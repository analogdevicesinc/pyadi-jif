"""Links whose lanes are in one transceiver quad share its QPLL.

A quad of a 7 series, UltraScale or UltraScale+ part has one COMMON block with
one reference, one M (QPLL_REFCLK_DIV), one N (QPLL_FBDIV) and one output rate
(QPLL_CLKOUT_RATE) per QPLL (ADI HDL 4840c81f2,
library/xilinx/util_adxcvr/util_adxcvr_xcm.v). The CPLL and the output divider
are in the channel.
"""

import copy
import math

import pytest

import adijif
from adijif.sys.verification import check_fpga_shared_quads

from .common import skip_solver

KEYS = ("type", "m", "n", "d", "clkout_rate")


def _daq2(kit, adc_rate=1e9, dac_rate=1e9, clock="hmc7044"):
    """AD9680 and AD9144 with lanes at 10 times their sample rate."""
    system = adijif.system(
        ["ad9680", "ad9144"], clock, "xilinx", 125e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    adc, dac = system.converter
    adc.sample_clock = adc_rate
    adc.decimation = 1
    adc.set_quick_configuration_mode(str(0x88))
    dac.sample_clock = dac_rate
    dac.interpolation = 1
    dac.set_quick_configuration_mode("4")
    adc.K = dac.K = 32
    return system


def _mxfe(kit="vcu118"):
    """AD9081 at 375 MSPS: 66 / 64 * 4 * 16 / L bits per sample and lane.

    ADC on two lanes at 12.375 Gbps, DAC on one lane at 24.75 Gbps.
    """
    system = adijif.system("ad9081", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.force_qpll = True
    adc, dac = system.converter.adc, system.converter.dac
    adc.sample_clock = dac.sample_clock = 375e6
    adc.datapath.cddc_decimations = [2] * 4
    adc.datapath.fddc_decimations = [4] * 8
    dac.datapath.cduc_interpolation = 4
    dac.datapath.fduc_interpolation = 4
    adc.set_quick_configuration_mode("6.0", "jesd204c")
    dac.set_quick_configuration_mode("1", "jesd204c")
    return system


def _pll(cfg, name):
    link = cfg[f"fpga_{name}"]
    return {key: link[key] for key in KEYS if key in link}


def _reference(system, cfg, name):
    outputs = cfg["clock"]["output_clocks"]
    return outputs[f"{system.fpga.name}_{name}_ref_clk"]["rate"]


# -- what a quad has one of -------------------------------------------------


@pytest.mark.parametrize("kit", ["zc706", "zcu102"])
def test_links_at_two_lane_rates_run_from_one_qpll(kit):
    skip_solver("CPLEX")
    # 10 Gbps = 250 MHz * 40 / (1 * 1), and 5 Gbps the same with D = 2.
    # The GTX has the VCO / 2 in front of D and 2 bits per cycle, the QPLL of
    # the GTH its HALF rate: the lane rate is VCO / D on both.
    system = _daq2(kit, dac_rate=5e8, clock="ad9523_1")
    adc, dac = system.converter
    system.fpga.force_qpll = True
    system.fpga.xcvr_pll_dividers = {adc: {"m": 1, "n": 40}}
    system.fpga.shared_quads = [[adc, dac]]
    cfg = system.solve({"AD9680_fpga_ref_clk": 250e6})

    rate = {"clkout_rate": 2} if kit == "zcu102" else {}
    assert _pll(cfg, "AD9680") == {
        "type": "qpll",
        "m": 1,
        "n": 40,
        "d": 1,
        **rate,
    }
    assert _pll(cfg, "AD9144") == {
        "type": "qpll",
        "m": 1,
        "n": 40,
        "d": 2,
        **rate,
    }
    assert _reference(system, cfg, "AD9680") == 250e6
    assert _reference(system, cfg, "AD9144") == 250e6


@pytest.mark.parametrize("kit", ["zc706", "zcu102"])
def test_two_references_cannot_feed_one_qpll(kit):
    skip_solver("CPLEX")
    pins = {"AD9680_fpga_ref_clk": 250e6, "AD9144_fpga_ref_clk": 500e6}
    system = _daq2(kit, clock="ad9523_1")
    system.fpga.force_qpll = True
    assert _pll(system.solve(dict(pins)), "AD9144")["n"] == 20

    system.fpga.shared_quads = [system.converter]
    with pytest.raises(Exception, match="No solution found"):
        system.solve(dict(pins))


def test_a_link_on_the_cpll_is_free():
    skip_solver("CPLEX")
    system = _daq2("zcu102", clock="ad9523_1")
    adc, dac = system.converter
    system.fpga.sys_clk_select = {adc: "XCVR_CPLL", dac: "XCVR_QPLL0"}
    system.fpga.shared_quads = [[adc, dac]]

    cfg = system.solve(
        {"AD9680_fpga_ref_clk": 250e6, "AD9144_fpga_ref_clk": 500e6}
    )

    # CPLL: VCO = 10 Gbps * 1 / 2; QPLL: 500 MHz * 20
    assert cfg["fpga_AD9680"]["type"] == "cpll"
    assert cfg["fpga_AD9680"]["vco"] == pytest.approx(5e9)
    assert _pll(cfg, "AD9144")["n"] == 20


def test_the_output_rate_of_a_gty_is_shared():
    skip_solver("CPLEX")
    system = _mxfe()
    alone = system.solve()
    # 12.375 Gbps needs a VCO of 12.375 GHz, and HALF rate (2) with D = 1
    # is what a link alone has. 24.75 Gbps is over the 16.375 Gbps of HALF.
    assert _pll(alone, "adc")["clkout_rate"] == 2
    assert _pll(alone, "dac")["clkout_rate"] == 1

    converter = system.converter
    system.fpga.shared_quads = [[converter.adc, converter.dac]]
    cfg = system.solve()

    adc, dac = _pll(cfg, "adc"), _pll(cfg, "dac")
    # FULL rate: the lane rate is 2 * VCO / D
    assert (adc.pop("d"), dac.pop("d")) == (2, 1)
    assert adc == dac
    assert adc["clkout_rate"] == 1
    assert cfg["fpga_adc"]["vco"] == cfg["fpga_dac"]["vco"] == 12.375e9
    reference = _reference(system, cfg, "adc")
    assert reference == _reference(system, cfg, "dac")
    assert reference * adc["n"] / adc["m"] == pytest.approx(12.375e9)


def test_half_rate_stays_the_spelling_where_no_link_needs_full():
    skip_solver("CPLEX")
    system = _daq2("vcu118", dac_rate=5e8)
    system.fpga.force_qpll = True
    system.fpga.shared_quads = [system.converter]

    cfg = system.solve()

    assert (_pll(cfg, "AD9680")["clkout_rate"], cfg["fpga_AD9680"]["d"]) == (
        2,
        1,
    )
    assert (_pll(cfg, "AD9144")["clkout_rate"], cfg["fpga_AD9144"]["d"]) == (
        2,
        2,
    )


def test_versal_shares_the_lcpll():
    skip_solver("CPLEX")
    pins = {"AD9680_fpga_ref_clk": 250e6, "AD9144_fpga_ref_clk": 250e6}
    system = _daq2("vck190", dac_rate=5e8)
    adc, dac = system.converter
    # N of an RPLL ends at 25, so both links are on the LCPLL
    system.fpga.xcvr_pll_dividers = {adc: {"n": 40}, dac: {"n": 40}}
    system.fpga.shared_quads = [[adc, dac]]

    cfg = system.solve(dict(pins))

    one, other = _pll(cfg, "AD9680"), _pll(cfg, "AD9144")
    assert other.pop("d") == 2 * one.pop("d")
    assert one == other
    # 250 MHz * 40 = 10 GHz, in the 8 to 16.375 GHz of the LCPLL
    assert one["type"] == "lcpll" and one["m"] == 1


def test_versal_shares_the_fractional_part_of_n():
    skip_solver("CPLEX")
    # Both links at 24.75 Gbps, over the 16 Gbps of the 8 GHz RPLL
    system = _mxfe("vck190")
    system.fpga.force_qpll = False
    adc, dac = system.converter.adc, system.converter.dac
    adc.set_quick_configuration_mode("2.0", "jesd204c")
    system.fpga.shared_quads = [[adc, dac]]
    system.fpga.xcvr_pll_fractional_n = True
    system.initialize({"adc_fpga_ref_clk": 300e6})
    # Said of one link: 0.25 is 2**18 / 2**20, and 2**14 / 2**16 as well
    width = system.fpga._quad_config(adc)[f"{adc.name}_sdm_width_lcpll"]
    system.model.add(width == 20)

    cfg = system.do_solve()

    # The VCO is 12.375 GHz = 300 MHz * 41.25: no N / M up to 160 / 4 is
    for name in ("adc", "dac"):
        link = cfg[f"fpga_{name}"]
        assert _reference(system, cfg, name) == 300e6
        assert (link["type"], link["m"], link["n"]) == ("lcpll", 1, 41)
        assert link["n_dot_frac"] == 41.25
        assert (link["clkout_rate"], link["d"]) == (1, 1)
        assert (link["sdm_data"], link["sdm_width"]) == (2**18, 20)

    wrong = copy.deepcopy(cfg)
    wrong["fpga_dac"].update(sdm_data=2**14, sdm_width=16)
    found = check_fpga_shared_quads(system, wrong)
    assert [item.clock.split()[0] for item in found] == [
        "sdm_data",
        "sdm_width",
    ]


def test_a_fraction_of_one_link_needs_it_allowed_for_the_quad():
    skip_solver("CPLEX")
    system = _mxfe("vck190")
    system.fpga.force_qpll = False
    adc, dac = system.converter.adc, system.converter.dac
    adc.set_quick_configuration_mode("2.0", "jesd204c")
    system.fpga.shared_quads = [[adc, dac]]
    # The other link has the same LCPLL, so its divider would have it too
    system.fpga.xcvr_pll_fractional_n = {adc: True}
    with pytest.raises(Exception, match="xcvr_pll_fractional_n") as error:
        system.solve({"adc_fpga_ref_clk": 300e6, "dac_fpga_ref_clk": 300e6})
    assert "dac (24.75 Gbps from 300 MHz)" in str(error.value)
    assert "adc (" not in str(error.value)


# -- which PLLs go together -------------------------------------------------


def test_a_quad_runs_one_of_qpll0_and_qpll1():
    skip_solver("CPLEX")
    # util_adxcvr.v:2667-2690: qpll_sel powers one of the two down
    system = _daq2("zcu102")
    adc, dac = system.converter
    system.fpga.sys_clk_select = {adc: "XCVR_QPLL0", dac: "XCVR_QPLL1"}
    cfg = system.solve()
    assert (cfg["fpga_AD9680"]["type"], cfg["fpga_AD9144"]["type"]) == (
        "qpll",
        "qpll1",
    )

    system.fpga.shared_quads = [[adc, dac]]
    with pytest.raises(ValueError, match="one of its two QPLLs"):
        system.solve()


def test_versal_links_can_be_on_an_lcpll_and_an_rpll():
    skip_solver("CPLEX")
    system = _daq2("vck190")
    adc, dac = system.converter
    # 13 to 160 for the LCPLL, 5 to 25 and 80 for the RPLL. A VCO of 5 GHz
    # (250 MHz * 20) is under the 8 GHz of an LCPLL.
    system.fpga.xcvr_pll_dividers = {
        adc: {"m": 1, "n": 40},
        dac: {"m": 1, "n": 20},
    }
    system.fpga.shared_quads = [[adc, dac]]

    cfg = system.solve(
        {"AD9680_fpga_ref_clk": 250e6, "AD9144_fpga_ref_clk": 250e6}
    )

    assert cfg["fpga_AD9680"]["type"] == "lcpll"
    assert cfg["fpga_AD9144"]["type"] == "rpll"


def test_lane_rates_that_do_not_fit_leave_one_link_the_cpll():
    skip_solver("CPLEX")
    # 10 and 6 Gbps are no power of two apart
    system = _daq2("zcu102", dac_rate=6e8)
    system.fpga.shared_quads = [system.converter]
    cfg = system.solve()
    assert "cpll" in (cfg["fpga_AD9680"]["type"], cfg["fpga_AD9144"]["type"])

    system.fpga.force_qpll = True
    with pytest.raises(ValueError, match="no output dividers make"):
        system.solve()


def test_dividers_that_contradict_are_named():
    skip_solver("CPLEX")
    system = _daq2("zc706")
    adc, dac = system.converter
    system.fpga.xcvr_pll_dividers = {adc: {"n": 40}, dac: {"n": 20}}
    system.fpga.shared_quads = [[adc, dac]]
    with pytest.raises(ValueError, match="n 40 and 20"):
        system.solve()


def test_output_rates_that_contradict_are_named():
    skip_solver("CPLEX")
    system = _daq2("vcu118")
    adc, dac = system.converter
    system.fpga.force_qpll = True
    system.fpga.qpll_clkout_rate = {adc: 1, dac: 2}
    system.fpga.shared_quads = [[adc, dac]]
    with pytest.raises(ValueError, match=r"output rates are \[1\] and \[2\]"):
        system.solve()


# -- groups -----------------------------------------------------------------


def _three_links():
    """Links at 24.75, 12.375 and 6.1875 Gbps: 375 MSPS on 1, 2, 4 lanes."""
    system = adijif.system(
        ["ad9081_tx", "ad9081_rx", "ad9081_rx"],
        "hmc7044",
        "xilinx",
        125e6,
        solver="CPLEX",
    )
    system.fpga.setup_by_dev_kit_name("vcu118")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.force_qpll = True
    dac, *adcs = system.converter
    dac.sample_clock = 375e6
    dac.datapath.cduc_interpolation = 4
    dac.datapath.fduc_interpolation = 4
    dac.set_quick_configuration_mode("1", "jesd204c")
    for number, mode, adc in zip((1, 2), ("6.0", "11.0"), adcs, strict=True):
        adc.name = f"RX{number}"
        adc.sample_clock = 375e6
        adc.datapath.cddc_decimations = [2] * 4
        adc.datapath.fddc_decimations = [4] * 8
        adc.set_quick_configuration_mode(mode, "jesd204c")
    return system


def test_a_link_in_two_groups_ties_them():
    skip_solver("CPLEX")
    system = _three_links()
    dac, first, second = system.converter
    # The DAC needs FULL rate, which reaches the second ADC over the first
    system.fpga.shared_quads = [[dac, first], [first, second]]

    cfg = system.solve()

    found = [_pll(cfg, name) for name in (dac.name, "RX1", "RX2")]
    # 2 * 12.375 GHz / D = 24.75, 12.375 and 6.1875 Gbps
    assert [link.pop("d") for link in found] == [1, 2, 4]
    assert found[0] == found[1] == found[2]
    assert found[0]["clkout_rate"] == 1


@pytest.mark.parametrize(
    "groups, message",
    [
        (lambda s: "ab", "list of groups"),
        (lambda s: [s.converter[0]], "list of groups"),
        (lambda s: [[s.converter[0]]], "two or more"),
        (lambda s: [[]], "two or more"),
        (lambda s: [[s.converter[0], s.converter[0]]], "two or more"),
        (lambda s: [["AD9680", "AD9144"]], "not a converter object"),
        (
            lambda s: [[s.converter[0], adijif.ad9081()]],
            "links of it that share a quad: adc, dac",
        ),
    ],
)
def test_a_group_that_is_no_group_is_refused(groups, message):
    system = _daq2("zcu102")
    with pytest.raises(ValueError, match=message):
        system.fpga.shared_quads = groups(system)
    assert system.fpga.shared_quads == ()


def test_a_converter_of_another_system_is_refused():
    skip_solver("CPLEX")
    system = _daq2("zcu102")
    system.fpga.shared_quads = [[system.converter[0], adijif.ad9144()]]
    with pytest.raises(ValueError, match="this system has no link for"):
        system.solve()


# -- a system that was solved -----------------------------------------------


def test_setting_and_clearing_after_a_solve_rebuilds():
    skip_solver("CPLEX")
    pins = {"AD9680_fpga_ref_clk": 250e6, "AD9144_fpga_ref_clk": 500e6}
    system = _daq2("zc706", clock="ad9523_1")
    system.solve(dict(pins))
    system.fpga.shared_quads = [system.converter]
    with pytest.raises(Exception, match="No solution found"):
        system.solve(dict(pins))
    system.fpga.shared_quads = None
    assert _pll(system.solve(dict(pins)), "AD9144")["n"] == 20


def test_the_order_of_a_group_is_no_change():
    system = _daq2("zc706")
    adc, dac = system.converter
    fpga = system.fpga
    fpga.shared_quads = [[adc, dac]]
    before = fpga._configuration_signature([adc, dac])
    fpga.shared_quads = [[dac, adc], [adc, dac]]
    assert fpga._configuration_signature([adc, dac]) == before


@pytest.mark.parametrize(
    "key, value, count", [("m", 2, 1), ("n", 80, 1), ("type", "qpll1", 1)]
)
def test_the_check_after_a_solve_sees_two_settings(key, value, count):
    skip_solver("CPLEX")
    system = _daq2("zcu102")
    system.fpga.force_qpll = True
    system.fpga.shared_quads = [system.converter]
    cfg = system.solve()
    assert check_fpga_shared_quads(system, cfg) == []
    wrong = copy.deepcopy(cfg)
    wrong["fpga_AD9144"][key] = value

    found = check_fpga_shared_quads(system, wrong)

    assert len(found) == count
    assert "AD9680 and AD9144" in str(found[0])
    system.fpga.shared_quads = None
    assert check_fpga_shared_quads(system, wrong) == []


def test_the_check_compares_the_references_and_skips_a_cpll():
    skip_solver("CPLEX")
    system = _daq2("zcu102")
    system.fpga.force_qpll = True
    system.fpga.shared_quads = [system.converter]
    wrong = copy.deepcopy(system.solve())
    output = wrong["clock"]["output_clocks"]["zcu102_AD9144_ref_clk"]
    output["rate"] *= 2

    (found,) = check_fpga_shared_quads(system, wrong)
    assert math.isclose(found.actual, 2 * found.expected)

    wrong["fpga_AD9144"]["type"] = "cpll"
    assert check_fpga_shared_quads(system, wrong) == []
