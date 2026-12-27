"""Bundle of inter-component clock expressions returned by ``system.initialize()``."""

import math
from dataclasses import dataclass, field
from numbers import Real
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from adijif.gekko_trans import RATE_TOLERANCE


class _EqualityConflict(ValueError):
    """A second, different equality for a clock that already has one.

    Raised as a plain ``ValueError`` to the caller of ``constrain``. The
    system reads the parts to word the error for a constraint dict.

    Attributes:
        statement: What contradicts what, without advice.
        existing: Record of the equality the clock already has.
    """

    def __init__(
        self, statement: str, advice: str, existing: "ClockConstraint"
    ) -> None:
        """Build the error from its statement and advice.

        Args:
            statement: What contradicts what.
            advice: What the caller of ``constrain`` can do about it.
            existing: Record of the equality the clock already has.
        """
        super().__init__(f"{statement} {advice}")
        self.statement = statement
        self.existing = existing


@dataclass(eq=False)
class ClockConstraint:
    """One constraint added to a clock through :class:`ClocksBundle`.

    The system keeps these records so that a constraint can be checked
    against the rates a solve returns, compared with later constraints on
    the same clock, and, when it is persistent, added again after the
    solver model is rebuilt.

    Attributes:
        name: Clock name (a key of the bundle).
        kind: ``"equal_to"``, ``"min"``, ``"max"`` or ``"choices"``.
        value: Rate in hertz, the name of another clock (``equal_to``
            only), a list of rates (``choices``), or a solver expression.
        persistent: Add the constraint again after a model reset. Off
            unless asked for: the constraint goes with the model.
        applied: Solver objects that carry the constraint in the current
            model. Empty when the constraint is not in a model.
    """

    name: str
    kind: str
    value: Any
    persistent: bool = False
    applied: List[Any] = field(default_factory=list, repr=False)

    @property
    def is_numeric(self) -> bool:
        """True when the value is a plain rate or a list of plain rates."""
        if self.kind == "choices":
            return True
        return _is_number(self.value)

    @property
    def is_model_bound(self) -> bool:
        """True when the value is an expression of one solver model."""
        return not self.is_numeric and not isinstance(self.value, str)


def _is_number(value: Any) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool)


