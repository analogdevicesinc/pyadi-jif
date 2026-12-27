"""The FPGA carrier table and the three places that are derived from it."""

import ast
import dataclasses
from pathlib import Path

import pytest

import adijif
from adijif.fpgas import carriers
from adijif.fpgas.carriers import CARRIERS, Carrier, get_carrier, list_carriers
from adijif.freqplan import jesd
from adijif.registry import get_component_class

# Written out by hand: from setup_by_dev_kit_name as it was before the table
# existed, and the later kits from their sources. These must not be derived
# from the table.
KIT_ORDER = ["zcu102", "zc706", "vcu118", "adsy1100", "vck190", "vpk180"]

ALL_OUT_CLKS = ["XCVR_REFCLK", "XCVR_REFCLK_DIV2", "XCVR_PROGDIV_CLK"]
NO_PROGDIV = ["XCVR_REFCLK", "XCVR_REFCLK_DIV2"]

OLD_VALUES = {
    "zc706": {
        "transceiver_type": "GTXE2",
        "fpga_family": "Zynq",
        "fpga_package": "FF",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        "ref_clock_max": 670000000,
        "max_serdes_lanes": 8,
        "_out_clk_selections": NO_PROGDIV,
        "_out_clk_select": NO_PROGDIV,
    },
    "zcu102": {
        "transceiver_type": "GTHE4",
        "fpga_family": "Zynq",
        "fpga_package": "FF",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        "ref_clock_max": 820000000,
        "max_serdes_lanes": 8,
        "_out_clk_selections": ALL_OUT_CLKS,
        "_out_clk_select": ALL_OUT_CLKS,
    },
    "vcu118": {
        "transceiver_type": "GTYE4",
        "fpga_family": "Virtex",
        "fpga_package": "FL",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        "ref_clock_max": 820000000,
        "max_serdes_lanes": 24,
        "_out_clk_selections": ALL_OUT_CLKS,
        "_out_clk_select": ALL_OUT_CLKS,
    },
    "adsy1100": {
        "transceiver_type": "GTYE4",
        "fpga_family": "Virtex",
        "fpga_package": "FL",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        "ref_clock_max": 820000000,
        "max_serdes_lanes": 24,
        "_out_clk_selections": ALL_OUT_CLKS,
        "_out_clk_select": ALL_OUT_CLKS,
    },
    "vck190": {
        "transceiver_type": "GTYE5",
        "fpga_family": "Versal",
        "fpga_package": "SV",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        # DS957: F_GTY_REFCLK is 60 to 820 MHz. It was 875 MHz
        "ref_clock_max": 820000000,
        "max_serdes_lanes": 12,
        "_out_clk_selections": ALL_OUT_CLKS,
        "_out_clk_select": ALL_OUT_CLKS,
    },
    # xcvp1802-lsvc4072-2MP-e-S, 8 lanes of FMCP1 in the HDL projects, and
    # 60 to 820 MHz in DS959
    "vpk180": {
        "transceiver_type": "GTYP",
        "fpga_family": "Versal",
        "fpga_package": "SV",
        "speed_grade": -2,
        "ref_clock_min": 60000000,
        "ref_clock_max": 820000000,
        "max_serdes_lanes": 8,
        "_out_clk_selections": ALL_OUT_CLKS,
        "_out_clk_select": ALL_OUT_CLKS,
    },
}


def _state(fpga):
    return {attr: getattr(fpga, attr) for attr in OLD_VALUES["zcu102"]}


# --- setup_by_dev_kit_name keeps its behaviour ------------------------------


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_setup_by_dev_kit_name_sets_the_old_values(kit):
    fpga = adijif.xilinx()

    fpga.setup_by_dev_kit_name(kit)

    assert _state(fpga) == OLD_VALUES[kit]
    assert fpga.name == kit


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_setup_by_dev_kit_name_ignores_case_and_keeps_the_given_name(kit):
    fpga = adijif.xilinx()

    fpga.setup_by_dev_kit_name(kit.upper())

    assert _state(fpga) == OLD_VALUES[kit]
    assert fpga.name == kit.upper()


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_repeated_setup_gives_the_same_values(kit):
    fpga = adijif.xilinx()

    fpga.setup_by_dev_kit_name(kit)
    fpga.setup_by_dev_kit_name(kit)

    assert _state(fpga) == OLD_VALUES[kit]


