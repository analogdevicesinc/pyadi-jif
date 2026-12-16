"""Clock configurator page for PyADI-JIF Tools Explorer."""

import inspect
import logging
from typing import Optional, Type, Union

import streamlit as st

from adijif.clocks import supported_parts as sp
from adijif.clocks.clock import clock
from adijif.plls import supported_parts as pll_parts
from adijif.plls.pll import pll
from adijif.registry import get_component_class

from ..utils import Page, get_diagram_theme

try:
    import adidt as dt
except ImportError:
    dt = None

log = logging.getLogger(__name__)
log.setLevel(logging.ERROR)

# Parse parts and options to skip
options_to_skip = ["list_references_available", "d_syspulse"]
parts_to_ignore = ["ad9545", "ad9523_1"]
sp = [p for p in sp if p not in parts_to_ignore]
sp = [p for p in sp if p != "hmc7044"]
sp.insert(0, "hmc7044")

# Selectable parts for each component type
parts_by_kind = {"clock": sp, "pll": list(pll_parts)}


DEFAULT_FREQ_LIMITS = (1, int(1e9))


def _first_attr(cls: type, names: tuple) -> Optional[float]:
    """Return the first numeric class attribute found in names."""
    for name in names:
        value = getattr(cls, name, None)
        if isinstance(value, (int, float)) and value > 0:
            return value
    return None


def get_reference_limits(cls: type) -> tuple:
    """Get (min, max) reference clock limits in Hz for a part class."""
    lo = _first_attr(cls, ("input_freq_min", "vcxo_min"))
    hi = _first_attr(cls, ("input_freq_max", "vcxo_max"))
    return _sanitize_limits(lo, hi)


def get_output_limits(cls: type) -> tuple:
    """Get (min, max) output clock limits in Hz for a part class.

    Derived from the VCO range and the output divider range.
    """
    vco_lo = _first_attr(cls, ("vco_freq_min", "vco_min"))
    vco_hi = _first_attr(cls, ("vco_freq_max", "vco_max"))
    dividers = []
    for name in ("o", "rf_div", "d"):
        opts = getattr(cls, name + "_available", None)
        if isinstance(opts, (list, tuple)) and opts:
            dividers = [v for v in opts if v > 0]
            break
    if vco_lo and vco_hi and dividers:
        return _sanitize_limits(vco_lo / max(dividers), vco_hi / min(dividers))
    return _sanitize_limits(None, vco_hi)


def _sanitize_limits(lo: Optional[float], hi: Optional[float]) -> tuple:
    """Fill in missing limits with defaults and return integer Hz."""
    lo = int(lo) if lo else DEFAULT_FREQ_LIMITS[0]
    hi = int(hi) if hi else DEFAULT_FREQ_LIMITS[1]
    lo = max(lo, 1)
    if hi < lo:
        lo, hi = DEFAULT_FREQ_LIMITS
    return lo, hi


def _clamp(value: int, limits: tuple) -> int:
    return min(max(value, limits[0]), limits[1])


