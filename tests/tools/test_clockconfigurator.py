"""Streamlit testing for the Clock Configurator page."""

import pathlib
import sys

import pytest
from streamlit.testing.v1 import AppTest

from adijif.clocks import supported_parts

from tests.common import skip_solver

app_path = (
    pathlib.Path(__file__).parent.parent.parent
    / "adijif"
    / "tools"
    / "explorer"
)
app_file_path = app_path / "main.py"

sys.path.append(str(app_path))

# The page leaves two parts out, see parts_to_ignore of clockconfigurator.py
PARTS = [p for p in supported_parts if p not in ("ad9545", "ad9523_1")]


def _open_page(part: str) -> AppTest:
    """Open the page with a part selected."""
    skip_solver("CPLEX")
    at = AppTest.from_file(app_file_path, default_timeout=30).run()
    (tool,) = (r for r in at.sidebar.radio if r.label == "Select a Tool")
    tool.set_value("Clock Configurator").run()
    at.selectbox(key="clock_part_select").set_value(part).run()
    return at


@pytest.mark.parametrize("part", PARTS)
def test_the_page_loads_for_every_part(part: str) -> None:
    at = _open_page(part)
    assert not at.exception
    assert at.title[0].value == "Clock Configurator"


def test_the_ad9516_divides_the_reference() -> None:
    at = _open_page("ad9516")
    assert not at.warning
    # 125 MHz on CLK and on both outputs to begin with, then one
    # over 500, which is 20 * 25
    slow = at.number_input(key="clock_output_1_input")
    slow.set_value(250_000).run()
    assert not at.exception
    assert not at.warning
    # With OUT6 to OUT9 as CMOS the others still make the two clocks
    at.multiselect(key="clock_internal_cmos_outputs_multiselect").set_value(
        ["OUT6", "OUT7"]
    ).run()
    assert not at.exception
    assert not at.warning


def test_a_solve_that_finds_nothing_says_why() -> None:
    # 1000 is no product of two numbers up to 32. The VCO divider can't help,
    # because the other output needs the 125 MHz of CLK
    at = _open_page("ad9516")
    at.number_input(key="clock_output_1_input").set_value(125_000).run()
    assert not at.exception
    assert any("five different rates" in item.value for item in at.warning)


def test_a_request_the_part_refuses_is_a_warning() -> None:
    # Refused before the solver runs: the chip has no multiplier
    at = _open_page("ad9516")
    fast = at.number_input(key="clock_output_0_input")
    fast.set_value(250_000_000).run()
    assert not at.exception
    assert any(
        "250000000 Hz" in item.value and "whole numbers" in item.value
        for item in at.warning
    )
