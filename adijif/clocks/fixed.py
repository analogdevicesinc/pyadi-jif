"""Clocks of a board that has no clock chip: every rate is given."""

from typing import Any, Dict, List, Mapping, Optional, Union

from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.clocks.clock import clock
from adijif.common import _given_rate
from adijif.draw import Layout, Node, draw_given_clocks
from adijif.gekko_trans import RATE_TOLERANCE, _is_known
from adijif.solvers import CpoExpr, GK_Intermediate


class fixed_clock(clock):
    """Clock source of a board without a clock chip.

    For a board whose clocks come from an oscillator, or from outside, and
    that has nothing to configure. It takes the place of the clock chip in
    a system and is no part: there is no PLL, no VCO and no divider, and
    every output has a rate that is given in :attr:`rates`::

        sys = adijif.system("ad9680", "fixed_clock", "xilinx", None)
        sys.fpga.setup_by_dev_kit_name("zcu102")
        sys.clock.rates = {
            "AD9680_ref_clk": 1e9,
            "AD9680_sysref": 7.8125e6,
            "zcu102_AD9680_ref_clk": 250e6,
            "zcu102_AD9680_device_clk": 250e6,
        }

    The names are those the clocks have in a solution. A clock the system
    asks for and that has no rate is an error that names it.

    The ``vcxo`` of the system is ``None``, or the rate of the oscillator
    in hertz. It is only reported: what it clocks is said in :attr:`rates`.
    """

    name = "fixed_clock"

    is_a_part = False

    _model_settings = ("_rates",)

    _mapping_settings = ("rates",)

    _rates: Any = {}
    _clk_names: List[str] = []
    _vcxo: Optional[Union[int, float]] = None

    @property
    def rates(self) -> Union[int, float, Dict[str, Union[int, float]]]:
        """Rate of every output.

        A dict of the rate in hertz by output name, for clocks that come
        from several places. A name no part asks for is ignored. One number
        is the rate of a single source that clocks everything.

        Returns:
            int, float, dict: The rates in use. A rate changed in the dict
                is checked and used by the next solve.
        """
        return self._rates

    @rates.setter
    def rates(self, value: Union[int, float, Mapping[str, Any]]) -> None:
        """Set the rate of every output.

        Args:
            value (int, float, dict): Rate in hertz of a single source, or
                rates by output name.

        Raises:
            ValueError: A name that is no string, or a rate that is not one
                positive number.
        """
        if not isinstance(value, Mapping):
            self._rates = _given_rate(value, "fixed_clock.rates")
            return
        for name in value:
            if not isinstance(name, str) or not name:
                raise ValueError(
                    "fixed_clock.rates has rates by output name, and"
                    f" {name!r} is no name"
                )
        self._rates = {
            name: _given_rate(rate, f"fixed_clock.rates[{name!r}]")
            for name, rate in value.items()
        }

    def _rate_of(self, clk_name: str) -> Optional[Union[int, float]]:
        """Find the rate that is given for an output.

        Args:
            clk_name (str): Name of the output.

        Returns:
            Optional[Union[int, float]]: Rate in hertz, None without one.

        Raises:
            ValueError: The rate was changed in the dict to one that is not
                one positive number.
        """
        if not isinstance(self._rates, Mapping):
            return self._rates
        if clk_name not in self._rates:
            return None
        return _given_rate(
            self._rates[clk_name], f"fixed_clock.rates[{clk_name!r}]"
        )

    def _given_rates(self) -> Dict[str, Union[int, float]]:
        """Rates of the outputs that were asked for.

        Returns:
            Dict[str, Union[int, float]]: Rate in hertz by output name.
        """
        return {name: self._rate_of(name) for name in self._clk_names}

    @property
    def _generates_sysref(self) -> bool:
        """Whether a link may have SYSREF at any fraction of its LMFC.

        Nothing is known about how SYSREF is made, so no divider limits it.
        """
        return True

    def _check_sysref_of(self, name: str, link: Any) -> None:  # noqa: ANN401
        """Compare the SYSREF that is given with the LMFC of a link.

        Args:
            name (str): Name of the link.
            link (converter): The link.

        Raises:
            ValueError: The LMFC is no whole multiple of SYSREF, or one
                beyond what a link offers.
        """
        rate = self._rate_of(f"{name}_sysref")
        multiframe_clock = link.multiframe_clock
        if rate is None or not _is_known(multiframe_clock):
            # No rate is an error of the request, and in a search for the
            # sample rate the solver compares the two
            return
        ratio = multiframe_clock / rate
        most = max(link._generator_lmfc_divisors)
        if (
            abs(ratio - round(ratio)) > ratio * RATE_TOLERANCE
            or not 1 <= round(ratio) <= most
        ):
            raise ValueError(
                f"{name}_sysref has a rate of {rate} Hz, and SYSREF has to be"
                f" the LMFC or LEMC of the link, {multiframe_clock} Hz, over a"
                f" whole number up to {most}"
            )
        if not link._takes_sysref_ratio(ratio):
            raise ValueError(
                f"{name}_sysref has a rate of {rate} Hz, which is the LMFC or"
                f" LEMC of the link over {round(ratio)}, and sysref_ratios of"
                f" the link has {[*link.sysref_ratios]}"
            )

    def setup_constraints(
        self, vcxo: Optional[Union[int, float]] = None
    ) -> None:
        """Take the rate of the oscillator. There is nothing to constrain.

        Args:
            vcxo (int, float): Rate of the oscillator in hertz, or None.
        """
        self._last_config = None
        self._clk_names = []
        self._vcxo = (
            None
            if vcxo is None
            else _given_rate(vcxo, "The vcxo of a fixed_clock")
        )

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get the rate of an output.

        Args:
            clk_name (str): Name of the output.

        Returns:
            (int or float or CpoExpr or GK_Intermediate): The rate, always
                a number.

        Raises:
            ValueError: No rate is given for the output.
        """
        rate = self._rate_of(clk_name)
        if rate is None:
            raise ValueError(
                f"fixed_clock has no rate for {clk_name}: nothing solves for"
                " it, so give it in rates. There are rates for:"
                f" {', '.join(self._rates) or 'nothing'}"
            )
        if clk_name not in self._clk_names:
            self._clk_names.append(clk_name)
        return rate

    def set_requested_clocks(
        self,
        vcxo: Optional[Union[int, float]],
        out_freqs: List[Union[int, float]],
        clk_names: List[str],
    ) -> None:
        """Compare the rates that are given with the ones that are needed.

        Args:
            vcxo (int, float): Rate of the oscillator in hertz, or None.
            out_freqs (List[int, float]): Rates needed in hertz.
            clk_names (List[str]): Names of the outputs.

        Raises:
            Exception: If len(out_freqs) != len(clk_names)
        """
        if len(clk_names) != len(out_freqs):
            raise Exception("clk_names is not the same size as out_freqs")
        self.setup_constraints(vcxo)
        for name, needed in zip(clk_names, out_freqs):  # noqa: B905
            self._connect_rates(
                self.request_clock_constraint(name), needed, name
            )

    def solve(self) -> None:
        """Do nothing but keep the configuration: nothing is solved."""
        self.get_config()

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Report the outputs, in the form of the clock chips.

        Args:
            solution (CpoSolveResult): Not used.

        Returns:
            Dict: ``output_clocks`` with the given rates. ``divider`` is
            None: there is none. ``vcxo`` when the system has one.

        Raises:
            Exception: No clock was requested.
        """
        if not self._clk_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )
        config: Dict[str, Any] = {
            "output_clocks": {
                name: {"rate": rate, "divider": None}
                for name, rate in self._given_rates().items()
            }
        }
        if self._vcxo is not None:
            config["vcxo"] = self._vcxo
        return self._cache_config(config)

    def draw(self, lo: Layout = None) -> Optional[str]:
        """Draw the source and what it clocks.

        Args:
            lo (Layout): Layout of a system to draw on.

        Returns:
            Optional[str]: The diagram, or None when it is drawn on the
            layout of a system.

        Raises:
            Exception: No solution is saved.
        """
        if not self._last_config:
            raise Exception("No solution to draw. Must call solve first.")
        self.ic_diagram_node = Node("FIXED_CLOCK")
        return draw_given_clocks(
            self.ic_diagram_node, self._last_config, lo, self.diagram_theme
        )

    def find_dividers(self, *args: Any, **kwargs: Any) -> Dict:
        """Refuse a search for dividers, which there are none of.

        Args:
            args (Any): Not used.
            kwargs (Any): Not used.

        Raises:
            ValueError: Always.
        """
        raise ValueError("fixed_clock has no dividers: its rates are given")

    def list_available_references(self, *args: Any, **kwargs: Any) -> List[int]:
        """Refuse a search over dividers, which there are none of.

        Args:
            args (Any): Not used.
            kwargs (Any): Not used.

        Raises:
            ValueError: Always.
        """
        raise ValueError("fixed_clock has no dividers: its rates are given")
