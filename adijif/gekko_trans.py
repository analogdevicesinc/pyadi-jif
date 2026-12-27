"""Translation methods for solvers and module."""

import math
from numbers import Real
from typing import Any, List, Optional, Union

import numpy as np

from adijif.solvers import (
    GEKKO,
    CpoExpr,
    CpoFunctionCall,
    CpoModel,
    CpoSolveResult,
    GK_Intermediate,
    GK_Operators,
    GKVariable,
    binary_var,
    integer_var,
)

RATE_TOLERANCE = 1e-9
"""Largest relative difference between two rates that are one rate: what the
arithmetic on floats leaves, not an offset of a clock."""


def _is_known(value: Any) -> bool:
    """Tell a number from a solver expression.

    Args:
        value (Any): Rate as a part returns or asks for it.

    Returns:
        bool: True for a number.
    """
    return isinstance(value, Real) and not isinstance(value, bool)


def _fraction_noise(*rates: Any) -> float:  # noqa: ANN401
    """Tell how far a PLL with a fraction can be off its lane rate.

    A fraction has to make the lane rate exactly: the two ends of a link run
    from one clock, and a lane that is off slips against its device clock. A
    step of the modulator can come close without that. From 108.03 MHz it
    comes within 6e-4 Hz of 10 Gbps.

    Args:
        rates (Any): Lane rate and reference in hertz, each a number or an
            expression.

    Returns:
        float: Offset of VCO times M in hertz. It is float arithmetic, four
        steps at 64 GHz, unless a given rate is not a whole number of hertz.
        That one can be typed to a millionth of a hertz. A sample rate that
        is typed so can be too far off: the lane rate has many times its
        rounding.
    """
    typed = any(_is_known(rate) and rate % 1 for rate in rates)
    return 1e-4 if typed else 3e-5


def _exceeds(rate: Union[int, float], limit: Union[int, float]) -> bool:
    """Whether a rate is above a limit, and not only by float arithmetic.

    A lane rate worked back from a sample rate can end a step above the
    limit it is at.

    Args:
        rate (int, float): Rate, a number.
        limit (int, float): Highest rate allowed.

    Returns:
        bool: True above the limit by more than :data:`RATE_TOLERANCE`.
    """
    return rate > limit and not math.isclose(
        rate, limit, rel_tol=RATE_TOLERANCE
    )


def _snapped(rate: Any, low: float, high: float) -> Any:  # noqa: ANN401
    """Move a rate that float arithmetic took past a limit back to it.

    The solver compares a rate with a limit almost exactly, so that a clock
    of 4000000000.0000005 Hz has no solution where 4 GHz has one.

    Args:
        rate (Any): Rate, a number or an expression of the solver.
        low (float): Lowest rate allowed.
        high (float): Highest rate allowed.

    Returns:
        Any: The limit for a rate that is past it by no more than
        :data:`RATE_TOLERANCE`, and the rate itself otherwise.
    """
    if not _is_known(rate):
        return rate
    if rate > high and not _exceeds(rate, high):
        return high
    if rate < low and not _exceeds(low, rate):
        return low
    return rate


