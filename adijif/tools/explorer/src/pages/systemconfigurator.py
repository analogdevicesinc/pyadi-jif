"""System configurator page."""

from typing import Optional

import pandas as pd
import streamlit as st

import adijif
from adijif.clocks import supported_parts as csp
from adijif.converters import supported_parts as xsp
from adijif.converters.adrv9042 import _adrv9042_link

# from adijif.utils import get_jesd_mode_from_params
from ..utils import Page, get_diagram_theme
from .helpers.adrv9042 import (
    configure_framing,
    configure_reference,
    render_system,
    select_link,
)
from .helpers.datapath import gen_datapath
from .helpers.optimization import gen_clock_constraints, gen_clock_objectives

# Clocks
options_to_skip = ["list_references_available", "d_syspulse"]
parts_to_ignore = ["ad9545", "ad9523_1"]
sp = [p for p in csp if p not in parts_to_ignore]
# Put HMC7044 at the front
sp = [p for p in sp if p != "hmc7044"]
sp.insert(0, "hmc7044")

# Converters


class SystemConfigurator(Page):
    """System configurator tool page."""

    name = "System Configurator"
    tagline = "End-to-end JESD system: converter + clock chip + Xilinx FPGA."
    help_text = (
        "Configure a complete JESD204 link in one place. Pick the "
        "converter, clock chip, and FPGA dev kit; set the converter "
        "sample rate, decimation/interpolation, and JESD mode; the "
        "solver wires it all together and reports the clocking and "
        "transceiver settings.\n\n"
        "Optimization controls and clock-source choices live in their "
        "own sections lower on the page.\n\n"
        "The system diagram at the bottom visualizes the solved link."
    )

    def __init__(self, state: Optional[object]) -> None:
        """Initialize system configurator page.

        Args:
            state: Application state object
        """
        self.state = state

    def write(self) -> None:
        """Render the system configurator page."""
        self.header()

        self.section("System settings")
        hsx = st.selectbox(
            label="Select a converter part",
            options=[*xsp, "adrv9042"],
            format_func=lambda x: x.upper(),
            key="converter_part_select",
        )

        clock = st.selectbox(
            label="Select a clock part",
            options=sp,
            format_func=lambda x: x.upper(),
            key="clock_part_select",
        )

        fpga_kit = st.selectbox(
            label="Select an FPGA development kit",
            options=adijif.xilinx._available_dev_kit_names,
            format_func=lambda x: x.upper(),
            key="fpga_dev_kit_select",
        )

        reference_rate = st.number_input(
            "VCXO reference (Hz)",
            value=125000000,
            min_value=int(100e6),
            max_value=int(400e6),
            key="system_reference_rate_input",
        )

        sys = adijif.system(
            hsx.lower(), clock.lower(), "xilinx", reference_rate
        )
        if hsx == "adrv9042":
            sys.fpga.setup_by_dev_kit_name(fpga_kit)
            render_system(sys)
            return
        is_adrv9042 = isinstance(sys.converter, _adrv9042_link)
        if is_adrv9042:
            sys.converter = select_link(sys.converter, "system_adrv9042")
            configure_reference(sys.converter, "system_adrv9042")

        # Get Converter clocking requirements
        sys.Debug_Solver = False

        # Get FPGA clocking requirements
        sys.fpga.setup_by_dev_kit_name(fpga_kit.lower())

        converter_c, fpga_c = st.columns(2)

        with converter_c:
            # st.header("Converter Configuration")
            self.section("Converter settings")
            # Units GHz, MHz, kHz
            units = st.selectbox(
                label="Select units for Converter Clock",
                options=["Hz", "kHz", "MHz", "GHz"],
                index=2,
                key="system_converter_units_select",
            )
            if units == "Hz":
                multiplier = 1
            elif units == "kHz":
                multiplier = 1e3
            elif units == "MHz":
                multiplier = 1e6
            elif units == "GHz":
                multiplier = 1e9

            # Converter Clock
            converter_clock = st.number_input(
                f"{'Interface Sample Rate' if is_adrv9042 else 'Converter Clock'} ({units})",
                value=(122_880_000 if is_adrv9042 else 1e9) / multiplier,
                format="%f",
                min_value=1e6 / multiplier,
                max_value=(491_520_000 if is_adrv9042 else 20e9) / multiplier,
                key="system_adrv9042_sample_clock"
                if is_adrv9042
                else "system_converter_clock_input",
            )
            # sys.converter.decimation = 1

            decimation = gen_datapath(sys.converter)
            sys.converter.sample_clock = (
                converter_clock * multiplier / decimation
            )

            # JESD modes
            qsm = sys.converter.quick_configuration_modes

            # Flatten dict for display as a list
            qsm_flat = {}
            for jesdclasses in qsm:
                for mode in qsm[jesdclasses]:
                    settings = qsm[jesdclasses][mode]
                    other_settings = (
                        f" (M={settings['M']}, "
                        + f"F={settings['F']},"
                        + f"Np={settings['Np']}, "
                        + f"L={settings['L']}, S={settings['S']})"
                    )
                    qsm_flat[
                        f"{jesdclasses.upper()} Mode: {mode} {other_settings}"
                    ] = {
                        "mode": mode,
                        "jesdclass": jesdclasses,
                    }

            # Sort by mode
            qsm_flat = dict(
                sorted(qsm_flat.items(), key=lambda item: item[1]["mode"])
            )

            mode = st.selectbox(
                label="Select JESD Configuration Mode",
                options=list(qsm_flat.keys()),
                # options=list(qsm_flat.keys()),
                # format_func=lambda x: f"{x} : {qsm_flat[x]}",
                key="system_jesd_mode_select",
            )
            sys.converter.set_quick_configuration_mode(
                qsm_flat[mode]["mode"], qsm_flat[mode]["jesdclass"]
            )
            if is_adrv9042:
                configure_framing(sys.converter, "system_adrv9042")

        # with clock_c:
        #     st.header("Clock Configuration")

        #     with st.container(border=True):
        #         st.markdown(cfg["clock"])

        with fpga_c:
            self.section("FPGA settings")
            # sys.fpga.ref_clock_constraint = "Unconstrained"
            ref_clock_constraint = st.selectbox(
                options=adijif.xilinx._ref_clock_constraint_options,
                label="FPGA Reference Clock Constraint",
                index=adijif.xilinx._ref_clock_constraint_options.index(
                    "Unconstrained"
                ),
                key="system_fpga_ref_constraint_select",
            )
            sys.fpga.ref_clock_constraint = ref_clock_constraint

            # sys.fpga.sys_clk_select = "XCVR_QPLL0"  # Use faster QPLL
            # The PLLs of the selected board: a Versal part has an LCPLL
            # and an RPLL, the others a CPLL and QPLLs
            sys_clk_options = sys.fpga.sys_clk_selections_of(
                sys.fpga.transceiver_type
            )
            sys_clk_select = st.multiselect(
                options=sys_clk_options,
                label="XCVR System Clock Source Selection",
                default=sys_clk_options,
                key="system_fpga_sys_clk_multiselect",
            )
            # The FPGA model honours this. Every source selected (the
            # default) or none selected leaves the choice to the solver;
            # only a narrower pick restricts it.
            if sys_clk_select and set(sys_clk_select) != set(sys_clk_options):
                sys.fpga.sys_clk_select = sys_clk_select

            # Read off the configured FPGA instance, since
            # `setup_by_dev_kit_name` may have removed options that the
            # selected board's transceiver doesn't support (e.g.
            # XCVR_PROGDIV_CLK is unavailable on 7-series GTX/zc706).
            fpga_out_clk_options = list(sys.fpga._out_clk_selections)
            out_clk_select = st.multiselect(
                options=fpga_out_clk_options,
                label="XCVR Output Clock Selection",
                default=fpga_out_clk_options,
                key="system_fpga_out_clk_multiselect",
            )
            # The FPGA model refuses an empty selection. Like the PLL
            # sources above, nothing selected leaves the board's own
            # options to the solver.
            if out_clk_select:
                sys.fpga.out_clk_select = out_clk_select

            # sys.fpga.force_qpll = 1
            force_flags = {
                f"Force {pll.upper()}": f"force_{pll}"
                for pll in ("qpll", "qpll1", "cpll", "lcpll", "rpll")
                if pll
                in (
                    sys.fpga._sys_clk_select_plls[name]
                    for name in sys_clk_options
                )
            }
            force_qpll_options = ["Auto", *force_flags]
            force_qpll_selection = st.selectbox(
                options=force_qpll_options,
                label="Transceiver PLL Selection",
                index=0,
                key="system_fpga_pll_select",
            )
            if force_qpll_selection in force_flags:
                setattr(sys.fpga, force_flags[force_qpll_selection], True)

        self.section("Converter clock source")
        # Pick converter mode
        if len(sys.converter.clocking_option_available) > 1:
            internal_clocking = st.radio(
                "Converter Clocking Option",
                options=["Internal PLL", "Direct"],
                index=0,
                key="system_converter_clocking_radio",
            )
            if internal_clocking == "Internal PLL":
                internal_clocking = "integrated_pll"
            else:
                internal_clocking = "direct"
        else:
            available = sys.converter.clocking_option_available[0]
            st.radio(
                "Converter Clocking Option",
                options=[available],
                format_func=lambda x: x.capitalize(),
                index=0,
                key="system_converter_clocking_single_radio",
            )
            internal_clocking = available

        sys.converter.clocking_option = internal_clocking

        # Pick source for clocking
        if internal_clocking == "direct":
            plls_plus_clock_chip = adijif.plls.supported_parts + [
                clock.lower() + " (Clock Chip)"
            ]
            ext_pll = st.selectbox(
                label="Select an external PLL part",
                options=plls_plus_clock_chip,
                format_func=lambda x: x.upper(),
                key="plls",
            )

            ext_pll = ext_pll.replace(" (Clock Chip)", "").lower()

            if ext_pll != clock.lower():
                sys.add_pll_inline(
                    ext_pll.lower(), reference_rate, sys.converter
                )
        else:  # integrated_pll
            st.radio(
                "Integrated PLL source",
                options=[clock.upper()],
                index=0,
                key="system_integrated_pll_radio",
            )

        self.section("Derived settings")
        # Table with lane rate and core clock
        lane_rate = sys.converter.bit_clock
        core_clock = (
            sys.converter.bit_clock / 66
            if sys.converter.jesd_class == "jesd204c"
            else sys.converter.bit_clock / 40
        )
        sample_clock = sys.converter.sample_clock
        converter_clock = sys.converter.converter_clock

        # Build pandas DataFrame
        df = pd.DataFrame(
            {
                "Setting": [
                    "Lane Rate (Gbps)",
                    "Needed Core Clock (MHz)",
                    "Sample Clock (MHz)",
                    "Converter Clock (MHz)",
                ],
                "Value": [
                    f"{lane_rate / 1e9:.4f}",
                    f"{core_clock / 1e6:.4f}",
                    f"{sample_clock / 1e6:.4f}",
                    f"{converter_clock / 1e6:.4f}",
                ],
            }
        )
        # Remove index
        df.index = df["Setting"]
        df = df.drop(columns=["Setting"])
        st.table(df)

        try:
            clocks = sys.initialize()
        except Exception as e:
            st.error(f"Error initializing system: {e}")
            clocks = None

        if clocks is not None:
            self.section("Optimization controls")
            st.caption(
                "Layer custom clock constraints and objectives on top of "
                "the built-in defaults. See the Constraints and "
                "Optimization tutorial for the full API."
            )
            gen_clock_constraints(clocks)
            gen_clock_objectives(sys, clocks)

        diagram = None
        self.section("Result")
        if clocks is None:
            st.write("System not initialized.")
        else:
            cfg = None
            try:
                cfg = sys.do_solve()
            except Exception as e:  # noqa: BLE001 -- solver raises bare Exception
                st.error(f"Error solving system configuration: {e}")

            if cfg is not None:
                st.subheader("Clock Configuration")
                st.write(cfg["clock"])

                st.subheader("Converter Configuration")
                st.write(
                    cfg.get("converter_" + sys.converter.name, cfg["converter"])
                )

                st.subheader("FPGA Configuration")
                st.write(cfg["fpga_" + sys.converter.name.upper()])

                st.subheader("Converter JESD Configuration")
                st.write(cfg["jesd_" + sys.converter.name.upper()])

                diagram = sys.draw(cfg, theme=get_diagram_theme())

        self.section("Diagram")
        if diagram:
            st.image(diagram, width="stretch")
        else:
            st.write("No diagram available.")
