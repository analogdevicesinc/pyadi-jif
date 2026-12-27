"""Helper functions for drawing ADC diagrams."""

import logging
from typing import Any, Optional

import streamlit as st

import adijif as jif
from adijif.registry import get_component_class

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def draw_adc(adc: Optional[Any] = None, theme: str = "dark") -> str:
    """Draw ADC clock tree diagram.

    Args:
        adc: ADC converter object. If None, uses ad9680 as default.
        theme: JIF palette, either ``"light"`` or ``"dark"``.

    Returns:
        Path to generated SVG file.
    """
    if adc is None:
        adc = jif.ad9680()

    # Check static
    adc.validate_config()

    required_clocks = adc.get_required_clocks()
    required_clock_names = adc.get_required_clock_names()

    # Add generic clock sources for solver
    clks = []
    for clock, name in zip(required_clocks, required_clock_names):  # noqa: B905
        clk = jif.types.arb_source(name)
        adc._add_equation(clk(adc.model) == clock)
        clks.append(clk)

    # Solve
    solution = adc.model.solve(LogVerbosity="Quiet")
    settings = adc.get_config(solution)

    # Get clock values
    clock_values = {}
    for clk in clks:
        clock_values.update(clk.get_config(solution))
    settings["clocks"] = clock_values

    adc.show_rates = False
    adc.diagram_theme = theme
    return adc.draw(settings["clocks"])


def draw_dac(dac: Optional[Any] = None, theme: str = "dark") -> str:
    """Draw DAC clock tree diagram.

    Args:
        dac: DAC converter object. If None, uses ad9144 as default.
        theme: JIF palette, either ``"light"`` or ``"dark"``.

    Returns:
        Path to generated SVG file.
    """
    if dac is None:
        dac = jif.ad9144()

    # Check static
    dac.validate_config()

    required_clocks = dac.get_required_clocks()
    required_clock_names = dac.get_required_clock_names()

    # Add generic clock sources for solver
    clks = []
    for clock, name in zip(required_clocks, required_clock_names):  # noqa: B905
        clk = jif.types.arb_source(name)
        dac._add_equation(clk(dac.model) == clock)
        clks.append(clk)

    # Solve
    solution = dac.model.solve(LogVerbosity="Quiet")
    settings = dac.get_config(solution)

    # Get clock values
    clock_values = {}
    for clk in clks:
        clock_values.update(clk.get_config(solution))
    settings["clocks"] = clock_values

    dac.show_rates = False
    dac.diagram_theme = theme
    return dac.draw(settings["clocks"])


@st.cache_data(show_spinner=False, max_entries=64)
def draw_part(part: str, link_index: Optional[int], theme: str) -> str:
    """Draw the clock tree diagram of a part with its default settings.

    The layout of a diagram takes about two seconds and a page runs again on
    each click, so a diagram that was drawn is kept. An error is not kept.

    Args:
        part: Name of the converter in the registry. Ex: ``ad9680``.
        link_index: Hardware link of a part that has several, else None.
        theme: JIF palette, either ``"light"`` or ``"dark"``.

    Returns:
        The SVG of the diagram.
    """
    settings = {} if link_index is None else {"link_index": link_index}
    converter = get_component_class("converter", part)(**settings)
    if converter.converter_type.lower() == "adc":
        return draw_adc(converter, theme=theme)
    return draw_dac(converter, theme=theme)