class ClockConfigurator(Page):
    """Clock configurator tool page."""

    name = "Clock Configurator"
    tagline = (
        "Configure an ADI clock distribution chip or PLL and inspect the "
        "solved divider tree."
    )
    help_text = (
        "Pick a clock chip or PLL, set the reference rate and desired output "
        "frequencies, and the solver finds a divider configuration that "
        "satisfies the chip's internal constraints (PFD/VCO ranges, "
        "divider sets, etc.).\n\n"
        "Use the **Internal configuration** section to constrain "
        "dividers manually if the default search space is too broad.\n\n"
        "Found configurations can be exported as a device-tree fragment "
        "where the chip model supports it."
    )

    def __init__(self, state: Optional[object]) -> None:
        """Initialize clock configurator page.

        Args:
            state: Application state object
        """
        self.state = state

    def write(self) -> None:
        """Render the clock configurator page."""
        self.header()
        # sp = ["hmc7044"]

        kind = st.radio(
            "Component type",
            options=["clock", "pll"],
            index=0,
            format_func=lambda x: x.upper() if x == "pll" else x.title(),
            horizontal=True,
            key="clock_kind_select",
        )

        sb = st.selectbox(
            label="Select a part",
            options=parts_by_kind[kind],
            format_func=lambda x: x.upper().replace("_", "-"),
            key=f"clock_part_{kind}_select",
        )

        # Branch on the literal kind so type checkers can narrow the class
        class_def: Union[Type[clock], Type[pll]]
        if kind == "pll":
            class_def = get_component_class("pll", sb)
        else:
            class_def = get_component_class("clock", sb)
        ref_limits = get_reference_limits(class_def)
        out_limits = get_output_limits(class_def)

        self.section("Inputs")
        reference = st.number_input(
            "Reference clock (Hz)",
            value=_clamp(125000000, ref_limits),
            min_value=ref_limits[0],
            max_value=ref_limits[1],
            step=1,
            key=f"clock_reference_{sb}_input",
        )

        if kind == "pll":
            # PLLs have a single output divider, so only one output
            num_outputs = 1
        else:
            num_outputs = st.number_input(
                "Number of output clocks",
                value=2,
                min_value=1,
                max_value=10,
                step=1,
                key="clock_num_outputs_input",
            )
        outputs = []
        output_names = []
        for i in range(num_outputs):
            columns = st.columns(2)
            with columns[0]:
                outputs.append(
                    st.number_input(
                        f"Output {i + 1} frequency (Hz)",
                        value=_clamp(125000000, out_limits),
                        min_value=out_limits[0],
                        max_value=out_limits[1],
                        step=1,
                        key=f"clock_output_{sb}_{i}_input",
                    )
                )
            with columns[1]:
                output_names.append(
                    st.text_input(
                        f"Output {i + 1} name",
                        f"CLK{i + 1}",
                        key=f"clock_output_{i}_name_input",
                    )
                )

        props = dir(class_def)

        props = [p for p in props if not p.startswith("__")]
        props = [p for p in props if not p.startswith("_")]
        configurable_props = [
            p.replace("_available", "") for p in props if "_available" in p
        ]

        prop_and_options = {}
        for prop in configurable_props:
            if prop in options_to_skip or prop + "_available" not in props:
                continue
            options = getattr(class_def, prop + "_available")
            if isinstance(options, (list, tuple)) and options:
                prop_and_options[prop] = options

        selections = {}
        self.section("Internal configuration")
        for prop, options in prop_and_options.items():
            prop_docstring = getattr(class_def, prop, None).__doc__
            label = f"""
            {prop} : {prop_docstring}"""
            if len(options) > 16:
                v_min, v_max = min(options), max(options)
                start, end = st.select_slider(
                    label,
                    options,
                    value=(v_min, v_max),
                    key=f"clock_internal_{prop}_slider",
                )
                selections[prop] = {"start": start, "end": end}
            else:
                selections[prop] = st.multiselect(
                    label,
                    options,
                    key=f"clock_internal_{prop}_multiselect",
                )

        clk_chip = class_def()

        for prop, values in selections.items():
            if isinstance(values, dict):
                props_available = getattr(clk_chip, prop + "_available")
                if (
                    min(props_available) == values["start"]
                    and max(props_available) == values["end"]
                ):
                    continue
                picked = [
                    v
                    for v in props_available
                    if values["start"] <= v <= values["end"]
                ]
                setattr(clk_chip, prop, picked)
            else:
                if not values:
                    continue
                setattr(clk_chip, prop, values)

        output_clocks = outputs
        output_clocks = list(map(int, output_clocks))  # force to be ints

        # Remove duplicates
        output_clocks_filtered = output_clocks
        output_names_filtered = output_names

        if kind == "pll":
            params = inspect.signature(clk_chip.set_requested_clocks).parameters
            if "clk_names" in params:
                clk_chip.set_requested_clocks(
                    reference, output_clocks_filtered, output_names_filtered
                )
            else:
                clk_chip.set_requested_clocks(
                    reference, output_clocks_filtered[0]
                )
        else:
            clk_chip.set_requested_clocks(
                reference, output_clocks_filtered, output_names_filtered
            )

        try:
            clk_chip.solve()
            o = clk_chip.get_config()
            log.info("Solution found")
            log.info(o)

            # if dt:
            #     columns_results = st.columns(2)

            #     with columns_results[0]:
            #         with st.expander("Found Configuration"):
            #             st.write(o)

            #     with columns_results[1]:
            #         if sb == "hmc7044":

            #             clk = dt.hmc7044_dt(offline=True)
            #             dtsi = clk.map_config_to_fragment(o)
            #             with st.expander("Device Tree Fragment"):
            #                 st.code(dtsi)
            # else:
            #     with st.expander("Found Configuration"):
            #         st.write(o)

            config_out = o
            clk_chip.diagram_theme = get_diagram_theme()
            image_data = clk_chip.draw()

            warning = False

        except Exception as e:
            log.warning(e)

            warning = True

        self.section("Result")
        if warning:
            st.warning("No valid configuration found")
        else:
            st.write(config_out)

        self.section("Diagram")
        if warning:
            st.warning("No diagram to show")
        else:
            st.image(image_data, width="stretch")
