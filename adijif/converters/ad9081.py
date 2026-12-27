"""AD9081 high speed MxFE clocking model."""

from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Tuple, Union

import numpy as np

from ..gekko_trans import _exceeds, _is_known, _snapped
from ..solvers import GEKKO, CpoExpr, CpoModel, CpoSolveResult  # type: ignore
from .ad9081_dp import ad9081_dp_rx, ad9081_dp_tx
from .ad9081_draw import ad9081_rx_draw, ad9081_tx_draw
from .ad9081_util import _load_rx_config_modes, _load_tx_config_modes
from .adc import adc
from .converter import converter
from .dac import dac

from ..solvers import integer_var  # type: ignore # isort: skip # noqa: I202


def _divider(name: str, text: str) -> property:
    """Make the setting of one divider of the clock tree of the part.

    The solver chooses from what it holds: one value, or a list of them. A
    new part has every value of ``<name>_available``.

    Args:
        name (str): Name of the divider.
        text (str): What the divider does, for the documentation.

    Returns:
        property: The setting.
    """

    def get(self: Any) -> Union[int, List[int]]:  # noqa: ANN401
        value = getattr(self, f"_{name}")
        if value is None:
            return [*getattr(self, f"{name}_available")]
        return [*value] if isinstance(value, list) else value

    def put(self: Any, value: Union[int, List[int], None]) -> None:  # noqa: ANN401
        if self._side_of:
            raise ValueError(
                f"{name} of the {self.name} has no effect on a combined part: "
                f"its ADCs and DACs have one clock tree. Set {name} on the "
                f"{self._side_of} itself, as in sys.converter.{name}"
            )
        if value is not None:
            self._check_in_range(
                value, getattr(self, f"{name}_available"), name
            )
        if isinstance(value, list):
            if not value:
                raise ValueError(f"{name} takes a divider or a list of them")
            value = [*value]
        setattr(self, f"_{name}", value)

    return property(get, put, doc=text)


