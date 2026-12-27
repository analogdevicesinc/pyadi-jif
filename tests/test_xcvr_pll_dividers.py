"""The dividers of the transceiver PLL of a link can be given.

Several sets give one VCO, and the solver returns any of them. The numbers
here are worked out from the PLL equations of the user guides (UG476 for
GTXE2, UG576 for GTHE4, AM002 for Versal):

- CPLL: VCO = reference * N1 * N2 / M, lane rate = 2 * VCO / D
- QPLL at HALF rate: VCO = reference * N / M, lane rate = VCO / D

A link at 10 Gbps with its reference at the link clock of 250 MHz is then a
CPLL at 5 GHz with N1 * N2 / M = 20, or a QPLL at 10 GHz with N / M = 40.
"""

import copy

import pytest

import adijif
from adijif.sys.verification import check_fpga_pll_dividers

from .common import skip_solver


def _ad9680(kit="zcu102", sample_clock=1e9):
    """AD9680 (M=2, L=4, 204B) on one link; 10 Gbps at 1 GSPS."""
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    system.converter.sample_clock = sample_clock
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    return system


def _daq2():
    """AD9680 and AD9144 at 10 Gbps each, on a ZCU102."""
    system = adijif.system(
        ["ad9680", "ad9144"], "ad9523_1", "xilinx", 125e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = system.converter
    adc.sample_clock = 1e9
    adc.decimation = 1
    adc.set_quick_configuration_mode(str(0x88))
    dac.sample_clock = 1e9
    dac.interpolation = 1
    dac.set_quick_configuration_mode("4")
    for link in (adc, dac):
        link.K = 32
    return system


def _found(cfg, name="AD9680"):
    """PLL and dividers of a link in a solution."""
    link = cfg[f"fpga_{name}"]
    keys = ("m", "n", "n1", "n2", "d")
    return link["type"], {key: link[key] for key in keys if key in link}


# -- the set that is given is the one that is used --------------------------


@pytest.mark.parametrize(
    "dividers, pll, vco",
    [
        ({"m": 1, "n1": 5, "n2": 4}, "cpll", 5e9),
        ({"m": 1, "n1": 4, "n2": 5}, "cpll", 5e9),
        ({"m": 1, "n": 40}, "qpll", 10e9),
        ({"m": 2, "n": 80}, "qpll", 10e9),
        ({"m": 3, "n": 120}, "qpll", 10e9),
        ({"m": 4, "n": 160}, "qpll", 10e9),
    ],
)
def test_each_set_of_one_vco_can_be_given(dividers, pll, vco):
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.disable_qpll1 = True
    system.fpga.xcvr_pll_dividers = {system.converter: dividers}

    cfg = system.solve()

    assert _found(cfg) == (pll, {**dividers, "d": 1})
    assert cfg["fpga_AD9680"]["vco"] == vco


def test_a_7_series_transceiver_takes_them():
    # QPLL of a GTXE2: 250 MHz * 80 / 2 = 10 GHz, in the upper band
    skip_solver("CPLEX")
    system = _ad9680("zc706")
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 2, "n": 80}}

    assert _found(system.solve()) == ("qpll", {"m": 2, "n": 80, "d": 1})


def test_one_divider_can_be_given_alone():
    # N1 = 4 leaves N2 = 5 and M = 1: 40 / 2 is beyond 4 * 5
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {system.converter: {"n1": 4}}

    assert _found(system.solve()) == (
        "cpll",
        {"m": 1, "n1": 4, "n2": 5, "d": 1},
    )


def test_a_link_with_a_fixed_reference_takes_them():
    # The reference is a number and no variable of the solver
    skip_solver("CPLEX")
    system = adijif.system(
        "ad9680", "fixed_clock", "xilinx", None, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    system.clock.rates = {
        "AD9680_ref_clk": 1e9,
        "AD9680_sysref": 7.8125e6,
        "zcu102_AD9680_ref_clk": 250e6,
        "zcu102_AD9680_device_clk": 250e6,
    }
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 2, "n": 80}}
    system.fpga.disable_qpll1 = True

    cfg = system.solve()

    assert _found(cfg) == ("qpll", {"m": 2, "n": 80, "d": 1})
    assert cfg["fpga_AD9680"]["vco"] == 10e9


@pytest.mark.parametrize("n, m", [(40, 1), (80, 2)])
def test_a_versal_transceiver_takes_them(n, m):
    # LCPLL at 10 GHz and HALF rate, D = 1; no fractional part next to a
    # feedback divider that is given
    skip_solver("CPLEX")
    system = _ad9680("vck190")
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": m, "n": n}}

    link = system.solve()["fpga_AD9680"]

    # N = 80 is one of the RPLL as well, which ends at 8 GHz
    assert link["type"] == "lcpll"
    assert (link["n"], link["m"], link["vco"]) == (n, m, 10e9)
    assert "sdm_data" not in link


