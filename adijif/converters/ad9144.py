"""AD9144 high speed DAC clocking model."""

from math import log2
from typing import Any, Dict, List, Union

from adijif.converters.ad9144_bf import ad9144_bf
from adijif.converters.ad9144_draw import ad9144_draw
from adijif.converters.converter import _ConverterClockLimit
from adijif.gekko_trans import _exceeds, _is_known

from ..solvers import CpoSolveResult  # noqa: I202


def _convert_to_config(
    L: Union[int, float],
    M: Union[int, float],
    F: Union[int, float],
    S: Union[int, float],
    # HD: Union[int, float],
    N: Union[int, float],
    Np: Union[int, float],
    # CS: Union[int, float],
    DualLink: bool,
) -> Dict:
    # return {"L": L, "M": M, "F": F, "S": S, "HD": HD, "N": N, "Np": Np, "CS": CS}
    return {
        "L": L,
        "M": M,
        "F": F,
        "S": S,
        "HD": 1 if F == 1 else 0,
        "Np": Np,
        "CS": 0,
        "DualLink": DualLink,
    }


# IF F==1, HD=1, otherwise 0
quick_configuration_modes = {
    str(0): _convert_to_config(DualLink=False, M=4, L=8, S=1, F=1, N=16, Np=16),
    str(1): _convert_to_config(DualLink=False, M=4, L=8, S=2, F=2, N=16, Np=16),
    str(2): _convert_to_config(DualLink=False, M=4, L=4, S=1, F=2, N=16, Np=16),
    str(3): _convert_to_config(DualLink=False, M=4, L=2, S=1, F=4, N=16, Np=16),
    str(4): _convert_to_config(DualLink=False, M=2, L=4, S=1, F=1, N=16, Np=16),
    str(5): _convert_to_config(DualLink=False, M=2, L=4, S=2, F=2, N=16, Np=16),
    str(6): _convert_to_config(DualLink=False, M=2, L=2, S=1, F=2, N=16, Np=16),
    str(7): _convert_to_config(DualLink=False, M=2, L=1, S=1, F=4, N=16, Np=16),
    # 8 is missing in datasheet
    str(9): _convert_to_config(DualLink=False, M=1, L=2, S=1, F=1, N=16, Np=16),
    str(10): _convert_to_config(
        DualLink=False, M=1, L=1, S=1, F=2, N=16, Np=16
    ),
}

quick_configuration_modes = {
    **quick_configuration_modes,
    **{
        str(4) + "-DL": _convert_to_config(
            DualLink=True, M=2, L=4, S=1, F=1, N=16, Np=16
        ),
        str(5) + "-DL": _convert_to_config(
            DualLink=True, M=2, L=4, S=2, F=2, N=16, Np=16
        ),
        str(6) + "-DL": _convert_to_config(
            DualLink=True, M=2, L=2, S=1, F=2, N=16, Np=16
        ),
        str(7) + "-DL": _convert_to_config(
            DualLink=True, M=2, L=1, S=1, F=4, N=16, Np=16
        ),
        # 8 is missing in datasheet
        str(9) + "-DL": _convert_to_config(
            DualLink=True, M=1, L=2, S=1, F=1, N=16, Np=16
        ),
        str(10) + "-DL": _convert_to_config(
            DualLink=True, M=1, L=1, S=1, F=2, N=16, Np=16
        ),
    },
}