class ad9081_core(converter, metaclass=ABCMeta):
    """AD9081 high speed MxFE model.

    This model supports both direct clock configurations and on-board
    generation

    Clocking: AD9081 can internally generate or leverage external clocks. The
    high speed clock within the system is referred to as the DAC clock and
    the ADC clock will be a divided down version of the clock:
    adc_clock  == dac_clock / L, where L = 1,2,3,4


    For internal generation, the DAC clock is generated through an integer PLL
    through the following relation:
    dac_clock == ((m_vco * n_vco) / R * ref_clock) / D

    A part without DACs has the same tree: its PLL still makes the clock that
    is called the DAC clock here, and the ADC clock comes from it.

    For external clocks, the clock must be provided at the DAC clock rate

    The dividers are the settings l, d, m_vco, n_vco and r. Each takes one
    value or a list for the solver to choose from, and starts with all the
    part has. On a combined part they belong to the part itself, not to its
    adc and dac.

    Once we have the DAC clock the data rates can be directly evaluated into
    each JESD framer:

    rx_baseband_sample_rate = (dac_clock / L) / datapath_decimation
    tx_baseband_sample_rate = dac_clock / datapath_interpolation

    """

    device_clock_available = None  # FIXME
    device_clock_ranges = None  # FIXME

    model: Union[GEKKO, CpoModel, CpoExpr, None] = None

    name = "AD9081"
    _side_of: Union[str, None] = None
    """Class of the combined part this one is the adc or the dac of."""

    _states_datapath = True

    # HD follows from the other parameters in the mode tables, and the driver
    # writes the HD it is given, so another one does not make a mode invalid
    _jesd_params_to_skip_check = [
        *converter._jesd_params_to_skip_check,
        "HD",
    ]

    # Dividers of the clock tree. UG-1578, Rev. A, "Clock Multiplier", and
    # adi_ad9081_device_clk_pll_startup(), which calls m_vco n_div and n_vco
    # m_div (adi_ad9081_device.c:410-497 at Linux 4b2e305bc496)
    l_available = [1, 2, 3, 4]
    _l: Union[int, List[int], None] = None
    l = _divider(  # pylint:  disable=E741
        "l", "l: Divider from the DAC clock to the ADC clock, 1 to 4."
    )
    m_vco_available = [5, 7, 8, 11]  # 8 is nominal
    _m_vco: Union[int, List[int], None] = None
    m_vco = _divider(
        "m_vco", "m_vco: Prescaler of the PLL feedback: 5, 7, 8 or 11."
    )
    n_vco_available = [*range(2, 50 + 1)]
    _n_vco: Union[int, List[int], None] = None
    n_vco = _divider("n_vco", "n_vco: Divider of the PLL feedback, 2 to 50.")
    r_available = [1, 2, 3, 4]
    _r: Union[int, List[int], None] = None
    r = _divider("r", "r: Divider of the reference of the PLL, 1 to 4.")
    d_available = [1, 2, 3, 4]
    _d: Union[int, List[int], None] = None
    d = _divider(
        "d",
        "d: Divider from the VCO to the DAC clock, 1 to 4. The phase of the"
        " DAC clock against SYSREF is not fixed when it is more than 1.",
    )
    _model_settings = ("l", "d", "m_vco", "n_vco", "r")
    # Integrated PLL limits
    pfd_min = 25e6
    pfd_max = 750e6
    # UG-1578 and the data sheets (AD9081 Rev. 0 table 6, AD9082 Rev. C,
    # AD9209 Rev. 0 table 5); adi_ad9081_device.c:434 takes 5.8 GHz as well
    vco_min = 5.8e9
    vco_max = 12e9

    # JESD parameters
    available_jesd_modes = ["jesd204b", "jesd204c"]
    M_available = [1, 2, 3, 4, 6, 8, 12, 16]
    L_available = [1, 2, 3, 4, 6, 8]
    N_available = [12, 16]
    Np_available = [8, 12, 16, 24]
    F_available = [1, 2, 3, 4, 6, 8, 12, 16, 24, 32]
    S_available = [1, 2, 4, 8]
    # FIXME
    # K_available = [4, 8, 12, 16, 20, 24, 28, 32]
    K_available = [16, 32, 64, 128, 256]
    CS_available = [0, 1, 2, 3]
    CF_available = [0]
    # FIXME

    # Clocking constraints
    clocking_option_available = ["integrated_pll", "direct"]
    _clocking_option = "integrated_pll"
    # As a solution has them in ``pll_config``. Board references state each
    _on_chip_pll_dividers = ("r", "d", "m_vco", "n_vco")
    # UG-1578, Rev. A, table 5, and "Physical Layer Updates" for the lowest
    # rate of JESD204B. The data sheets have 1.0 Gbps there (AD9081 Rev. 0
    # table 11, AD9082 Rev. C). 1.5 Gbps is a rate both of them allow
    bit_clock_min_available = {"jesd204b": 1.5e9, "jesd204c": 6e9}
    bit_clock_max_available = {"jesd204b": 15.5e9, "jesd204c": 24.75e9}

    config = {}  # type: ignore

    # Limits of the device clock without the PLL, in whole hertz. It is the
    # DAC clock then. That one goes down to 2.9 GHz, but the driver turns the
    # PLL on for a device clock of 3 GHz and below
    # (AD9081_REF_CLK_FREQ_HZ_MAX)
    device_clock_min = 3_000_000_001
    device_clock_max = 12_000_000_000
    _lmfc_divisor_sysref_available = [
        1,
        2,
        4,
        8,
        16,
        32,
        64,
        128,
        256,
        512,
        1024,
    ]

    def _check_valid_internal_configuration(self) -> None:
        # FIXME
        pass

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
        if self.clocking_option == "integrated_pll":
            pll_config: Dict = {
                "m_vco": self._get_val(self.config["ad9081_m_vco"]),
                "n_vco": self._get_val(self.config["ad9081_n_vco"]),
                "r": self._get_val(self.config["ad9081_r"]),
                "d": self._get_val(self.config["ad9081_d"]),
            }
            if "serdes_pll_div" in self.config:
                pll_config["serdes_pll_div"] = self._get_val(
                    self.config["serdes_pll_div"]
                )
            return {
                "clocking_option": self.clocking_option,
                "pll_config": pll_config,
            }
        else:
            if "serdes_pll_div" in self.config:
                return {
                    "serdes_pll_div": self._get_val(
                        self.config["serdes_pll_div"]
                    ),
                    "clocking_option": self.clocking_option,
                }
            return {"clocking_option": self.clocking_option}

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        # clk = (
        # "ad9081_dac_clock" if self.clocking_option == "direct" else "ad9081_pll_ref"
        # )
        clk = f"{self.name.lower()}_ref_clk"
        sysref = f"{self.name.lower()}_sysref"
        return [clk, sysref]

    @abstractmethod
    def _dac_clock_limits(self) -> Tuple[float, float]:
        """Get the limits of the DAC clock, the output of the on-chip PLL.

        Returns:
            Tuple[float, float]: Lowest and highest rate in hertz.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    def _receiver(self) -> Union["ad9081_rx", None]:
        """Get the side that has the ADCs.

        Returns:
            Union[ad9081_rx, None]: The part itself, its adc, or None for a
            transmitter.
        """
        return getattr(self, "adc", None)

    @abstractmethod
    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: Rate in hertz the converters of the part
            need.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    @abstractmethod
    def _converter_clock_config(self) -> None:
        """Define source clocking relation based on ADC, DAC, or both.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    @abstractmethod
    def _direct_clock(self) -> Any:  # noqa: ANN401
        """Work out the device clock of a part that bypasses its PLL.

        The device clock is then the DAC clock. The ADC clock is made from
        it by a divider of 1 to 4, also on a part that only receives.

        Returns:
            Any: Rate in hertz, or a solver expression of it.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    def _check_direct_clock(self, clk: Any) -> Any:  # noqa: ANN401
        """Hold the device clock to the rates that bypass the PLL.

        The Linux driver reads the choice from the rate, in whole hertz: it
        bypasses the PLL for a device clock above 3 GHz
        (AD9081_REF_CLK_FREQ_HZ_MAX) and turns it on for any other. The
        device clock is then the DAC clock, which ends at 12 GHz.

        Args:
            clk (Any): Rate in hertz, or a solver expression of it.

        Returns:
            Any: The rate, without what float arithmetic adds to the highest.

        Raises:
            ValueError: The rate is beyond the limits.
        """
        low, high = self.device_clock_min, self.device_clock_max
        if not _is_known(clk):
            self._add_equation([clk >= low, clk <= high])
        elif clk < low or _exceeds(clk, high):
            raise ValueError(
                f"The {self.name} cannot run directly on a clock of "
                f"{clk / 1e9:g} GHz: the on-chip PLL is bypassed for a "
                f"device clock above {low / 1e9:g} GHz and up to "
                f"{high / 1e9:g} GHz"
            )
        return _snapped(clk, low, high) if _is_known(clk) else clk

    def _choices(self, name: str) -> List[int]:
        """Get the values a divider can have, as a list the solver can sort.

        Args:
            name (str): Name of the divider.

        Returns:
            List[int]: The values, one for a divider that is set.
        """
        value = getattr(self, name)
        return [*value] if isinstance(value, list) else [value]

    def _clock_dividers(self) -> Dict[str, List[int]]:
        """Get the values the settings of the clock tree leave.

        Returns:
            Dict[str, List[int]]: Values by the name of the divider.
        """
        return {name: self._choices(name) for name in self._model_settings}

    def _pll_config(self) -> Dict:
        if self.solver != "CPLEX":
            # Said first: no setting of the part changes it
            raise Exception(
                f"The {self.name} with its on-chip PLL needs the CPLEX "
                f"solver, not {self.solver}. Set clocking_option to 'direct' "
                "for a device clock that bypasses the PLL"
            )
        self._converter_clock_config()  # type: ignore

        self.config["ad9081_m_vco"] = self._convert_input(
            self._choices("m_vco"), self._variable_name("ad9081_m_vco")
        )
        self.config["ad9081_n_vco"] = self._convert_input(
            self._choices("n_vco"), self._variable_name("ad9081_n_vco")
        )
        self.config["ad9081_r"] = self._convert_input(
            self._choices("r"), self._variable_name("ad9081_r")
        )
        self.config["ad9081_d"] = self._convert_input(
            self._choices("d"), self._variable_name("ad9081_d")
        )

        self.config["ad9081_ref_clk"] = self._add_intermediate(
            self.config["converter_clk"]
            * self.config["ad9081_d"]
            * self.config["ad9081_r"]
            / (self.config["ad9081_m_vco"] * self.config["ad9081_n_vco"])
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

        self.config["ad9081_vco"] = self._add_intermediate(
            self.config["ad9081_ref_clk"]
            * self.config["ad9081_m_vco"]
            * self.config["ad9081_n_vco"]
            / self.config["ad9081_r"],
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

        low, high = self._dac_clock_limits()
        self._add_equation(
            [
                self.config["ad9081_vco"] >= self.vco_min,
                self.config["ad9081_vco"] <= self.vco_max,
                self.config["ad9081_ref_clk"] / self.config["ad9081_r"]
                <= self.pfd_max,
                self.config["ad9081_ref_clk"] / self.config["ad9081_r"]
                >= self.pfd_min,
                self.config["ad9081_ref_clk"] >= int(100e6),
                self.config["ad9081_ref_clk"] <= int(2e9),
                self.config["converter_clk"] >= low,
                self.config["converter_clk"] <= high,
            ]
        )

        # Make ref_clk an integer since API requires it
        self.config["integer_ad9081_ref_clk"] = integer_var(
            min=int(100e6),
            max=int(2e9),
            name=self._variable_name("integer_ad9081_ref_clk"),
        )
        self._add_equation(
            [
                self.config["integer_ad9081_ref_clk"]
                == self.config["ad9081_ref_clk"]
            ]
        )

        return self.config["ad9081_ref_clk"]

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        For AD9081 this will contain [converter clock, sysref requirement SOS]

        Returns:
            List: List of solver variables, equations, and constants
        """
        # SYSREF
        self.config = {}
        if self._takes_sysref:
            self.config["lmfc_divisor_sysref"] = self._convert_input(
                self._lmfc_divisors(self._lmfc_divisor_sysref_available),
                self._variable_name("lmfc_divisor_sysref"),
            )

            self.config["sysref"] = self._add_intermediate(
                self.multiframe_clock / self.config["lmfc_divisor_sysref"]
            )

        # Device Clocking
        if self.clocking_option == "direct":
            clk = self._check_direct_clock(self._direct_clock())
        else:
            clk = self._pll_config()  # type: ignore

        # Objectives
        # self.model.Obj(self.config["sysref"])  # This breaks many searches
        # self.model.Obj(-1*self.config["lmfc_divisor_sysref"])

        return [clk, self.config.get("sysref")]