@pytest.mark.parametrize("kit", [k for k in KIT_ORDER if k != "zc706"])
def test_switching_from_zc706_restores_progdiv(kit):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zc706")

    fpga.setup_by_dev_kit_name(kit)

    assert _state(fpga) == OLD_VALUES[kit]
    fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    assert fpga.out_clk_select == "XCVR_PROGDIV_CLK"


@pytest.mark.parametrize("kit", [k for k in KIT_ORDER if k != "zc706"])
def test_switching_to_zc706_removes_progdiv_again(kit):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name(kit)

    fpga.setup_by_dev_kit_name("zc706")

    assert _state(fpga) == OLD_VALUES["zc706"]
    with pytest.raises(Exception, match="Invalid out_clk_select"):
        fpga.out_clk_select = "XCVR_PROGDIV_CLK"


def test_zc706_restriction_stays_on_the_instance():
    restricted = adijif.xilinx()
    restricted.setup_by_dev_kit_name("zc706")

    assert adijif.xilinx._out_clk_selections == ALL_OUT_CLKS
    assert adijif.xilinx._out_clk_select == ALL_OUT_CLKS
    assert adijif.xilinx()._out_clk_select == ALL_OUT_CLKS


@pytest.mark.parametrize("name", ["zcu103", "", "a10soc", "not a kit"])
def test_unknown_dev_kit_raises_as_before(name):
    fpga = adijif.xilinx()

    with pytest.raises(Exception) as info:
        fpga.setup_by_dev_kit_name(name)

    assert type(info.value) is Exception
    assert str(info.value) == f"No boardname found in library for {name}"
    assert fpga.name == "Xilinx-FPGA"


# --- the lists that used to be literals -------------------------------------


def test_available_dev_kit_names_is_a_list_of_the_kits():
    assert adijif.xilinx._available_dev_kit_names == [
        "zcu102",
        "zc706",
        "vcu118",
        "adsy1100",
        "vck190",
        "vpk180",
    ]
    assert isinstance(adijif.xilinx._available_dev_kit_names, list)


def test_freqplan_dev_kits_is_a_tuple_of_the_kits():
    assert jesd.DEV_KITS == tuple(KIT_ORDER)
    assert isinstance(jesd.DEV_KITS, tuple)
    assert adijif.freqplan.DEV_KITS is jesd.DEV_KITS


# --- the table --------------------------------------------------------------


def test_table_holds_the_kits_in_order():
    assert [c.name for c in CARRIERS] == KIT_ORDER
    assert list_carriers() == KIT_ORDER


def test_list_carriers_filters_by_vendor():
    assert list_carriers(vendor="xilinx") == KIT_ORDER
    assert list_carriers(vendor="Xilinx") == KIT_ORDER
    assert list_carriers(vendor="intel") == []


def test_list_carriers_returns_a_new_list():
    list_carriers().append("not a kit")

    assert list_carriers() == KIT_ORDER
    assert adijif.xilinx._available_dev_kit_names == KIT_ORDER


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_carrier_fields_are_the_old_values(kit):
    carrier = get_carrier(kit)
    old = OLD_VALUES[kit]

    assert carrier.name == kit
    assert carrier.vendor == "xilinx"
    for attr in (
        "transceiver_type",
        "fpga_family",
        "fpga_package",
        "speed_grade",
        "ref_clock_min",
        "ref_clock_max",
        "max_serdes_lanes",
    ):
        assert getattr(carrier, attr) == old[attr], attr
    assert carrier.kuiper_names == ()


def test_only_zc706_excludes_an_output_clock():
    assert get_carrier("zc706").out_clk_exclude == ("XCVR_PROGDIV_CLK",)
    for kit in KIT_ORDER:
        if kit != "zc706":
            assert get_carrier(kit).out_clk_exclude == ()