class ad9144(ad9144_draw, ad9144_bf):
    """AD9144 high speed DAC model.

    This model supports both direct clock configurations and on-board
    generation

    With a direct clock the DACs run on the input clock, and the sample rate of
    the link is

        sample_clock = input_clock / interpolation
    """

    name = "AD9144"
    converter_type = "DAC"

    # JESD parameters
    _jesd_params_to_skip_check = ["DualLink", "K"]
    DualLink = False
    available_jesd_modes = ["jesd204b"]
    K_available = [16, 32]
    _K = 32  # Valid for all cases pg 31 of datasheet
    L_available = [1, 2, 4, 8]
    M_available = [1, 2, 4, 4]
    N_available = [*range(7, 16 + 1)]
    Np_available = [8, 16]
    F_available = [1, 2, 4, 8, 16]
    CS_available = [0, 1, 2, 3]
    CF_available = [0]
    S_available = [1, 2]

    # Clock constraints
    clocking_option_available = ["integrated_pll", "direct"]
    _clocking_option = "direct"

    converter_clock_min = 420e6  # checked by dac
    converter_clock_max = 2.8e9  # checked by dac

    bit_clock_min_available = {"jesd204b": 1.44e9}  # checked by jesd
    bit_clock_max_available = {"jesd204b": 12.4e9}  # checked by jesd

    sample_clock_min = 1.44e9 / 40  # checked by jesd
    # The link takes 1.06 GSPS, and less where the DAC clock over the
    # interpolation ends below that
    sample_clock_max = _ConverterClockLimit("max", 1.06e9)  # checked by jesd

    interpolation_available = [1, 2, 4, 8]
    _interpolation = 1

    _model_settings = (
        "clocking_option",
        "interpolation",
        "sample_clock",
        *("M", "L", "S", "K", "Np"),
    )

    quick_configuration_modes = {"jesd204b": quick_configuration_modes}

    # Input clock requirements
    input_clock_divider_available = [
        1,
        2,
        4,
        8,
        16,
    ]  # only used with integrated PLL for now

    # Integrated PLL limits
    pfd_min = 35e6
    pfd_max = 80e6

    # With integrated PLL
    input_clock_min = 35e6
    input_clock_max = 1e9

    _lo_div_modes = (
        (1, 1500e6, 2800e6),
        (2, 750e6, 1500e6),
        (3, 420e6, 750e6),
    )
    """LODivMode by DAC clock: the mode, and the lowest and the highest DAC
    clock in hertz (Table 23 of the data sheet, Rev. D). It keeps the VCO, DAC
    clock * 2^(LODivMode + 1), within 6 GHz to 12 GHz. At a bound of two rows
    the first one is used."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize AD9144 class.

        Objects will default to mode 0x88 with 1e9 sample_clock.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        # Set default mode
        self.set_quick_configuration_mode(str(9))
        self.sample_clock = 1e9
        super().__init__(*args, **kwargs)
        # self._init_diagram()

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Collect internal converter configuration and output clock definitions
        leading to connected devices (clock chips, FPGAs)

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration
        """
        config: Dict = {
            "clocking_option": self.clocking_option,
            "interpolation": self.interpolation,
        }
        if self.clocking_option == "direct":
            return config

        if self.solver == "CPLEX":
            if solution:
                self._solution = solution
            config.update(
                {
                    "BCount": self._get_val(self.config["BCount"]),
                    "ref_div_factor": self._get_val(
                        self.config["ref_div_factor"]
                    ),
                    # The value of register 0x08B[1:0]
                    "lo_div_mode": round(
                        log2(self._get_val(self.config["lo_div_mode_p2"]))
                    )
                    - 1,
                }
            )
        return config

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        name = self.name.lower()
        return [f"{name}_ref_clk", f"{name}_sysref"]

    def _check_valid_internal_configuration(self) -> None:
        """Verify K of the mode in use, and the DAC clock.

        The lowest DAC clock is that of the on-chip PLL. The data sheet has
        none for a direct clock.

        Raises:
            Exception: The DAC clock is faster than the part allows.
        """
        mode = self._check_valid_jesd_mode()
        # cfg = self.quick_configuration_modes[self.jesd_class][mode]

        if mode in ["0", "4", "9"]:
            assert self.K == 32, "K must be 32 for JESD mode 0, 4, or 9"

        if _exceeds(self.converter_clock, self.converter_clock_max):
            raise Exception(
                f"DAC Clock too fast: the {self.name} takes"
                f" {self.converter_clock_max} Hz, and {self.sample_clock} Hz"
                f" with an interpolation of {self.interpolation} need"
                f" {self.converter_clock} Hz"
            )

    def _lo_div_mode(self, dac_clk: float) -> int:
        """Find LODivMode of the on-chip PLL for a DAC clock.

        Args:
            dac_clk (float): DAC clock in hertz.

        Returns:
            int: The mode.

        Raises:
            Exception: No mode has the DAC clock in its range.
        """
        for mode, lowest, highest in self._lo_div_modes:
            if not _exceeds(lowest, dac_clk) and not _exceeds(dac_clk, highest):
                return mode
        if _exceeds(dac_clk, self._lo_div_modes[0][2]):
            raise Exception("DAC Clock too fast")
        if _exceeds(self._lo_div_modes[-1][1], dac_clk):
            raise Exception("DAC Clock too slow")
        raise Exception(
            f"DAC Clock and VCO range mismatch for dac_clk={dac_clk}"
        )

    def _pll_config(self) -> Dict:
        dac_clk = self.interpolation * self.sample_clock
        # In a rate search it is an expression of the solver
        known = _is_known(dac_clk)
        self.config["dac_clk"] = (
            self._convert_input(dac_clk, self._variable_name("dac_clk"))
            if known
            else dac_clk
        )

        self.config["BCount"] = self._convert_input(
            [*range(6, 127 + 1)], name=self._variable_name("BCount")
        )

        # Datasheet says refclk div can support 32 but tables do not reflect this and
        # a div of 32 would put you under supported range

        if self.solver == "gekko":
            self.config["ref_div_factor"] = self.model.sos1(
                self.input_clock_divider_available
            )
            # self.config["ref_div_factor_i"] = self.model.Var(
            #     integer=True, lb=0, ub=4, value=4
            # )
            # self.config["ref_div_factor"] = self.model.Intermediate(
            #     2 ** (self.config["ref_div_factor_i"])
            # )

            self.config["ref_clk"] = self.model.Var(
                integer=False, lb=35e6, ub=1e9, value=35e6
            )
        elif self.solver == "CPLEX":
            self.config["ref_div_factor"] = self._convert_input(
                self.input_clock_divider_available,
                self._variable_name("ref_div_factor"),
            )

            self.config["ref_clk"] = (
                self.config["dac_clk"]
                * self.config["ref_div_factor"]
                / self.config["BCount"]
                / 2
            )

        self.config["lo_div_mode_p2"] = self._convert_input(
            2 ** (self._lo_div_mode(dac_clk) + 1)
            if known
            else [2 ** (mode + 1) for mode, _, _ in self._lo_div_modes],
            name=self._variable_name("lo_div_mode_p2"),
        )
        if not known:
            for mode, lowest, highest in self._lo_div_modes:
                chosen = self.config["lo_div_mode_p2"] == 2 ** (mode + 1)
                self._add_equation(
                    [
                        self.model.if_then(chosen, dac_clk >= lowest),
                        self.model.if_then(chosen, dac_clk <= highest),
                    ]
                )

        self.config["vco"] = self._add_intermediate(
            self.config["dac_clk"] * self.config["lo_div_mode_p2"]
        )

        # At 420 MHz, the lowest DAC clock, the phase detector runs at pfd_min.
        # The solver doesn't use pfd_max itself: twice the ref_div_factor
        # makes the same clocks
        self._add_equation(
            [
                self.config["ref_div_factor"] * self.pfd_min
                <= self.config["ref_clk"],
                self.config["ref_div_factor"] * self.pfd_max
                > self.config["ref_clk"],
                self.config["ref_clk"] >= self.input_clock_min,
                self.config["ref_clk"] <= self.input_clock_max,
            ]
        )

        if self.solver == "gekko":
            self._add_equation(
                [
                    self.config["ref_clk"] * 2 * self.config["BCount"]
                    == self.config["dac_clk"] * self.config["ref_div_factor"]
                ]
            )

        return self.config["ref_clk"]

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        This will contain [converter clock, sysref requirement SOS]

        Returns:
            List: List of dictionaries of solver components
        """
        self.config = {}

        if self._takes_sysref:
            self.config["lmfc_divisor_sysref"] = self._convert_input(
                self._lmfc_divisors(),
                name=self._variable_name("lmfc_divisor_sysref"),
            )

            self.config["sysref"] = self._add_intermediate(
                self.multiframe_clock
                / self._lmfc_ratio(self.config["lmfc_divisor_sysref"])
            )

        if self.clocking_option == "direct":
            clk = self.sample_clock * self.interpolation
            # LaneRate = (20 × DataRate × M)/L
            assert not _is_known(clk) or self._same_rate(
                self.bit_clock, (20 * self.sample_clock * self.M) / self.L
            ), f"{self.name} direct clock requirement invalid"
        else:
            # vco = dac_clk * 2^(LO_DIV_MODE + 1)
            # 6 GHz <= vco <= 12 GHz
            # BCount = floor( dac_clk/(2 * ref_clk/ref_div ) )
            # 5 <= BCount <= 127
            # ref_div = 2^ref_div_mode = 1,2,4,8,16
            clk = self._pll_config()  # type: ignore

        # Objectives
        # self.model.Obj(self.config["sysref"])  # This breaks many searches
        # self.model.Obj(-1*self.config["lmfc_divisor_sysref"])

        return [clk, self.config.get("sysref")]
