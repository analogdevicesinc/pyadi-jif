"""PLL parent metaclass to maintain consistency for all pll chips."""

import copy
from abc import ABCMeta
from typing import Any, Dict, Tuple, Union

from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.common import _freeze_setting, core
from adijif.gekko_trans import gekko_translation
from adijif.optimization import apply_objectives


class pll(core, gekko_translation, metaclass=ABCMeta):
    """Parent metaclass for all pll chip classes."""

    _model_settings: Tuple[str, ...] = ()
    """Names of the attributes a system reads while it builds its model and
    watches afterwards, as on a clock chip. A class lists its own."""

    makes_sysref = True
    """Whether ``system.add_pll_sysref`` takes the part."""

    _ref: Any = None
    """What the part runs on: a rate, or the clock chip that makes it."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize solver state and isolate mutable PLL selections."""
        super().__init__(*args, **kwargs)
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

    @classmethod
    def _check_reference(cls, ref: Any) -> None:  # noqa: ANN401
        """Refuse a reference the part cannot have, before it is added.

        Args:
            ref (Any): Clock chip object or rate, as given to the system.
        """

    def _configuration_signature(self) -> tuple:
        """Snapshot of the settings the solver model is built from.

        Returns:
            tuple: Name and value of every attribute in ``_model_settings``.
        """
        return tuple(
            (name.lstrip("_"), _freeze_setting(getattr(self, name)))
            for name in self._model_settings
        )

    def _given_rates(self) -> Dict[str, Union[int, float]]:
        """Rates of the outputs that are given and not solved for.

        Returns:
            Dict[str, Union[int, float]]: Rate in hertz by output name,
            empty for a PLL.
        """
        return {}

    # @property
    # @abstractmethod
    # def find_dividers(self) -> Dict:
    #     """Find all possible divider settings that validate config.

    #     Raises:
    #         NotImplementedError: Method not implemented
    #     """
    #     raise NotImplementedError  # pragma: no cover

    # @property
    # @abstractmethod
    # def list_available_references(self) -> List[int]:
    #     """Determine all references that can be generated.

    #     Based on config list possible references that can be generated
    #     based on VCO and output dividers

    #     Raises:
    #         NotImplementedError: Method not implemented
    #     """
    #     raise NotImplementedError  # pragma: no cover

    _connected_to_output = ""
    _connected_to_input = ""

    _converter_name = ""
    """Name of the converter the PLL was added for, as a whole part."""

    _feeds_converter = False
    """The PLL was added as the SYSREF source of a converter."""

    _feeds_fpga = False
    """The PLL was added as the SYSREF source of the FPGA."""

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
        apply_objectives(self.model, self.solver, self._objectives)
        self._solution = self.model.solve(
            # Workers=1,
            # agent="local",
            # SearchType="DepthFirst",
            LogVerbosity="Quiet",
            # OptimalityTolerance=1e-12,
            # RelativeOptimalityTolerance=1e-12,
        )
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