def test_only_the_link_that_is_named_is_pinned():
    skip_solver("CPLEX")
    system = _daq2()
    adc, dac = system.converter
    system.fpga.force_qpll = True
    system.fpga.xcvr_pll_dividers = {
        adc: {"m": 2, "n": 80},
        dac: {"m": 1, "n": 40},
    }
    cfg = system.solve()
    assert _found(cfg) == ("qpll", {"m": 2, "n": 80, "d": 1})
    assert _found(cfg, "AD9144") == ("qpll", {"m": 1, "n": 40, "d": 1})

    system.fpga.xcvr_pll_dividers = {adc: None, dac: {"m": 4, "n": 160}}
    cfg = system.solve()
    assert _found(cfg, "AD9144") == ("qpll", {"m": 4, "n": 160, "d": 1})
    kind, free = _found(cfg)
    assert kind == "qpll"
    assert free["n"] == 40 * free["m"]


def test_a_set_that_makes_another_rate_has_no_solution():
    # 250 MHz * 80 / 1 is 20 GHz, above the QPLL, and D = 2 is no way out
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 1, "n": 80}}

    with pytest.raises(Exception, match="No solution found"):
        system.solve()


# -- which PLL the dividers are for -----------------------------------------


def _allowed(system):
    """PLLs the solver may choose for the one link."""
    system.initialize()
    model = system.fpga._transceiver_models[system.converter.name]
    return {
        name
        for name, pll in model.plls.items()
        if name.lower() not in system.fpga._get_pll_pins(system.converter)[1]
    }


@pytest.mark.parametrize(
    "kit, dividers, plls",
    [
        ("zcu102", None, {"CPLL", "QPLL", "QPLL1"}),
        ("zcu102", {"n1": 5}, {"CPLL"}),
        ("zcu102", {"n": 40}, {"QPLL", "QPLL1"}),
        # Every PLL has an M, a CPLL one of 1 or 2
        ("zcu102", {"m": 2}, {"CPLL", "QPLL", "QPLL1"}),
        ("zcu102", {"m": 3}, {"QPLL", "QPLL1"}),
        ("vck190", {"n": 80}, {"RPLL", "LCPLL"}),
        # 5 to 25 and 80 on the RPLL, 13 to 160 on the LCPLL
        ("vck190", {"n": 40}, {"LCPLL"}),
        ("vck190", {"n": 10}, {"RPLL"}),
    ],
)
def test_the_dividers_leave_the_plls_that_can_have_them(kit, dividers, plls):
    system = _ad9680(kit)
    if dividers is not None:
        system.fpga.xcvr_pll_dividers = {system.converter: dividers}

    assert _allowed(system) == plls


def test_a_divider_of_another_pll_than_the_pinned_one_is_an_error():
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 1, "n": 40}}
    system.fpga.sys_clk_select = "XCVR_CPLL"

    with pytest.raises(ValueError) as error:
        system.initialize()

    text = str(error.value)
    assert "xcvr_pll_dividers" in text and "AD9680" in text
    assert "GTHE4" in text
    assert "cpll has no n (it has m, n1, n2)" in text
    assert "qpll" not in text.replace("cpll", "")


def test_a_force_flag_leaves_that_pll_only():
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {system.converter: {"n1": 5}}
    system.fpga.force_qpll = True

    with pytest.raises(ValueError, match=r"qpll has no n1 \(it has m, n\)"):
        system.initialize()


@pytest.mark.parametrize(
    "kit, dividers, texts",
    [
        (
            "zcu102",
            {"m": 5, "n": 40},
            [
                "cpll takes m 1, 2 and has no n (it has m, n1, n2)",
                "qpll takes m 1 to 4;",
                "qpll1 takes m 1 to 4",
            ],
        ),
        ("zcu102", {"n1": 3}, ["cpll takes n1 4, 5", "qpll has no n1"]),
        # 33 is an N of UltraScale only
        ("zc706", {"n": 33}, ["qpll takes n 16, 20, 32, 40, 64, 66, 80, 100"]),
        ("vck190", {"n": 161}, ["lcpll takes n 13 to 160"]),
        # No PLL has all three
        ("zcu102", {"n": 40, "n1": 5}, ["cpll has no n", "qpll has no n1"]),
    ],
)
def test_a_value_no_pll_takes_is_an_error_with_the_choices(
    kit, dividers, texts
):
    system = _ad9680(kit)
    system.fpga.xcvr_pll_dividers = {system.converter: dividers}

    with pytest.raises(ValueError) as error:
        system.initialize()

    for text in texts:
        assert text in str(error.value)


# -- the setting ------------------------------------------------------------


def test_the_default_leaves_the_dividers_to_the_solver():
    assert adijif.xilinx().xcvr_pll_dividers is None


@pytest.mark.parametrize(
    "dividers, text",
    [
        ({}, "no divider"),
        ({"q": 1}, "'q'.*options are m, n, n1, n2"),
        # Follows from the VCO and the lane rate
        ({"m": 1, "n": 40, "d": 1}, "'d'.*options are m, n, n1, n2"),
        ({"m": True}, "m True"),
        ({"m": 1.0}, "m 1.0"),
        ({"m": [1, 2]}, r"m \[1, 2\]"),
        ({"m": 0}, "m 0"),
        (40, "40"),
    ],
)
def test_a_set_names_dividers_with_whole_numbers(dividers, text):
    fpga = adijif.xilinx()
    with pytest.raises(ValueError, match=text):
        fpga.xcvr_pll_dividers = {adijif.ad9680(): dividers}
    assert fpga.xcvr_pll_dividers is None


