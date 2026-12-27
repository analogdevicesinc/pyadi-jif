"""Common class for all JIF components."""

import copy
import math
from numbers import Real
from typing import Any, Dict, List, Optional, Union

import numpy as np

from adijif.optimization import Objective
from adijif.solvers import GEKKO, CpoModel


def _freeze_setting(value: Any, selection: bool = False) -> Any:
    """Copy a setting into a value that can be compared later.

    Lists and dicts are copied, so a later change in place is seen. A dict
    becomes a set of its entries: neither the order they were added in nor
    the address of a key has a part in it, so the copy of a frozen dict
    still equals what the copied setting freezes to. A converter object
    used as key is compared by identity: another object of the same part
    is another link.

    Args:
        value (Any): Value of a setting: a scalar, a list or tuple, or a
            dict keyed by converter objects.
        selection (bool): The setting is a selection: one item, or a list
            of items of which the order says nothing. One item is then
            frozen as a list of one, and a list in sorted order. A
            repeated item still counts; None stays None.

    Returns:
        Any: The scalar itself, nested tuples for a list or tuple, a
        frozenset of (key, value) pairs for a dict.
    """
    if isinstance(value, dict):
        return frozenset(
            (key, _freeze_setting(item, selection))
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        items = tuple(_freeze_setting(item) for item in value)
        if selection:
            items = tuple(sorted(items, key=repr))
        return items
    if selection and value is not None:
        return (value,)
    return value


def _given_rate(value: Any, what: str) -> Union[int, float]:
    """Check a rate that is given and not solved for.

    Args:
        value (Any): Rate in hertz.
        what (str): What has the rate, for the error message.

    Returns:
        Union[int, float]: The rate, an integer for whole hertz.

    Raises:
        ValueError: The value is no positive number. A rate for the solver
            to choose (a range or an arb_source) is none either.
    """
    if (
        isinstance(value, (bool, np.bool_))
        or not isinstance(value, Real)
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{what} takes one rate in hertz, not {value!r}")
    return int(value) if value == int(value) else float(value)


class core:
    """Common class for all JIF components.

    This is the central point for all classes in module

    """

    solver = "CPLEX"

    is_a_part = True
    """False for a stand-in of a clock from outside the board. Lists of
    parts leave it out."""

    @property
    def diagram_theme(self) -> str:
        """Palette used by standalone component diagrams."""
        return self._diagram_theme

    @diagram_theme.setter
    def diagram_theme(self, value: str) -> None:
        if value not in ("light", "dark"):
            raise ValueError("diagram_theme must be 'light' or 'dark'")
        self._diagram_theme = value

    def _add_objective(
        self,
        expr: Any,
        *,
        sense: str = "min",
        tier: int = 0,
        weight: float = 1.0,
        name: Optional[str] = None,
        last: bool = False,
    ) -> None:
        """Register an optimization objective for this component.

        Skipped silently when ``name`` matches an entry in
        ``self._disabled_objectives``, letting users suppress built-in
        objectives via ``disable_objective``.

        Args:
            expr: Solver expression to optimize. May also be a list of
                expressions; each is registered as a separate Objective with
                the same metadata.
            sense: ``"min"`` to minimize (default) or ``"max"`` to maximize.
            tier: Lexicographic priority. Lower tier = higher priority.
            weight: Within-tier multiplier when summing.
            name: Optional identifier for debugging.
            last: Comes after every objective without this mark, whatever
                its tier.
        """
        if name and name in self._disabled_objectives:
            return
        if isinstance(expr, list):
            for i, e in enumerate(expr):
                item_name = f"{name}[{i}]" if name else None
                if item_name and item_name in self._disabled_objectives:
                    continue
                self._objectives.append(
                    Objective(
                        expr=e,
                        sense=sense,
                        tier=tier,
                        weight=weight,
                        name=item_name,
                        last=last,
                    )
                )
        else:
            self._objectives.append(
                Objective(
                    expr=expr,
                    sense=sense,
                    tier=tier,
                    weight=weight,
                    name=name,
                    last=last,
                )
            )

    def _cache_config(self, config: Dict) -> Dict:
        """Cache an owned configuration snapshot and return the caller's record."""
        self._last_config = copy.deepcopy(config)
        return config

    def disable_objective(self, name: str) -> None:
        """Suppress a built-in objective by name on subsequent solves.

        Components register their default objectives with stable names
        (e.g. ``"hmc7044.r2_min"``); calling this method causes future
        ``_add_objective`` calls with that name to be ignored. Already-
        registered objectives are also removed, and an initialized system
        solves without them.

        Args:
            name: The ``name`` field of the Objective to suppress.
        """
        self._disabled_objectives.add(name)
        self._objectives = [o for o in self._objectives if o.name != name]

    def _reset_config(self) -> None:
        """Reset runtime configuration from the component's class template."""
        self.config = copy.deepcopy(getattr(type(self), "config", {}))

    def __init__(
        self, model: Union[GEKKO, CpoModel] = None, solver: str = None
    ) -> None:
        """Initalize clocking model.

        When usings the clocking models standalone, typically for
        validation flows, a solver model is created internally.
        For system level work, a shared model is passed.

        Args:
            model (GEKKO,CpoModel): Solver model
            solver (str): Solver name (gekko or CPLEX)

        Raises:
            Exception: If solver is not valid
        """
        self._last_config = None
        self._diagram_theme = "dark"
        self.config: Dict = {}
        self._reset_config()
        self._objectives: List[Objective] = []
        self._disabled_objectives: set = set()
        self._solution = None
        self.configs = []  # type: List[dict]
        if hasattr(self, "_init_diagram"):
            self._init_diagram()
        if solver:
            self.solver = solver
        if self.solver == "gekko":
            if model:
                assert isinstance(model, GEKKO), (
                    "Input model must be of type gekko.GEKKO"
                )
            else:
                model = GEKKO(remote=False)
        elif self.solver == "CPLEX":
            if model:
                assert isinstance(model, CpoModel), (
                    "Input model must be of type docplex.cp.model.CpoModel"
                )
            else:
                model = CpoModel()
        else:
            raise Exception(f"Unknown solver {self.solver}")
        self.model = model