class ad9081_rx(ad9081_rx_draw, adc, ad9081_core):
    """AD9081 Receive model."""

    name = "AD9081_RX"
    converter_type = "adc"

    converter_clock_min = 1.45e9
    converter_clock_max = 4e9

    sample_clock_min = 312.5e6 / 16
    sample_clock_max = 4e9

    quick_configuration_modes = _load_rx_config_modes()

    datapath = ad9081_dp_rx()
    decimation_available = [
        1,
        2,
        3,
        4,
        6,
        8,
        9,
        12,
        16,
        18,
        24,
        32,
        36,
        48,
        64,
        72,
        96,
        144,
        "auto",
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

    _adc_lmfc_divisor_sysref = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024]

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize AD9081 clocking model for RX.

        This is a common class used to handle RX constraints
        together.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        self.datapath = ad9081_dp_rx()
        self.set_quick_configuration_mode("3.01", "jesd204b")
        self.datapath.cddc_decimations = [2] * 4
        self.datapath.fddc_decimations = [4] * 8
        self.datapath.fddc_enabled = [True] * 8
        assert self.decimation == 8
        super().__init__(*args, **kwargs)

    def _dac_clock_limits(self) -> Tuple[float, float]:
        """Get the limits of the clock the ADC clock is divided from.

        They are those of the DAC clock, also on a part without DACs: the
        driver holds every part of the family to them
        (AD9081_DAC_CLK_FREQ_HZ_MIN and _MAX, adi_ad9081.h:284-285).

        Returns:
            Tuple[float, float]: Lowest and highest rate in hertz.
        """
        return ad9081_tx.converter_clock_min, ad9081_tx.converter_clock_max

    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: The ADC clock times its divider, in hertz.
        """
        return self.converter_clock * section["l"]

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: Settings of the clock tree, with the divider of the ADC
            clock as ``l``.
        """
        config = super().get_config(solution)
        config["l"] = self._get_val(self.config["l"])
        return config

    def _receiver(self) -> "ad9081_rx":
        """Get the side that has the ADCs.

        Returns:
            ad9081_rx: The part itself.
        """
        return self

    def _check_adc_clock(self, clk: Any) -> Any:  # noqa: ANN401
        """Hold the ADC clock to its highest rate.

        The lowest one, ``converter_clock_min``, is not checked, as it never
        was: a new part, with a sample clock of 122.88 MHz, is below it.

        Args:
            clk (Any): Rate in hertz, or a solver expression of it.

        Returns:
            Any: The rate, without what float arithmetic adds to the highest.

        Raises:
            ValueError: The rate is beyond the limit.
        """
        high = self.converter_clock_max
        if not _is_known(clk):
            self._add_equation([clk <= high])
        elif _exceeds(clk, high):
            raise ValueError(
                f"The ADC clock of the {self.name} ends at {high / 1e9:g}"
                f" GHz. The sample clock and the decimation ask for"
                f" {clk / 1e9:g} GHz"
            )
        return _snapped(clk, 0, high)

    def _converter_clock_config(self) -> None:
        """RX specific configuration of internal PLL config.

        This method will update the config struct to include
        the RX clocking constraints
        """
        adc_clk = self._check_adc_clock(self.decimation * self.sample_clock)
        self.config["l"] = self._convert_input(
            self._choices("l"), self._variable_name("l")
        )
        self.config["adc_clk"] = self._convert_input(adc_clk)
        self.config["converter_clk"] = self._add_intermediate(
            self.config["adc_clk"] * self.config["l"]
        )

    def _direct_clock(self) -> Any:  # noqa: ANN401
        """Get the device clock: the ADC clock times its divider.

        Returns:
            Any: Solver expression of the rate, which has a divider of 1 to
            4 to choose. Of an ADC clock that is known only the dividers
            with a device clock within the limits are left.
        """
        adc_clk = self._check_adc_clock(self.decimation * self.sample_clock)
        allowed = dividers = self._choices("l")
        if _is_known(adc_clk):
            dividers = [
                divider
                for divider in dividers
                if self.device_clock_min
                <= adc_clk * divider
                <= self.device_clock_max
            ]
            if not dividers:
                self._check_direct_clock(adc_clk * max(allowed))
        self.config["l"] = self._convert_input(
            dividers, self._variable_name("l")
        )
        return adc_clk * self.config["l"]

    def _check_valid_internal_configuration(self) -> None:
        mode = self._check_valid_jesd_mode()
        cfg = self.quick_configuration_modes[self.jesd_class][mode]

        # Check decimation is valid
        if isinstance(self.decimation, int) or isinstance(
            self.decimation, float
        ):
            found = False
            combos = []
            for dec in cfg["decimations"]:
                found = found or dec["coarse"] * dec["fine"] == self.decimation
                combos.append(f"{dec['coarse']}/{dec['fine']}")
            assert found, (
                f"Decimation {self.decimation} not valid for current JESD mode\n"
                + f"Valid CDDC/FDDC {combos}"
            )
        elif self.decimation == "auto":
            for dec in cfg["decimations"]:
                dec = dec["coarse"] * dec["fine"]
                # Check
                cc = dec * self.sample_clock
                # if dec == 64:
                #     print("dec", dec, cc, cfg["coarse"], cfg["fine"])
                if (
                    cc <= self.converter_clock_max
                    and cc >= self.converter_clock_min
                ):
                    self.decimation = dec
                    print("Decimation automatically determined:", dec)
                    return
            raise Exception("No valid decimation found")
        else:
            raise Exception("Decimation not valid")


