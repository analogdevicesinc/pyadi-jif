"""AD9528 clock chip model."""

from math import isfinite
from numbers import Real
from typing import Any, Dict, List, Optional, Union

from adijif.clocks.ad9528_bf import ad9528_bf
from adijif.gekko_trans import _is_known
from adijif.solvers import CpoExpr, CpoSolveResult, GK_Intermediate


class ad9528(ad9528_bf):
    """AD9528 clock chip model.

    This model currently supports VCXO+PLL2 configurations.

    The channel dividers divide the M1 output. SYSREF has a generator of its
    own, which divides the input of the PLL2 phase detector, the VCXO behind
    the doubler and R1, by ``2 * K``. There is one K, so every output that
    carries the SYSREF of the generator has the same rate. An output can
    carry that SYSREF or its channel divider, and :attr:`sysref_from` says
    which one a system uses.
    """

    name = "AD9528"

    # Ranges
    """ VCO divider """
    m1_available = [3, 4, 5]
    """ Output dividers, 8 bits """
    d_available = [*range(1, 257)]
    """ K divider of the SYSREF generator, 16 bits """
    k_available = [*range(1, 65536)]
    """ VCXO multiplier """
    n2_available = [*range(1, 256)]
    """ VCO calibration dividers """
    a_available = [0, 1, 2, 3]
    b_availble = [*range(3, 64)]
    b_available = b_availble
    # N = (PxB) + A, P=4, A==[0,1,2,3], B=[3..63]
    # See table 49 of DS (Rev. G) for limits
    """ VCXO dividers """
    r1_available = [*range(1, 32)]

    # State management
    _clk_names: List[str] = []

    # Defaults
    _m1: Union[List[int], int] = [3, 4, 5]
    _d: Union[List[int], int] = [*range(1, 257)]
    _k: Union[List[int], int] = k_available
    _n2: Union[List[int], int] = n2_available
    _r1: Union[List[int], int] = [*range(1, 32)]
    _a: Union[List[int], int] = [*range(0, 4)]
    _b: Union[List[int], int] = [*range(3, 64)]

    # Limits
    vco_min = 3450e6
    vco_max = 4025e6
    pfd_max = 275e6

    use_vcxo_double = False
    vcxo = 125e6

    _model_settings = (
        "m1",
        "d",
        "k",
        "n2",
        "r1",
        "a",
        "b",
        "vco_min",
        "vco_max",
        "pfd_max",
        "use_vcxo_double",
        "sysref_external",
        "_sysref_from",
        "_sysref",
    )
    """Every setting that is read while the solver model is built. A system
    rebuilds its model when one of them changes between two solves. ``vcxo``
    is none: a system hands its own reference to the build."""

    _selection_settings = ("m1", "d", "k", "n2", "r1", "a", "b")

    # sysref parameters
    sysref_external = False
    """The SYSREF generator divides the signal at the VCXO input (PLL1 out in
    register 0x0402 bit 4) and not the input of the PLL2 phase detector. The
    doubler and R1 are part of PLL2, so neither is in front of it."""

    _sysref_sources = ("generator", "channel_divider")
    _sysref_from = "generator"
    _sysref: Optional[Union[int, float]] = None
    _sysref_solved: Optional[float] = None
    _sysref_names: List[str] = []
    """Outputs of the current model that carry SYSREF of the generator."""

    _sysref_tier = 100
    """Tier of the objective for the SYSREF generator. It is marked to come
    last, so it only decides what every other objective, those of a user
    included, leaves open. That holds for tiers above this one as well."""

    _generator_in_use = False
    """The current model ties the K divider to something."""

    _sysref_match = 1e-11
    """Relative difference between the SYSREF of the generator and a
    fraction of the multiframe clock that still counts as equal. Both are
    floats made of different divisions: for 100 MHz / 3 / 32 and the LMFC of
    the same link over 37 they are equal to the last bits, not always to the
    last one, and the solver takes an equality literally."""

    @property
    def m1(self) -> Union[int, List[int]]:
        """VCO divider path 1.

        Valid dividers are 3,4,5

        Returns:
            int: Current allowable dividers
        """
        return self._m1

    @m1.setter
    def m1(self, value: Union[int, List[int]]) -> None:
        """VCO divider path 1.

        Valid dividers are 3,4,5

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.m1_available, "m1")
        self._m1 = self._own_selection(value)

    @property
    def d(self) -> Union[int, List[int]]:
        """Output dividers.

        Valid dividers are 1->256

        Returns:
            int: Current allowable dividers
        """
        return self._d

    @d.setter
    def d(self, value: Union[int, List[int]]) -> None:
        """Output dividers.

        Valid dividers are 1->256

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.d_available, "d")
        self._d = self._own_selection(value)

    @property
    def k(self) -> Union[int, List[int]]:
        """K divider of the SYSREF generator.

        The generator divides VCXO / R1 by 2 * K. Valid dividers are
        1->65535

        Returns:
            int: Current allowable dividers
        """
        return self._k

    @k.setter
    def k(self, value: Union[int, List[int]]) -> None:
        """K divider of the SYSREF generator.

        The generator divides VCXO / R1 by 2 * K. Valid dividers are
        1->65535

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.k_available, "k")
        self._k = self._own_selection(value)

    @property
    def n2(self) -> Union[int, List[int]]:
        """n2: VCO feedback divider.

        Valid dividers are 1->255

        Returns:
            int: Current allowable dividers
        """
        return self._n2

    @n2.setter
    def n2(self, value: Union[int, List[int]]) -> None:
        """VCO feedback divider.

        Valid dividers are 1->255

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.n2_available, "n2")
        self._n2 = self._own_selection(value)

    @property
    def r1(self) -> Union[int, List[int]]:
        """VCXO input dividers.

        Valid dividers are 1->31

        Returns:
            int: Current allowable dividers
        """
        return self._r1

    @r1.setter
    def r1(self, value: Union[int, List[int]]) -> None:
        """VCXO input dividers.

        Valid dividers are 1->31

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.r1_available, "r1")
        self._r1 = self._own_selection(value)

    @property
    def a(self) -> Union[int, List[int]]:
        """VCO calibration divider 1.

        Valid dividers are 0->3

        Returns:
            int: Current allowable dividers
        """
        return self._a

    @a.setter
    def a(self, value: Union[int, List[int]]) -> None:
        """VCO calibration divider 1.

        Valid dividers are 0->3

        Args:
            value (int, list[int]): Allowable values for counter

        """
        self._check_in_range(value, self.a_available, "a")
        self._a = self._own_selection(value)

    @property
    def b(self) -> Union[int, List[int]]:
        """VCO calibration divider 2.

        Valid dividers are 3->63

        Returns:
            int: Current allowable dividers
        """
        return self._b

    @b.setter
    def b(self, value: Union[int, List[int]]) -> None:
        """VCO calibration divider 2.

        Valid dividers are 3->63

        Args:
            value (int, list[int]): Allowable values for counter

        """
        self._check_in_range(value, self.b_available, "b")
        self._b = self._own_selection(value)

    @property
    def vco(self) -> float:
        """VCO Frequency in Hz.

        Returns:
            float: computed VCO frequency
        """
        r1 = self._get_val(self.config["r1"])
        m1 = self._get_val(self.config["m1"])
        n2 = self._get_val(self.config["n2"])

        return self.vcxo / r1 * m1 * n2

    @property
    def sysref_from(self) -> str:
        """What a system makes the SYSREF of the converters with.

        ``generator`` is the SYSREF generator with its K divider, 1 to
        65535. Every SYSREF then has the same rate. This is how the Linux
        driver sets the part up, and the default. ``channel_divider`` is
        the channel divider of each SYSREF output, 1 to 256, which can have
        rates of their own.

        The generator takes the highest rate that divides the multiframe
        clock of every link, unless :attr:`sysref` or a clock constraint
        asks for another one. It is a whole number of hertz whenever one
        such rate is. With GEKKO it is any rate that fits, and with an
        objective of your own the solver can miss the highest one. A part that
        limits its SYSREF, such as the AD9371, holds the generator to that.

        A clock requested by name in ``set_requested_clocks`` is always a
        channel divider output.

        Returns:
            str: ``generator`` or ``channel_divider``
        """
        return self._sysref_from

    @sysref_from.setter
    def sysref_from(self, value: str) -> None:
        """Choose what makes SYSREF in a system.

        Args:
            value (str): ``generator`` or ``channel_divider``

        Raises:
            ValueError: Any other value
        """
        if value not in self._sysref_sources:
            raise ValueError(
                f"{value!r} invalid for sysref_from. Only"
                f" {', '.join(map(repr, self._sysref_sources))} possible"
            )
        self._sysref_from = value

    @property
    def sysref(self) -> Optional[Union[int, float]]:
        """SYSREF Frequency in Hz.

        Setting it asks for that rate: of the SYSREF generator, or of each
        SYSREF a system requests when ``sysref_from`` is
        ``channel_divider``. A rate that is no whole number of hertz can be
        given rounded: CPLEX takes the SYSREF within 1 Hz and one part in a
        million of it. ``None`` leaves the rate to the solver.

        Returns:
            int, float: SYSREF of the generator in the last solution, the
            rate asked for when there is none, None when neither is known
        """
        if self._sysref_solved is not None:
            return self._sysref_solved
        return self._sysref

    @sysref.setter
    def sysref(self, value: Optional[Union[int, float]]) -> None:
        """Set sysref frequency.

        Args:
            value (int, float): Frequency, None to leave it to the solver

        Raises:
            ValueError: The value is not a rate
        """
        if value is not None:
            if (
                isinstance(value, bool)
                or not isinstance(value, Real)
                or not isfinite(value)
                or value <= 0
            ):
                raise ValueError(
                    f"sysref takes a rate in hertz above 0, not {value!r}"
                )
            whole = int(value)
            value = whole if whole == value else float(value)
        self._sysref = value
        self._sysref_solved = None

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Collect internal clock chip configuration and output clock definitions
        leading to connected devices (converters, FPGAs)

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration.
                ``vco`` is the PLL2 VCO rate and ``m1_out`` the rate after
                the M1 VCO divider, which the channel dividers divide down.
                ``out_dividers`` lists the channel dividers in use.
                When the SYSREF generator is in use ``k`` is its divider and
                ``sysref`` its rate. ``output_clocks`` has one entry per
                output with its ``rate`` and ``divider``, the channel
                divider. An output that carries the SYSREF of the generator
                has no channel divider: its ``divider`` is None, it is not
                in ``out_dividers``, its ``k_divider`` is ``k`` and its
                ``source`` is ``sysref_generator``.

        Raises:
            Exception: If solver is not called first
        """
        if not self._clk_names and not self._sysref_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )

        if solution:
            self._solution = solution

        # out_dividers = [solution.get_value(x) for x in self.config["out_dividers"]]
        out_dividers = [self._get_val(x) for x in self.config["out_dividers"]]

        # Handle different vcxo types
        if hasattr(self, "vcxo_arb") and self.vcxo_arb:
            # arb_source case
            vcxo_cfg = self.vcxo_arb.get_config(self._solution)  # type: ignore
            vcxo = list(vcxo_cfg.values())[0]
            self.vcxo = vcxo
        elif self.vcxo_i:
            # range case
            vcxo = self._get_val(self.vcxo_i["range"])
            self.vcxo = vcxo

        config: Dict = {
            "vcxo": self.vcxo / 2 if self.use_vcxo_double else self.vcxo,
            "vco": self.vco,
            "r1": self._get_val(self.config["r1"]),
            "n2": self._get_val(self.config["n2"]),
            "m1": self._get_val(self.config["m1"]),
            "a": self._get_val(self.config["a"]),
            "b": self._get_val(self.config["b"]),
            "out_dividers": out_dividers,
            "output_clocks": [],
        }

        clk = self.vcxo * config["n2"] / config["r1"]

        output_cfg = {}
        for i, div in enumerate(out_dividers):
            rate = clk / div
            output_cfg[self._clk_names[i]] = {
                "rate": rate,
                "divider": div,
            }

        if self._generator_in_use:
            k = self._get_val(self.config["k"])
            # One division, so rounded once
            source, r1 = self.vcxo, config["r1"]
            if self.sysref_external:
                source, r1 = config["vcxo"], 1
            self._sysref_solved = source / (2 * r1 * k)
            config["k"] = k
            config["sysref"] = self._sysref_solved
            for name in self._sysref_names:
                output_cfg[name] = {
                    "rate": self._sysref_solved,
                    "divider": None,
                    "k_divider": k,
                    "source": "sysref_generator",
                }

        config["output_clocks"] = output_cfg
        config["m1_out"] = clk

        return self._cache_config(config)

    def _setup_solver_constraints(self, vcxo: int) -> None:
        """Apply constraints to solver model.

        Args:
            vcxo (int): VCXO frequency in hertz

        Raises:
            Exception: Unknown solver
        """
        self.vcxo = self._parse_reference(vcxo)

        self.config = {
            "r1": self._convert_input(self._r1, "r1"),
            "m1": self._convert_input(self._m1, "m1"),
            "k": self._convert_input(self._k, "k"),
            "n2": self._convert_input(self._n2, "n2"),
            "a": self._convert_input(self._a, "a"),
            "b": self._convert_input(self._b, "b"),
        }
        # self.config = {"r1": self.model.Var(integer=True, lb=1, ub=31, value=1)}
        # self.config["m1"] = self.model.Var(integer=True, lb=3, ub=5, value=3)
        # self.config["n2"] = self.model.Var(integer=True, lb=12, ub=255, value=12)

        # PLL2 equations
        self._add_equation(
            [
                self.vcxo / self.config["r1"] <= self.pfd_max,
                self.vcxo
                / self.config["r1"]
                * self.config["m1"]
                * self.config["n2"]
                <= self.vco_max,
                self.vcxo
                / self.config["r1"]
                * self.config["m1"]
                * self.config["n2"]
                >= self.vco_min,
                4 * self.config["b"] + self.config["a"] >= 16,
                4 * self.config["b"] + self.config["a"]
                == self.config["m1"] * self.config["n2"],
            ]
        )
        # A can be 1 at most with B 4, 2 with B 5 or 6, and 3 from B 7 on
        # (table 49 of the data sheet). One line through whole numbers says
        # it. M1 * N2 is never 18, 19, 23 or 27 then, as in
        # valid_calibration_divider, which the brute force search uses.
        self._add_equation([10 * self.config["a"] + 9 <= 6 * self.config["b"]])
        # Objectives: minimize n2 (VCO feedback divider) for jitter.
        self._add_objective(
            self.config["n2"], sense="min", tier=1, name="ad9528.n2_min"
        )

    def setup_constraints(self, vcxo: int) -> None:
        """Wire solver variables and PLL constraints for the chip.

        Public entry point used by both standalone mode (called from
        ``set_requested_clocks``) and system mode (called from
        ``adijif.system.initialize``). Must run before any
        ``request_clock_constraint`` call or ``solve``.

        Args:
            vcxo (int): VCXO frequency in hertz, range expression, or
                arb_source callable.
        """
        # FIXME: ADD SPLIT m1 configuration support
        self._last_config = None
        if self.use_vcxo_double:
            vcxo *= 2
        self._setup_solver_constraints(vcxo)

        # Add requested clocks to output constraints
        self.config["out_dividers"] = []
        self._clk_names = []  # Reset clock names
        self._sysref_names = []
        self._sysref_solved = None
        self._generator_in_use = False
        if self._sysref is not None and self._generates_sysref:
            self._pin_sysref(self._sysref_of_the_generator())

    @property
    def _generates_sysref(self) -> bool:
        """Whether the SYSREF of a system comes from the generator."""
        return self._sysref_from == "generator"

    @property
    def _sysref_divider_is_set(self) -> bool:
        """Whether K is not free. R1 alone does not matter: K makes up."""
        return self._k != self.k_available

    def _check_sysref_use(self, links: List[str]) -> None:
        """Refuse a rate for channel dividers that make no SYSREF.

        Args:
            links (List[str]): Names of the links that take their SYSREF
                from this chip.

        Raises:
            ValueError: ``sysref`` is set for channel dividers and no link
                has one. The generator runs without a link as well.
        """
        if links or self._sysref is None or self._generates_sysref:
            return
        raise ValueError(
            f"sysref asks the {self.name} for {self._sysref} Hz, and no"
            " output has it: sysref_from is 'channel_divider', and no link"
            " takes its SYSREF from this chip. Set sysref to None, or"
            " sysref_from to 'generator'"
        )

    def _check_sysref_of(self, name: str, link: Any) -> None:  # noqa: ANN401
        """Refuse a rate for the generator above the limit of a link.

        Args:
            name (str): Name of the link.
            link (converter): The link.

        Raises:
            ValueError: ``sysref`` asks for more than the part takes.
        """
        limit, rate = link._sysref_max_hz, self._sysref
        if not self._generates_sysref or None in (limit, rate) or rate <= limit:
            return
        raise ValueError(
            f"sysref asks the {self.name} for {rate} Hz, and the"
            f" {link.name} takes a SYSREF of {limit} Hz at most. Ask for a"
            " lower rate, or set sysref to None for the highest one within"
            " the limit"
        )

    def _prefer_a_whole_sysref(self) -> None:
        """Take a whole number of hertz before a higher rate.

        The highest rate all links have in common is one whenever any is.
        The highest one within a limit need not be: of 7.68 MHz and at most
        78125 Hz that is a 99th, and 76.8 kHz is a 100th.
        """
        source = self.vcxo
        if self.sysref_external and self.use_vcxo_double:
            source = source / 2
        if not _is_known(source) or source != int(source):
            return
        division = 2 * self.config["k"]
        if not self.sysref_external:
            division = self.config["r1"] * division
        if isinstance(division, Real):
            return
        self._add_objective(
            int(source) % division != 0,
            sense="min",
            tier=self._sysref_tier - 1,
            name="ad9528.sysref_whole",
            last=True,
        )

    def _prefer_the_highest_sysref(self) -> None:
        """Take the smallest division the links allow.

        All rates that fit a set of links are whole fractions of the
        highest one, so what the solver returned first said nothing.
        Written with R1 * K, which is the rate the other way round and a
        whole number. GEKKO has one tier of objectives, which is taken.
        """
        if self.solver == "gekko":
            return
        if self._sysref_limit is not None:
            self._prefer_a_whole_sysref()
        division = self.config["k"]
        if not self.sysref_external:
            division = self.config["r1"] * division
        if isinstance(division, Real):
            return
        self._add_objective(
            division,
            sense="min",
            tier=self._sysref_tier,
            name="ad9528.sysref_max",
            last=True,
        )

    def _sysref_of_the_generator(self) -> Any:
        """Use the SYSREF generator in the current model.

        Returns:
            Any: Rate of the generator, an expression of R1 and the one K.
        """
        self._generator_in_use = True
        source = self.vcxo
        if not self.sysref_external:
            source = source / self.config["r1"]
        elif self.use_vcxo_double:
            source = source / 2
        return source / (2 * self.config["k"])

    @staticmethod
    def _sysref_tolerance(rate: Union[int, float]) -> float:
        """How far SYSREF can be from a rate that asks for it.

        A rate is often written in whole hertz. Two settings of the K
        divider are at least one part in 65535 apart, so no other K fits.

        Args:
            rate (int, float): Rate asked for in hertz

        Returns:
            float: Largest difference in hertz
        """
        return min(1.0, rate * 1e-6)

    def _pin_sysref(self, output: Any) -> None:
        """Hold a SYSREF to the rate set as :attr:`sysref`.

        Args:
            output (Any): SYSREF of the generator or of a channel divider

        Raises:
            ValueError: The dividers are fixed to another rate
        """
        rate = self._sysref
        margin = self._sysref_tolerance(rate)
        if isinstance(output, Real):
            # Every divider is a fixed number, nothing is left to solve
            if abs(output - rate) > margin:
                raise ValueError(
                    f"The dividers of the {self.name} are fixed to a SYSREF"
                    f" of {output} Hz, and sysref asks for {rate} Hz"
                )
        elif self.solver == "gekko":
            self._add_equation([output == rate])
        else:
            self._add_equation(
                [rate - margin <= output, output <= rate + margin]
            )

    def request_sysref_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get the abstract SYSREF of a converter.

        See :attr:`sysref_from` for what makes it.

        Args:
            clk_name (str):  String of clock name

        Returns:
            (int or float or CpoExpr or GK_Intermediate): Abstract
                or concrete clock reference
        """
        if self._generates_sysref:
            if not self._sysref_names and self._sysref is None:
                self._prefer_the_highest_sysref()
            self._sysref_names.append(clk_name)
            return self._sysref_of_the_generator()
        output = self.request_clock_constraint(clk_name)
        if self._sysref is not None:
            self._pin_sysref(output)
        return output

    def _require_sysref(
        self,
        output: Union[int, float, CpoExpr, GK_Intermediate],
        required: Union[int, float, CpoExpr, GK_Intermediate],
        name: str = "SYSREF",
    ) -> None:
        """Tie a SYSREF of this chip to the one a converter link needs.

        The generator has a K for whole ratios only, and one K for all
        links, so the comparison allows for the last bits of the floats
        (see ``_sysref_match``). That also keeps CP Optimizer away from two
        equalities on the one rate of the generator, which it can get wrong.

        Args:
            output (int, float, CpoExpr, GK_Intermediate): SYSREF as
                :meth:`request_sysref_constraint` returned it.
            required (int, float, CpoExpr, GK_Intermediate): SYSREF the
                converter model asks for.
            name (str): Name of the SYSREF, for an error message.
        """
        if not self._generates_sysref or self.solver == "gekko":
            super()._require_sysref(output, required, name)
            return
        above = 1 + self._sysref_match
        self._add_equation(
            [output <= required * above, required <= output * above]
        )

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get abstract clock output.

        Args:
            clk_name (str):  String of clock name

        Returns:
            (int or float or CpoExpr or GK_Intermediate): Abstract
                or concrete clock reference
        """
        od = self._convert_input(self._d, "d_" + str(clk_name))
        self.config["out_dividers"].append(od)
        self._clk_names.append(clk_name)
        return self.vcxo / self.config["r1"] * self.config["n2"] / od

    def set_requested_clocks(
        self,
        vcxo: int,
        out_freqs: List,
        clk_names: List[str],
    ) -> None:
        """Define necessary clocks to be generated in model.

        Args:
            vcxo (int): VCXO frequency in hertz
            out_freqs (List): list of required clocks to be output
            clk_names (List[str]):  list of strings of clock names

        Raises:
            Exception: If len(out_freqs) != len(clk_names)
            ValueError: If sysref is set and sysref_from is channel_divider
        """
        self._last_config = None
        if len(clk_names) != len(out_freqs):
            raise Exception("clk_names is not the same size as out_freqs")
        if self._sysref is not None and not self._generates_sysref:
            raise ValueError(
                "sysref is the rate of the SYSREF generator, and sysref_from"
                " is 'channel_divider'. Request SYSREF from a channel divider"
                " as one of the output clocks"
            )

        # Setup clock chip internal constraints
        self.setup_constraints(vcxo)
        self._clk_names = list(clk_names)

        # Add requested clocks to output constraints
        for out_freq, name in zip(out_freqs, clk_names):  # noqa: B905
            # od = self.model.Var(integer=True, lb=1, ub=256, value=1)
            od = self._convert_input(self._d, f"d_{name}_{out_freq}")
            # od = self.model.sos1([n*n for n in range(1,9)])
            self._add_equation(
                [
                    self.vcxo / self.config["r1"] * self.config["n2"] / od
                    == out_freq
                ]
            )
            self.config["out_dividers"].append(od)
