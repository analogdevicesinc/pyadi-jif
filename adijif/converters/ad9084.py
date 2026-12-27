"""AD9084 high speed MxFE clocking model."""

import math
from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Union

from ..solvers import GEKKO, CpoExpr, CpoModel, CpoSolveResult  # type: ignore
from .ad9084_dp import ad9084_dp_rx, ad9084_dp_tx
from .ad9084_draw import ad9084_draw
from .ad9084_util import (
    _load_rx_config_modes,
    _load_tx_config_modes,
    apply_settings,
)
from .ad9084_util import parse_json_config as parse_json_cfg
from .ad9088_dp import ad9088_dp_rx
from .adc import adc
from .converter import converter
from .dac import dac

# from .ad9081_util import _load_rx_config_modes
# from .dac import dac


class ad9084_core(ad9084_draw, converter, metaclass=ABCMeta):
    """AD9084 high speed MxFE model.

    This model supports both direct clock and internal pll configurations

    Once we have the DAC clock the data rates can be directly evaluated into
    each JESD framer:

    rx_baseband_sample_rate = (dac_clock / L) / datapath_decimation
    tx_baseband_sample_rate = dac_clock / datapath_interpolation

    """

    device_clock_available = None  # FIXME
    device_clock_ranges = None  # FIXME

    model: Union[GEKKO, CpoModel, CpoExpr, None] = None

    name = "AD9084"

    # Integrated PLL constants
    l_available = [1, 2, 3, 4]
    l = 1  # noqa: E741
    m_vco_available = [1]
    m_vco = 1
    n_vco_available = [*range(1, 2**11 + 1)]
    n_vco = 2
    r_available = [*range(1, 63 + 1)]
    r = 1
    d_available = [1, 2]
    d = 1
    # Integrated PLL limits
    pfd_min = 1
    pfd_max = 500e6
    vco_min = 7e9
    vco_max = 14e9
    refclk_max = 1e9

    _states_datapath = True

    # K, N and HD are settings of the link and not of the mode. The table has
    # defaults for them, and a device profile states them.
    _jesd_params_to_skip_check = [
        *converter._jesd_params_to_skip_check,
        "K",
        "N",
        "HD",
    ]

    # JESD parameters
    available_jesd_modes = ["jesd204b", "jesd204c"]
    M_available = [1, 2, 3, 4, 6, 8, 12, 16]
    L_available = [1, 2, 3, 4, 6, 8, 12]
    N_available = [8, 12, 16]
    Np_available = [8, 12, 16]
    F_available = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32]
    S_available = [1, 2, 3, 4, 6, 8, 12, 16]
    # 8 is K of a JESD204C mode with F = 32, as mode 0 of the AD9088 has. A
    # profile holds K - 1 in 8 bits. UNCONFIRMED against UG-2300, the user
    # guide of the part.
    K_available = [8, 16, 32, 64, 128, 256]
    CS_available = [0, 1, 2, 3]
    CF_available = [0]

    # Clocking constraints
    clocking_option_available = ["integrated_pll", "direct"]
    _clocking_option = "direct"
    bit_clock_min_available = {
        "jesd204b": 5e9,
        "jesd204c": 1e9,
    }
    bit_clock_max_available = {"jesd204b": 20e9, "jesd204c": 28.21e9}
    _sysref_ratios = tuple(n * n for n in range(1, 21))

    config = {}  # type: ignore

    device_clock_max = 20e9
    _model_type = "adc"

    def _check_valid_internal_configuration(self) -> None:
        # FIXME
        pass

    def _check_valid_jesd_mode(self) -> str:
        """Verify that the JESD204 settings are a mode of the part.

        The mode table does not limit K. The standards do: K frames of
        a JESD204C link fill whole multiblocks of 256 octets, and a multiframe
        of a JESD204B link has 17 to 1024 octets and 32 frames at most.

        Raises:
            ValueError: K does not fit F.

        Returns:
            str: Mode of the table the settings belong to.
        """
        mode = super()._check_valid_jesd_mode()
        octets = self.F * self.K
        if self.jesd_class == "jesd204c":
            if octets % 256:
                raise ValueError(
                    f"{self.name}: K={self.K} with F={self.F} is"
                    f" {octets} octets, and an extended multiblock of a"
                    " JESD204C link is a multiple of 256. Set K to a"
                    f" multiple of {256 // math.gcd(int(self.F), 256)}"
                )
        elif self.K > 32 or not 17 <= octets <= 1024:
            raise ValueError(
                f"{self.name}: K={self.K} with F={self.F} is no multiframe"
                " of a JESD204B link, which has 32 frames at most and 17 to"
                " 1024 octets"
            )
        return mode

    def _configuration_signature(self) -> tuple:
        """List the settings of the link the model of the clocks reads.

        N, CS and HD are not among them: they change no clock.

        Returns:
            tuple: Values that differ after a change the model has to follow.
        """
        return (
            self.clocking_option,
            self.jesd_class,
            self.sample_clock,
            self.converter_clock,
            *(getattr(self, key) for key in ("M", "L", "F", "S", "K", "Np")),
        )

    def apply_profile_settings(
        self, profile_json: str, bypass_version_check: bool = False
    ) -> None:
        """Parse Apollo profiles and apply settings to the model.

        Args:
            profile_json (str): Path to the profile JSON file.
            bypass_version_check (bool): Bypass the version check for profile
        """
        self._last_config = None
        settings = parse_json_cfg(profile_json, bypass_version_check)
        apply_settings(self, settings)

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Collect internal converter configuration and output clock definitions
        leading to connected devices (clock chips, FPGAs)

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration
        """
        if solution:
            self._solution = solution
            self._last_config = solution

        if self.clocking_option == "integrated_pll":
            pll_config: Dict = {
                "m_vco": self._get_val(self.config["ad9084_m_vco"]),
                "n_vco": self._get_val(self.config["ad9084_n_vco"]),
                "r": self._get_val(self.config["ad9084_r"]),
                "d": self._get_val(self.config["ad9084_d"]),
            }
            return {
                "clocking_option": self.clocking_option,
                "pll_config": pll_config,
            }
        else:
            return {"clocking_option": self.clocking_option}

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        name = "AD9084" if "9084" in self.name else "AD9088"
        return [f"{name}_ref_clk", f"{name}_sysref"]

    @abstractmethod
    def _converter_clock_config(self) -> None:
        """Define source clocking relation based on ADC, DAC, or both.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    def _pll_config(self, rxtx: bool = False) -> Dict:
        self._converter_clock_config()  # type: ignore

        self.config["ad9084_m_vco"] = self._convert_input(
            self.m_vco_available, self._variable_name("ad9084_m_vco")
        )

        self.config["ad9084_r"] = self._convert_input(
            self.r_available, self._variable_name("ad9084_r")
        )
        self.config["ad9084_n_vco"] = self._convert_input(
            self.n_vco_available, self._variable_name("ad9084_n_vco")
        )
        self.config["ad9084_d"] = self._convert_input(
            self.d_available, self._variable_name("ad9084_d")
        )

        self.config["ad9084_ref_clk"] = self._add_intermediate(
            self.config["converter_clk"]
            * self.config["ad9084_d"]
            * self.config["ad9084_r"]
            / (self.config["ad9084_m_vco"] * self.config["ad9084_n_vco"])
        )
        # if self.solver == "gekko":
        #     self.config["ref_clk"] = self.model.Var(
        #         integer=True,
        #         lb=1e6,
        #         ub=self.device_clock_max,
        #         value=self.device_clock_max,
        #     )
        # elif self.solver == "CPLEX":
        #     # self.config["ref_clk"] = integer_var(
        #     #     int(1e6), int(self.device_clock_max), "ref_clk"
        #     # )
        #     self.config["ref_clk"] = (
        #         self.config["converter_clk"]
        #         * self.config["d"]
        #         * self.config["r"]
        #         / (self.config["m_vco"] * self.config["n_vco"])
        #     )
        # else:
        #     raise Exception("Unknown solver")

        self.config["ad9084_vco"] = self._add_intermediate(
            self.config["ad9084_ref_clk"]
            * self.config["ad9084_m_vco"]
            * self.config["ad9084_n_vco"]
            / self.config["ad9084_r"],
        )

        # if self.solver == "gekko":
        #     self.config["vco"] = self.model.Intermediate(
        #         self.config["ref_clk"]
        #         * self.config["m_vco"]
        #         * self.config["n_vco"]
        #         / self.config["r"],
        #     )
        # elif self.solver == "CPLEX":
        #     self.config["vco"] = (
        #         self.config["ref_clk"]
        #         * self.config["m_vco"]
        #         * self.config["n_vco"]
        #         / self.config["r"]
        #     )
        # else:
        #     raise Exception("Unknown solver: %s" % self.solver)

        self._add_equation(
            [
                self.config["ad9084_vco"] >= self.vco_min,
                self.config["ad9084_vco"] <= self.vco_max,
                self.config["ad9084_ref_clk"] <= self.refclk_max,
                self.config["ad9084_ref_clk"] / self.config["ad9084_r"]
                <= self.pfd_max,
                self.config["ad9084_ref_clk"] / self.config["ad9084_r"]
                >= self.pfd_min,
                # self.config["converter_clk"] <= self.device_clock_max,
                self.config["converter_clk"]
                >= (
                    self.converter_clock_min
                    if not rxtx
                    else self.dac.converter_clock_min  # type: ignore
                ),
                self.config["converter_clk"]
                <= (
                    self.converter_clock_max
                    if not rxtx
                    else self.dac.converter_clock_max  # type: ignore
                ),
            ]
        )

        return self.config["ad9084_ref_clk"]

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        For AD9084 this will contain [converter clock, sysref requirement SOS]

        Returns:
            List: List of solver variables, equations, and constants
        """
        # SYSREF
        self.config = {}
        if self._takes_sysref:
            self.config["lmfc_divisor_sysref"] = self._convert_input(
                self._lmfc_divisors(),
                self._variable_name("lmfc_divisor_sysref"),
            )

            if self.solver == "gekko":
                self.config["sysref"] = self.model.Intermediate(
                    self.multiframe_clock  # type: ignore
                    / self._lmfc_ratio(self.config["lmfc_divisor_sysref"])
                )
            elif self.solver == "CPLEX":
                self.config["sysref"] = (
                    self.multiframe_clock
                    / self._lmfc_ratio(self.config["lmfc_divisor_sysref"])
                )

        # Device Clocking
        if self.clocking_option == "direct":
            clk = self.sample_clock * self.datapath.decimation_overall
        elif self.clocking_option == "external":
            return [[], self.config.get("sysref")]
        else:
            clk = self._pll_config()  # type: ignore

        # Objectives
        # self.model.Obj(self.config["sysref"])  # This breaks many searches
        # self.model.Obj(-1*self.config["lmfc_divisor_sysref"])

        return [clk, self.config.get("sysref")]


class ad9084_rx(adc, ad9084_core):
    """AD9084 Receive model."""

    converter_type = "adc"
    name = "AD9084_RX"

    converter_clock_min = 8e9  # FIXME
    converter_clock_max = 20e9

    sample_clock_min = 312.5e6 / 16  # FIXME
    sample_clock_max = 20e9

    quick_configuration_modes = _load_rx_config_modes(part="AD9084")

    datapath_type = ad9084_dp_rx
    default_sample_clock = int(2.5e9)
    default_jesd_mode = "47"
    datapath_channel_multiplier = 1

    decimation_available = [
        cddc * fddc
        for cddc in [1, 2, 3, 4, 6, 12]
        for fddc in [1, 2, 4, 8, 16, 32, 64]
    ]

    @property
    def decimation(self) -> int:
        """Decimation factor. This is the product of the coarse and fine decimation."""
        return self.datapath.decimation_overall

    @decimation.setter
    def decimation(self, value: int) -> None:
        raise Exception(
            "Decimation is not writable and should be set by the properties\n"
            + " datapath.cddc_decimations and datapath.fddc_decimations"
        )

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize AD9084 clocking model for RX.

        This is a common class used to handle RX constraints
        together.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        self.datapath = self.datapath_type()
        self.sample_clock = self.default_sample_clock
        channels = self.datapath_channel_multiplier
        self.datapath.cddc_decimations = [4] * 4 * channels
        self.datapath.fddc_decimations = [2] * 8 * channels
        self.datapath.fddc_enabled = [True] * 8 * channels

        self.set_quick_configuration_mode(self.default_jesd_mode, "jesd204c")

        super().__init__(*args, **kwargs)
        self._init_diagram()

    def _converter_clock_config(self) -> None:
        """RX specific configuration of internall PLL config.

        This method will update the config struct to include
        the RX clocking constraints

        Raises:
            Exception: If solver is not valid
        """
        adc_clk = self.decimation * self.sample_clock
        # FIXME: Not sure if this divider is here anymore
        # self.config["l"] = self._convert_input([1, 2, 3, 4], "l")
        self.config["l"] = self._convert_input([1], self._variable_name("l"))
        self.config["adc_clk"] = self._convert_input(adc_clk)

        if self.solver == "gekko":
            self.config["converter_clk"] = self.model.Intermediate(
                self.config["adc_clk"] * self.config["l"]
            )
        elif self.solver == "CPLEX":
            self.config["converter_clk"] = (
                self.config["adc_clk"] * self.config["l"]
            )
        else:
            raise Exception(f"Unknown solver {self.solver}")

    def _check_valid_internal_configuration(self) -> None:
        ...
        # mode = self._check_valid_jesd_mode()
        # cfg = self.quick_configuration_modes[self.jesd_class][mode]

        # Check decimation is valid
        # if isinstance(self.decimation, int) or isinstance(self.decimation, float):
        #     found = False
        #     for dec in cfg["decimations"]:
        #         found = found or dec["coarse"] * dec["fine"] == self.decimation
        #     assert (
        #         found
        #     ), f"Decimation {self.decimation} not valid for current JESD mode"
        # elif self.decimation == "auto":
        #     for dec in cfg["decimations"]:
        #         dec = dec["coarse"] * dec["fine"]
        #         # Check
        #         cc = dec * self.sample_clock
        #         # if dec == 64:
        #         #     print("dec", dec, cc, cfg["coarse"], cfg["fine"])
        #         if cc <= self.converter_clock_max and cc >= self.converter_clock_min:
        #             self.decimation = dec
        #             print("Decimation automatically determined:", dec)
        #             return
        #     raise Exception("No valid decimation found")
        # else:
        #     raise Exception("Decimation not valid")


class ad9088_rx(ad9084_rx):
    """AD9088 Receive model."""

    converter_type = "adc"
    name = "AD9088_RX"

    converter_clock_min = 5e9
    converter_clock_max = 8e9

    sample_clock_min = 5e9 / (12 * 64)  # with max decimation
    sample_clock_max = 8e9

    datapath_type = ad9088_dp_rx
    default_sample_clock = int(1e9)
    default_jesd_mode = "45"
    datapath_channel_multiplier = 2

    quick_configuration_modes = _load_rx_config_modes(part="AD9088")


class ad9084_tx(dac, ad9084_core):
    """AD9084 Transmit model."""

    _model_type = "dac"
    converter_type = "dac"
    name = "AD9084_TX"

    converter_clock_min = 8e9
    converter_clock_max = 28e9

    sample_clock_min = 8e9 / (12 * 64)  # with max interpolation
    sample_clock_max = 28e9

    quick_configuration_modes = _load_tx_config_modes(part="AD9084")

    datapath = ad9084_dp_tx()
    interpolation_available = [
        cdu * fdu
        for cdu in [1, 2, 3, 4, 6, 8, 12]
        for fdu in [1, 2, 4, 8, 16, 32, 64]
    ]

    @property
    def interpolation(self) -> int:
        """Interpolation factor.

        This is the product of the CDUC and FDUC interpolation.

        Returns:
            int: Interpolation factor
        """
        return self.datapath.interpolation_overall

    @interpolation.setter
    def interpolation(self, value: int) -> None:
        raise Exception(
            "Interpolation is not writable and should be set by the properties\n"
            + " datapath.cduc_interpolation and datapath.fduc_interpolation"
        )

    def __init__(self, model: CpoModel = None, solver: str = None) -> None:
        """Initialize AD9084 clocking model for TX.

        This is a common class used to handle TX constraints
        together.

        Args:
            model (CpoModel): Solver model
            solver (str): Solver name (CPLEX)
        """
        super().__init__(model=model, solver=solver)
        self.datapath = ad9084_dp_tx()
        self.sample_clock = int(8e9)
        self.set_quick_configuration_mode("2", "jesd204c")

    def _converter_clock_config(self) -> None:
        """TX specific configuration of internall PLL config.

        This method will update the config struct to include
        the TX clocking constraints

        Raises:
            Exception: If solver is not valid
        """
        dac_clk = self.interpolation * self.sample_clock
        self.config["dac_clk"] = self._convert_input(dac_clk)
        if self.solver == "gekko":
            self.config["converter_clk"] = self.model.Intermediate(
                self.config["dac_clk"]
            )
        elif self.solver == "CPLEX":
            self.config["converter_clk"] = self.config["dac_clk"]
        else:
            raise Exception(f"Unknown solver {self.solver}")


class ad9088_tx(ad9084_tx):
    """AD9088 Transmit model."""

    _model_type = "dac"
    converter_type = "dac"
    name = "AD9088_TX"

    converter_clock_min = 5e9
    converter_clock_max = 16e9

    sample_clock_min = 5e9 / (12 * 64)  # with max interpolation
    sample_clock_max = 16e9

    datapath = ad9088_dp_rx()

    quick_configuration_modes = _load_tx_config_modes(part="AD9088")


class ad9084(ad9084_core):
    """AD9084 combined transmit and receive model."""

    converter_clock_min = ad9084_rx.converter_clock_min
    converter_clock_max = ad9084_rx.converter_clock_max
    quick_configuration_modes: Dict[str, Any] = {}
    _nested = ["adc", "dac"]
    converter_type = "adc_dac"

    def __init__(self, model: CpoModel = None, solver: str = None) -> None:
        """Initialize AD9084 clocking model for TX and RX.

        Args:
            model (GEKKO,CpoModel): Solver model
            solver (str): Solver name (gekko or CPLEX)
        """
        if solver:
            self.solver = solver
        self.adc = ad9084_rx(model, solver=self.solver)
        self.dac = ad9084_tx(model, solver=self.solver)
        self.model = model

    def validate_config(self) -> None:
        """Validate device configurations including JESD and clocks of both ADC and DAC.

        This check only is for static configuration that does not include
        variables which are solved.
        """
        self.adc.validate_config()
        self.dac.validate_config()

    def _get_converters(self) -> List[Union[converter, converter]]:
        return [self.adc, self.dac]

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        clk = (
            "ad9084_dac_clock"
            if self.adc.clocking_option == "direct"
            else "ad9084_pll_ref"
        )
        return [clk, "ad9084_adc_sysref", "ad9084_dac_sysref"]

    def _configuration_signature(self) -> tuple:
        """List the settings of both links the model of the clocks reads.

        Returns:
            tuple: Clocking option of the part and the signature of each link.
        """
        return (
            self.clocking_option,
            self.adc._configuration_signature(),
            self.dac._configuration_signature(),
        )

    def _converter_clock_config(self) -> None:
        """Combined RX+TX configuration of internal PLL config.

        Sets converter_clk to the DAC clock (the higher-rate clock that drives
        both converters in the AD9084).
        """
        adc_clk = self.adc.decimation * self.adc.sample_clock
        dac_clk = self.dac.interpolation * self.dac.sample_clock

        if adc_clk != dac_clk and adc_clk * 2 != dac_clk:
            raise Exception(
                f"ADC and DAC clocking are inconsistent: ADC clock {adc_clk} Hz, DAC clock {dac_clk} Hz. "
                + "For valid configurations, the DAC clock should be equal to or twice the ADC clock."
            )

        self.config["adc_clk"] = self._convert_input(adc_clk)
        self.config["dac_clk"] = self._convert_input(dac_clk)
        self.config["converter_clk"] = self._add_intermediate(
            self.config["dac_clk"]
        )

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        For AD9084 combined this will contain
        [converter clock, adc sysref, dac sysref].

        Returns:
            List: List of solver variables, equations, and constants
        """
        self.config = {}
        if self.adc._takes_sysref:
            self.config["adc_lmfc_divisor_sysref"] = self._convert_input(
                self.adc._lmfc_divisors(),
                self._variable_name("adc_lmfc_divisor_sysref"),
            )
        if self.dac._takes_sysref:
            self.config["dac_lmfc_divisor_sysref"] = self._convert_input(
                self.dac._lmfc_divisors(),
                self._variable_name("dac_lmfc_divisor_sysref"),
            )

        if self.adc._takes_sysref:
            self.config["sysref_adc"] = self._add_intermediate(
                self.adc.multiframe_clock
                / self.adc._lmfc_ratio(self.config["adc_lmfc_divisor_sysref"])
            )
        if self.dac._takes_sysref:
            self.config["sysref_dac"] = self._add_intermediate(
                self.dac.multiframe_clock
                / self.dac._lmfc_ratio(self.config["dac_lmfc_divisor_sysref"])
            )

        if self.clocking_option == "direct":
            clk = self.dac.interpolation * self.dac.sample_clock
        else:
            clk = self._pll_config(rxtx=True)

        return [
            clk,
            self.config.get("sysref_adc"),
            self.config.get("sysref_dac"),
        ]