class ad9081_tx(ad9081_tx_draw, dac, ad9081_core):
    """AD9081 Transmit model."""

    name = "AD9081_TX"
    converter_type = "dac"

    converter_clock_min = 2.9e9
    converter_clock_max = 12e9

    sample_clock_min = 2.9e9 / (6 * 24)  # with max interpolation
    sample_clock_max = 12e9

    quick_configuration_modes = _load_tx_config_modes()

    datapath = ad9081_dp_tx()
    interpolation_available = [
        1,
        2,
        3,
        4,
        6,
        8,
        9,
        12,
        16,
        18,
        24,
        32,
        36,
        48,
        64,
        72,
        96,
        144,
    ]

    @property
    def interpolation(self) -> int:
        """Interpolation factor.

        This is the product of the coarse and fine interpolation.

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

    _dac_lmfc_divisor_sysref = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024]

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize AD9081 clocking model for TX.

        This is a common class used to handle TX constraints
        together.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        self.datapath = ad9081_dp_tx()
        self.set_quick_configuration_mode("0", "jesd204c")
        self.datapath.cduc_interpolation = 6
        self.datapath.fduc_interpolation = 4
        self.datapath.fduc_enabled = [True] * 8
        super().__init__(*args, **kwargs)

    def _dac_clock_limits(self) -> Tuple[float, float]:
        """Get the limits of the DAC clock.

        Returns:
            Tuple[float, float]: Lowest and highest rate in hertz.
        """
        return self.converter_clock_min, self.converter_clock_max

    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: Rate in hertz.
        """
        return self.converter_clock

    def _converter_clock_config(self) -> None:
        """TX specific configuration of internall PLL config.

        This method will update the config struct to include
        the TX clocking constraints
        """
        dac_clk = _snapped(
            self.interpolation * self.sample_clock, *self._dac_clock_limits()
        )
        self.config["dac_clk"] = self._convert_input(dac_clk)
        self.config["converter_clk"] = self._add_intermediate(
            self.config["dac_clk"]
        )

    def _direct_clock(self) -> Any:  # noqa: ANN401
        """Get the device clock: the DAC clock itself.

        Returns:
            Any: Rate in hertz, or a solver expression when the sample
            clock is one.
        """
        return self.interpolation * self.sample_clock


