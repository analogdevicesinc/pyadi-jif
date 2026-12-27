"""Pins on the Xilinx transceiver model do what they say.

Covers the link clock mux (``out_clk_select``), the per-link PLL choice
(``force_cpll`` / ``force_qpll`` / ``force_qpll1``, ``sys_clk_select``)
and keeping QPLL1 out of a solve (``disable_qpll1``).

The system solves set ``ref_clock_constraint = "Unconstrained"`` so that
the reference clock is fixed by the pin under test alone.
"""

from types import SimpleNamespace

import pytest
from docplex.cp.expression import integer_var

import adijif

from .common import skip_solver

ALL_OUT_CLKS = ["XCVR_REFCLK", "XCVR_REFCLK_DIV2", "XCVR_PROGDIV_CLK"]


def _ad9680(kit="zcu102", sample_clock=1e9):
    """AD9680 (M=2, L=4, 204B) on one link; 10 Gbps at 1 GSPS."""
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.sample_clock = sample_clock
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    return system


def _adrv9009(kit="zcu102"):
    """ADRV9009 with two links: adc at 9.8304 Gbps, dac at 4.9152 Gbps."""
    system = adijif.system(
        "adrv9009", "hmc7044", "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    for path, lanes in ((system.converter.adc, 2), (system.converter.dac, 4)):
        mode = adijif.utils.get_jesd_mode_from_params(
            path, M=4, L=lanes, S=1, Np=16
        )
        path.set_quick_configuration_mode(
            mode[0]["mode"], mode[0]["jesd_class"]
        )
        path.sample_clock = 245.76e6
    system.converter.adc.decimation = 8
    system.converter.dac.interpolation = 8
    return system


def _ad9081_vck190():
    system = adijif.system("ad9081", "hmc7044", "xilinx", 100e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("vck190")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    system.converter.clocking_option = "integrated_pll"
    system.converter.adc.sample_clock = 2900000000 / 24
    system.converter.dac.sample_clock = 5800000000 / 24
    system.converter.adc.datapath.cddc_decimations = [6] * 4
    system.converter.adc.datapath.fddc_decimations = [4] * 8
    system.converter.adc.datapath.fddc_enabled = [True] * 8
    system.converter.dac.datapath.cduc_interpolation = 6
    system.converter.dac.datapath.fduc_interpolation = 4
    system.converter.dac.datapath.fduc_enabled = [True] * 8
    system.converter.dac.set_quick_configuration_mode("0", "jesd204c")
    system.converter.adc.set_quick_configuration_mode("1.0", "jesd204c")
    return system


def _ref_clk(cfg, system, link):
    return cfg["clock"]["output_clocks"][f"{system.fpga.name}_{link}_ref_clk"][
        "rate"
    ]


# --------------------------------------------------------------------------
# out_clk_select
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "selection", ["XCVR_REFCLK_DIV2", ["XCVR_REFCLK_DIV2"]], ids=["str", "list"]
)
def test_out_clk_select_refclk_div2_is_not_refclk(selection):
    # As a string this used to enable XCVR_REFCLK as well (substring match)
    # and the solve came back with XCVR_REFCLK and a 250 MHz reference.
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.out_clk_select = selection

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["out_clk_select"] == "XCVR_REFCLK_DIV2"
    assert system.converter.bit_clock == 10e9
    assert _ref_clk(cfg, system, "AD9680") == 2 * 10e9 / 40


@pytest.mark.parametrize(
    "selection, expected, ref_div",
    [
        ("XCVR_REFCLK", "XCVR_REFCLK", 40),
        (["XCVR_REFCLK"], "XCVR_REFCLK", 40),
        ("XCVR_REFCLK_DIV2", "XCVR_REFCLK_DIV2", 20),
    ],
)
def test_out_clk_select_one_value_for_every_link(selection, expected, ref_div):
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.out_clk_select = selection

    cfg = system.solve()

    for link in ("adc", "dac"):
        path = getattr(system.converter, link)
        assert cfg["fpga_" + link]["out_clk_select"] == expected
        assert _ref_clk(cfg, system, link) == path.bit_clock / ref_div


def test_out_clk_select_per_converter_takes_a_string_or_a_list():
    # A list as a per-converter value used to be rejected by the setter.
    skip_solver("CPLEX")
    system = _adrv9009()
    adc, dac = system.converter.adc, system.converter.dac
    system.fpga.out_clk_select = {
        adc: "XCVR_REFCLK_DIV2",
        dac: ["XCVR_REFCLK"],
    }

    cfg = system.solve()

    assert cfg["fpga_adc"]["out_clk_select"] == "XCVR_REFCLK_DIV2"
    assert cfg["fpga_dac"]["out_clk_select"] == "XCVR_REFCLK"
    assert _ref_clk(cfg, system, "adc") == adc.bit_clock / 20
    assert _ref_clk(cfg, system, "dac") == dac.bit_clock / 40


def test_out_clk_select_per_converter_list_lets_the_solver_choose():
    skip_solver("CPLEX")
    system = _adrv9009()
    adc, dac = system.converter.adc, system.converter.dac
    system.fpga.out_clk_select = {
        adc: ["XCVR_REFCLK", "XCVR_REFCLK_DIV2"],
        dac: "XCVR_PROGDIV_CLK",
    }

    cfg = system.solve()

    assert cfg["fpga_adc"]["out_clk_select"] in (
        "XCVR_REFCLK",
        "XCVR_REFCLK_DIV2",
    )
    assert cfg["fpga_dac"]["out_clk_select"] == "XCVR_PROGDIV_CLK"
    assert cfg["fpga_dac"]["progdiv"] == 40


def test_out_clk_select_per_converter_must_cover_every_link():
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.out_clk_select = {system.converter.adc: "XCVR_REFCLK"}

    with pytest.raises(Exception, match="out_clk_select invalid for converter"):
        system.solve()


def test_out_clk_select_default_is_every_selection_of_the_board():
    fpga = adijif.xilinx()
    assert fpga.out_clk_select == ALL_OUT_CLKS

    fpga.setup_by_dev_kit_name("zc706")
    assert fpga.out_clk_select == ["XCVR_REFCLK", "XCVR_REFCLK_DIV2"]


def test_out_clk_select_reads_back_in_the_form_it_was_given():
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    converter = adijif.ad9680()

    fpga.out_clk_select = "XCVR_REFCLK_DIV2"
    assert fpga.out_clk_select == "XCVR_REFCLK_DIV2"

    fpga.out_clk_select = ["XCVR_REFCLK_DIV2", "XCVR_REFCLK"]
    assert fpga.out_clk_select == ["XCVR_REFCLK_DIV2", "XCVR_REFCLK"]

    fpga.out_clk_select = {converter: ["XCVR_REFCLK_DIV2"]}
    assert fpga.out_clk_select == {converter: ["XCVR_REFCLK_DIV2"]}

    fpga.out_clk_select = {converter: "XCVR_REFCLK"}
    assert fpga.out_clk_select == {converter: "XCVR_REFCLK"}


def test_out_clk_select_keeps_its_own_copy():
    # Editing the caller's list or dict later must not get an unchecked
    # value into the model.
    fpga = adijif.xilinx()
    converter = adijif.ad9680()

    given = ["XCVR_REFCLK"]
    fpga.out_clk_select = given
    given.append("NOT_A_CLOCK")
    assert fpga.out_clk_select == ["XCVR_REFCLK"]

    per_converter = {converter: ["XCVR_REFCLK"]}
    fpga.out_clk_select = per_converter
    per_converter[converter].append("NOT_A_CLOCK")
    per_converter["adc"] = "XCVR_REFCLK"
    assert fpga.out_clk_select == {converter: ["XCVR_REFCLK"]}


@pytest.mark.parametrize(
    "make_value",
    [
        lambda c: "XCVR_REFCLK_DIV4",
        lambda c: "XCVR_REFCLK_DIV",  # a substring of a real name
        lambda c: ["XCVR_REFCLK", "XCVR_REFCLK_DIV4"],
        lambda c: {c: "XCVR_REFCLK_DIV4"},
        lambda c: {c: ["XCVR_REFCLK", "XCVR_REFCLK_DIV4"]},
        lambda c: {c: 1},
        lambda c: 1,
        # No selection at all used to get as far as the solve, which
        # failed with a bare IndexError.
        lambda c: [],
        lambda c: (),
        lambda c: {c: []},
    ],
    ids=[
        "str",
        "substring",
        "list",
        "dict-str",
        "dict-list",
        "dict-int",
        "int",
        "empty-list",
        "empty-tuple",
        "dict-empty-list",
    ],
)
def test_out_clk_select_rejects_unknown_selections(make_value):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")

    with pytest.raises(Exception, match="Invalid out_clk_select"):
        fpga.out_clk_select = make_value(adijif.ad9680())

    assert fpga.out_clk_select == ALL_OUT_CLKS


@pytest.mark.parametrize(
    "make_value",
    [
        lambda c: "XCVR_PROGDIV_CLK",
        lambda c: ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"],
        lambda c: {c: "XCVR_PROGDIV_CLK"},
        lambda c: {c: ["XCVR_PROGDIV_CLK"]},
    ],
    ids=["str", "list", "dict-str", "dict-list"],
)
def test_out_clk_select_is_checked_against_the_board(make_value):
    # GTXE2 on the zc706 has no programmable divider.
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zc706")

    with pytest.raises(Exception, match="Invalid out_clk_select"):
        fpga.out_clk_select = make_value(adijif.ad9680())


def test_out_clk_select_dict_keys_must_be_converters():
    fpga = adijif.xilinx()

    with pytest.raises(Exception, match="out_clk_select"):
        fpga.out_clk_select = {"adc": "XCVR_REFCLK"}


@pytest.mark.parametrize(
    "selection", ["XCVR_PROGDIV_CLK", ["XCVR_PROGDIV_CLK"]], ids=["str", "list"]
)
def test_out_clk_select_progdiv_only_with_a_lane_rate_still_to_be_solved(
    selection,
):
    # In a rate search the lane rate is a solver expression. The PROGDIV
    # pre-check must not try to evaluate it (it did for a one-item list,
    # and a string is a one-item list now).
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    fpga.out_clk_select = selection
    link = SimpleNamespace(
        name="link",
        jesd_class="jesd204b",
        bit_clock=integer_var(int(1e9), int(10e9), name="lane_rate"),
    )

    config, _ = fpga._set_link_layer_requirements(link, 250000000, {})

    assert config["link_out_clk_select"].get_domain() == (2,)


# --------------------------------------------------------------------------
# force_cpll / force_qpll / force_qpll1 given per converter
# --------------------------------------------------------------------------

FORCE_FLAGS = ["force_cpll", "force_qpll", "force_qpll1"]


@pytest.mark.parametrize("flag", FORCE_FLAGS)
@pytest.mark.parametrize("key", ["adc", "ADRV9009_RX", 0])
def test_force_pll_dict_key_that_is_not_a_converter_is_an_error(flag, key):
    # {'adc': True} used to be ignored and the solve picked its own PLL.
    system = _adrv9009()
    setattr(system.fpga, flag, {key: True})

    with pytest.raises(ValueError, match=flag) as error:
        system.solve()

    assert repr(key) in str(error.value)
    assert "converter object" in str(error.value)
    # ... and the keys that would have worked
    assert "ADRV9009_RX, ADRV9009_TX" in str(error.value)


@pytest.mark.parametrize("flag", FORCE_FLAGS)
def test_force_pll_dict_key_of_a_part_with_several_links_is_an_error(flag):
    # The FPGA model works per link, so the parent was never matched.
    system = _adrv9009()
    setattr(system.fpga, flag, {system.converter: True})

    with pytest.raises(ValueError, match=flag) as error:
        system.solve()

    assert "ADRV9009" in str(error.value)
    assert "adc" in str(error.value) and "dac" in str(error.value)


def test_force_pll_dict_bad_key_is_reported_next_to_good_ones():
    system = _adrv9009()
    system.fpga.force_cpll = {system.converter.adc: True, "dac": True}

    with pytest.raises(ValueError, match="force_cpll.*'dac'"):
        system.solve()


@pytest.mark.parametrize(
    "adc_flag, dac_flag, adc_pll, dac_pll",
    [
        ("force_cpll", "force_qpll", "XCVR_CPLL", "XCVR_QPLL0"),
        ("force_qpll", "force_cpll", "XCVR_QPLL0", "XCVR_CPLL"),
        ("force_qpll1", "force_qpll", "XCVR_QPLL1", "XCVR_QPLL0"),
    ],
)
def test_force_pll_dict_keyed_by_converter_objects_is_honoured(
    adc_flag, dac_flag, adc_pll, dac_pll
):
    skip_solver("CPLEX")
    system = _adrv9009()
    setattr(system.fpga, adc_flag, {system.converter.adc: True})
    setattr(system.fpga, dac_flag, {system.converter.dac: True})

    cfg = system.solve()

    assert cfg["fpga_adc"]["sys_clk_select"] == adc_pll
    assert cfg["fpga_dac"]["sys_clk_select"] == dac_pll


def test_force_pll_dict_may_leave_a_link_out():
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.force_cpll = {system.converter.dac: True}

    cfg = system.solve()

    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"
    assert cfg["fpga_adc"]["sys_clk_select"] in adijif.xilinx.sys_clk_selections


# Every setting that takes a {converter: value} dict, with a valid value
PER_CONVERTER_PINS = [
    ("force_cpll", True),
    ("force_qpll", True),
    ("force_qpll1", True),
    ("disable_qpll1", True),
    ("sys_clk_select", "XCVR_CPLL"),
    ("qpll_clkout_rate", 2),
]


@pytest.mark.parametrize("pin, value", PER_CONVERTER_PINS)
def test_per_converter_pin_keyed_by_another_part_is_an_error(pin, value):
    # A converter object that is no link of this system (a dict made for
    # another system, say) never matched a link, so the pin did nothing.
    system = _adrv9009()
    setattr(system.fpga, pin, {adijif.ad9680(): value})

    with pytest.raises(ValueError, match=pin) as error:
        system.solve()

    assert "AD9680" in str(error.value)
    assert "ADRV9009_RX, ADRV9009_TX" in str(error.value)


@pytest.mark.parametrize("pin, value", PER_CONVERTER_PINS)
def test_per_converter_pin_keyed_by_another_systems_link_is_an_error(
    pin, value
):
    # Same part and same name, but not the object this system solves for
    system = _adrv9009()
    setattr(system.fpga, pin, {_adrv9009().converter.adc: value})

    with pytest.raises(ValueError, match=pin) as error:
        system.solve()

    assert "another converter object" in str(error.value)
    assert "ADRV9009_RX, ADRV9009_TX" in str(error.value)


def test_per_converter_pin_error_names_the_link_of_a_one_link_system():
    system = _ad9680()
    system.fpga.force_cpll = {adijif.ad9144(): True}

    with pytest.raises(ValueError, match="force_cpll.*AD9144.*AD9680"):
        system.solve()


@pytest.mark.parametrize("pin, value", PER_CONVERTER_PINS)
def test_per_converter_pin_keyed_by_the_links_of_the_system_is_fine(pin, value):
    system = _adrv9009()
    setattr(
        system.fpga,
        pin,
        {system.converter.adc: value, system.converter.dac: value},
    )

    system.initialize()


def test_out_clk_select_dict_is_not_a_per_link_pin():
    # out_clk_select has to name every link, so no link can be left
    # without its value by a key that does not match; other keys are
    # ignored as before.
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.out_clk_select = {
        system.converter: "XCVR_REFCLK",
        adijif.ad9144(): "XCVR_REFCLK_DIV2",
    }

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["out_clk_select"] == "XCVR_REFCLK"


# --------------------------------------------------------------------------
# sys_clk_select
# --------------------------------------------------------------------------


def test_sys_clk_select_is_unset_by_default():
    fpga = adijif.xilinx()

    assert fpga.sys_clk_select is None
    assert fpga.sys_clk_selections == [
        "XCVR_CPLL",
        "XCVR_QPLL0",
        "XCVR_QPLL1",
        "XCVR_LCPLL",
        "XCVR_RPLL",
    ]


@pytest.mark.parametrize(
    "kit, names",
    [
        ("zc706", ["XCVR_CPLL", "XCVR_QPLL0"]),
        ("zcu102", ["XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"]),
        ("vcu118", ["XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"]),
        ("vck190", ["XCVR_LCPLL", "XCVR_RPLL"]),
        ("vpk180", ["XCVR_LCPLL", "XCVR_RPLL"]),
    ],
)
def test_the_selections_of_a_transceiver_are_the_plls_of_its_model(kit, names):
    system = _ad9680()
    system.fpga.setup_by_dev_kit_name(kit)
    system.initialize()

    assert (
        adijif.xilinx.sys_clk_selections_of(system.fpga.transceiver_type)
        == names
    )
    model = system.fpga._transceiver_models["AD9680"]
    plls = system.fpga._sys_clk_select_plls
    assert {plls[name].upper() for name in names} == set(model.plls)


def test_sys_clk_select_unset_adds_nothing_to_the_model():
    # Leaving every PLL pin alone must build the same model as before.
    system = _adrv9009()
    converter = system.converter.adc
    system.fpga._setup_quad_tile(converter, 245.76e6, 245.76e6)

    force, excluded = system.fpga._get_pll_pins(converter)

    assert force == {"cpll": False, "qpll": False, "qpll1": False}
    assert excluded == []


@pytest.mark.parametrize(
    "value, stored",
    [
        ("XCVR_CPLL", "XCVR_CPLL"),
        ("XCVR_QPLL0", "XCVR_QPLL0"),
        ("XCVR_QPLL1", "XCVR_QPLL1"),
        ("XCVR_LCPLL", "XCVR_LCPLL"),
        ("XCVR_RPLL", "XCVR_RPLL"),
        ("XCVR_QPLL", "XCVR_QPLL0"),  # the device tree name of QPLL0
        (["XCVR_QPLL", "XCVR_CPLL"], ["XCVR_QPLL0", "XCVR_CPLL"]),
        (("XCVR_QPLL1",), ["XCVR_QPLL1"]),
        (None, None),
    ],
)
def test_sys_clk_select_accepts_and_reads_back(value, stored):
    fpga = adijif.xilinx()
    converter = adijif.ad9680()

    fpga.sys_clk_select = value
    assert fpga.sys_clk_select == stored

    fpga.sys_clk_select = {converter: value}
    assert fpga.sys_clk_select == {converter: stored}


@pytest.mark.parametrize(
    "value",
    [
        "SYSCLK_QPLL0",
        "CPLL",
        "XCVR_QPLL2",
        "LCPLL",
        "xcvr_cpll",
        3,
        True,
        [],
        ["XCVR_CPLL", "QPLL0"],
    ],
)
def test_sys_clk_select_rejects_other_values(value):
    fpga = adijif.xilinx()
    converter = adijif.ad9680()

    with pytest.raises(ValueError, match="sys_clk_select"):
        fpga.sys_clk_select = value
    with pytest.raises(ValueError, match="sys_clk_select"):
        fpga.sys_clk_select = {converter: value}

    assert fpga.sys_clk_select is None


def test_sys_clk_select_error_names_the_value_and_the_options():
    fpga = adijif.xilinx()

    with pytest.raises(ValueError) as error:
        fpga.sys_clk_select = "SYSCLK_QPLL0"

    for text in ("SYSCLK_QPLL0", "XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"):
        assert text in str(error.value)


@pytest.mark.parametrize("key", ["adc", 0])
def test_sys_clk_select_dict_keys_must_be_converters(key):
    fpga = adijif.xilinx()

    with pytest.raises(ValueError, match="sys_clk_select") as error:
        fpga.sys_clk_select = {key: "XCVR_CPLL"}

    assert repr(key) in str(error.value)
    assert fpga.sys_clk_select is None


def test_sys_clk_select_dict_key_of_a_part_with_several_links_is_an_error():
    system = _adrv9009()

    with pytest.raises(ValueError, match="sys_clk_select.*ADRV9009"):
        system.fpga.sys_clk_select = {system.converter: "XCVR_CPLL"}


def test_sys_clk_select_dict_edited_after_assignment_is_still_checked():
    system = _adrv9009()
    system.fpga.sys_clk_select = {system.converter.adc: "XCVR_CPLL"}
    system.fpga._sys_clk_select["dac"] = "XCVR_CPLL"

    with pytest.raises(ValueError, match="sys_clk_select.*'dac'"):
        system.solve()


@pytest.mark.parametrize(
    "adc_pll, dac_pll",
    [
        ("XCVR_CPLL", "XCVR_QPLL0"),
        ("XCVR_QPLL0", "XCVR_CPLL"),
        ("XCVR_QPLL1", "XCVR_QPLL0"),
        ("XCVR_QPLL0", "XCVR_QPLL1"),
        ("XCVR_CPLL", "XCVR_CPLL"),
    ],
)
def test_sys_clk_select_per_link_is_what_the_solve_returns(adc_pll, dac_pll):
    # Assigning sys_clk_select used to do nothing at all.
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.sys_clk_select = {
        system.converter.adc: adc_pll,
        system.converter.dac: dac_pll,
    }

    cfg = system.solve()

    assert cfg["fpga_adc"]["sys_clk_select"] == adc_pll
    assert cfg["fpga_dac"]["sys_clk_select"] == dac_pll


@pytest.mark.parametrize(
    "value, expected, pll_type",
    [
        ("XCVR_CPLL", "XCVR_CPLL", "cpll"),
        ("XCVR_QPLL0", "XCVR_QPLL0", "qpll"),
        ("XCVR_QPLL", "XCVR_QPLL0", "qpll"),
        ("XCVR_QPLL1", "XCVR_QPLL1", "qpll1"),
        (["XCVR_QPLL1"], "XCVR_QPLL1", "qpll1"),
    ],
)
def test_sys_clk_select_one_value_applies_to_every_link(
    value, expected, pll_type
):
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.sys_clk_select = value

    cfg = system.solve()

    for link in ("adc", "dac"):
        assert cfg["fpga_" + link]["sys_clk_select"] == expected
        assert cfg["fpga_" + link]["type"] == pll_type


def test_sys_clk_select_dict_may_leave_a_link_out():
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.sys_clk_select = {system.converter.dac: "XCVR_CPLL"}

    cfg = system.solve()

    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"
    assert cfg["fpga_adc"]["sys_clk_select"] in adijif.xilinx.sys_clk_selections


@pytest.mark.parametrize(
    "select, flag",
    [
        ("XCVR_CPLL", "force_cpll"),
        ("XCVR_QPLL0", "force_qpll"),
        ("XCVR_QPLL1", "force_qpll1"),
    ],
)
def test_sys_clk_select_one_pll_is_the_same_pin_as_the_force_flag(select, flag):
    skip_solver("CPLEX")
    selected = _ad9680()
    selected.fpga.sys_clk_select = select
    forced = _ad9680()
    setattr(forced.fpga, flag, True)

    assert selected.solve()["fpga_AD9680"] == forced.solve()["fpga_AD9680"]
    transceiver = selected.fpga._transceiver_models["AD9680"]
    assert getattr(transceiver, flag) is True


def test_sys_clk_select_list_restricts_the_choice():
    # 8.5 Gbps needs an 8.5 GHz QPLL VCO: inside QPLL1's range (8 to 13 GHz)
    # and outside QPLL0's (9.8 to 16.375 GHz). The CPLL would do it too.
    skip_solver("CPLEX")
    free = _ad9680(sample_clock=850e6)
    assert free.converter.bit_clock == 8.5e9
    # Left alone the link goes to QPLL1. The list leaves that one out, so
    # the result below is the list's doing: a list that is not applied
    # would give QPLL1 again.
    assert free.solve()["fpga_AD9680"]["sys_clk_select"] == "XCVR_QPLL1"

    system = _ad9680(sample_clock=850e6)
    system.fpga.sys_clk_select = ["XCVR_CPLL", "XCVR_QPLL0"]

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["sys_clk_select"] == "XCVR_CPLL"


def test_sys_clk_select_list_may_name_a_pll_that_cannot_lock():
    # QPLL0 cannot lock at 8.5 Gbps (see above); the other name is used
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.sys_clk_select = ["XCVR_QPLL0", "XCVR_QPLL1"]

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["sys_clk_select"] == "XCVR_QPLL1"


def test_sys_clk_select_that_the_link_cannot_lock_has_no_solution():
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.sys_clk_select = "XCVR_QPLL0"

    with pytest.raises(Exception, match="No solution found"):
        system.solve()


@pytest.mark.parametrize(
    "flag, select",
    [
        ("force_cpll", "XCVR_QPLL0"),
        ("force_qpll", "XCVR_QPLL1"),
        ("force_qpll1", ["XCVR_CPLL", "XCVR_QPLL0"]),
    ],
)
def test_sys_clk_select_against_a_force_flag_is_an_error(flag, select):
    system = _ad9680()
    setattr(system.fpga, flag, True)
    system.fpga.sys_clk_select = select

    with pytest.raises(ValueError, match=f"{flag}.*sys_clk_select"):
        system.solve()


def test_sys_clk_select_agreeing_with_a_force_flag_is_fine():
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.force_qpll = True
    system.fpga.sys_clk_select = ["XCVR_QPLL0", "XCVR_QPLL1"]

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["sys_clk_select"] == "XCVR_QPLL0"


def test_sys_clk_select_qpll0_on_seven_series_is_the_qpll():
    skip_solver("CPLEX")
    system = _adrv9009("zc706")
    system.fpga.sys_clk_select = {
        system.converter.adc: "XCVR_QPLL",
        system.converter.dac: "XCVR_CPLL",
    }

    cfg = system.solve()

    assert cfg["fpga_adc"]["sys_clk_select"] == "XCVR_QPLL0"
    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_CPLL"


def test_sys_clk_select_list_skips_plls_the_transceiver_lacks():
    skip_solver("CPLEX")
    system = _adrv9009("zc706")
    system.fpga.sys_clk_select = ["XCVR_QPLL1", "XCVR_QPLL0"]

    cfg = system.solve()

    assert cfg["fpga_adc"]["sys_clk_select"] == "XCVR_QPLL0"
    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_QPLL0"


def test_sys_clk_select_qpll1_on_seven_series_is_an_error():
    system = _adrv9009("zc706")
    system.fpga.sys_clk_select = "XCVR_QPLL1"

    with pytest.raises(ValueError, match="sys_clk_select.*GTXE2") as error:
        system.solve()

    assert "XCVR_QPLL1" in str(error.value)
    assert "XCVR_CPLL" in str(error.value) and "XCVR_QPLL0" in str(error.value)


@pytest.mark.parametrize(
    "select", ["XCVR_QPLL0", ["XCVR_CPLL", "XCVR_QPLL1"]], ids=["one", "list"]
)
def test_a_pll_of_another_part_is_an_error_on_versal(select):
    system = _ad9081_vck190()
    system.fpga.sys_clk_select = select

    with pytest.raises(ValueError, match="sys_clk_select.*GTYE5") as error:
        system.solve()

    assert "which has ['XCVR_LCPLL', 'XCVR_RPLL']" in str(error.value)


@pytest.mark.parametrize("name", ["XCVR_LCPLL", "XCVR_RPLL"])
def test_a_versal_pll_is_an_error_on_another_part(name):
    system = _ad9680()
    system.fpga.sys_clk_select = name

    with pytest.raises(ValueError, match=f"{name}.*GTHE4") as error:
        system.solve()

    text = str(error.value)
    assert "['XCVR_CPLL', 'XCVR_QPLL0', 'XCVR_QPLL1']" in text


@pytest.mark.parametrize(
    "kit, flag, choices",
    [
        ("vck190", "force_cpll", "force_lcpll, force_rpll"),
        ("vck190", "force_qpll", "force_lcpll, force_rpll"),
        ("vck190", "force_qpll1", "force_lcpll, force_rpll"),
        ("zcu102", "force_lcpll", "force_cpll, force_qpll, force_qpll1"),
        ("zcu102", "force_rpll", "force_cpll, force_qpll, force_qpll1"),
        ("zc706", "force_rpll", "force_cpll, force_qpll"),
        ("zc706", "force_qpll1", "force_cpll, force_qpll"),
    ],
)
def test_a_force_flag_of_a_pll_the_part_lacks_is_an_error(kit, flag, choices):
    # Such a flag used to have no effect
    system = _ad9680()
    system.fpga.setup_by_dev_kit_name(kit)
    setattr(system.fpga, flag, True)

    with pytest.raises(ValueError, match=f"{flag} for AD9680") as error:
        system.initialize()

    assert str(error.value).endswith(choices)


def _versal_at_10_gbps():
    """An AD9680 at 10 Gbps on the vck190, which both PLLs can make.

    250 MHz * 20 is 5 GHz on the RPLL, whose lanes run at twice that, and
    250 MHz * 40 is 10 GHz on the LCPLL.
    """
    system = _ad9680()
    system.fpga.setup_by_dev_kit_name("vck190")
    system.converter.sample_clock = 1e9
    assert system.converter.bit_clock == 10e9
    return system


VERSAL_PLLS = [("XCVR_LCPLL", "lcpll", 10e9), ("XCVR_RPLL", "rpll", 5e9)]


@pytest.mark.parametrize("name, pll, vco", VERSAL_PLLS)
@pytest.mark.parametrize("form", ["name", "list", "dict", "flag", "flag dict"])
def test_each_pll_of_a_versal_part_can_be_pinned(name, pll, vco, form):
    skip_solver("CPLEX")
    system = _versal_at_10_gbps()
    link = system.converter
    if form.startswith("flag"):
        value = {link: True} if form == "flag dict" else True
        setattr(system.fpga, f"force_{pll}", value)
    else:
        forms = {"name": name, "list": [name], "dict": {link: name}}
        system.fpga.sys_clk_select = forms[form]

    found = system.solve()["fpga_AD9680"]

    assert (found["type"], found["sys_clk_select"]) == (pll, name)
    assert found["vco"] == vco


def test_a_versal_link_can_be_pinned_without_the_other():
    skip_solver("CPLEX")
    system = _ad9081_vck190()
    adc, dac = system.converter.adc, system.converter.dac
    # The transmit link runs at 23.925 Gbps, which no RPLL drives
    free = {adc: ["lcpll", "rpll"], dac: ["lcpll"]}
    for one, other in ((adc, dac), (dac, adc)):
        system.fpga.sys_clk_select = {one: "XCVR_LCPLL"}
        system.initialize()
        models = system.fpga._transceiver_models
        assert models[one.name].force_lcpll is True
        assert models[other.name].force_lcpll is False
        assert models[other.name].force_rpll is False
        assert system.fpga._link_plls[one.name] == ["lcpll"]
        assert system.fpga._link_plls[other.name] == free[other]


@pytest.mark.parametrize("name, pll, vco", VERSAL_PLLS)
def test_a_versal_pin_after_a_solve_rebuilds_the_model(name, pll, vco):
    skip_solver("CPLEX")
    system = _versal_at_10_gbps()
    other = {"lcpll": "force_rpll", "rpll": "force_lcpll"}[pll]
    setattr(system.fpga, other, True)
    assert system.solve()["fpga_AD9680"]["type"] == other[len("force_") :]

    setattr(system.fpga, other, False)
    system.fpga.sys_clk_select = name

    assert system.solve()["fpga_AD9680"]["type"] == pll


def _versal_at_15_gbps():
    """An AD9081 receiver at 15 Gbps on the vck190."""
    system = adijif.system(
        "ad9081_rx", "hmc7044", "xilinx", 100e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("vck190")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.clocking_option = "integrated_pll"
    system.converter.datapath.cddc_decimations = [2] * 4
    system.converter.datapath.fddc_decimations = [1] * 8
    system.converter.set_quick_configuration_mode("18.0", "jesd204b")
    system.converter.sample_clock = 1.5e9
    assert system.converter.bit_clock == 15e9
    return system


def test_an_rpll_drives_lanes_up_to_12_5_gbps():
    # DS957. The VCOs, 6.25 and 7.5 GHz, are both in its 4 to 8 GHz
    skip_solver("CPLEX")
    system = _versal_at_10_gbps()
    system.converter.sample_clock = 1.25e9
    assert system.converter.bit_clock == 12.5e9
    system.fpga.sys_clk_select = "XCVR_RPLL"
    found = system.solve()["fpga_AD9680"]
    assert (found["type"], found["vco"], found["d"]) == ("rpll", 6.25e9, 1)

    system = _versal_at_15_gbps()
    system.fpga.sys_clk_select = "XCVR_RPLL"
    with pytest.raises(ValueError, match="15 Gbps.*RPLL up to 12.5 Gbps"):
        system.initialize()


def test_a_faster_versal_link_is_left_the_lcpll():
    skip_solver("CPLEX")
    system = _versal_at_15_gbps()
    name = system.converter.name
    found = system.solve()[f"fpga_{name}"]
    assert (found["type"], found["vco"]) == ("lcpll", 15e9)
    assert system.fpga._link_plls[name] == ["lcpll"]
    rpll = system.fpga._transceiver_models[name].plls["RPLL"]
    assert rpll.vcos(15e9) == []
    assert rpll.vcos(12.5e9) == [(6.25e9, 1, 1)]


@pytest.mark.parametrize(
    "flag, select", [("force_lcpll", "XCVR_RPLL"), ("force_rpll", "XCVR_LCPLL")]
)
def test_the_two_versal_pins_must_agree(flag, select):
    system = _versal_at_10_gbps()
    setattr(system.fpga, flag, True)
    system.fpga.sys_clk_select = select

    with pytest.raises(ValueError, match=f"{flag}.*contradicts sys_clk_select"):
        system.initialize()


def test_both_versal_force_flags_are_an_error():
    system = _versal_at_10_gbps()
    system.fpga.force_lcpll = system.fpga.force_rpll = True

    with pytest.raises(ValueError) as error:
        system.initialize()
    text = str(error.value)
    assert "force_lcpll" in text and "force_rpll" in text
    assert "AD9680" in text


@pytest.mark.parametrize(
    "kit, flags",
    [
        ("zc706", ("force_cpll", "force_qpll")),
        ("zcu102", ("force_cpll", "force_qpll1")),
        ("zcu102", ("force_qpll", "force_qpll1")),
    ],
)
def test_two_force_flags_are_an_error_that_names_them(kit, flags):
    system = _ad9680(kit)
    for flag in flags:
        setattr(system.fpga, flag, {system.converter: True})

    with pytest.raises(ValueError) as error:
        system.initialize()
    text = str(error.value)
    assert flags[0] in text and flags[1] in text
    assert system.converter.name in text


@pytest.mark.parametrize(
    "name, dividers, vco",
    [("XCVR_LCPLL", {"m": 2, "n": 80}, 10e9), ("XCVR_RPLL", {"n": 20}, 5e9)],
)
def test_the_dividers_of_a_pinned_versal_pll(name, dividers, vco):
    # 250 MHz / 2 * 80 = 10 GHz, 250 MHz * 20 = 5 GHz
    skip_solver("CPLEX")
    system = _versal_at_10_gbps()
    system.fpga.sys_clk_select = name
    system.fpga.xcvr_pll_dividers = {system.converter: dividers}

    found = system.solve()["fpga_AD9680"]

    assert {key: found[key] for key in dividers} == dividers
    assert (found["sys_clk_select"], found["vco"]) == (name, vco)


def test_sys_clk_select_unknown_name_keeps_the_plain_message():
    fpga = adijif.xilinx()

    with pytest.raises(ValueError, match="Invalid sys_clk_select") as error:
        fpga.sys_clk_select = "XCVR_NOPE"

    assert "XCVR_LCPLL" in str(error.value)


# --------------------------------------------------------------------------
# disable_qpll1
# --------------------------------------------------------------------------


def test_disable_qpll1_is_off_by_default():
    assert adijif.xilinx.disable_qpll1 is False
    assert adijif.xilinx().disable_qpll1 is False


def test_disable_qpll1_keeps_qpll1_out_of_an_unforced_solve():
    # With nothing forced this solve puts the adc link on QPLL1 (base
    # commit c0b1871: adc XCVR_QPLL1 N=40 D=2, dac XCVR_QPLL0 N=80 D=4).
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.disable_qpll1 = True

    cfg = system.solve()

    for link in ("adc", "dac"):
        assert cfg["fpga_" + link]["type"] in ("cpll", "qpll")
        assert cfg["fpga_" + link]["sys_clk_select"] != "XCVR_QPLL1"


def test_disable_qpll1_leaves_the_cpll_when_qpll0_cannot_lock():
    # See test_sys_clk_select_list_restricts_the_choice: at 8.5 Gbps only
    # the CPLL and QPLL1 can lock.
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.disable_qpll1 = True

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["sys_clk_select"] == "XCVR_CPLL"


def test_disable_qpll1_removes_the_only_qpll_that_can_lock():
    # Same link limited to the QPLLs: QPLL1 is the answer (see above), so
    # without it there is none.
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.sys_clk_select = ["XCVR_QPLL0", "XCVR_QPLL1"]
    system.fpga.disable_qpll1 = True

    with pytest.raises(Exception, match="No solution found"):
        system.solve()


@pytest.mark.parametrize(
    "disabled, expected", [(True, "XCVR_CPLL"), (False, "XCVR_QPLL1")]
)
def test_disable_qpll1_per_converter(disabled, expected):
    # The dict form on a link that goes to QPLL1 when it is left alone
    # (test_sys_clk_select_list_restricts_the_choice): a dict that is not
    # applied would give QPLL1 for True as well.
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.disable_qpll1 = {system.converter: disabled}

    cfg = system.solve()

    assert cfg["fpga_AD9680"]["sys_clk_select"] == expected


def test_disable_qpll1_per_converter_removes_the_only_qpll_that_can_lock():
    # As test_disable_qpll1_removes_the_only_qpll_that_can_lock, by dict
    skip_solver("CPLEX")
    system = _ad9680(sample_clock=850e6)
    system.fpga.sys_clk_select = ["XCVR_QPLL0", "XCVR_QPLL1"]
    system.fpga.disable_qpll1 = {system.converter: True}

    with pytest.raises(Exception, match="No solution found"):
        system.solve()


def test_disable_qpll1_per_converter_leaves_the_other_link_alone():
    # Applied to every link, the dict would contradict the pin of the dac
    skip_solver("CPLEX")
    system = _adrv9009()
    system.fpga.disable_qpll1 = {system.converter.adc: True}
    system.fpga.sys_clk_select = {system.converter.dac: "XCVR_QPLL1"}

    cfg = system.solve()

    assert cfg["fpga_adc"]["sys_clk_select"] in ("XCVR_CPLL", "XCVR_QPLL0")
    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_QPLL1"


@pytest.mark.parametrize(
    "link, name", [("adc", "ADRV9009_RX"), ("dac", "ADRV9009_TX")]
)
def test_disable_qpll1_per_converter_reaches_the_link_it_names(link, name):
    # Both links can run on QPLL1 (the control below), so the error is the
    # dict's doing, and it is about the link the dict names
    skip_solver("CPLEX")
    control = _adrv9009()
    control.fpga.sys_clk_select = "XCVR_QPLL1"
    cfg = control.solve()
    assert cfg["fpga_adc"]["sys_clk_select"] == "XCVR_QPLL1"
    assert cfg["fpga_dac"]["sys_clk_select"] == "XCVR_QPLL1"

    system = _adrv9009()
    system.fpga.sys_clk_select = "XCVR_QPLL1"
    system.fpga.disable_qpll1 = {getattr(system.converter, link): True}

    with pytest.raises(
        ValueError, match=f"sys_clk_select.*{name}.*disable_qpll1"
    ):
        system.solve()


def test_disable_qpll1_dict_key_that_is_not_a_converter_is_an_error():
    system = _adrv9009()
    system.fpga.disable_qpll1 = {"adc": True}

    with pytest.raises(ValueError, match="disable_qpll1.*'adc'"):
        system.solve()


def test_disable_qpll1_against_force_qpll1_is_an_error():
    system = _ad9680()
    system.fpga.force_qpll1 = True
    system.fpga.disable_qpll1 = True

    with pytest.raises(ValueError, match="force_qpll1.*disable_qpll1"):
        system.solve()


def test_disable_qpll1_against_sys_clk_select_qpll1_is_an_error():
    system = _ad9680()
    system.fpga.sys_clk_select = "XCVR_QPLL1"
    system.fpga.disable_qpll1 = True

    with pytest.raises(ValueError, match="sys_clk_select.*disable_qpll1"):
        system.solve()


def test_disable_qpll1_does_nothing_where_there_is_no_qpll1():
    skip_solver("CPLEX")
    system = _adrv9009("zc706")
    system.fpga.disable_qpll1 = True

    cfg = system.solve()

    for link in ("adc", "dac"):
        assert cfg["fpga_" + link]["sys_clk_select"] in (
            "XCVR_CPLL",
            "XCVR_QPLL0",
        )
