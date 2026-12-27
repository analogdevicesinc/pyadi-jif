"""Xilinx Common PLL class."""

import copy
import math
from fractions import Fraction
from itertools import product
from typing import Any, Dict, List, Optional, Tuple, Union

from docplex.cp.modeler import allowed_assignments, if_then, logical_and
from docplex.cp.solution import CpoSolveResult  # type: ignore

from ...common import core
from ...converters.converter import converter as conv
from ...gekko_trans import (
    RATE_TOLERANCE,
    _exceeds,
    _is_known,
    gekko_translation,
)
from ...optimization import apply_objectives, remove_objectives
from ...solvers import CpoModel


class XilinxPLL(core, gekko_translation):
    """Xilinx Common PLL class."""

    plls = None
    parent = None
    _model = None  # Hold internal model when used standalone
    _local_solution = None  # Hold internal solution when used standalone

    shares_a_quad = False
    """The link of this transceiver shares a quad with another link."""

    def __init__(
        self,
        parent=None,  # noqa: ANN001
        speed_grade: Optional[str] = "-2",
        transceiver_type: Optional[str] = "GTXE2",
        *args,  # noqa: ANN002
        **kwargs,  # noqa: ANN003
    ) -> None:
        """Initalize 7 series transceiver PLLs.

        Args:
            parent (system or converter, optional): Parent object. Defaults to None.
            speed_grade (str, optional): Speed grade. Defaults to "-2".
            transceiver_type (str, optional): Transceiver type. Defaults to "GTXE2".
            *args: Variable length argument list.
            **kwargs: Arbitrary keyword arguments.

        Raises:
            Exception: If Gekko solver is used
        """
        self.transceiver_type = transceiver_type
        self.speed_grade = speed_grade
        super().__init__(*args, **kwargs)
        self.parent = parent
        if parent:
            self._model = parent.model
            self.solver = parent.solver
        self.add_plls()
        if self.solver == "gekko":
            raise Exception("Gekko solver not supported for Xilinx PLLs")

    @property
    def model(self) -> CpoModel:
        """Internal system model for solver.

        Returns:
            CpoModel: Internal system model for solver
        """
        if self.parent:
            return self.parent.model
        return self._model

    @model.setter
    def model(self, val: Any) -> None:
        """Set internal system model for solver.

        Args:
            val (Any): Internal system model for solver

        Raises:
            Exception: If parent model is used
        """
        if self.parent:
            raise Exception("Cannot set model when parent model is used")
        self._model = val

    @property
    def _solution(self) -> CpoSolveResult:
        """Solution object from solver.

        Delegates to the parent's solution when used as a child PLL of
        an FPGA / system object; otherwise returns the locally stored
        solution from a standalone solve.
        """
        if self.parent:
            return self.parent._solution
        return self._local_solution

    @_solution.setter
    def _solution(self, val: CpoSolveResult) -> None:
        """Set solution object from solver.

        Args:
            val (CpoSolveResult): Solution object from solver

        Raises:
            Exception: If parent model is used
        """
        if self.parent:
            raise Exception("Cannot set solution when parent model is used")
        self._local_solution = val

    @property
    def transceiver_type(self) -> str:
        """Transceiver type.

        Returns:
            str: Transceiver type
        """
        return self._transceiver_type

    @transceiver_type.setter
    def transceiver_type(self, val: str) -> None:
        """Set transceiver type.

        Args:
            val (str): Transceiver type
        """
        self._check_in_range(
            val, self.transceiver_types_available, "transceiver_type"
        )
        self._transceiver_type = val

    _speed_grade = -2

    @property
    def speed_grade(self) -> str:
        """speed_grade for transceiver.

        Returns:
            str: Speed grade
        """
        if self.parent:
            return self.parent.speed_grade
        return self._speed_grade

    @speed_grade.setter
    def speed_grade(self, val: str) -> None:
        """Set speed grade for transceiver.

        Args:
            val (str): Speed grade

        Raises:
            Exception: If parent model is used
        """
        if self.parent:
            raise Exception("Cannot set speed_grade when parent model is used")
        self._speed_grade = val

    def _solve_gekko(self) -> bool:
        """Local solve method for clock model.

        Call model solver with correct arguments.

        Returns:
            bool: Always False
        """
        self.model.options.SOLVER = 1  # APOPT solver
        self.model.solver_options = [
            "minlp_maximum_iterations 1000",  # minlp iterations with integer solution
            "minlp_max_iter_with_int_sol 100",  # treat minlp as nlp
            "minlp_as_nlp 0",  # nlp sub-problem max iterations
            "nlp_maximum_iterations 500",  # 1 = depth first, 2 = breadth first
            "minlp_branch_method 1",  # maximum deviation from whole number
            "minlp_integer_tol 0",  # covergence tolerance (MUST BE 0 TFC)
            "minlp_gap_tol 0.1",
        ]

        self.model.solve(disp=False)
        self.model.cleanup()
        return False

    # def _add_objective(self, sysrefs: List) -> None:
    #     pass

    def _solve_cplex(self) -> CpoSolveResult:
        # A system applies the objectives of its parts. Here nobody else does
        applied = apply_objectives(self.model, self.solver, self._objectives)
        try:
            self._solution = self.model.solve(LogVerbosity="Normal")
        finally:
            remove_objectives(self.model, self.solver, applied)
        if self._solution.solve_status not in ["Feasible", "Optimal"]:
            raise Exception("Solution Not Found")
        return self._solution

    def solve(self) -> Union[None, CpoSolveResult]:
        """Local solve method for clock model.

        Call model solver with correct arguments.

        Returns:
            [None,CpoSolveResult]: When cplex solver is used CpoSolveResult is returned

        Raises:
            Exception: If solver is not valid

        """
        if self.solver == "gekko":
            return self._solve_gekko()
        elif self.solver == "CPLEX":
            return self._solve_cplex()
        else:
            raise Exception(f"Unknown solver {self.solver}")