class ad9081(ad9081_core):
    """AD9081 combined transmit and receive model."""

    converter_clock_min = ad9081_rx.converter_clock_min
    converter_clock_max = ad9081_rx.converter_clock_max
    quick_configuration_modes: Dict[str, Any] = {}
    _nested = ["adc", "dac"]
    converter_type = "adc_dac"

    def __init__(
        self, model: Union[GEKKO, CpoModel] = None, solver: str = None
    ) -> None:
        """Initialize AD9081 clocking model for TX and RX.

        This is a common class used to handle TX and RX constraints
        together.

        Args:
            model (GEKKO,CpoModel): Solver model
            solver (str): Solver name (gekko or CPLEX)
        """
        if solver:
            self.solver = solver
        self.adc = ad9081_rx(model, solver=self.solver)
        self.dac = ad9081_tx(model, solver=self.solver)
        self.adc._side_of = self.dac._side_of = "AD9081"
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
            "ad9081_dac_clock"
            if self.clocking_option == "direct"
            else "ad9081_pll_ref"
        )
        return [clk, "ad9081_adc_sysref", "ad9081_dac_sysref"]

    def _dac_clock_limits(self) -> Tuple[float, float]:
        """Get the limits of the DAC clock.

        Returns:
            Tuple[float, float]: Lowest and highest rate in hertz.
        """
        return self.dac._dac_clock_limits()

    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: Rate in hertz.
        """
        return self.dac.converter_clock

    def _check_converter_clocks(self) -> Tuple[float, float]:
        """Check that the ADC clock can be made from the DAC clock.

        Returns:
            Tuple[float, float]: Rate of the ADC and of the DAC clock.

        Raises:
            Exception: The DAC clock is not 1 to 4 times the ADC clock.
            ValueError: The ADC clock is faster than the part allows.
        """
        adc_clk = self.adc.decimation * self.adc.sample_clock
        dac_clk = _snapped(
            self.dac.interpolation * self.dac.sample_clock,
            *self._dac_clock_limits(),
        )
        l = dac_clk / adc_clk
        if np.abs(l - round(l)) > 1e-6:
            raise Exception(
                f"Sample clock ratio is not integer {adc_clk} {dac_clk}"
            )
        else:
            l = int(round(l))
        if l not in self._choices("l"):
            raise Exception(
                f"ADC clock must be DAC clock/L where L={self._choices('l')}."
                + f" Got {l} ({dac_clk}/{adc_clk})"
            )
        return self.adc._check_adc_clock(adc_clk), dac_clk

    def _direct_clock(self) -> float:
        """Get the device clock: the DAC clock itself.

        The two sides still share it and the SERDES PLL.

        Returns:
            float: Rate in hertz.
        """
        _, dac_clk = self._check_converter_clocks()
        self._share_serdes_pll()
        return dac_clk

    def _converter_clock_config(self) -> None:
        adc_clk, dac_clk = self._check_converter_clocks()

        self.config["dac_clk"] = self._convert_input(dac_clk)
        self.config["adc_clk"] = self._convert_input(adc_clk)
        self.config["converter_clk"] = self._add_intermediate(
            self.config["dac_clk"]
        )
        self._share_serdes_pll()

    def _share_serdes_pll(self) -> None:
        """Tie the lane rates of the two sides, which have one SERDES PLL.

        The lane rate of the JESD204 transmitter is that of the receiver
        divided by a power of 2.

        Raises:
            ValueError: No such divider exists (GEKKO, which has no
                variable for it: both lane rates are known).
            Exception: Unknown solver.
        """
        divs = [int(2**d) for d in range(16)]
        if self.solver == "gekko":
            div = self.dac.bit_clock / self.adc.bit_clock
            found = [d for d in divs if abs(div - d) <= d * 1e-9]
            if not found:
                raise ValueError(
                    f"The lane rate of the DAC, {self.dac.bit_clock} bps, is "
                    "no power of 2 times that of the ADC, "
                    f"{self.adc.bit_clock} bps. The {self.name} has one "
                    "SERDES PLL for both"
                )
            self.config["serdes_pll_div"] = found[0]
            return
        elif self.solver == "CPLEX":
            self.config["serdes_pll_div"] = self._convert_input(
                divs, self._variable_name("serdes_pll_div"), default=1
            )
        else:
            raise Exception(f"Unknown solver {self.solver}")

        self._add_equation(
            [
                self.config["serdes_pll_div"] * self.adc.bit_clock
                == self.dac.bit_clock
            ]
        )

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        For AD9081 this will contain [converter clock, sysref requirement SOS]

        Returns:
            List: List of solver variables, equations, and constants
        """
        # SYSREF
        self.config = {}
        if self.adc._takes_sysref:
            self.config["adc_lmfc_divisor_sysref"] = self._convert_input(
                self.adc._lmfc_divisors(self.adc._adc_lmfc_divisor_sysref),
                self._variable_name("adc_lmfc_divisor_sysref"),
            )
        if self.dac._takes_sysref:
            self.config["dac_lmfc_divisor_sysref"] = self._convert_input(
                self.dac._lmfc_divisors(self.dac._dac_lmfc_divisor_sysref),
                self._variable_name("dac_lmfc_divisor_sysref"),
            )

        if self.adc._takes_sysref:
            self.config["sysref_adc"] = self._add_intermediate(
                self.adc.multiframe_clock
                / self.config["adc_lmfc_divisor_sysref"]
            )
        if self.dac._takes_sysref:
            self.config["sysref_dac"] = self._add_intermediate(
                self.dac.multiframe_clock
                / self.config["dac_lmfc_divisor_sysref"]
            )

        # Device Clocking
        if self.clocking_option == "direct":
            clk = self._check_direct_clock(self._direct_clock())
        else:
            clk = self._pll_config()

        # Objectives
        # self.model.Obj(self.config["sysref"])  # This breaks many searches
        # self.model.Obj(-1*self.config["lmfc_divisor_sysref"])

        return [
            clk,
            self.config.get("sysref_adc"),
            self.config.get("sysref_dac"),
        ]