@pytest.mark.parametrize("value", [{"m": 1, "n": 40}, {"AD9680": {"m": 1}}])
def test_the_keys_are_converter_objects(value):
    with pytest.raises(ValueError, match="is not a converter object"):
        adijif.xilinx().xcvr_pll_dividers = value


def test_one_set_for_every_link_is_refused():
    with pytest.raises(ValueError, match="per link"):
        adijif.xilinx().xcvr_pll_dividers = 40


def test_a_part_with_several_links_is_named_by_its_links():
    with pytest.raises(ValueError, match="part with several links"):
        adijif.xilinx().xcvr_pll_dividers = {adijif.adrv9009(): {"m": 1}}


def test_a_foreign_converter_is_an_error():
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {adijif.ad9680(): {"m": 1}}
    with pytest.raises(ValueError, match="another converter object"):
        system.initialize()


def test_the_setting_keeps_its_own_copy():
    fpga, adc, given = adijif.xilinx(), adijif.ad9680(), {"m": 1}
    fpga.xcvr_pll_dividers = {adc: given}
    given["m"] = 2
    assert fpga.xcvr_pll_dividers == {adc: {"m": 1}}
    assert adijif.xilinx().xcvr_pll_dividers is None


def test_gekko_is_refused():
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="gekko")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 1, "n": 40}}
    with pytest.raises(Exception, match="Gekko solver not supported"):
        system.solve()


# -- a change after a solve -------------------------------------------------


def test_a_set_changed_after_a_solve_is_applied():
    skip_solver("CPLEX")
    system = _ad9680()
    adc, fpga = system.converter, system.fpga
    fpga.disable_qpll1 = True
    fpga.xcvr_pll_dividers = {adc: {"m": 1, "n": 40}}
    assert _found(system.solve())[1] == {"m": 1, "n": 40, "d": 1}

    fpga.xcvr_pll_dividers = {adc: {"m": 2, "n": 80}}
    assert _found(system.solve())[1] == {"m": 2, "n": 80, "d": 1}

    # In place, as the other settings take it
    fpga.xcvr_pll_dividers[adc]["m"] = 3
    fpga.xcvr_pll_dividers[adc]["n"] = 120
    assert _found(system.solve())[1] == {"m": 3, "n": 120, "d": 1}

    fpga.xcvr_pll_dividers = {adc: {"m": 1, "n1": 5, "n2": 4}}
    assert _found(system.solve())[0] == "cpll"

    fpga.xcvr_pll_dividers = {adc: {"n": 41}}
    fpga.setup_by_dev_kit_name("zc706")
    with pytest.raises(ValueError, match="qpll takes n 16, 20"):
        system.solve()


def test_a_value_changed_in_place_is_checked_when_the_model_is_built():
    system = _ad9680()
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 1}}
    system.fpga.xcvr_pll_dividers[system.converter]["m"] = 1.5
    with pytest.raises(ValueError, match="m 1.5"):
        system.initialize()


def test_the_signature_is_what_each_link_gets():
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = adijif.ad9680(), adijif.ad9144()

    def signature(value):
        fpga.xcvr_pll_dividers = value
        return fpga._configuration_signature([adc, dac])

    one, two = {"m": 1, "n": 40}, {"m": 2, "n": 80}
    assert signature(None) == signature({}) == signature({adc: None})
    assert signature({adc: one}) == signature({adc: dict(one), dac: None})
    assert signature({adc: one}) == signature({adc: {"n": 40, "m": 1}})
    assert signature({adc: one}) != signature({adc: two})
    assert signature({adc: one}) != signature({dac: one})
    assert signature({adc: one}) != signature(None)


# -- the check after a solve ------------------------------------------------


def test_a_solution_with_another_set_is_reported():
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.disable_qpll1 = True
    system.fpga.xcvr_pll_dividers = {system.converter: {"m": 1, "n": 40}}
    cfg = system.solve()
    assert check_fpga_pll_dividers(system, cfg) == []

    # The same VCO by another set
    wrong = copy.deepcopy(cfg)
    wrong["fpga_AD9680"].update(m=2, n=80)
    found = check_fpga_pll_dividers(system, wrong)
    assert [(v.expected, v.actual) for v in found] == [(1, 2), (40, 80)]
    assert "divider m of the transceiver PLL of AD9680" in str(found[0])
    assert "xcvr_pll_dividers" in str(found[0])
    assert "Hz" not in str(found[0])

    # A PLL without such a divider
    del wrong["fpga_AD9680"]["n"]
    assert len(check_fpga_pll_dividers(system, wrong)) == 2


def test_the_check_is_one_a_system_runs():
    system = _ad9680()
    assert check_fpga_pll_dividers in system.solution_checks
    assert check_fpga_pll_dividers(system, {}) == []
