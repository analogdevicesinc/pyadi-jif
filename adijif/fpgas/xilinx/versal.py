"""Versal GTY/GTYP transceiver models.

Versal devices (Gen 5) use a fundamentally different PLL architecture
compared to previous generations. Instead of CPLL/QPLL variants, Versal has:
- RPLL (Ring PLL): 4.0-8.0 GHz VCO range
- LCPLL (LC-Tank PLL): 8.0-16.375 GHz VCO range

Both PLLs have a fractional part for the feedback divider. The model uses whole
dividers unless it is told otherwise, and a lane never runs from an RPLL with a
fraction, see ``RPLL.fraction_limits``.

References:
- AM002 Versal GTY Transceivers Architecture Manual
- DS957 Versal AI Core Data Sheet
- DS959 Versal Premium Data Sheet
"""

from typing import List, Union

from docplex.cp.modeler import if_then

from ...common import core
from ...converters.converter import converter as conv
from ...gekko_trans import _is_known, gekko_translation
from ...solvers import CpoIntVar, GK_Intermediate, GK_Operators, GKVariable
from .pll import FractionalN, XilinxPLL


class Versal(XilinxPLL, core, gekko_translation):
    """Versal GTY/GTYP transceiver models with RPLL and LCPLL.

    Versal supports two transceiver types:
    - GTYE5: the GTY, as in the XCVC1902 (Versal AI Core) of the VCK190
    - GTYP: as in the XCVP1802 (Versal Premium) of the VPK180

    Both use the same PLL architecture with RPLL and LCPLL. The highest lane
    rate of each is ``xilinx.max_lane_rate``.
    """

    transceiver_types_available = ["GTYE5", "GTYP"]
    _transceiver_type = "GTYE5"

    force_rpll = False
    force_lcpll = False

    def add_plls(self) -> None:
        """Add PLLs to the model."""
        self.plls = {
            "RPLL": RPLL(self),
            "LCPLL": LCPLL(self),
        }

    def add_constraints(
        self,
        config: dict,
        fpga_ref: Union[
            CpoIntVar, GK_Intermediate, GK_Operators, GKVariable, int
        ],
        converter: conv,
    ) -> dict:
        """Add constraints for PLLs.

        Args:
            config (dict): Configuration dictionary.
            fpga_ref (int, CpoIntVar): FPGA reference clock.
            converter (conv): Converter object.

        Returns:
            dict: Updated configuration dictionary.
        """
        assert self.plls, "No PLLs configured. Run the add_plls method"
        assert not (self.force_rpll and self.force_lcpll), (
            "Both RPLL and LCPLL enabled"
        )
        for pll in self.plls:
            config = self.plls[pll].add_constraints(config, fpga_ref, converter)
        # 2-way mutual exclusivity: rpll XOR lcpll
        self._add_equation(
            config[converter.name + "_use_rpll"]
            + config[converter.name + "_use_lcpll"]
            == 1
        )
        return config

    def get_config(
        self, config: dict, converter: conv, fpga_ref: Union[int, float]
    ) -> dict:
        """Get PLL configuration.

        Args:
            config (dict): Configuration dictionary.
            converter (conv): Converter object.
            fpga_ref (Union[int, float]): FPGA reference clock.

        Returns:
            dict: Updated configuration dictionary.
        """
        if self.force_rpll:
            erpll = 1
            elcpll = self._solution.get_kpis()[converter.name + "_use_lcpll"]
        elif self.force_lcpll:
            erpll = self._solution.get_kpis()[converter.name + "_use_rpll"]
            elcpll = 1
        else:
            erpll = self._solution.get_kpis()[converter.name + "_use_rpll"]
            elcpll = self._solution.get_kpis()[converter.name + "_use_lcpll"]

        assert erpll != elcpll, "Both RPLL and LCPLL enabled"
        pll = "RPLL" if erpll else "LCPLL"
        return self.plls[pll].get_config(config, converter, fpga_ref)