def test_source_comments_are_kept_as_notes():
    assert "XCVU9P-L2FLGA2104" in get_carrier("vcu118").notes
    assert "xcvu11p-flgb2104-2-i" in get_carrier("adsy1100").notes
    assert "NEED TO VERIFY" in get_carrier("adsy1100").notes
    assert "XCVC1902-2VSVA2197E" in get_carrier("vck190").notes
    # DS957 is the data sheet of the Versal AI Core series, and DS959 that
    # of the Versal Premium one
    assert "(Versal AI Core)" in get_carrier("vck190").notes
    assert "xcvp1802-lsvc4072-2MP-e-S" in get_carrier("vpk180").notes
    assert "(Versal Premium)" in get_carrier("vpk180").notes
    assert "PROGDIV" in get_carrier("zc706").notes


def test_only_the_unverified_ref_clock_limits_are_flagged():
    assert [c.name for c in CARRIERS if not c.verified] == ["adsy1100"]


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_fpga_model_is_a_registered_fpga_class(kit):
    carrier = get_carrier(kit)

    assert carrier.fpga_model == "xilinx"
    assert get_component_class("fpga", carrier.fpga_model) is adijif.xilinx


def test_get_carrier_ignores_case():
    assert get_carrier("ZCU102") is get_carrier("zcu102")
    assert get_carrier("Vck190").name == "vck190"


def test_get_carrier_unknown_name_raises():
    with pytest.raises(
        Exception, match="^No boardname found in library for zcu103$"
    ):
        get_carrier("zcu103")


def test_carrier_is_frozen_and_defaults_are_plain():
    carrier = get_carrier("zcu102")

    with pytest.raises(dataclasses.FrozenInstanceError):
        carrier.max_serdes_lanes = 99

    minimal = Carrier(
        name="x",
        vendor="xilinx",
        fpga_model="xilinx",
        transceiver_type="GTHE4",
        fpga_family="Zynq",
        fpga_package="FF",
        speed_grade=-2,
        ref_clock_min=1,
        ref_clock_max=2,
        max_serdes_lanes=4,
    )
    assert minimal.out_clk_exclude == ()
    assert minimal.kuiper_names == ()
    assert minimal.verified is True
    assert minimal.notes == ""


def test_carrier_names_are_unique_and_lower_case():
    names = [c.name for c in CARRIERS]

    assert len(set(names)) == len(names)
    assert names == [n.lower() for n in names]


# --- Carrier.apply ----------------------------------------------------------


@pytest.mark.parametrize("kit", KIT_ORDER)
def test_apply_matches_setup_by_dev_kit_name(kit):
    by_name = adijif.xilinx()
    by_name.setup_by_dev_kit_name(kit)
    applied = adijif.xilinx()

    get_carrier(kit).apply(applied)

    assert _state(applied) == _state(by_name) == OLD_VALUES[kit]
    assert applied.name == kit


def test_apply_starts_from_the_class_defaults():
    fpga = adijif.xilinx()
    get_carrier("zc706").apply(fpga)

    get_carrier("zcu102").apply(fpga)

    assert fpga._out_clk_selections == ALL_OUT_CLKS
    assert fpga._out_clk_select == ALL_OUT_CLKS
    assert fpga._out_clk_selections is not adijif.xilinx._out_clk_selections
    assert fpga._out_clk_select is not adijif.xilinx._out_clk_select


def test_carriers_imports_nothing_from_adijif():
    # The FPGA models import the table, so it must not import them back.
    tree = ast.parse(Path(carriers.__file__).read_text())

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            assert not node.module.startswith("adijif"), node.module
        elif isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("adijif"), alias.name


# --- the table is the source ------------------------------------------------


def test_setup_by_dev_kit_name_reads_the_table(monkeypatch):
    changed = tuple(
        dataclasses.replace(c, max_serdes_lanes=3, out_clk_exclude=())
        if c.name == "zc706"
        else c
        for c in CARRIERS
    )
    monkeypatch.setattr(carriers, "CARRIERS", changed)
    fpga = adijif.xilinx()

    fpga.setup_by_dev_kit_name("zc706")

    assert fpga.max_serdes_lanes == 3
    assert fpga._out_clk_selections == ALL_OUT_CLKS