class ClocksBundle(dict):
    """Inter-component clock expressions returned by ``system.initialize()``.

    Maps a clock name to the solver expression representing the rate of a clock
    that flows between two high-level components in the system (clock chip to
    converter, clock chip to FPGA, clock chip to inline / sysref PLL, etc.).

    ``ClocksBundle`` is a regular ``dict``: ``clocks[name]`` returns the raw
    solver expression, ``for k in clocks`` iterates clock names, and
    ``dict()``-consuming code keeps working. ``constrain()`` is provided as a
    convenience that hides the solver-backend differences.

    Canonical clock names (created by ``system.initialize()``):

    - ``{converter}_ref_clk`` -- clock chip to converter device clock.
    - ``{converter}_ref_clk_from_ext_pll`` -- inline PLL output to converter
      (when ``add_pll_inline`` is used).
    - ``{converter}_sysref`` -- sysref to converter, only if its
      ``sysref_source`` is ``"clock"``.
    - ``{converter}_fpga_ref_clk`` -- clock chip to FPGA reference clock.
    - ``{converter}_fpga_device_clk`` -- clock chip to FPGA device clock,
      unless ``fpga.device_clock_source`` of the link leaves out
      ``"external"``.
    - ``fpga_sysref`` -- sysref to FPGA, only if ``fpga.request_sysref`` is
      set or a sysref PLL was added for the FPGA alone.
    - ``{pll}_ref_clk`` -- clock chip to inline / sysref PLL reference.
    - ``{pll}_bsync_reference`` -- clock chip to sysref PLL BSYNC reference.

    For nested converters (MxFE / transceivers) the converter name is replaced
    by the nested channel name (e.g. ``adc_sysref``, ``dac_fpga_ref_clk``).

    A solve reports the FPGA clocks under the names the clock chip uses,
    ``{fpga}_{converter}_ref_clk``, ``{fpga}_{converter}_device_clk``
    (e.g. ``zcu102_adc_ref_clk``) and ``{fpga}_sysref``. Those names are accepted wherever a clock
    name is; :meth:`solution_name` gives the reported name of a clock.

    Every solve checks the returned rates against the constraints added
    with :meth:`constrain`. A constraint lasts as long as the solver model,
    so a model reset drops it; one added with ``persistent=True`` belongs to
    the system and is added again when the model is rebuilt. When the
    system rebuilds the model because an FPGA or clock chip setting
    changed, every constraint is added again, persistent or not.

    A bundle belongs to the model it was made for. Once the system has
    discarded that model, :meth:`constrain` on the old bundle raises:
    call ``initialize()`` again for the bundle of the current model.

    Example:
        clocks = sys.initialize()
        clocks.constrain("AD9680_fpga_ref_clk", range=(250e6, 350e6))
        clocks.constrain("AD9680_sysref", equal_to=7.8125e6)
        cfg = sys.do_solve()
    """

    def __init__(
        self,
        items: dict,
        owner: Any,
        solution_names: Optional[Dict[str, str]] = None,
    ) -> None:
        """Wrap a dict of clock expressions with constraint helpers.

        Args:
            items: Mapping of clock name to solver expression.
            owner: System instance that owns the solver model. Used to
                forward constraints to the active solver via
                ``owner.clock._add_equation``.
            solution_names: Mapping of clock name to the name the same
                clock has in a solution's ``output_clocks``, for the clocks
                where the two differ.
        """
        super().__init__(items)
        self._owner = owner
        self._model = owner.model
        self._solution_names: Dict[str, str] = dict(solution_names or {})
        self._aliases: Dict[str, str] = {
            reported: name
            for name, reported in self._solution_names.items()
            if reported not in self
        }

    def resolve_name(self, name: str) -> str:
        """Return the bundle key for a clock name or a solution name.

        Args:
            name: Clock name of this bundle, or the name the clock has in a
                solution's ``output_clocks``.

        Returns:
            str: The key of the clock in this bundle.

        Raises:
            KeyError: ``name`` is neither.
        """
        if name in self:
            return name
        if name in self._aliases:
            return self._aliases[name]
        raise KeyError(self._unknown_message(name))

    def solution_name(self, name: str) -> str:
        """Return the name a clock has in a solution's ``output_clocks``.

        Args:
            name: Clock name of this bundle, or already a solution name.

        Returns:
            str: Key of the clock in ``output_clocks`` of a solved system.
        """
        key = self.resolve_name(name)
        return self._solution_names.get(key, key)

    def valid_names(self) -> List[str]:
        """List every name a clock of this bundle can be addressed by.

        Returns:
            List[str]: Bundle keys followed by the solution names that
            differ from them, each group sorted.
        """
        return sorted(self.keys()) + sorted(self._aliases)

    def _resolve(self, value: Any) -> Any:
        """Resolve ``value`` to a solver expression or scalar.

        Strings are looked up as another clock name in this bundle so users
        can express equality between two clocks without grabbing the
        expression themselves.

        Args:
            value: Scalar, solver expression, or name of another clock.

        Returns:
            The solver expression / scalar to use in a constraint.

        Raises:
            KeyError: If ``value`` is a string that is not a clock name.
        """
        if isinstance(value, str):
            return self[self.resolve_name(value)]
        return value

    def _unknown_message(self, name: str) -> str:
        message = (
            f"Unknown clock name '{name}'. "
            f"Available clocks: {sorted(self.keys())}"
        )
        if self._aliases:
            message += f". Names used in solutions: {sorted(self._aliases)}"
        return message

    def _records(self) -> List[ClockConstraint]:
        """Constraint records of the owning system."""
        return self._owner._clock_constraints

    def _check_current(self) -> None:
        """Refuse to change the constraints through an outdated bundle.

        The clocks of this bundle are expressions of one solver model. In
        another model they are variables nothing ties to the clock chip,
        and a solve with them ends in an unrelated error.

        Raises:
            RuntimeError: The system has discarded the model this bundle
                was made for.
        """
        if self._owner.model is not self._model:
            raise RuntimeError(
                "This ClocksBundle belongs to a solver model the system "
                "has discarded: the model was reset, a PLL was added, or "
                "a converter, FPGA or clock chip setting changed since "
                "initialize() "
                "returned the bundle. Constraints cannot be changed "
                "through it. Call initialize() on the system for the "
                "bundle of the current model, or pass a constrain "
                "callback to solve(), which is handed the current one."
            )

    def _add_to_model(self, record: ClockConstraint) -> None:
        """Add the constraint of ``record`` to the current solver model.

        Args:
            record: Constraint to add. Its ``applied`` list is replaced by
                the solver objects that now carry it.

        Raises:
            ValueError: The rate of the clock is known without a solver and
                does not meet the constraint.
        """
        expr = self[record.name]
        model = self._owner.model
        if _is_number(expr) and self._check_known(record, expr):
            record.applied = []
            return
        if record.kind == "choices":
            from docplex.cp.modeler import logical_or  # noqa: PLC0415

            constraint = logical_or(*[expr == c for c in record.value])
            model.add(constraint)
            record.applied = [constraint]
            return
        if record.kind == "equal_to":
            constraint = expr == self._resolve(record.value)
        elif record.kind == "min":
            constraint = expr >= record.value
        else:
            constraint = expr <= record.value
        if self._owner.solver == "gekko":
            before = len(model._equations)
            self._owner.clock._add_equation(constraint)
            record.applied = model._equations[before:]
        else:
            self._owner.clock._add_equation(constraint)
            record.applied = [constraint]

    def _check_known(self, record: ClockConstraint, rate: float) -> bool:
        """Check a constraint on a clock whose rate is no expression.

        A clock from outside has a rate that is given, and so does an
        output of a chip whose dividers are all fixed. There is nothing to
        tell the solver then.

        Args:
            record: Constraint on the clock.
            rate: Rate of the clock in hertz.

        Returns:
            bool: False when the constraint compares the clock with an
            expression, which only the solver can check.

        Raises:
            ValueError: The rate does not meet the constraint.
        """
        value = self._resolve(record.value)
        wanted = list(value) if record.kind == "choices" else [value]
        if not all(_is_number(item) for item in wanted):
            return False
        same = any(
            math.isclose(rate, item, rel_tol=RATE_TOLERANCE) for item in wanted
        )
        beyond = (record.kind == "min" and rate > wanted[0]) or (
            record.kind == "max" and rate < wanted[0]
        )
        if not same and not beyond:
            raise ValueError(
                f"Clock '{record.name}' has a rate of {rate} Hz that no "
                f"solver changes, and the constraint {record.kind}="
                f"{record.value!r} asks for another one"
            )
        return True

    def _remove_from_model(self, record: ClockConstraint) -> None:
        """Take the constraint of ``record`` out of the current model.

        Args:
            record: Constraint to remove. Its ``applied`` list is emptied.
        """
        model = self._owner.model
        if self._owner.solver == "gekko":
            gone = {id(eq) for eq in record.applied}
            model._equations[:] = [
                eq for eq in model._equations if id(eq) not in gone
            ]
        else:
            if record.applied:
                model.remove(record.applied)
        record.applied = []

    def _restore(self) -> None:
        """Add the system's persistent constraints to a rebuilt model.

        Raises:
            KeyError: A persistent constraint names a clock that the system
                no longer has.
        """
        for record in self._records():
            names = [record.name]
            if isinstance(record.value, str):
                names.append(record.value)
            for name in names:
                if name not in self:
                    raise KeyError(
                        f"Clock constraint {record.kind} on '{record.name}' "
                        f"refers to clock '{name}', which this system no "
                        f"longer has. Available clocks: {sorted(self.keys())}"
                        ". Call clear_clock_constraints() on the system to "
                        "drop the stored constraints."
                    )
            self._add_to_model(record)

    def clear_constraints(self) -> None:
        """Remove every constraint added through this bundle.

        Raises:
            RuntimeError: The system has discarded the solver model this
                bundle was made for.
        """
        self._check_current()
        records = self._records()
        for record in records:
            self._remove_from_model(record)
        del records[:]

    def constrain(
        self,
        name: str,
        *,
        equal_to: Any = None,
        min: Optional[Union[int, float]] = None,
        max: Optional[Union[int, float]] = None,
        range: Optional[Tuple[Union[int, float], Union[int, float]]] = None,
        choices: Optional[Iterable[Union[int, float]]] = None,
        replace: bool = False,
        persistent: bool = False,
    ) -> None:
        """Add a constraint on an inter-component clock.

        Pass ``range=(lo, hi)`` as sugar for ``min=lo, max=hi``. Bounds and
        ``equal_to`` may be combined (e.g. ``min=`` plus ``max=``); ``choices``
        and ``equal_to`` are mutually exclusive with bounds.

        A constraint that the clock already has is accepted and adds
        nothing, so the same calls can be made again. A clock can hold one
        numeric equality: asking for a different rate is an error unless
        ``replace=True``. Two different equalities on one clock can never be
        met, and the CPLEX engine does not always report that: it can return
        a solution that meets only one of them.

        Args:
            name: Clock name. Must be a key in this bundle, or the name the
                clock has in a solution's ``output_clocks``.
            equal_to: Force the clock equal to a scalar, another solver
                expression, or another clock by name.
            min: Lower bound on the clock rate.
            max: Upper bound on the clock rate.
            range: ``(lo, hi)`` tuple; equivalent to ``min=lo, max=hi``.
            choices: Iterable of allowed exact rates. Currently CPLEX only.
            replace: Remove every constraint added earlier on this clock
                through the bundle before adding the new ones.
            persistent: Keep the constraint when the solver model is
                rebuilt (a reset, a topology or converter profile change),
                so that it has to be added only once, as a board preset
                does. By default the constraint lasts as long as the
                model, and a reset followed by other constraints starts
                from none. A rebuild after a changed FPGA setting keeps
                the constraint either way.
                Persistent constraints add up over resets until
                ``replace=True`` or ``clear_clock_constraints()`` on the
                system removes them. Repeating a recorded constraint with
                ``persistent=True`` makes it persistent. A constraint whose
                ``equal_to`` is a solver expression belongs to one model
                and is never kept.

        Raises:
            KeyError: ``name`` is not in this bundle.
            ValueError: No constraint kwarg was given, ``range`` was passed
                together with ``min`` / ``max``, or the clock already has a
                different numeric equality and ``replace`` is not set.
            NotImplementedError: ``choices`` was passed with a non-CPLEX
                solver backend.
            RuntimeError: The system has discarded the solver model this
                bundle was made for.
        """
        self._check_current()
        name = self.resolve_name(name)

        if range is not None:
            if min is not None or max is not None:
                raise ValueError(
                    "Pass either range=(lo, hi) or min=/max=, not both"
                )
            min, max = range[0], range[1]

        new: List[ClockConstraint] = []
        if equal_to is not None:
            if isinstance(equal_to, str):
                equal_to = self.resolve_name(equal_to)
            new.append(ClockConstraint(name, "equal_to", equal_to))
        if min is not None:
            new.append(ClockConstraint(name, "min", min))
        if max is not None:
            new.append(ClockConstraint(name, "max", max))
        if choices is not None:
            choices_list: List[Union[int, float]] = list(choices)
            if not choices_list:
                raise ValueError("choices must be a non-empty iterable")
            if self._owner.solver != "CPLEX":
                raise NotImplementedError(
                    "constrain(..., choices=...) currently requires the "
                    "CPLEX solver. Use range=/equal_to= with GEKKO."
                )
            new.append(ClockConstraint(name, "choices", choices_list))

        if not new:
            raise ValueError(
                "constrain() requires at least one of "
                "equal_to=, min=, max=, range=, or choices="
            )

        records = self._records()
        if replace:
            for record in [r for r in records if r.name == name]:
                self._remove_from_model(record)
                records.remove(record)
        else:
            fresh = []
            for record in new:
                existing = self._existing(record)
                if existing is None:
                    fresh.append(record)
                elif persistent:
                    existing.persistent = True
            new = fresh

        for record in new:
            record.persistent = persistent and not record.is_model_bound
            self._add_to_model(record)
            records.append(record)

    def _existing(self, new: ClockConstraint) -> Optional[ClockConstraint]:
        """Find a recorded constraint that already says what ``new`` says.

        Adding the same constraint twice, for example by running a preset or
        a ``constrain`` callback again, must not stack copies of it.

        Args:
            new: Constraint about to be added.

        Returns:
            Optional[ClockConstraint]: The recorded constraint with the same
            clock, kind and value, or None when ``new`` is not recorded yet.

        Raises:
            ValueError: ``new`` is a numeric equality and the clock already
                has a different one.
        """
        if new.is_model_bound:
            return None
        for record in self._records():
            if (
                record.name != new.name
                or record.kind != new.kind
                or record.is_model_bound
            ):
                continue
            if isinstance(new.value, str) or isinstance(record.value, str):
                if new.value == record.value:
                    return record
                continue
            if new.kind == "choices":
                if sorted(map(float, new.value)) == sorted(
                    map(float, record.value)
                ):
                    return record
                continue
            if float(record.value) == float(new.value):
                return record
            if new.kind == "equal_to":
                raise _EqualityConflict(
                    f"Clock '{new.name}' is already constrained equal to "
                    f"{float(record.value)} Hz; a second equality to "
                    f"{float(new.value)} Hz can never be met.",
                    "Pass replace=True to constrain() to replace the "
                    "earlier constraint.",
                    record,
                )
        return None