class ad9082_rx(ad9081_rx):
    """AD9082 MxFE RX Clocking Model."""

    name = "AD9082_RX"
    # AD9082 data sheet, Rev. C, table 8, and a receive path without
    # decimation has the rate of the ADC. The Linux driver warns only above
    # 6.3 GHz (AD9082_ADC_CLK_FREQ_HZ_MAX, adi_ad9081.h:283 at 4b2e305bc496)
    converter_clock_max = 6e9
    sample_clock_max = 6e9


class ad9082_tx(ad9081_tx):
    """AD9082 MxFE TX Clocking Model."""

    pass


class ad9082(ad9081):
    """AD9081 combined transmit and receive model."""

    converter_clock_min = ad9082_rx.converter_clock_min
    converter_clock_max = ad9082_rx.converter_clock_max
    quick_configuration_modes: Dict[str, Any] = {}
    _nested = ["adc", "dac"]

    def __init__(
        self, model: Union[GEKKO, CpoModel] = None, solver: str = None
    ) -> None:
        """Initialize AD9081 clocking model for TX and RX.

        This is a common class used to handle TX and RX constraints
        together.

        Args:
            model (GEKKO,CpoModel): Solver model
            solver (str): Solver name (gekko or CPLEX)
        """
        if solver:
            self.solver = solver
        self.adc = ad9082_rx(model, solver=self.solver)
        self.dac = ad9082_tx(model, solver=self.solver)
        self.adc._side_of = self.dac._side_of = "AD9082"
        self.model = model

    def _get_converters(self) -> List[Union[converter, converter]]:
        return [self.adc, self.dac]

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        clk = (
            "ad9082_dac_clock"
            if self.clocking_option == "direct"
            else "ad9082_pll_ref"
        )
        return [clk, "ad9082_adc_sysref", "ad9082_dac_sysref"]


class ad9209_rx(ad9081_rx):
    """AD9209 quad ADC clocking model.

    The receive side of an AD9081 on its own: four ADCs, up to 4 GSPS, with
    the same data path, JESD204 modes and clock tree. The part has no DACs,
    but its on-chip PLL still makes the DAC clock that the ADC clock is
    divided from. The Linux driver takes that rate from adi,dac-frequency-hz
    and treats the part as an AD9081 without a transmit side
    (drivers/iio/adc/ad9081.c:5741-5759 at 4b2e305bc496).

    Limits: AD9209 data sheet, Rev. 0, tables 5 to 7. They are those of the
    AD9081, but for the lowest JESD204B lane rate. The model has the 1.5 Gbps
    of the user guide of the family, UG-1578, and not the 1.0 Gbps of the data
    sheet. Lower it for one link with ``bit_clock_min``.
    """

    name = "AD9209"


ad9209 = ad9209_rx
"""The part has no other side, so both names are one class."""