class RPLL(FractionalN):
    """Ring PLL (RPLL) for Versal transceivers.

    VCO Range: 4.0 - 8.0 GHz
    Highest lane rate: 12.5 Gb/s
    Input Divider M: [1, 2, 3, 4]
    Feedback Divider N:
        - Integer mode: [5, 6, ..., 25, 80]
        - Fractional mode, not for a lane: [8.0 - 80.999]
    Output Divider D: [1, 2, 4, 8, 16]

    Formulas:
        f_VCO = f_REFCLK × (N / M)
        f_PLLCLKOUT = f_VCO (no CLKOUTRATE divider)
        f_Linerate = (f_PLLCLKOUT × 2) / D

    Key constraint:
        bit_clock × D = f_VCO × 2

    From AM002, "Ring PLL".
    """

    @property
    def vco_min(self) -> int:
        """Get the VCO min frequency in Hz for RPLL."""
        if self.parent.transceiver_type in ["GTYE5", "GTYP"]:
            return 4000000000  # 4.0 GHz
        raise Exception(
            f"Unknown vco_min for transceiver type {self.parent.transceiver_type}"
        )

    @property
    def vco_max(self) -> int:
        """Get the VCO max frequency in Hz for RPLL."""
        if self.parent.transceiver_type in ["GTYE5", "GTYP"]:
            return 8000000000  # 8.0 GHz
        raise Exception(
            f"Unknown vco_max for transceiver type {self.parent.transceiver_type}"
        )

    M_available = [1, 2, 3, 4]
    _M = [1, 2, 3, 4]

    @property
    def M(self) -> Union[int, List[int]]:
        """Get the M value for RPLL."""
        return self._M

    @M.setter
    def M(self, value: Union[int, List[int]]) -> None:
        """Set the M value for RPLL."""
        self._check_in_range(value, self.M_available, "M")
        self._M = self._own_selection(value)

    # Whole dividers. With a fraction see fraction_limits
    N_available = [*range(5, 26), 80]  # [5, 6, ..., 25, 80]
    _N = [*range(5, 26), 80]

    @property
    def N(self) -> Union[int, List[int]]:
        """Get the N value for RPLL."""
        return self._N

    @N.setter
    def N(self, value: Union[int, List[int]]) -> None:
        """Set the N value for RPLL."""
        # A divider with a fraction can have any whole part from 8 to 80
        if isinstance(value, int):
            if value < 5 or value > 80:
                raise ValueError(f"N must be between 5 and 80, got {value}")
        self._N = self._own_selection(value)

    D_available = [1, 2, 4, 8, 16]
    _D = [1, 2, 4, 8, 16]

    @property
    def D(self) -> Union[int, List[int]]:
        """Get the D value for RPLL."""
        return self._D

    @D.setter
    def D(self, value: Union[int, List[int]]) -> None:
        """Set the D value for RPLL."""
        self._check_in_range(value, self.D_available, "D")
        self._D = self._own_selection(value)

    fraction_limits = ((12.5e9, 8, 80),)
    """AM002, "RPLL Divider Settings". With a fraction the RPLL is for a
    clock to the fabric: "the output of the RPLL must not be used to drive the
    actual datapath (PMA or PCS)". So ``fpga.xcvr_pll_fractional_n`` leaves a
    link on the RPLL with a whole divider."""

    shared_in_a_quad = ("m", "n")

    max_lane_rate = 12.5e9
    """DS957 and DS959, note to "RINGPLL line rate range": "The highest
    supported line rate when using the RPLL to drive the datapath is
    12.5 Gb/s". At D = 1 the VCO alone would allow 16 Gb/s."""

    _pname = "rpll"

    def get_config(
        self, config: dict, converter: conv, fpga_ref: Union[int, float]
    ) -> dict:
        """Get the configuration of the RPLL.

        Args:
            config (dict): Configuration dictionary.
            converter (conv): Converter object.
            fpga_ref (int, float): FPGA reference clock.

        Returns:
            dict: Updated configuration dictionary.
        """
        pname = self._pname
        pll_config = {"type": pname}
        pll_config["m"] = self._get_val(config[converter.name + f"_m_{pname}"])
        pll_config["d"] = self._get_val(config[converter.name + f"_d_{pname}"])

        pll_config.update(self._get_feedback_divider(config, converter))
        pll_config["vco"] = self._solution.get_kpis()[
            converter.name + f"_vco_{pname}"
        ]

        # Verify the configuration
        # RPLL: f_VCO = f_REFCLK × (N / M)
        #       f_PLLCLKOUT = f_VCO (no CLKOUTRATE divider)
        #       f_Linerate = (f_PLLCLKOUT × 2) / D
        pll_out = fpga_ref * pll_config["n_dot_frac"] / pll_config["m"]
        lane_rate = pll_out * 2 / pll_config["d"]
        if type(lane_rate) in [int, float]:
            assert abs(lane_rate - converter.bit_clock) < 1, (
                f"{lane_rate} != {converter.bit_clock}"
            )

        return pll_config

    def add_constraints(
        self,
        config: dict,
        fpga_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ],
        converter: conv,
    ) -> dict:
        """Add constraints for RPLL.

        Args:
            config (dict): Configuration dictionary.
            fpga_ref (int, CpoIntVar): FPGA reference clock.
            converter (conv): Converter object.

        Returns:
            dict: Updated configuration dictionary.
        """
        pname = self._pname

        # Global flag to use RPLL
        if self.parent.force_rpll:
            v = 1
        else:
            v = [0, 1]

        config[converter.name + f"_use_{pname}"] = self._convert_input(
            v, converter.name + f"_use_{pname}"
        )
        if v == [0, 1]:
            self.model.add_kpi(
                config[converter.name + f"_use_{pname}"],
                name=converter.name + f"_use_{pname}",
            )

        # Add divider variables
        config[converter.name + f"_m_{pname}"] = self._convert_input(
            self.M, converter.name + f"_m_{pname}"
        )
        config[converter.name + f"_d_{pname}"] = self._convert_input(
            self.D, converter.name + f"_d_{pname}"
        )
        self._add_feedback_divider(config, converter)

        # PLL output and VCO calculation
        # RPLL: f_VCO = f_REFCLK × (N / M)
        #       f_PLLCLKOUT = f_VCO (no CLKOUTRATE divider)
        config[converter.name + f"_pll_out_{pname}"] = self._add_intermediate(
            fpga_ref
            * config[converter.name + f"_n_dot_frac_{pname}"]
            / config[converter.name + f"_m_{pname}"]
        )
        config[converter.name + f"_vco_{pname}"] = self._add_intermediate(
            fpga_ref
            * config[converter.name + f"_n_dot_frac_{pname}"]
            / config[converter.name + f"_m_{pname}"]
        )
        self.model.add_kpi(
            config[converter.name + f"_vco_{pname}"],
            name=converter.name + f"_vco_{pname}",
        )

        # Add constraints
        # Lane rate constraint: bit_clock × D = pll_out × 2
        self._add_equation(
            [
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    converter.bit_clock * config[converter.name + f"_d_{pname}"]
                    == config[converter.name + f"_pll_out_{pname}"] * 2,
                ),
            ]
        )
        self._hold_fraction(
            config,
            converter,
            converter.bit_clock * config[converter.name + f"_d_{pname}"] / 2,
        )
        # The FPGA model rules the RPLL out for a lane rate it knows
        if not _is_known(converter.bit_clock):
            self._add_equation(
                [
                    if_then(
                        config[converter.name + f"_use_{pname}"] == 1,
                        converter.bit_clock <= self.max_lane_rate,
                    )
                ]
            )

        # VCO range constraints
        self._add_equation(
            [
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    config[converter.name + f"_vco_{pname}"] >= self.vco_min,
                ),
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    config[converter.name + f"_vco_{pname}"] <= self.vco_max,
                ),
            ]
        )

        return config


