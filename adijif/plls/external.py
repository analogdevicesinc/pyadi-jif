"""Clock from outside the board, wired straight into a converter."""

from typing import Any, Dict, List, Optional, Union

from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.common import _given_rate
from adijif.draw import Layout, Node
from adijif.plls.pll import pll
from adijif.solvers import CpoExpr, GK_Intermediate


class external_clock(pll):
    """Source of a converter's device clock that nobody has to solve.

    For a converter that runs on a clock from outside, such as a signal
    generator or a synthesizer on another card, while the clock chip makes
    SYSREF and the clocks of the FPGA. It takes the place of an inline PLL
    and is no part: it has one rate, which is given, and no reference,
    dividers or VCO::

        sys.converter.clocking_option = "direct"
        sys.add_pll_inline("external_clock", 12e9, sys.converter)

    The rate has to be the one the converter needs with its settings. Where
    both are known the system says so if they differ. A converter that has
    its PLL on is solved for a setting that takes the rate.

    Change :attr:`rate` to solve with another one.
    """

    name = "external_clock"

    is_a_part = False
    makes_sysref = False

    _model_settings = ("rate",)

    _clk_names: List[str] = []

    @property
    def rate(self) -> Optional[Union[int, float]]:
        """Rate of the clock in hertz.

        Returns:
            Optional[Union[int, float]]: The rate given to
            ``add_pll_inline`` or set here since. None before that.
        """
        return self._ref

    @rate.setter
    def rate(self, value: Union[int, float]) -> None:
        """Set the rate of the clock.

        Args:
            value (int, float): Rate in hertz.
        """
        self._ref = _given_rate(value, "external_clock.rate")

    @classmethod
    def _check_reference(cls, ref: Any) -> None:  # noqa: ANN401
        """Refuse anything but the rate of the clock.

        Args:
            ref (Any): Clock chip object or rate, as given to the system.
        """
        _given_rate(
            ref,
            "external_clock comes from outside and has no reference. It",
        )

    def _given_rates(self) -> Dict[str, Union[int, float]]:
        """Rates of the outputs, which all have the one that is given.

        Returns:
            Dict[str, Union[int, float]]: Rate in hertz by output name.
        """
        return dict.fromkeys(self._clk_names, self.rate)

    def setup_constraints(self, input_ref: Union[int, float]) -> None:
        """Take the rate of the clock. There is nothing to constrain.

        Args:
            input_ref (int, float): Rate of the clock in hertz.
        """
        self._last_config = None
        self._clk_names = []
        self.rate = input_ref

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get the rate of the clock for one consumer.

        Args:
            clk_name (str): Name of the clock.

        Returns:
            (int or float or CpoExpr or GK_Intermediate): The rate, always
                a number.
        """
        if clk_name not in self._clk_names:
            self._clk_names.append(clk_name)
        return self.rate

    def set_requested_clocks(
        self, input_ref: Union[int, float], out_freq: Union[int, float]
    ) -> None:
        """Compare the clock with the rate that is needed.

        Args:
            input_ref (int, float): Rate of the clock in hertz.
            out_freq (int, float): Rate needed in hertz.
        """
        self.setup_constraints(input_ref)
        self._connect_rates(
            self.request_clock_constraint("rf_out"), out_freq, "external_clock"
        )

    def solve(self) -> None:
        """Do nothing but keep the configuration: nothing is solved."""
        self.get_config()

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Report the outputs, in the form of the other PLLs.

        Args:
            solution (CpoSolveResult): Not used.

        Returns:
            Dict: ``output_clocks`` with the given rate. ``divider`` is
            None: there is none.

        Raises:
            Exception: No clock was requested.
        """
        if not self._clk_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )
        return self._cache_config(
            {
                "output_clocks": {
                    name: {"rate": rate, "divider": None}
                    for name, rate in self._given_rates().items()
                }
            }
        )

    def _init_diagram(self) -> None:
        """Initialize diagram with a block without content."""
        self.ic_diagram_node = Node("EXTERNAL_CLOCK")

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
            raise Exception("No solution to draw. Must call solve first")
        system_draw = lo is not None
        if not system_draw:
            lo = Layout("External clock", theme=self.diagram_theme)
        lo.add_node(self.ic_diagram_node)
        for name, output in self._last_config["output_clocks"].items():
            node = Node(name, ntype="dummy")
            lo.add_node(node)
            lo.add_connection(
                {
                    "from": self.ic_diagram_node,
                    "to": node,
                    "rate": output["rate"],
                }
            )
        return None if system_draw else lo.draw()