class PLLCommon(gekko_translation):
    """Common PLL class for Xilinx and Intel PLLs."""

    shared_in_a_quad: Tuple[str, ...] = ()
    """Settings the channels of a quad have one of, by the name they have in
    a solution. Empty for a PLL that belongs to one channel."""

    max_lane_rate = math.inf
    """Highest lane rate in bits per second the PLL may drive, where that is
    below what its VCO reaches."""

    def __init__(self, parent_transceiver: CpoModel) -> None:
        """Initialize PLL common class.

        Args:
            parent_transceiver (CpoModel): Parent transceiver object
        """
        self.parent = parent_transceiver
        for cls in type(self).__mro__:
            for name, value in vars(cls).items():
                if (
                    name.startswith("_")
                    and not name.startswith("__")
                    and isinstance(value, (list, dict, set))
                    and name not in self.__dict__
                ):
                    setattr(self, name, copy.deepcopy(value))

    @staticmethod
    def _own_selection(value: Any) -> Any:
        """Copy mutable public selections before retaining them."""
        if isinstance(value, (list, dict, set)):
            return copy.deepcopy(value)
        return value

    @property
    def model(self) -> CpoModel:
        """Internal system model for solver.

        Returns:
            CpoModel: Internal system model for solver
        """
        return self.parent.model

    @model.setter
    def model(self, val: Any) -> None:
        """Set internal system model for solver."""
        self.parent.model = val

    @property
    def solver(self) -> str:
        """Solver type.

        Returns:
            str: Solver type
        """
        return self.parent.solver

    @property
    def _solution(self) -> CpoSolveResult:
        """Solution object from solver.

        Returns:
            CpoSolveResult: Solution object from solver
        """
        return self.parent._solution


def _items(selection: Union[int, List[int]]) -> List[int]:
    """Give a selection of divider values as a list.

    Args:
        selection (int, List[int]): One value or several.

    Returns:
        List[int]: The values.
    """
    return selection if isinstance(selection, list) else [selection]