class LCPLL(FractionalN):
    """LC-Tank PLL (LCPLL) for Versal transceivers.

    VCO Range: 8.0 - 16.375 GHz
    Input Divider M: [1, 2, 3, 4]
    Feedback Divider N:
        - Integer mode: [13, 14, ..., 160]
        - Fractional mode (lane rate ≤ 25.78125 Gb/s): [16.0 - 160.999]
        - Fractional mode (lane rate ≤ 30.5 Gb/s): [16.0 - 80.999]
    Output Divider D: [1, 2, 4, 8, 16]
    LCPLL_CLKOUTRATE: [1, 2] (Full rate / Half rate)

    Formulas:
        f_VCO = f_REFCLK × (N / M)
        f_PLLCLKOUT = f_VCO / LCPLL_CLKOUTRATE
        f_Linerate = (f_PLLCLKOUT × 2) / D

    Key constraint:
        bit_clock × D × LCPLL_CLKOUTRATE = f_VCO × 2

    From AM002, "LC-Tank PLL".
    """

    @property
    def vco_min(self) -> int:
        """Get the VCO min frequency in Hz for LCPLL."""
        if self.parent.transceiver_type in ["GTYE5", "GTYP"]:
            return 8000000000  # 8.0 GHz
        raise Exception(
            f"Unknown vco_min for transceiver type {self.parent.transceiver_type}"
        )

    @property
    def vco_max(self) -> int:
        """Get the VCO max frequency in Hz for LCPLL."""
        if self.parent.transceiver_type in ["GTYE5", "GTYP"]:
            return 16375000000  # 16.375 GHz
        raise Exception(
            f"Unknown vco_max for transceiver type {self.parent.transceiver_type}"
        )

    M_available = [1, 2, 3, 4]
    _M = [1, 2, 3, 4]

    @property
    def M(self) -> Union[int, List[int]]:
        """Get the M value for LCPLL."""
        return self._M

    @M.setter
    def M(self, value: Union[int, List[int]]) -> None:
        """Set the M value for LCPLL."""
        self._check_in_range(value, self.M_available, "M")
        self._M = self._own_selection(value)

    # Whole dividers. With a fraction see fraction_limits
    N_available = [*range(13, 161)]  # [13, 14, ..., 160]
    _N = [*range(13, 161)]

    @property
    def N(self) -> Union[int, List[int]]:
        """Get the N value for LCPLL."""
        return self._N

    @N.setter
    def N(self, value: Union[int, List[int]]) -> None:
        """Set the N value for LCPLL."""
        if isinstance(value, int):
            if value < 13 or value > 160:
                raise ValueError(f"N must be between 13 and 160, got {value}")
        self._N = self._own_selection(value)

    D_available = [1, 2, 4, 8, 16]
    _D = [1, 2, 4, 8, 16]

    @property
    def D(self) -> Union[int, List[int]]:
        """Get the D value for LCPLL."""
        return self._D

    @D.setter
    def D(self, value: Union[int, List[int]]) -> None:
        """Set the D value for LCPLL."""
        self._check_in_range(value, self.D_available, "D")
        self._D = self._own_selection(value)

    # LCPLL_CLKOUTRATE: 1 = full rate, 2 = half rate
    LCPLL_CLKOUTRATE_available = [1, 2]
    _LCPLL_CLKOUTRATE = [1, 2]

    @property
    def LCPLL_CLKOUTRATE(self) -> Union[int, List[int]]:
        """Get the LCPLL_CLKOUTRATE value."""
        return self._LCPLL_CLKOUTRATE

    @LCPLL_CLKOUTRATE.setter
    def LCPLL_CLKOUTRATE(self, val: Union[int, List[int]]) -> None:
        """Set the LCPLL_CLKOUTRATE."""
        self._check_in_range(
            val, self.LCPLL_CLKOUTRATE_available, "LCPLL_CLKOUTRATE"
        )
        self._LCPLL_CLKOUTRATE = self._own_selection(val)

    fraction_limits = ((25.78125e9, 16, 160), (30.5e9, 16, 80))
    """AM002, "LCPLL Divider Settings"."""

    shared_in_a_quad = ("m", "n", "clkout_rate")

    @property
    def clkout_rates(self) -> Union[int, List[int]]:
        """Output rates the solver may choose from."""
        return self.LCPLL_CLKOUTRATE

    _pname = "lcpll"

    def get_config(
        self, config: dict, converter: conv, fpga_ref: Union[int, float]
    ) -> dict:
        """Get the configuration of the LCPLL.

        Args:
            config (dict): Configuration dictionary.
            converter (conv): Converter object.
            fpga_ref (int, float): FPGA reference clock.

        Returns:
            dict: Updated configuration dictionary.
        """
        pname = self._pname
        pll_config = {"type": pname}
        pll_config["m"] = self._get_val(config[converter.name + f"_m_{pname}"])
        pll_config["d"] = self._get_val(config[converter.name + f"_d_{pname}"])
        pll_config["clkout_rate"] = self._get_val(
            config[converter.name + f"_clkout_rate_{pname}"]
        )

        pll_config.update(self._get_feedback_divider(config, converter))
        pll_config["vco"] = self._solution.get_kpis()[
            converter.name + f"_vco_{pname}"
        ]

        # Verify the configuration
        # LCPLL: f_VCO = f_REFCLK × (N / M)
        #        f_PLLCLKOUT = f_VCO / LCPLL_CLKOUTRATE
        #        f_Linerate = (f_PLLCLKOUT × 2) / D
        pll_out = (
            fpga_ref
            * pll_config["n_dot_frac"]
            / (pll_config["m"] * pll_config["clkout_rate"])
        )
        lane_rate = pll_out * 2 / pll_config["d"]
        if type(lane_rate) in [int, float]:
            assert abs(lane_rate - converter.bit_clock) < 1, (
                f"{lane_rate} != {converter.bit_clock}"
            )

        return pll_config

    def add_constraints(
        self,
        config: dict,
        fpga_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ],
        converter: conv,
    ) -> dict:
        """Add constraints for LCPLL.

        Args:
            config (dict): Configuration dictionary.
            fpga_ref (int, CpoIntVar): FPGA reference clock.
            converter (conv): Converter object.

        Returns:
            dict: Updated configuration dictionary.
        """
        pname = self._pname

        # Global flag to use LCPLL
        if self.parent.force_lcpll:
            v = 1
        else:
            v = [0, 1]

        config[converter.name + f"_use_{pname}"] = self._convert_input(
            v, converter.name + f"_use_{pname}"
        )
        if v == [0, 1]:
            self.model.add_kpi(
                config[converter.name + f"_use_{pname}"],
                name=converter.name + f"_use_{pname}",
            )

        # Add divider variables
        config[converter.name + f"_m_{pname}"] = self._convert_input(
            self.M, converter.name + f"_m_{pname}"
        )
        config[converter.name + f"_d_{pname}"] = self._convert_input(
            self.D, converter.name + f"_d_{pname}"
        )
        self._add_feedback_divider(config, converter)
        config[converter.name + f"_clkout_rate_{pname}"] = self._convert_input(
            self.LCPLL_CLKOUTRATE, converter.name + f"_clkout_rate_{pname}"
        )

        # PLL output and VCO calculation
        # LCPLL: f_VCO = f_REFCLK × (N / M)
        #        f_PLLCLKOUT = f_VCO / LCPLL_CLKOUTRATE
        config[converter.name + f"_pll_out_{pname}"] = self._add_intermediate(
            fpga_ref
            * config[converter.name + f"_n_dot_frac_{pname}"]
            / (
                config[converter.name + f"_m_{pname}"]
                * config[converter.name + f"_clkout_rate_{pname}"]
            )
        )
        config[converter.name + f"_vco_{pname}"] = self._add_intermediate(
            fpga_ref
            * config[converter.name + f"_n_dot_frac_{pname}"]
            / config[converter.name + f"_m_{pname}"]
        )
        self.model.add_kpi(
            config[converter.name + f"_vco_{pname}"],
            name=converter.name + f"_vco_{pname}",
        )

        # Add constraints
        # Lane rate constraint: bit_clock × D × LCPLL_CLKOUTRATE = vco × 2
        # Note: This differs from RPLL which has no CLKOUTRATE divider
        self._add_equation(
            [
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    converter.bit_clock
                    * config[converter.name + f"_d_{pname}"]
                    * config[converter.name + f"_clkout_rate_{pname}"]
                    == config[converter.name + f"_vco_{pname}"] * 2,
                ),
            ]
        )
        self._hold_fraction(
            config,
            converter,
            converter.bit_clock
            * config[converter.name + f"_d_{pname}"]
            * config[converter.name + f"_clkout_rate_{pname}"]
            / 2,
        )

        # VCO range constraints
        self._add_equation(
            [
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    config[converter.name + f"_vco_{pname}"] >= self.vco_min,
                ),
                if_then(
                    config[converter.name + f"_use_{pname}"] == 1,
                    config[converter.name + f"_vco_{pname}"] <= self.vco_max,
                ),
            ]
        )

        return config
