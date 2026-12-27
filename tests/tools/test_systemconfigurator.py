"""Streamlit testing for System Configurator page."""

import json
import pathlib
import sys
import time

import pytest
from streamlit.testing.v1 import AppTest

import adijif
from adijif.clocks import supported_parts as _clock_parts
from adijif.converters import supported_parts as _converter_parts

from tests.common import skip_solver

app_path = (
    pathlib.Path(__file__).parent.parent.parent
    / "adijif"
    / "tools"
    / "explorer"
)
app_file_path = app_path / "main.py"

sys.path.append(str(app_path))

# Match the page's own filtering (see systemconfigurator.py:18) — these
# clock parts are deliberately hidden in the explorer UI.
_PAGE_HIDDEN_CLOCK_PARTS = {"ad9545", "ad9523_1"}
CLOCK_PARTS = [p for p in _clock_parts if p not in _PAGE_HIDDEN_CLOCK_PARTS]
CONVERTER_PARTS = list(_converter_parts)
FPGA_DEV_KITS = list(adijif.xilinx._available_dev_kit_names)

# AppTest's default 3s timeout is too tight for the System Configurator
# page when solve + d2 diagram rendering both run.
_APP_TIMEOUT = 30


def _new_app(timeout: int = _APP_TIMEOUT) -> AppTest:
    return AppTest.from_file(app_file_path, default_timeout=timeout).run()


def navigate_to_systemconfigurator(at: AppTest) -> AppTest:
    """Navigate the sidebar to the System Configurator page."""
    sb = at.sidebar
    for item in sb.radio:
        if item.label == "Select a Tool":
            item.set_value("System Configurator").run()
            break
    time.sleep(0.5)
    return at


def _set_selectbox(at: AppTest, key: str, value: str) -> None:
    """Set a selectbox by `key` to the given underlying value and re-run."""
    for sb in at.selectbox:
        if sb.key == key:
            sb.set_value(value).run()
            return
    raise AssertionError(f"Selectbox with key={key!r} not found")


def test_systemconfigurator_page_loads() -> None:
    at = _new_app()
    navigate_to_systemconfigurator(at)

    assert not at.exception
    assert len(at.title) > 0
    assert at.title[0].value == "System Configurator"


def test_systemconfigurator_infeasible_shows_st_error() -> None:
    """An infeasible config surfaces via st.error, not a raised exception."""
    at = _new_app()
    navigate_to_systemconfigurator(at)

    # Force an infeasible converter clock (well above the device max for
    # the default ad9680 converter, whose sample rate ceiling is ~1 GSPS).
    for ni in at.number_input:
        if ni.label and ni.label.startswith("Converter Clock"):
            ni.set_value(15000.0).run()  # 15 GHz in MHz units
            break

    # Solver failure should be surfaced as an st.error message, and must
    # NOT escape as a Python exception. The failure can come from either
    # `sys.initialize()` (clock chip) or `sys.do_solve()` (final solve).
    assert not at.exception, f"Unexpected exception: {at.exception}"
    expected_prefixes = (
        "Error solving system configuration",
        "Error initializing system",
    )
    assert any(
        any(prefix in e.value for prefix in expected_prefixes) for e in at.error
    ), (
        f"Expected one of {expected_prefixes!r} in st.error; "
        f"got: {[e.value for e in at.error]}"
    )


