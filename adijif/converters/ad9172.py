"""AD9172 high speed DAC clocking model."""

from typing import Any, Dict, List, Tuple, Union

from adijif.converters.ad9172_dp import ad9172_dp
from adijif.converters.ad9172_draw import ad9172_draw
from adijif.converters.clock_tree import Limits, clock_tree, divider
from adijif.converters.dac import dac
from adijif.gekko_trans import _exceeds, _is_known, _snapped
from adijif.solvers import CpoSolveResult


def _mode(L: int, M: int, F: int, S: int, Np: int = 16) -> Dict:
    return {
        "L": L,
        "M": M,
        "F": F,
        "S": S,
        "K": 32,
        "N": Np,
        "Np": Np,
        "CS": 0,
        "HD": 1,
        "jesd_class": "jesd204b",
    }


# Table 15 of the data sheet, Rev. C, which Table 28 repeats: the modes with
# one link. K 32 and HD 1 go for all of them, and Table 27 fixes CS and CF at
# 0. projects/dac_fmc_ebz/common/config.tcl:95-107 at HDL 4840c81f2 has the
# same values for all but 5, 6, 7 and 12, which that project doesn't build.
quick_configuration_modes = {
    str(0): _mode(1, 2, 4, 1),
    str(1): _mode(2, 4, 4, 1),
    str(2): _mode(3, 6, 4, 1),
    str(3): _mode(2, 2, 2, 1),
    str(4): _mode(4, 4, 2, 1),
    str(5): _mode(1, 2, 3, 1, 12),
    str(6): _mode(2, 4, 3, 1, 12),
    str(7): _mode(1, 4, 8, 1),
    str(8): _mode(4, 2, 1, 1),
    str(9): _mode(4, 2, 2, 2),
    str(10): _mode(8, 2, 1, 2),
    str(11): _mode(8, 2, 2, 4),
    str(12): _mode(8, 2, 3, 8, 12),
    str(18): _mode(4, 1, 1, 2),
    str(19): _mode(4, 1, 2, 4),
    str(20): _mode(8, 1, 1, 4),
    str(21): _mode(8, 1, 2, 8),
}

# Table 13: channel times main interpolation by mode. Table 6 has a latency
# for each of them but 4 * 8 in mode 4, which the shipped device tree of the
# evaluation board runs
_NARROW = ((2, 8), (4, 6), (4, 8), (6, 6), (6, 8))
_NARROW_MORE_CHANNELS = ((4, 6), (4, 8), (6, 6), (6, 8))
_ONE_CHANNEL = ((1, 2), (1, 4), (1, 6), (1, 8), (1, 12))
_BYPASS = ((1, 1),)
_INTERPOLATIONS: Dict[str, Tuple[Tuple[int, int], ...]] = {
    "0": _NARROW,
    "1": _NARROW_MORE_CHANNELS,
    "2": _NARROW_MORE_CHANNELS,
    "3": ((1, 8), (2, 6), (2, 8), (3, 6), (3, 8)),
    "4": ((2, 6), (2, 8), (3, 6), (3, 8), (4, 8)),
    "5": ((2, 6), (3, 6), (3, 8)),
    "6": ((3, 6), (3, 8)),
    "7": ((8, 6), (8, 8)),
    "8": _ONE_CHANNEL,
    "9": _ONE_CHANNEL,
    "10": _BYPASS,
    "11": _BYPASS,
    "12": _BYPASS,
    "18": _BYPASS,
    "19": _BYPASS,
    "20": _BYPASS,
    "21": _BYPASS,
}

# The highest channel data rate of Table 13 is what 15.4 Gbps per lane leaves,
# but for these. By mode and channel interpolation. Table 8 has 4100 MSPS for
# 12 bits and no interpolation too.
# UNCONFIRMED: 385 MSPS was read in one place, the text of Table 13. It is
# the 1540 MHz the channel NCO runs at (Table 8) over 4
_MAX_DATA_RATE = {("4", 4): 385e6, ("12", 1): 4.1e9}