class gekko_translation:
    """Collection of utility functions to translate to and from solver types."""

    # @property
    # @abstractmethod
    # def model(self):
    #     raise NotImplementedError
    model: Union[GEKKO, CpoModel, CpoExpr, None] = None

    solution: CpoSolveResult = None

    solver = "gekko"  # "CPLEX"

    def _add_intermediate(
        self, eqs: Union[GK_Operators, CpoFunctionCall]
    ) -> Union[GK_Intermediate, CpoFunctionCall]:
        """Add intermediate/simplified equation.

        Args:
            eqs (GK_Operators, CpoFunctionCall): Equation

        Returns:
            GK_Intermediate/CpoFunctionCall: Converted equation for solver

        Raises:
            Exception: Unknown solver selected
        """
        if self.solver == "gekko":
            return self.model.Intermediate(eqs)
        elif self.solver == "CPLEX":
            return eqs
        else:
            raise Exception(f"Unknown solver: {self.solver}")

    def _add_equation(
        self,
        eqs: List[Union[GKVariable, GK_Intermediate, GK_Operators, CpoExpr]],
    ) -> None:
        """Add equation or relation to solver.

        Args:
            eqs (List[Union[GKVariable, GK_Intermediate, GK_Operators, CpoExpr]]):
                List of equations or CPLEX constraints to add to solver.

        Raises:
            Exception: Unknown solver selected
            ValueError: GEKKO, which takes no equation without a variable,
                and one between two numbers is not met.
        """
        if not isinstance(eqs, list):
            eqs = [eqs]

        if self.solver == "gekko":
            # Two numbers compare to a truth value, not to an equation
            known = [eq for eq in eqs if isinstance(eq, (bool, np.bool_))]
            if not all(known):
                raise ValueError(
                    "No solution: two rates that are given contradict"
                )
            eqs = [eq for eq in eqs if not isinstance(eq, (bool, np.bool_))]
            self.model.Equations(eqs)
        elif self.solver == "CPLEX":
            for eq in eqs:
                self.model.add_constraint(eq)
        else:
            raise Exception(f"Unknown solver {self.solver}")

    @staticmethod
    def _same_rate(rate: Any, other: Any) -> Any:  # noqa: ANN401
        """Compare two rates in a rule for the solver.

        Args:
            rate (Any): Rate, a number or an expression.
            other (Any): Rate, a number or an expression.

        Returns:
            Any: The equation of the two, or its truth when both are
            numbers. Then the last bits of the floats do not count.
        """
        if _is_known(rate) and _is_known(other):
            return math.isclose(rate, other, rel_tol=RATE_TOLERANCE)
        return rate == other

    def _connect_rates(
        self,
        output: Any,  # noqa: ANN401
        required: Any,  # noqa: ANN401
        name: str,
    ) -> None:
        """Make the rate of an output the one a part asks for.

        Usually one of the two is a solver expression. Where the output has
        a rate that is given, no solver has to look for it: two numbers are
        compared here, and a mismatch says so. A given rate and an
        expression are held together within :data:`RATE_TOLERANCE`, so that
        a third of a rate need not have the last bit of what the solver
        works out.

        Args:
            output (Any): Rate of the output, a number or an expression.
            required (Any): Rate asked for, a number or an expression.
            name (str): Name of the output, for the error message.

        Raises:
            ValueError: Both rates are known and differ.
        """
        if not _is_known(output) or (
            self.solver == "gekko" and not _is_known(required)
        ):
            self._add_equation([output == required])
        elif not _is_known(required):
            self._add_equation(
                [
                    required >= output * (1 - RATE_TOLERANCE),
                    required <= output * (1 + RATE_TOLERANCE),
                ]
            )
        elif not math.isclose(output, required, rel_tol=RATE_TOLERANCE):
            raise ValueError(
                f"{name} has a rate of {output} Hz, and what it clocks"
                f" needs {required} Hz"
            )

    def _get_val(
        self,
        value: Union[int, float, GKVariable, GK_Intermediate, GK_Operators],
    ) -> Union[int, float, str]:
        """Extract value from solver types.

        Args:
            value (GKVariable, GK_Intermediate, GK_Operators): Solver variable

        Returns:
            int/float: Extracted value

        Raises:
            Exception: Unknown solver selected
        """
        if isinstance(value, (float, int)):
            return value
        if self.solver == "gekko":
            if type(value) in [
                GKVariable,
                GK_Intermediate,
            ]:
                return value.value[0]
            elif type(value) is GK_Operators:
                return value.value
            else:
                return value
        elif self.solver == "CPLEX":
            if isinstance(value, (int, float)):
                return value
            return self._solution.get_value(value.get_name())
        else:
            raise Exception(f"Unknown solver {self.solver}")

    def _check_in_range(
        self,
        value: Union[int, str, List[int], List[str]],
        possible: Union[List[int], List[str]],
        varname: str,
    ) -> None:
        """Check if desired value in list.

        Args:
            value (int, str, List[int], List[str]): Desired input value
            possible (List[int], List[str]): Possible valid options
            varname (str): Name of variable

        Raises:
            Exception: Value not indexable from list or possible

        """
        if not isinstance(value, list):
            value = [value]  # type: ignore
        for v in value:  # type: ignore
            if v not in possible:
                raise Exception(
                    f"{v} invalid for {varname}. Only {possible} possible"
                )

    def _convert_input(
        self,
        val: Union[int, List[int], float, List[float]],
        name: Optional[str] = None,
        default: Union[int, float] = None,
    ) -> Union[CpoExpr, GKVariable, GK_Operators]:
        """Convert input to solver variables.

        Args:
            val (int, List[int], float, List[float]): Values or list of
                values to convert to solver variables.
            name (Optional[str]): Name of variable
            default (Optional[int, float]): Default/initial value

        Returns:
            CpoExpr, GKVariable, GK_Operators: Solver variables

        Raises:
            Exception: Unknown solver selected
        """
        if self.solver == "gekko":
            name = None
            return self._convert_input_gekko(val, name, default)
        elif self.solver == "CPLEX":
            return self._convert_input_cplex(val, name)
        else:
            raise Exception(f"Unknown solver {self.solver}")

    def _convert_input_gekko(
        self,
        val: Union[int, List[int], float, List[float]],
        name: Optional[str] = None,
        default: Optional[Union[int, float]] = None,
    ) -> Union[GKVariable, GK_Operators]:
        """Convert input to GEKKO solver variables.

        Args:
            val (int, List[int], float, List[float]): Values or list of
                values to convert to solver variables.
            name (str): Name of variable
            default (Optional[int, float]): Default/initial value

        Returns:
            GKVariable, GK_Operators: Solver variables
        """
        if isinstance(val, list) and len(val) > 1:
            return self._convert_list(val, name, default)
        if isinstance(val, list) and val:
            # A constant of GEKKO is one number
            (val,) = val
        if name:
            name + "_Const"
        return self.model.Const(value=val, name=name)

    def _convert_input_cplex(
        self,
        val: Union[int, List[int], float, List[float]],
        name: Optional[str] = None,
    ) -> CpoExpr:
        """Convert input to CPLEX solver variables.

        Args:
            val (int, List[int], float, List[float]): Values or list of
                values to convert to solver variables.
            name (str): Name of variable

        Returns:
            CpoExpr: Solver variables

        Raises:
            Exception: Variable already exists in solver model
        """
        if name:
            names = [var.get_name() for var in self.model.get_all_variables()]
            if name in names:
                raise Exception(f"Variable {name} already exists in model")
        if isinstance(val, list) and val.sort() == [0, 1]:
            return binary_var(name=name)
        # if isinstance(val, (float, int)):
        #     return constant(val)
        # return integer_var(domain=(val, val), name=name)
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            if float(int(val)) == val:
                val = int(val)
            return val
            # return integer_var(domain=(val, val), name=name)
            # return self.model.continuous_var(domain=(val, val), name=name)
        return integer_var(domain=val, name=name)

    def _convert_list(
        self,
        val: Union[List[int], List[float]],
        name: Optional[str] = None,
        default: Optional[Union[int, float]] = None,
    ) -> GK_Operators:
        """Convert input list to GEKKO solver variables.

        Args:
            val (List[int], List[float]): List of values to convert
                to solver variables.
            name (str): Name of variable
            default (Optional[int, float]): Default/initial value

        Returns:
            GK_Operators: Solver variables

        Raises:
            Exception: Unsupported case
        """
        # Check if contiguous by simply stride
        delta = val[0] - val[1]
        for i in range(len(val) - 1):
            if val[i] - val[i + 1] is not delta:
                # Must use SOS2
                # print(val[i] - val[i + 1], delta)
                # return self._convert_list2sos(val, name)
                return self.model.sos1(val)

        if np.abs(delta) == 1:  # Easy mode
            # print(np.min(val), np.max(val))
            if not default:
                default = np.min(val)
            if name:
                name + "_Var"
            return self.model.Var(
                integer=True,
                lb=np.min(val),
                ub=np.max(val),
                value=default,
                name=name,
            )

        else:
            # SOS practical in small cases
            if len(val) < 6:
                print("SOS pract")
                # Need to still handle name
                return self.model.sos1(val)
            # Since stride is not zero the best is to use a scale
            # factor and intermediate for best solving performance

            # Need to fit-> (Array+B)*C+D == org_arrar
            # 1,3,5 -> ([1,2,3]-1) * 2 + 1
            # 3,6,9 -> [1,2,3]*3
            # 2,4,6 -> [1,2,3]*2

            raise Exception("NOT COMPLETE")

            # val = np.array(val)
            # vlen = len(val)
            # Array = np.array(range(1, vlen + 1))
            # for B in range(0, vlen):
            #     for C in range(1, vlen):
            #         for D in range(0, vlen):
            #             if val == (Array + B) * C + D:
            #                 break
            # array = self.model.Var(
            #     integer=True, lb=1, ub=4, value=1, name=name + "_Var"
            # )

    # def _convert_back(self, value):
    #     return value