class FractionalN(PLLCommon):
    """A transceiver PLL whose feedback divider can have a fractional part.

    A sigma-delta modulator adds the fraction, so that the divider is
    ``n + sdm_data / 2**sdm_width``, and a solution has these numbers as the
    registers take them. Without a fraction it has ``n`` alone.

    A whole divider is the rule, and a fraction the exception that
    ``force_integer_mode = False`` allows. The solver then takes one only
    where no whole divider makes the lane rate.
    """

    force_integer_mode = True
    """The feedback divider is a whole number."""

    fraction_limits: Tuple[Tuple[float, int, int], ...] = ()
    """What the PLL takes with a fraction, by rising lane rate: the highest
    lane rate in bits per second, and the lowest and the highest whole part
    of N up to it. None above the last one."""

    _VCO_NOISE = 1e-3
    """Offset in hertz of VCO times M that is float arithmetic, or that of a
    reference typed to a millionth of a hertz. With
    whole dividers and rates in whole hertz a miss is a hertz or more."""

    N_available: List[int]
    """Numbers N can have without a fraction."""

    _pname: str

    SDMDATA_min_max = [0, 2**24 - 1]
    _SDMDATA_min = 0
    _SDMDATA_max = 2**24 - 1

    @property
    def SDMDATA_min(self) -> int:
        """Get the SDMDATA_min value."""
        return self._SDMDATA_min

    @SDMDATA_min.setter
    def SDMDATA_min(self, val: int) -> None:
        """Set the SDMDATA_min.

        Args:
            val (int): SDMDATA_min value.

        Raises:
            ValueError: If SDMDATA_min is out of range.
        """
        self._check_sdmdata(val, "SDMDATA_min")
        self._SDMDATA_min = val

    @property
    def SDMDATA_max(self) -> int:
        """Get the SDMDATA_max value."""
        return self._SDMDATA_max

    @SDMDATA_max.setter
    def SDMDATA_max(self, val: int) -> None:
        """Set the SDMDATA_max.

        Args:
            val (int): SDMDATA_max value.

        Raises:
            ValueError: If SDMDATA_max is out of range.
        """
        self._check_sdmdata(val, "SDMDATA_max")
        self._SDMDATA_max = val

    def _check_sdmdata(self, val: int, name: str) -> None:
        """Check a bound of SDMDATA.

        Args:
            val (int): The bound.
            name (str): Name of the setting, for the error message.

        Raises:
            ValueError: The register cannot hold the value.
        """
        low, high = self.SDMDATA_min_max
        if val < low or val > high:
            raise ValueError(f"{name} must be between {low} and {high}")

    SDMWIDTH_available = [16, 20, 24]
    _SDMWIDTH = [16, 20, 24]

    @property
    def SDMWIDTH(self) -> Union[int, List[int]]:
        """Get the SDMWIDTH value."""
        return self._SDMWIDTH

    @SDMWIDTH.setter
    def SDMWIDTH(self, val: Union[int, List[int]]) -> None:
        """Set the SDMWIDTH.

        Args:
            val (int, List[int]): SDMWIDTH value, or a list of them for the
                solver to choose from.
        """
        self._check_in_range(val, self.SDMWIDTH_available, "SDMWIDTH")
        self._SDMWIDTH = self._own_selection(val)

    def _fractional_n(self, converter: conv) -> List[int]:
        """List the whole parts of N that can have a fraction next to them.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            List[int]: The numbers, empty when the divider of the link is
            whole: in integer mode, above the highest lane rate of
            ``fraction_limits`` and with an N none of them allows. For a
            lane rate that is not known yet, those of any lane rate.
        """
        if self.force_integer_mode:
            return []
        return self._whole_parts(converter.bit_clock)

    def _whole_parts(self, bit_clock: Any) -> List[int]:  # noqa: ANN401
        """List the whole parts of N the PLL takes with a fraction.

        Args:
            bit_clock (Any): Lane rate in bits per second, a number or an
                expression of the solver.

        Returns:
            List[int]: The numbers, for a lane rate that is not known those
            of any lane rate.
        """
        limits = self.fraction_limits
        if _is_known(bit_clock):
            limits = [at for at in limits if not _exceeds(bit_clock, at[0])][:1]
        found = {n for _, low, high in limits for n in range(low, high + 1)}
        given = _items(self.N)
        if set(given) != set(self.N_available):
            found &= set(given)
        return sorted(found)

    clkout_rates: Union[int, List[int]] = 1
    """Divider between the VCO and the output of the PLL."""

    def vco_max_at(self, clkout_rate: int) -> Union[int, float]:
        """Get the highest VCO rate at an output rate.

        Args:
            clkout_rate (int): Divider between the VCO and the output.

        Returns:
            int, float: Rate in hertz.
        """
        return self.vco_max

    def vcos(self, bit_clock: Union[int, float]) -> List[Tuple[Any, int, int]]:
        """List the VCO rates that make a lane rate.

        Args:
            bit_clock (int, float): Lane rate in bits per second.

        Returns:
            List[Tuple[Any, int, int]]: Rate in hertz, output divider D and
            ``clkout_rate`` of each, for the dividers the PLL has now.
        """
        if _exceeds(bit_clock, self.max_lane_rate):
            return []
        return [
            (bit_clock * d * rate / 2, d, rate)
            for d, rate in product(_items(self.D), _items(self.clkout_rates))
            if not _exceeds(self.vco_min, bit_clock * d * rate / 2)
            and not _exceeds(bit_clock * d * rate / 2, self.vco_max_at(rate))
        ]

    def makes(
        self,
        bit_clock: Union[int, float],
        reference: Union[int, float],
        fraction: bool = False,
    ) -> bool:
        """Whether the PLL can make a lane rate from a reference.

        Args:
            bit_clock (int, float): Lane rate in bits per second.
            reference (int, float): Reference in hertz.
            fraction (bool): With a feedback divider that has a fraction,
                instead of a whole one. The model takes the same ones: a
                number of steps of a modulator width, from
                ``SDMDATA_min`` to ``SDMDATA_max``, that makes the rate
                exactly.

        Returns:
            bool: Whether a set of the dividers the PLL has now does.
        """
        partial = self._whole_parts(bit_clock) if fraction else []
        for vco, _, _ in self.vcos(bit_clock):
            for m in _items(self.M):
                n = vco * m / reference
                if fraction:
                    if int(n) in partial and self._has_fraction(
                        vco * m, reference
                    ):
                        return True
                    continue
                # As exact as the model: 10 GHz / 33 rounded to a hertz is
                # close to a reference that solves, and does not solve
                missed = Fraction(reference) * round(n) - Fraction(vco * m)
                if round(n) in _items(self.N) and (
                    abs(missed) <= self._VCO_NOISE
                ):
                    return True
        return False

    def _has_fraction(
        self, rate: Union[int, float], reference: Union[int, float]
    ) -> bool:
        """Whether a setting of the modulator makes a rate exactly.

        Args:
            rate (int, float): VCO times M in hertz.
            reference (int, float): Reference in hertz.

        Returns:
            bool: Whether the part of the divider behind the point is a
            number of steps the modulator has.
        """
        ratio = Fraction(rate) / Fraction(reference)
        for width in _items(self.SDMWIDTH):
            data = round((ratio - int(ratio)) * 2**width)
            highest = min(self.SDMDATA_max, 2**width - 1)
            if not max(1, self.SDMDATA_min) <= data <= highest:
                continue
            made = (int(ratio) + Fraction(data, 2**width)) * Fraction(reference)
            if abs(made - Fraction(rate)) <= self._fraction_noise(reference):
                return True
        return False

    def _add_feedback_divider(
        self,
        config: dict,
        converter: conv,
    ) -> None:
        """Add the feedback divider of the PLL to the model.

        Puts it in the configuration as ``n_dot_frac``, and the whole part
        as ``n``. ``fractional`` is 1 for a divider with a fraction. The
        rules are on whole numbers: the solver holds an equation or a limit
        on a float within a tolerance, and takes ``sdm_data = 2**sdm_width``
        for a fraction below 1.

        Args:
            config (dict): Configuration of the link. It has the ``use`` of
                the PLL.
            converter (conv): Converter object of the link.
        """
        link, pname = converter.name, self._pname
        partial = self._fractional_n(converter)
        if not partial:
            n = self._convert_input(self.N, f"{link}_n_{pname}")
            config[f"{link}_n_{pname}"] = n
            config[f"{link}_n_dot_frac_{pname}"] = self._add_intermediate(n)
            return

        given = _items(self.N)
        whole = [value for value in given if value in self.N_available]
        use = config[f"{link}_use_{pname}"]
        n = self._convert_input(sorted({*whole, *partial}), f"{link}_n_{pname}")
        fractional = self.model.integer_var(
            min=0, max=1, name=f"{link}_fractional_{pname}"
        )
        data = self.model.integer_var(
            min=0, max=self.SDMDATA_max, name=f"{link}_sdm_data_{pname}"
        )
        width = self._convert_input(self.SDMWIDTH, f"{link}_sdm_width_{pname}")
        widths = _items(self.SDMWIDTH)
        rules = [
            allowed_assignments(
                (n, fractional),
                [(value, 0) for value in whole]
                + [(value, 1) for value in partial],
            ),
            (data >= 1) == (fractional == 1),
            fractional <= use,
        ]
        for value in widths:
            below_one = data <= 2**value - 1
            rules.append(
                below_one
                if len(widths) == 1
                else if_then(width == value, below_one)
            )
        if self.SDMDATA_min:
            enough = data >= self.SDMDATA_min
            rules.append(
                enough if _is_known(use) else if_then(use == 1, enough)
            )
        if not _is_known(converter.bit_clock):
            slower = 0.0
            for highest, _, high in self.fraction_limits:
                rules.append(
                    if_then(
                        logical_and(
                            fractional == 1, converter.bit_clock > slower
                        ),
                        n <= high,
                    )
                )
                slower = highest
            rules.append(
                if_then(fractional == 1, converter.bit_clock <= slower)
            )
        self._add_equation(rules)

        config[f"{link}_n_{pname}"] = n
        config[f"{link}_fractional_{pname}"] = fractional
        config[f"{link}_sdm_data_{pname}"] = data
        config[f"{link}_sdm_width_{pname}"] = width
        config[f"{link}_n_dot_frac_{pname}"] = self._add_intermediate(
            n + data / 2**width
        )
        # In front of every other objective: with a tier behind one of them
        # a fraction could pay for a better clock tree
        owner = self.parent.parent or self.parent
        owner._add_objective(
            fractional, tier=-1, name="xilinx.whole_feedback_divider"
        )

    def _hold_lane_rate(
        self,
        config: dict,
        fpga_ref: Any,  # noqa: ANN401
        converter: conv,
        divider: Any,  # noqa: ANN401
    ) -> None:
        """Make the VCO the one a lane rate needs, if the link uses the PLL.

        An equation of two floats would refuse a rate in thirds of a hertz
        whose reference is off by the last bit. The bound is the one
        ``makes`` has, so a failed solve gives the right reason.

        Args:
            config (dict): Configuration of the link.
            fpga_ref (Any): Reference in hertz.
            converter (conv): Converter object of the link.
            divider (Any): Twice the VCO over the lane rate.
        """
        link, pname = converter.name, self._pname
        used = config[f"{link}_use_{pname}"] == 1
        needed = converter.bit_clock * divider
        if not _is_known(converter.bit_clock):
            # A rate search, in which the rates are expressions
            vco = config[f"{link}_vco_{pname}"]
            self._add_equation([if_then(used, needed == vco * 2)])
            self._hold_fraction(config, converter, needed / 2)
            return
        missed = (
            fpga_ref * config[f"{link}_n_dot_frac_{pname}"]
            - needed / 2 * config[f"{link}_m_{pname}"]
        )
        self._add_equation(
            [
                if_then(used, missed <= self._VCO_NOISE),
                if_then(used, missed >= -self._VCO_NOISE),
            ]
        )
        fractional = config.get(f"{link}_fractional_{pname}")
        if fractional is not None:
            noise = self._fraction_noise(fpga_ref)
            self._add_equation(
                [
                    if_then(fractional == 1, missed <= noise),
                    if_then(fractional == 1, missed >= -noise),
                ]
            )

    @staticmethod
    def _fraction_noise(reference: Any) -> float:  # noqa: ANN401
        """Tell how far VCO times M can be off with a fraction.

        A fraction has to make the lane rate exactly: the two ends of a link
        run from one clock, and a lane that is off slips against its device
        clock. One step of the modulator moves the VCO by the reference over
        2**24, and with a reference of 108.03 MHz a step comes within 6e-4 Hz
        of a lane rate that it does not make.

        Args:
            reference (Any): Reference in hertz, a number or an expression.

        Returns:
            float: Offset in hertz. It is two float steps of the highest
            VCO, and more for a given reference that is not a whole number
            of hertz, which can be typed to a millionth of one.
        """
        if _is_known(reference) and Fraction(reference).denominator != 1:
            return 1e-4
        return 2e-5

    def _vco_limits(self, converter: conv) -> Tuple[float, float]:
        """Give the factors to put on the VCO limits of the model.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            Tuple[float, float]: Factor of the lowest and of the highest
            VCO. For a lane rate that is given they leave the room that
            ``vcos`` has, as the VCO is reference * N / M and can end a
            float step beside the one the lane rate needs.
        """
        if not _is_known(converter.bit_clock):
            return 1.0, 1.0
        return 1 - RATE_TOLERANCE, 1 + RATE_TOLERANCE

    def _hold_fraction(
        self,
        config: dict,
        converter: conv,
        vco: Any,  # noqa: ANN401
    ) -> None:
        """Keep a fraction to the lane rate exactly.

        One step of ``sdm_data`` moves the VCO by a few hertz. That can be
        within the tolerance of the solver for an equation of two rates, and
        not for their difference. What is left is float arithmetic, so
        ``makes`` and the model agree on the fractions there are.

        Args:
            config (dict): Configuration of the link.
            converter (conv): Converter object of the link.
            vco (Any): VCO the lane rate needs in hertz, an expression.
        """
        link, pname = converter.name, self._pname
        fractional = config.get(f"{link}_fractional_{pname}")
        if fractional is None:
            return
        offset = config[f"{link}_vco_{pname}"] - vco
        self._add_equation(
            [
                if_then(fractional == 1, offset <= self._VCO_NOISE),
                if_then(fractional == 1, offset >= -self._VCO_NOISE),
            ]
        )

    def _get_feedback_divider(
        self, config: dict, converter: conv
    ) -> Dict[str, Union[int, float]]:
        """Read the feedback divider of a solution.

        Args:
            config (dict): Configuration of the link.
            converter (conv): Converter object of the link.

        Returns:
            Dict[str, Union[int, float]]: ``n``, the whole part, and
            ``n_dot_frac``, the divider. With a fraction also ``frac`` and
            the ``sdm_data`` and ``sdm_width`` that make it.
        """
        link, pname = converter.name, self._pname
        n = self._get_val(config[f"{link}_n_{pname}"])
        data = 0
        if f"{link}_sdm_data_{pname}" in config:
            data = self._get_val(config[f"{link}_sdm_data_{pname}"])
        if not data:
            return {"n": n, "n_dot_frac": n}
        width = self._get_val(config[f"{link}_sdm_width_{pname}"])
        fraction = data / 2**width
        return {
            "n": n,
            "sdm_data": data,
            "sdm_width": width,
            "frac": fraction,
            "n_dot_frac": n + fraction,
        }