def test_systemconfigurator_display_bug_propagates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Programming bugs in the display block must not be swallowed.

    Stub `system.do_solve` to return a malformed cfg dict missing the
    `"clock"` key. The page now reads cfg["clock"] outside the
    try/except, so a `KeyError` should surface as `at.exception`. If
    someone re-broadens the catch, this test fails.
    """

    def fake_do_solve(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return {"converter": {}, "fpga_AD9680": {}, "jesd_AD9680": {}}

    # `adijif.system` resolves to the class (re-exported in
    # adijif/__init__.py), not the module — patch `do_solve` directly on
    # it. The page calls `sys.initialize()` then `sys.do_solve()`; the
    # initialize step still runs normally and only the solve result is
    # replaced.
    monkeypatch.setattr(adijif.system, "do_solve", fake_do_solve)

    at = _new_app()
    navigate_to_systemconfigurator(at)

    # The default 1 GHz converter clock is infeasible at JESD204B for
    # ad9680's default mode (lane rate 20 Gbps), which trips
    # `sys.initialize()` and short-circuits the page before reaching
    # `do_solve`. Drop to a feasible clock so the patched `do_solve`
    # actually runs.
    for ni in at.number_input:
        if ni.label and ni.label.startswith("Converter Clock"):
            ni.set_value(500.0).run()
            break

    assert at.exception, (
        "Expected an exception to propagate from the display block, but "
        "none was recorded. The broad except may have been re-introduced "
        "around the cfg[...] reads."
    )
    # AppTest exposes the KeyError's args as `e.value` (e.g. `"'clock'"`).
    # The presence of "clock" is sufficient evidence the display block
    # raised on `cfg["clock"]` rather than the solver itself.
    assert any("clock" in str(e.value) for e in at.exception), (
        f"Expected 'clock' KeyError, got: "
        f"{[str(e.value) for e in at.exception]}"
    )


# ---------------------------------------------------------------------------
# Part-coverage smoke tests
#
# Each parametrized test selects a single component on the page and asserts
# that the page mounts without raising a Python exception. The solve may or
# may not succeed for a given combination — that's surfaced via st.error and
# is fine here. The point is that no part triggers a programming bug that
# crashes the page.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("part", CONVERTER_PARTS)
def test_systemconfigurator_loads_for_converter(part: str) -> None:
    at = _new_app()
    navigate_to_systemconfigurator(at)

    _set_selectbox(at, "converter_part_select", part)

    assert not at.exception, (
        f"Page raised with converter={part!r}: "
        f"{[str(e.value) for e in at.exception]}"
    )


@pytest.mark.parametrize("part", CLOCK_PARTS)
def test_systemconfigurator_loads_for_clock(part: str) -> None:
    at = _new_app()
    navigate_to_systemconfigurator(at)

    _set_selectbox(at, "clock_part_select", part)

    assert not at.exception, (
        f"Page raised with clock={part!r}: "
        f"{[str(e.value) for e in at.exception]}"
    )


@pytest.mark.parametrize("kit", FPGA_DEV_KITS)
def test_systemconfigurator_loads_for_fpga_kit(kit: str) -> None:
    at = _new_app()
    navigate_to_systemconfigurator(at)

    _set_selectbox(at, "fpga_dev_kit_select", kit)

    assert not at.exception, (
        f"Page raised with fpga_kit={kit!r}: "
        f"{[str(e.value) for e in at.exception]}"
    )


# ---------------------------------------------------------------------------
# "XCVR System Clock Source Selection" (fpga.sys_clk_select)
#
# The FPGA model honours sys_clk_select, so what the page assigns matters.
# ---------------------------------------------------------------------------


def _feasible_page(kit: str) -> AppTest:
    """Page on `kit` with a converter clock the default AD9680 can solve."""
    at = _new_app()
    navigate_to_systemconfigurator(at)
    _set_selectbox(at, "fpga_dev_kit_select", kit)
    for ni in at.number_input:
        if ni.label and ni.label.startswith("Converter Clock"):
            ni.set_value(500.0).run()
            break
    return at


def _pick_sys_clk_sources(at: AppTest, sources: list) -> None:
    for ms in at.multiselect:
        if ms.key == "system_fpga_sys_clk_multiselect":
            ms.set_value(sources).run()
            return
    raise AssertionError("System clock source multiselect not found")


def _solved_sys_clk_select(at: AppTest) -> list:
    shown = [json.loads(j.value) for j in at.json]
    return [
        cfg["sys_clk_select"]
        for cfg in shown
        if isinstance(cfg, dict) and "sys_clk_select" in cfg
    ]


@pytest.mark.parametrize("kit", FPGA_DEV_KITS)
def test_systemconfigurator_default_pll_sources_restrict_nothing(
    kit: str,
) -> None:
    """Every source selected (the default) must not fail a board."""
    at = _feasible_page(kit)

    assert not at.exception, [str(e.value) for e in at.exception]
    assert not [e.value for e in at.error if "sys_clk_select" in e.value]


@pytest.mark.parametrize("source", ["XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"])
def test_systemconfigurator_pll_source_pick_reaches_the_solver(
    source: str,
) -> None:
    skip_solver("CPLEX")
    at = _feasible_page("zcu102")

    _pick_sys_clk_sources(at, [source])

    assert not at.exception, [str(e.value) for e in at.exception]
    assert _solved_sys_clk_select(at) == [source]


def _pll_widgets(at: AppTest) -> tuple:
    (sources,) = (
        ms.options
        for ms in at.multiselect
        if ms.key == "system_fpga_sys_clk_multiselect"
    )
    (forced,) = (
        sb.options for sb in at.selectbox if sb.key == "system_fpga_pll_select"
    )
    return sources, forced


def test_systemconfigurator_offers_the_plls_of_the_board() -> None:
    at = _feasible_page("zcu102")
    assert _pll_widgets(at) == (
        ["XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1"],
        ["Auto", "Force QPLL", "Force QPLL1", "Force CPLL"],
    )

    # A choice the next board does not have does not follow to it
    _pick_sys_clk_sources(at, ["XCVR_QPLL0"])
    _set_selectbox(at, "system_fpga_pll_select", "Force QPLL")
    _set_selectbox(at, "fpga_dev_kit_select", "vck190")

    assert not at.exception, [str(e.value) for e in at.exception]
    assert _pll_widgets(at) == (
        ["XCVR_LCPLL", "XCVR_RPLL"],
        ["Auto", "Force LCPLL", "Force RPLL"],
    )
    assert not [e.value for e in at.error if "sys_clk_select" in e.value]
    assert not [e.value for e in at.error if "force_" in e.value]


@pytest.mark.parametrize("source", ["XCVR_LCPLL", "XCVR_RPLL"])
def test_systemconfigurator_versal_pll_pick_reaches_the_solver(
    source: str,
) -> None:
    skip_solver("CPLEX")
    at = _feasible_page("vck190")

    _pick_sys_clk_sources(at, [source])

    assert not at.exception, [str(e.value) for e in at.exception]
    assert _solved_sys_clk_select(at) == [source]


def test_systemconfigurator_force_pll_reaches_the_solver() -> None:
    skip_solver("CPLEX")
    at = _feasible_page("vck190")

    _set_selectbox(at, "system_fpga_pll_select", "Force RPLL")

    assert not at.exception, [str(e.value) for e in at.exception]
    assert _solved_sys_clk_select(at) == ["XCVR_RPLL"]


def test_systemconfigurator_no_pll_source_picked_restricts_nothing() -> None:
    skip_solver("CPLEX")
    at = _feasible_page("zcu102")

    _pick_sys_clk_sources(at, [])

    assert not at.exception, [str(e.value) for e in at.exception]
    assert len(_solved_sys_clk_select(at)) == 1


# ---------------------------------------------------------------------------
# "XCVR Output Clock Selection" (fpga.out_clk_select)
# ---------------------------------------------------------------------------


def _pick_out_clks(at: AppTest, selections: list) -> None:
    for ms in at.multiselect:
        if ms.key == "system_fpga_out_clk_multiselect":
            ms.set_value(selections).run()
            return
    raise AssertionError("Output clock multiselect not found")


def _solved_out_clk_select(at: AppTest) -> list:
    shown = [json.loads(j.value) for j in at.json]
    return [
        cfg["out_clk_select"]
        for cfg in shown
        if isinstance(cfg, dict) and "out_clk_select" in cfg
    ]


@pytest.mark.parametrize("kit", ["zc706", "vcu118"])
def test_systemconfigurator_no_out_clk_picked_restricts_nothing(
    kit: str,
) -> None:
    """Clearing the output clock selection must not crash the page.

    The FPGA model refuses an empty out_clk_select, so the page must not
    hand it one. Like the PLL sources, nothing picked restricts nothing.
    """
    skip_solver("CPLEX")
    at = _feasible_page(kit)

    _pick_out_clks(at, [])

    assert not at.exception, [str(e.value) for e in at.exception]
    assert not [e.value for e in at.error]
    assert len(_solved_out_clk_select(at)) == 1


def test_systemconfigurator_out_clk_pick_reaches_the_solver() -> None:
    skip_solver("CPLEX")
    at = _feasible_page("vcu118")

    _pick_out_clks(at, ["XCVR_PROGDIV_CLK"])

    assert not at.exception, [str(e.value) for e in at.exception]
    assert _solved_out_clk_select(at) == ["XCVR_PROGDIV_CLK"]


def test_systemconfigurator_solves_the_ad9172_evaluation_board() -> None:
    skip_solver("CPLEX")
    at = _new_app()
    navigate_to_systemconfigurator(at)
    _set_selectbox(at, "converter_part_select", "ad9172")
    _set_selectbox(at, "clock_part_select", "hmc7044")
    _set_selectbox(at, "fpga_dev_kit_select", "zcu102")
    for key, value in (
        ("system_reference_rate_input", 122880000),
        ("system_converter_clock_input", 11796.48),
    ):
        (item,) = (ni for ni in at.number_input if ni.key == key)
        item.set_value(value).run()
    (modes,) = (
        sb for sb in at.selectbox if sb.key == "system_jesd_mode_select"
    )
    (mode,) = (name for name in modes.options if "Mode: 4 " in name)
    modes.set_value(mode).run()

    assert not at.exception, [str(e.value) for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    shown = [json.loads(item.value) for item in at.json]
    (part,) = (cfg for cfg in shown if "pll_config" in cfg)
    assert part["interpolation"] == 32
    pll = part["pll_config"]
    # 11796.48 MHz / 8, what the dividers and the reference have to make
    (outputs,) = (
        cfg["output_clocks"] for cfg in shown if "output_clocks" in cfg
    )
    assert outputs["AD9172_ref_clk"]["rate"] * pll["n_div"] == pytest.approx(
        1474.56e6 * pll["m_div"] * pll["vco_div"]
    )


def test_systemconfigurator_clocks_an_ad9172_directly() -> None:
    """Direct clocking adds a PLL of the list beside the clock chip."""
    skip_solver("CPLEX")
    at = _new_app()
    navigate_to_systemconfigurator(at)
    _set_selectbox(at, "converter_part_select", "ad9172")
    _set_selectbox(at, "clock_part_select", "hmc7044")
    _set_selectbox(at, "fpga_dev_kit_select", "zcu102")
    (clocking,) = (
        item
        for item in at.radio
        if item.key == "system_converter_clocking_radio"
    )
    clocking.set_value("Direct").run()
    _set_selectbox(at, "plls", "adf4382")
    (rate,) = (
        ni for ni in at.number_input if ni.key == "system_converter_clock_input"
    )
    rate.set_value(12000.0).run()
    (modes,) = (
        sb for sb in at.selectbox if sb.key == "system_jesd_mode_select"
    )
    (mode,) = (name for name in modes.options if "Mode: 4 " in name)
    modes.set_value(mode).run()

    assert not at.exception, [str(e.value) for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    shown = [json.loads(item.value) for item in at.json]
    assert {"clocking_option": "direct", "interpolation": 32} in shown