class ad9172(ad9172_draw, clock_tree, dac):
    """AD9172 high speed DAC model.

    Two DACs up to 12.6 GSPS behind one JESD204B link. The limits and modes
    are those of the data sheet, Rev. C.

    Clocking: the DAC clock is the device clock itself (``direct``) or comes
    from the on-chip PLL (``integrated_pll``, the default):

        dac_clock = 8 * n_div * ref_clock / m_div / vco_div

    The dividers are the settings m_div, n_div and vco_div. Each takes one
    value or a list for the solver to choose from, and starts with all the
    part has. The VCO runs from 8.74 to 12.42 GHz, so the PLL makes no DAC
    clock from 4.14 to 4.37 GHz or from 6.21 to 8.74 GHz.

    The data goes through a channel datapath and a main datapath, and each
    interpolates:

        sample_rate = dac_clock / (channel_interpolation * main_interpolation)

    A mode allows some pairs of the two only. Set both on ``datapath``.

    The model has the modes with one link. It doesn't have the dual-link
    modes (Table 16 of the data sheet), the CLKOUT output, or the NCOs.
    """

    name = "AD9172"
    converter_type = "dac"

    # JESD parameters
    available_jesd_modes = ["jesd204b"]
    M_available = [1, 2, 4, 6]
    L_available = [1, 2, 3, 4, 8]
    N_available = [12, 16]
    Np_available = [12, 16]
    F_available = [1, 2, 3, 4, 8]
    S_available = [1, 2, 4, 8]
    K_available = [32]
    CS_available = [0]
    CF_available = [0]

    quick_configuration_modes = {"jesd204b": quick_configuration_modes}

    # Clocking constraints
    clocking_option_available = ["integrated_pll", "direct"]
    _clocking_option = "integrated_pll"

    # Table 2. The Linux driver has 2.9 to 12 GHz (ad917x_api.c:25-26)
    converter_clock_min = 2.91e9
    converter_clock_max = 12.6e9
    # Table 3, for lanes above 11 Gbps with SVDD1.0 within 2.5 %. It is 11.67
    # GHz within 5 %. Up to 11 Gbps it is 12.6 GHz, and 12.37 GHz within 5 %
    fast_lane_rate = 11e9
    fast_lane_converter_clock_max = 11.79e9
    # Tables 2 and 8: the node that adds the channels, where they interpolate.
    # The text says 1.5 GSPS, which is less than Table 13 needs for 12.6 GSPS
    # with a main interpolation of 8
    summing_node_max = 1.575e9
    # Table 7. The text about the link says 15 Gbps
    bit_clock_min_available = {"jesd204b": 3e9}
    bit_clock_max_available = {"jesd204b": 15.4e9}

    # Dividers of the on-chip PLL, by the names of ad917x_set_dac_pll_config()
    # (ad917x_api.c:326-338 at Linux 4b2e305bc496). Registers 0x793, 0x799
    # and 0x094 of the data sheet
    m_div_available = [1, 2, 3, 4]
    _m_div: Union[int, List[int], None] = None
    m_div = divider(
        "m_div", "m_div: Divider of the reference of the PLL, 1 to 4."
    )
    n_div_available = [*range(2, 50 + 1)]
    _n_div: Union[int, List[int], None] = None
    n_div = divider(
        "n_div",
        "n_div: Divider of the PLL feedback behind a fixed 8, 2 to 50.",
    )
    vco_div_available = [1, 2, 3]
    _vco_div: Union[int, List[int], None] = None
    vco_div = divider(
        "vco_div", "vco_div: Divider from the VCO to the DAC clock, 1 to 3."
    )
    _divider_settings = ("m_div", "n_div", "vco_div")
    # As a solution has them in ``pll_config``. Board references state each
    _on_chip_pll_dividers = _divider_settings
    _model_settings = (
        *_divider_settings,
        "clocking_option",
        "channel_interpolation",
        "main_interpolation",
        "sample_clock",
        *("M", "L", "S", "Np"),
    )

    # Limits of the on-chip PLL. Table 2 has the DAC clocks by the divider of
    # the VCO, and range_boundary of the driver the same (ad917x_api.c:40)
    dac_clock_ranges = {
        1: (8.74e9, 12.42e9),
        2: (4.37e9, 6.21e9),
        3: (2.91e9, 4.14e9),
    }
    pfd_min = 25e6
    pfd_max = 770e6
    # The phase detector ends lower for the VCO rates between these two
    pfd_max_sensitive = 225e6
    vco_sensitive_range = (9.96e9, 10.87e9)
    # ad917x_api.c:27-28. Table 2 has 25 MHz to 3.08 GHz, by M divider
    ref_clock_min = 30e6
    ref_clock_max = 2e9

    # Channel times main interpolation, Tables 13 and 35
    interpolation_available = [1, 2, 4, 6, 8, 12, 16, 18, 24, 32, 36, 48, 64]
    datapath = ad9172_dp()
    _states_datapath = True

    # The device tree of the evaluation board
    _default_mode = "4"
    _sample_clock = 368.64e6

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Initialize AD9172 class.

        A new object has mode 4 at 368.64 MSPS with an interpolation of
        4 * 8, and its DAC clock of 11.79648 GHz comes from the on-chip PLL.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        self.datapath = ad9172_dp()
        self.set_quick_configuration_mode(self._default_mode)
        super().__init__(*args, **kwargs)

    @property
    def channel_interpolation(self) -> int:
        """Interpolation of each channel datapath in use.

        Returns:
            int: ``datapath.channel_interpolation``
        """
        return self.datapath.channel_interpolation

    @property
    def main_interpolation(self) -> int:
        """Interpolation of the main datapath of the DAC.

        Returns:
            int: ``datapath.main_interpolation``
        """
        return self.datapath.main_interpolation

    @property
    def interpolation(self) -> int:
        """Interpolation factor: channel times main interpolation.

        Returns:
            int: Interpolation factor
        """
        return self.datapath.interpolation_overall

    @interpolation.setter
    def interpolation(self, value: int) -> None:
        """Refuse the product, which does not say the two factors.

        Args:
            value (int): Interpolation factor

        Raises:
            AttributeError: Always
        """
        raise AttributeError(
            f"interpolation of the {self.name} is the product of two stages."
            " Set datapath.channel_interpolation and"
            " datapath.main_interpolation"
        )

    @property
    def _lane_bits(self) -> float:
        """Bits a lane carries for one sample period of the link."""
        return self.M / self.L * self.Np * self.encoding_d / self.encoding_n

    def _dac_clock_max(self) -> Tuple[float, str]:
        """Get the highest DAC clock that does not depend on the lanes.

        Returns:
            Tuple[float, str]: Rate in hertz, and what limits it.
        """
        limits = [(self.converter_clock_max, "of the part")]
        if self.clocking_option == "integrated_pll":
            highest = max(high for _, high in self.dac_clock_ranges.values())
            limits.append((highest, "of the on-chip PLL"))
        if self.channel_interpolation > 1:
            limits.append(
                (
                    self.summing_node_max * self.main_interpolation,
                    f"of {self.summing_node_max / 1e9:g} GHz at the summing"
                    " node of the channels, times main_interpolation",
                )
            )
        return min(limits, key=lambda limit: limit[0])

    @property
    def sample_clock_min(self) -> float:
        """Lowest rate of the link with the interpolation it has now.

        Returns:
            float: Samples per second
        """
        return self.converter_clock_min / self.interpolation

    @property
    def sample_clock_max(self) -> float:
        """Highest rate of the link with the mode and interpolation it has.

        The DAC clock ends lower with lanes above 11 Gbps, so it is the
        higher of the two rates: with lanes up to that, and above.

        Returns:
            float: Samples per second
        """
        bits, factor = self._lane_bits, self.interpolation
        highest = self._dac_clock_max()[0]
        return min(
            self._data_rate_max(),
            max(
                min(self.fast_lane_rate / bits, highest / factor),
                min(
                    self.bit_clock_max / bits,
                    self.fast_lane_converter_clock_max / factor,
                    highest / factor,
                ),
            ),
        )

    def _data_rate_max(self) -> float:
        """Get the highest channel data rate Table 13 has for the mode.

        Returns:
            float: Samples per second. Infinite where the lanes set it.
        """
        return _MAX_DATA_RATE.get(
            (self._mode_of_the_framing(), self.channel_interpolation),
            float("inf"),
        )

    def _interpolation_pairs(self) -> Tuple[Tuple[int, int], ...]:
        """Get the interpolations the mode allows.

        Returns:
            Tuple[Tuple[int, int], ...]: Channel and main interpolation.
        """
        return _INTERPOLATIONS[self._mode_of_the_framing()]

    def _check_settings_of_the_mode(self) -> None:
        """Check the pair of interpolation factors against the mode.

        Raises:
            ValueError: The data sheet does not list the pair.
        """
        pair = self.channel_interpolation, self.main_interpolation
        allowed = self._interpolation_pairs()
        if pair not in allowed:
            mode = self._mode_of_the_framing()
            listed = ", ".join(f"{one} * {two}" for one, two in allowed)
            raise ValueError(
                f"{self.name} has no channel interpolation of {pair[0]} with"
                f" a main interpolation of {pair[1]} in mode {mode}. The data"
                f" sheet lists {listed} (channel * main, Table 13)"
            )

    def _check_rates(self) -> None:
        """Hold a known sample clock to the limits of the DAC clock.

        Raises:
            ValueError: The DAC clock or the data rate is beyond a limit, or
                the on-chip PLL does not make the DAC clock.
        """
        rate, clock = self.sample_clock, self.converter_clock
        if not _is_known(rate):
            return
        ask = (
            f"A sample clock of {rate / 1e6:g} MHz and an interpolation of"
            f" {self.interpolation} ask for {clock / 1e9:g} GHz"
        )
        if _exceeds(self.converter_clock_min, clock):
            raise ValueError(
                f"The DAC clock of the {self.name} starts at"
                f" {self.converter_clock_min / 1e9:g} GHz. {ask}"
            )
        highest, limit = self._dac_clock_max()
        if _exceeds(clock, highest):
            raise ValueError(
                f"The DAC clock of the {self.name} ends at"
                f" {highest / 1e9:g} GHz, the limit {limit}. {ask}"
            )
        if _exceeds(self.bit_clock, self.fast_lane_rate) and _exceeds(
            clock, self.fast_lane_converter_clock_max
        ):
            raise ValueError(
                f"The DAC clock of the {self.name} ends at"
                f" {self.fast_lane_converter_clock_max / 1e9:g} GHz with lanes"
                f" above {self.fast_lane_rate / 1e9:g} Gbps, and they run at"
                f" {self.bit_clock / 1e9:g} Gbps. {ask}"
            )
        highest = self._data_rate_max()
        if _exceeds(rate, highest):
            raise ValueError(
                f"The {self.name} takes up to {highest / 1e6:g} MSPS in this"
                f" mode with a channel interpolation of"
                f" {self.channel_interpolation}, not {rate / 1e6:g} MSPS"
            )
        if self.clocking_option == "integrated_pll":
            # Its three ranges have gaps, and a pinned divider can leave none
            self._dividers_of(clock)

    def device_clock_available(self) -> List[float]:
        """List the device clocks the part can run from as it is set.

        Returns:
            List[float]: Rates in hertz, lowest first: the DAC clock itself
            for a direct clock, and one for each pair of m_div and n_div with
            the on-chip PLL.
        """
        if self.clocking_option == "direct":
            return [self.converter_clock]
        left = self._dividers_of(self.converter_clock)
        vco = self.converter_clock * left["vco_div"][0]
        rates = {
            vco * m_div / (8 * n_div)
            for m_div in left["m_div"]
            for n_div in left["n_div"]
        }
        return sorted(
            rate
            for rate in rates
            if not _exceeds(self.ref_clock_min, rate)
            and not _exceeds(rate, self.ref_clock_max)
        )

    def device_clock_ranges(self) -> Tuple[float, float]:
        """Get the lowest and the highest device clock.

        Returns:
            Tuple[float, float]: Rates in hertz.
        """
        rates = self.device_clock_available()
        return rates[0], rates[-1]

    def _check_valid_internal_configuration(self) -> None:
        """Verify the interpolation and the clocks behind it."""
        self._check_settings_of_the_mode()
        self._check_rates()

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
        config: Dict = {
            "clocking_option": self.clocking_option,
            "interpolation": self.interpolation,
        }
        if self.clocking_option == "integrated_pll":
            config["pll_config"] = {
                name: self._get_val(self.config[f"ad9172_{name}"])
                for name in self._divider_settings
            }
        return config

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order
        """
        return [f"{self.name}_ref_clk", f"{self.name}_sysref"]

    def _dac_clock_limits(self) -> Limits:
        """Get the limits of the DAC clock with the lane rate it has now.

        Returns:
            Limits: Lowest and highest rate in hertz.
        """
        highest = self._dac_clock_max()[0]
        if _exceeds(self.bit_clock, self.fast_lane_rate):
            highest = min(highest, self.fast_lane_converter_clock_max)
        return self.converter_clock_min, highest

    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: Rate in hertz.
        """
        return self.converter_clock

    def _pfd_max_at(self, vco: Union[int, float]) -> float:
        """Get the highest rate of the phase detector for a VCO rate.

        Args:
            vco (int, float): Rate of the VCO in hertz.

        Returns:
            float: Rate in hertz.
        """
        low, high = self.vco_sensitive_range
        outside = _exceeds(low, vco) or _exceeds(vco, high)
        return self.pfd_max if outside else self.pfd_max_sensitive

    def _on_chip_pll_rules(
        self,
        pll: Dict[str, int],
        dac_clock: Union[int, float],
        reference: Union[int, float],
    ) -> Tuple[Union[int, float], str, List[Tuple[str, float, Limits]]]:
        """Work out what the dividers of the on-chip PLL ask for.

        Args:
            pll (Dict[str, int]): Dividers by name, the ``pll_config`` of a
                solution.
            dac_clock (int, float): Rate of the DAC clock in hertz.
            reference (int, float): Rate of the device clock in hertz.

        Returns:
            Tuple[Union[int, float], str, List[Tuple[str, float, Limits]]]:
            Device clock in hertz the dividers need, the equation behind it,
            and the name, rate and limits of the VCO, the phase detector and
            the reference.
        """
        by = pll["vco_div"]
        vco = dac_clock * by
        low, high = self.dac_clock_ranges[by]
        return (
            vco * pll["m_div"] / (8 * pll["n_div"]),
            "DAC clock * vco_div * m_div / (8 * n_div) of the on-chip PLL",
            [
                ("on-chip VCO", vco, (low * by, high * by)),
                (
                    "on-chip PFD",
                    reference / pll["m_div"],
                    (self.pfd_min, self._pfd_max_at(vco)),
                ),
                (
                    "on-chip PLL reference",
                    reference,
                    (self.ref_clock_min, self.ref_clock_max),
                ),
            ],
        )

    def _dividers_of(self, dac_clock: Union[int, float]) -> Dict:
        """Narrow the dividers of the PLL down to those for a DAC clock.

        Args:
            dac_clock (int, float): Rate in hertz.

        Returns:
            Dict: Values by the name of the divider.

        Raises:
            ValueError: No divider the settings allow makes the DAC clock.
        """
        left = self._clock_dividers()
        ranges = {
            by: (low, high)
            for by, (low, high) in self.dac_clock_ranges.items()
            if not _exceeds(low, dac_clock) and not _exceeds(dac_clock, high)
        }
        spans = ", ".join(
            f"{low / 1e9:g} to {high / 1e9:g} GHz with vco_div {by}"
            for by, (low, high) in self.dac_clock_ranges.items()
        )
        if not ranges:
            raise ValueError(
                f"The on-chip PLL of the {self.name} makes no DAC clock of"
                f" {dac_clock / 1e9:g} GHz. It makes {spans}. Set"
                " clocking_option to 'direct' for a device clock of that rate"
            )
        # The three ranges have no rate in common
        ((by, _),) = ranges.items()
        if by not in left["vco_div"]:
            raise ValueError(
                f"The on-chip PLL of the {self.name} needs vco_div {by} for a"
                f" DAC clock of {dac_clock / 1e9:g} GHz, and it is set to"
                f" {self.vco_div}. It makes {spans}"
            )
        vco = dac_clock * by
        highest = self._pfd_max_at(vco)
        # The rate of the phase detector is that of the VCO / 8 / n_div,
        # whatever the reference is
        feedback = [
            n_div
            for n_div in self.n_div_available
            if not _exceeds(self.pfd_min, vco / 8 / n_div)
            and not _exceeds(vco / 8 / n_div, highest)
        ]
        sets = [
            (m_div, n_div)
            for n_div in left["n_div"]
            if n_div in feedback
            for m_div in left["m_div"]
            if not _exceeds(self.ref_clock_min, vco / 8 / n_div * m_div)
            and not _exceeds(vco / 8 / n_div * m_div, self.ref_clock_max)
        ]
        if not sets:
            raise ValueError(
                f"The on-chip PLL of the {self.name} has no dividers left for"
                f" a DAC clock of {dac_clock / 1e9:g} GHz: m_div is set to"
                f" {self.m_div} and n_div to {self.n_div}. The phase detector"
                f" runs at {self.pfd_min / 1e6:g} to {highest / 1e6:g} MHz"
                f" with the VCO at {vco / 1e9:g} GHz, which takes n_div"
                f" {feedback[0]} to {feedback[-1]}. The reference, that rate"
                f" times m_div, goes from {self.ref_clock_min / 1e6:g} MHz to"
                f" {self.ref_clock_max / 1e9:g} GHz"
            )
        m_divs, n_divs = (
            sorted(set(values)) for values in zip(*sets, strict=True)
        )
        return {"m_div": m_divs, "n_div": n_divs, "vco_div": [by]}

    def _pll_config(self) -> Any:  # noqa: ANN401
        """Write the on-chip PLL into the solver model.

        Returns:
            Any: Solver expression of the reference of the PLL.

        Raises:
            Exception: The solver is not CPLEX.
        """
        if self.solver != "CPLEX":
            # Said first: no setting of the part changes it
            raise Exception(
                f"The {self.name} with its on-chip PLL needs the CPLEX "
                f"solver, not {self.solver}. Set clocking_option to 'direct' "
                "for a device clock that bypasses the PLL"
            )
        dac_clock = self.converter_clock
        known = _is_known(dac_clock)
        if known:
            for limits in self.dac_clock_ranges.values():
                dac_clock = _snapped(dac_clock, *limits)
        left = self._dividers_of(dac_clock) if known else self._clock_dividers()
        for name, values in left.items():
            self.config[f"ad9172_{name}"] = self._convert_input(
                values, self._variable_name(f"ad9172_{name}")
            )
        m_div, n_div, vco_div = (
            self.config[f"ad9172_{name}"] for name in self._divider_settings
        )
        # A single value is a number here, so the VCO rate can be known
        vco = dac_clock * vco_div
        ref_clock = vco * m_div / (8 * n_div)
        self._add_equation(
            [ref_clock >= self.ref_clock_min, ref_clock <= self.ref_clock_max]
        )
        if not known:
            self._add_equation(
                self._limits_of_a_search(dac_clock, left["vco_div"])
            )
        self.config["ad9172_ref_clk"] = ref_clock
        return ref_clock

    def _limits_of_a_search(
        self,
        dac_clock: Any,  # noqa: ANN401
        dividers: List[int],
    ) -> List:
        """Write the limits of the VCO and the phase detector as equations.

        In a rate search the DAC clock is an expression, and which limits hold
        is for the solver to find.

        Args:
            dac_clock (Any): Solver expression of the rate.
            dividers (List[int]): Values left for the VCO divider.

        Returns:
            List: Equations of the solver.
        """
        n_div, vco_div = (
            self.config[f"ad9172_{name}"] for name in ("n_div", "vco_div")
        )
        vco = dac_clock * vco_div
        pfd = vco / (8 * n_div)
        low, high = self.vco_sensitive_range
        equations = [
            pfd >= self.pfd_min,
            pfd <= self.pfd_max,
            self.model.logical_or(
                [pfd <= self.pfd_max_sensitive, vco < low, vco > high]
            ),
        ]
        for by in dividers:
            lowest, highest = self.dac_clock_ranges[by]
            for limit in (dac_clock >= lowest, dac_clock <= highest):
                equations.append(
                    limit
                    if len(dividers) == 1
                    else self.model.if_then(vco_div == by, limit)
                )
        return equations

    def get_required_clocks(self) -> List:
        """Generate list required clocks.

        For AD9172 this will contain [device clock, sysref requirement SOS]

        Returns:
            List: List of solver variables, equations, and constants
        """
        # A rate search leaves out validate_config
        self._check_settings_of_the_mode()
        self._check_rates()

        self.config = {}
        if self._takes_sysref:
            self.config["lmfc_divisor_sysref"] = self._convert_input(
                self._lmfc_divisors(),
                self._variable_name("lmfc_divisor_sysref"),
            )
            self.config["sysref"] = self._add_intermediate(
                self.multiframe_clock
                / self._lmfc_ratio(self.config["lmfc_divisor_sysref"])
            )

        if not _is_known(self.sample_clock):
            self._add_equation(
                [
                    self.sample_clock >= self.sample_clock_min,
                    self.sample_clock <= self.sample_clock_max,
                ]
            )
        if self.clocking_option == "direct":
            clk = self.converter_clock
            # The limits of the sample clock hold it in a rate search
            if _is_known(clk):
                clk = _snapped(clk, *self._dac_clock_limits())
        else:
            clk = self._pll_config()
        return [clk, self.config.get("sysref")]
