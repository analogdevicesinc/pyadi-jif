"""System level interface for manage clocks across all devices."""

import os
import shutil  # noqa: F401
import warnings
from collections import Counter
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Optional,
    Tuple,
    Union,
)

if TYPE_CHECKING:
    from adijif.fpgas.xilinx.xgt_wizard import XgtWizardConfig
    from adijif.jif_dt import JifDtContract

import numpy as np

import adijif.solvers as solvers
from adijif.clocks.clock import clock as clockc
from adijif.common import _freeze_setting
from adijif.converters.converter import converter as convc
from adijif.optimization import (
    Objective,
    apply_objectives,
    collect_objectives,
    remove_objectives,
    settle_last_objectives,
)
from adijif.plls.pll import pll as pllc
from adijif.registry import get_component_class
from adijif.sys.clocks_bundle import (
    ClockConstraint,
    ClocksBundle,
    _EqualityConflict,
    _is_number,
)
from adijif.sys.s_plls import SystemPLL
from adijif.sys.verification import (
    DEFAULT_CHECKS,
    SolutionCheck,
    SolutionVerificationError,
    Violation,
    sysref_above_the_limit,
)
from adijif.system_draw import system_draw as system_draw
from adijif.types import arb_source as arb_sourcec
from adijif.types import range as rangec


class system(SystemPLL, system_draw):
    """System Manager Class.

    Manage requirements from all system components and feed into clock rate
    generation algorithms

    All converters shared a common sysref. This requires that all
        converters have the same multiframe clock (LMFC)
    """

    use_common_sysref = False

    enable_converter_clocks = True
    enable_fpga_clocks = True

    Debug_Solver = False
    solver = "CPLEX"
    _solution = None

    strict_clock_constraints = False
    """Raise when a clock-constraint dict passed to :meth:`solve` or
    :meth:`initialize` holds a key that names no clock or a value that is
    not a rate. Off by default: such entries are reported with ``print`` and
    skipped. When on, the names a solution uses for the FPGA clocks (e.g.
    ``zcu102_adc_ref_clk``) are accepted as well, so the ``output_clocks`` of
    an earlier solve can be passed back in."""

    _plls = []
    _initialized = False
    _last_clocks: Optional[ClocksBundle] = None

    @property
    def plls(self) -> List[pllc]:
        """External PLLs used to drive converters.

        Returns:
            List: List of PLL objects
        """
        return self._plls

    def add_objective(
        self,
        expr,
        *,
        sense: str = "min",
        tier: int = 0,
        weight: float = 1.0,
        name: str = None,
    ) -> None:
        """Register a system-level optimization objective.

        Layered on top of the built-in objectives that components register
        during ``initialize``. Persists across re-solves of one solver
        model. It counts from the next solve on, also when the system is
        initialized or was solved before.

        An objective registered before the model is built (a constant, a
        variable of your own) stays with the system and goes into every
        model it builds. One registered on an initialized system is made
        of variables of that model, such as ``sys.clock.config`` entries
        or the clocks of the bundle, and lasts as long as the model: when
        the model is built again it is dropped and has to be registered
        again after ``initialize()``. A rebuild the system starts on its
        own (a changed FPGA setting or converter profile, an added PLL)
        says so in a ``UserWarning`` that names the objective;
        ``_model_reset()`` drops it without one.

        Args:
            expr: Solver expression to optimize.
            sense: ``"min"`` or ``"max"``.
            tier: Lexicographic priority. Lower tier = higher priority.
                A built-in objective with the same tier is summed with
                yours; most have tier 1, see :meth:`list_objectives`. The
                one for the highest SYSREF of an AD9528 comes after all of
                yours, whatever their tiers. Set ``sys.clock.sysref`` where
                the rate matters: the solver works with floats and can miss
                the highest one that yours leave open.
            weight: Within-tier multiplier when summing.
            name: Optional debug identifier.
        """
        objective = Objective(
            expr=expr, sense=sense, tier=tier, weight=weight, name=name
        )
        self._user_objectives.append(objective)
        if self._initialized:
            self._model_objectives.append(objective)

    def _apply_objectives(self) -> None:
        """Bring the objective in the solver model up to date.

        A model has one objective, made of all that are registered. The
        build writes the ones there are, and every solve calls this again
        right before the engine runs: one that was added or disabled in
        between replaces it. Without a change the model stays as it is,
        and with it the solution of a system without objectives of a user.
        """
        wanted = [
            (item.expr, (item.sense, item.last, item.tier, item.weight))
            for item in collect_objectives(self)
        ]
        # Solver expressions make an equation of ==, so compare identities
        if len(wanted) == len(self._applied_objectives) and all(
            expr is old_expr and rest == old_rest
            for (expr, rest), (old_expr, old_rest) in zip(
                wanted, self._applied_objectives, strict=True
            )
        ):
            return
        remove_objectives(self.model, self.solver, self._objective_in_model)
        self._applied_objectives, self._objective_in_model = [], None
        self._objective_in_model = apply_objectives(
            self.model, self.solver, collect_objectives(self)
        )
        self._applied_objectives = wanted

    def list_objectives(self) -> List[Objective]:
        """Return all currently-registered objectives across components.

        Useful for debugging which optimizations are active before solving.
        Must be called after ``initialize`` (so components have populated
        their ``_objectives`` lists).

        Returns:
            List of Objective instances with ``component`` set to the
            originating class name (or ``"user"`` for system-level).
        """
        return collect_objectives(self)

    def add_pll_inline(
        self, pll_name: str, clk: Union[clockc, int, float], cnv: convc
    ) -> None:
        """Add External PLL to system between clock chip and converter.

        Args:
            pll_name (str): Name of PLL class, or ``"external_clock"`` for
                a clock from outside the board
            clk (clockc, int, float): Clock chip that makes the reference
                of the PLL, or the rate of the reference in hertz. For
                ``"external_clock"`` the rate of the clock itself.
            cnv (convc): Converter of the system that the PLL clocks. A part
                with several links as a whole: they share its clock.

        Raises:
            ValueError: ``cnv`` is no converter of this system.
        """
        pll_class = get_component_class("pll", pll_name)
        pll_class._check_reference(clk)
        self._check_converter_of_the_system(cnv)
        self._prepare_topology_change()
        pll = pll_class(self.model, solver=self.solver)
        self._plls.append(pll)
        pll._connected_to_output = cnv.name
        pll._converter_name = cnv.name
        pll._ref = clk

    def _check_converter_of_the_system(self, cnv: convc) -> None:
        """Refuse a PLL for an object that is no converter of the system.

        The output of a PLL is found by the name of the converter or its
        links, so the PLL would clock nothing, or a converter that only has
        the same name.

        Args:
            cnv (convc): Converter a PLL is added for.

        Raises:
            ValueError: It is a link of a part with several, or no
                converter of this system.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        if any(cnv is conv for conv in converters):
            return
        name = getattr(cnv, "name", repr(cnv))
        for conv in converters:
            if any(cnv is link for _, link in self._links_of(conv)):
                raise ValueError(
                    f"{name} is a link of {conv.name}, and the PLL is for "
                    "all links of the part. Give the converter itself"
                )
        raise ValueError(
            f"{name} is not a converter of this system. Its converters are: "
            + ", ".join(conv.name for conv in converters)
        )

    def _check_plls_have_their_converter(self) -> None:
        """Check that the converter of every external PLL is still there.

        A PLL goes with the name of the converter or its links, so another
        part of the same name can take the place of the first. So can one
        with no other links, for a SYSREF PLL. Any other would be left
        without the PLL.

        Raises:
            ValueError: No converter of the system can have the output of a
                PLL that was added for one.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        for pll in [*self._plls, *self._plls_sysref]:
            if pll in self._plls:
                missing = pll._connected_to_output not in [
                    conv.name for conv in converters
                ]
            else:
                missing = pll._feeds_converter and not any(
                    conv.name == pll._converter_name
                    or {name for name, _ in self._links_of(conv)}
                    <= set(pll._connected_to_output)
                    for conv in converters
                )
            if missing:
                raise ValueError(
                    f"The PLL {pll.name} was added for the converter "
                    f"{pll._converter_name}, which is not a converter of this "
                    "system any more. Its converters are: "
                    + ", ".join(conv.name for conv in converters)
                    + ". Make a new system for another part, or replace a "
                    "converter before you add the PLL"
                )

    def _prepare_topology_change(self) -> None:
        """Discard cached wiring before changing an initialized topology."""
        if self._initialized:
            self._model_reset(reason="a PLL was added")

    def _new_solver_model(self) -> Any:
        """Create an empty model for the configured solver backend."""
        if self.solver == "gekko":
            if not solvers.gekko_solver:
                raise Exception("GEKKO Solver not installed")
            return solvers.GEKKO(remote=False)
        elif self.solver == "CPLEX":
            if not solvers.cplex_solver:
                raise Exception("CPLEX Solver not installed")
            return solvers.CpoModel()
        else:
            raise Exception(f"Unknown solver {self.solver}")

    def _rebind_component(self, component) -> None:
        """Bind a component hierarchy to the new, unsolved model."""
        component.model = self.model
        component._reset_config()
        component._solution = None
        component._last_config = None
        component.configs = []
        for name in getattr(component, "_nested", []) or []:
            self._rebind_component(getattr(component, name))

    def _model_reset(
        self,
        reason: Optional[str] = None,
        keep_clock_constraints: bool = False,
    ) -> None:
        """Rebuild solver state while preserving the configured topology.

        Called without arguments this is the reset a caller asks for: the
        clock constraints that were not added as persistent go with the
        model, so that other constraints can be added to the next one.

        The objectives that :meth:`add_objective` took on the initialized
        system always go with the model: they are made of its variables.

        Args:
            reason: Why the system starts a new model on its own, for the
                warning about what cannot follow to it. Leave it out for a
                reset the caller asked for, which drops without a word.
            keep_clock_constraints: Keep every clock constraint for the
                next model, not only the persistent ones. A constraint
                whose value is a solver expression belongs to the model
                that is discarded and is dropped all the same.
        """
        self.model = self._new_solver_model()
        self._applied_objectives, self._objective_in_model = [], None
        components = [self.clock, self.fpga]
        components.extend(
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        components.extend(self._plls)
        components.extend(self._plls_sysref)
        for component in components:
            self._rebind_component(component)

        self._solution = None
        self._initialized = False
        self._last_clocks = None
        # A clock constraint goes with the model unless it was added as
        # persistent: those belong to the system and move to the next model.
        # When the system rebuilds on its own, all that can move do.
        kept, lost = [], []
        for record in self._clock_constraints:
            if record.persistent or (
                keep_clock_constraints and not record.is_model_bound
            ):
                kept.append(record)
            elif keep_clock_constraints:
                lost.append(record)
        self._clock_constraints = kept
        for record in kept:
            record.applied = []
        # An objective taken on the initialized model is an expression of
        # its variables. In the next model those are strangers: the solve
        # returns values for them that get_config reads as its own.
        dropped = self._model_objectives
        self._model_objectives = []
        self._user_objectives = [
            objective
            for objective in self._user_objectives
            if not any(objective is other for other in dropped)
        ]
        if dropped and reason:
            warnings.warn(
                f"The solver model is built again ({reason}). "
                + f"{len(dropped)} objective(s) that add_objective() took "
                + "on the initialized system are made of variables of the "
                + "old model and are dropped: "
                + ", ".join(o.name or "(no name)" for o in dropped)
                + ". Add them again after initialize().",
                stacklevel=4,
            )
        if lost:
            warnings.warn(
                "The solver model is built again"
                + (f" ({reason}). " if reason else ". ")
                + f"{len(lost)} clock constraint(s) are not in the new "
                + "model, because their value is a solver expression of "
                + "the old one: "
                + ", ".join(f"{r.kind} on '{r.name}'" for r in lost)
                + ". Add them again through the bundle initialize() "
                + "returns now, unless a constrain callback of this "
                + "solve() does.",
                stacklevel=4,
            )

    def clear_clock_constraints(self) -> None:
        """Remove every clock constraint added through a clocks bundle.

        Covers constraints added with :meth:`ClocksBundle.constrain` and
        the ones passed as ``out_clock_constraints``. Constraints written
        to ``self.model`` directly are not tracked and stay.
        """
        if self._last_clocks is not None:
            self._last_clocks.clear_constraints()
        self._clock_constraints = []

    def verify_solution(self, config: Dict) -> None:
        """Check a solved configuration against the rules it has to obey.

        Runs every check in ``solution_checks`` on the values in
        ``config``. :meth:`do_solve` calls this on each result, because the
        CPLEX engine can return a solution for a model that holds two
        contradicting equalities on one clock. Set ``solution_checks`` to an
        empty list to skip the checks, or append a callable
        ``check(system, config) -> List[Violation]`` to add one.

        Args:
            config: Configuration as returned by :meth:`solve`.

        Raises:
            SolutionVerificationError: A returned value breaks a rule. The
                message names each clock with the expected and the returned
                rate.
        """
        violations: List[Violation] = []
        for check in self.solution_checks:
            violations.extend(check(self, config))
        if violations:
            raise SolutionVerificationError(violations)

    def __init__(
        self,
        conv: Union[str, List[str]],
        clk: str,
        fpga: str,
        vcxo: Union[int, float, rangec, arb_sourcec, None],
        solver: str = None,
    ) -> None:
        """Initialize system interface and manage all clocking aspects.

        Args:
            conv (str): Name of converter class
            clk (str): Name of Clock chip class
            fpga (str): Name of FPGA class
            vcxo (int,float,rangec,arb_sourcec): Fixed VCXO value, range, or
                arb_source. ``None`` for a ``fixed_clock`` only
            solver (str): Solver name (gekko, cplex)

        Raises:
            Exception: Unknown solver
            Exception: GEKKO Solver not installed
            Exception: arb_source requires CPLEX solver
        """
        if solver:
            self.solver = solver
        self.model = self._new_solver_model()
        self.vcxo = vcxo
        self._plls = []
        self._plls_sysref = []
        self._initialized = False
        self._last_clocks = None
        self._user_objectives: List[Objective] = []
        # The ones of _user_objectives that belong to the current model
        self._model_objectives: List[Objective] = []
        # Expression and settings of every objective in the current model,
        # and the one objective the solver has of them
        self._applied_objectives: List[Tuple[Any, tuple]] = []
        self._objective_in_model: Any = None
        self._clock_constraints: List[ClockConstraint] = []
        self._clock_solution_names: Dict[str, str] = {}
        self.solution_checks: List[SolutionCheck] = list(DEFAULT_CHECKS)

        # Validate arb_source compatibility with solver
        if isinstance(vcxo, arb_sourcec) and self.solver == "gekko":
            raise Exception(
                "arb_source type requires CPLEX solver. "
                "Either use solver='CPLEX' or use adijif.types.range "
                "for discrete values."
            )

        # FIXME: Do checks

        self.converter: Union[convc, List[convc]] = []
        if isinstance(conv, list):
            for c in conv:
                converter_class = get_component_class("converter", c)
                self.converter.append(
                    converter_class(self.model, solver=self.solver)
                )
        else:
            converter_class = get_component_class("converter", conv)
            self.converter: convc = converter_class(
                self.model, solver=self.solver
            )
        self.clock = get_component_class("clock", clk)(
            self.model, solver=self.solver
        )
        self.fpga = get_component_class("fpga", fpga)(
            self.model, solver=self.solver
        )
        self.vcxo = vcxo

        # TODO: Add these constraints to solver options
        self.configs_to_find = 1
        self.sysref_sample_clock_ratio = 16
        self.sysref_min_div = 4
        self.sysref_max_div = 2**14

        # self.solver_options = [
        #     "minlp_maximum_iterations 1000",  # minlp iterations with integer solution
        #     "minlp_max_iter_with_int_sol 100",  # treat minlp as nlp
        #     "minlp_as_nlp 0",  # nlp sub-problem max iterations
        #     "nlp_maximum_iterations 5000",  # 1 = depth first, 2 = breadth first
        #     "minlp_branch_method 1",  # maximum deviation from whole number
        #     "minlp_integer_tol 0.05",  # covergence tolerance
        #     "minlp_gap_tol 0.01",
        # ]
        self.solver_options = [
            "minlp_maximum_iterations 10000",  # minlp iterations with integer solution
            "minlp_max_iter_with_int_sol 100",  # treat minlp as nlp
            "minlp_as_nlp 0",  # nlp sub-problem max iterations
            "nlp_maximum_iterations 500",  # 1 = depth first, 2 = breadth first
            "minlp_branch_method 1",  # maximum deviation from whole number
            "minlp_integer_tol 0",  # covergence tolerance 0.000001
            "minlp_gap_tol 0.1",
        ]
        # self.solver_options = [
        #     "minlp_maximum_iterations 1000",  # minlp iterations with integer solution
        # ]

    def __del__(self) -> None:
        """Deconstructor: Cleanup system by clearing all leaf objects."""
        self.fpga = []
        converter = getattr(self, "converter", None)
        if isinstance(converter, list):
            converter.clear()
        self.converter = []
        self.clock = []

    def _get_configs(self) -> Dict:
        """Collect extracted configurations from all components in system from solver.

        Returns:
            Dict: Dictionary containing all clocking configurations of all components
        """
        cfg = {"clock": self.clock.get_config(self._solution), "converter": []}

        c = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        nested = sum(bool(conv._nested) for conv in c)
        for conv in c:
            if conv._nested:
                names = conv._nested
                section = conv.get_config(self._solution)  # type: ignore
                # One part with several links has the plain key
                cfg[
                    "converter" if nested == 1 else f"converter_{conv.name}"
                ] = section
                for name in names:
                    clk_ref = cfg["clock"]["output_clocks"][
                        f"{self.fpga.name}_{name}_ref_clk"
                    ]["rate"]
                    cfg["fpga_" + name] = self.fpga.get_config(
                        solution=self._solution,
                        converter=getattr(conv, name),
                        fpga_ref=clk_ref,
                    )
                    cfg["jesd_" + name] = getattr(conv, name).get_jesd_config(
                        self._solution
                    )
                    if getattr(conv, name).datapath:
                        cfg["datapath_" + name] = getattr(
                            conv, name
                        ).datapath.get_config()
            else:
                clk_ref = cfg["clock"]["output_clocks"][
                    f"{self.fpga.name}_{conv.name}_ref_clk"
                ]["rate"]
                cfg["fpga_" + conv.name] = self.fpga.get_config(
                    solution=self._solution, converter=conv, fpga_ref=clk_ref
                )
                cfg["converter_" + conv.name] = conv.get_config(self._solution)
                cfg["jesd_" + conv.name] = conv.get_jesd_config(self._solution)
                if conv.datapath and conv._states_datapath:
                    cfg["datapath_" + conv.name] = conv.datapath.get_config()

        # Collect PLLs driving converter sampling clock configs
        for pll in self._plls:
            section = pll.get_config(self._solution)
            key = "clock_ext_pll_" + pll.name
            if key in cfg and pll._given_rates():
                # Clocks from outside have no settings to keep apart
                section["output_clocks"].update(cfg[key]["output_clocks"])
            cfg[key] = section

        # Collect PLLs driving sysref clocks configurations.
        for pll in self._plls_sysref:
            cfg["clock_ext_pll_sysref_" + pll.name] = pll.get_config(
                self._solution
            )
        return cfg

    def _filter_sysref(
        self,
        cnv_clocks: List,
        clock_names: List[str],
        convs: List[convc],
    ) -> Tuple[List, List[str]]:
        """Filter sysref clocks to remove duplicate constraints.

        Args:
            cnv_clocks (List): List of clock constraints
            clock_names (List[str]): List of clock names
            convs (List[convc]): List of converter objects

        Returns:
            List,List[str]: Touple with list of filter clocks and names

        Raises:
            Exception: Invalid shared sysref configuration
        """
        cnv_clocks_filters = []
        clock_names_filters = []
        if len(cnv_clocks) > 2 and self.use_common_sysref:
            ref = convs[0].multiframe_clock
            for conv in convs:
                if ref != conv.multiframe_clock:
                    raise Exception(
                        "SYSREF cannot be shared. "
                        + "Converters at different LMFCs."
                        + "\nSet use_common_sysref to False "
                        + "for current rates"
                    )

            for i, clk in enumerate(cnv_clocks):
                # 1,3,5,... are sysrefs. Keep first 1
                if i / 2 == int(i / 2) or i == 1:
                    cnv_clocks_filters.append(clk)
                    clock_names_filters.append(clock_names[i])
        else:
            cnv_clocks_filters = cnv_clocks
            clock_names_filters = clock_names
        return cnv_clocks_filters, clock_names_filters

    def _solve_gekko(self) -> None:
        """Call gekko solver API."""
        self._apply_objectives()
        # Set up solver
        self.model.solver_options = self.solver_options
        self.model.options.SOLVER = 1  # APOPT solver
        folder = self.model._path
        # The solve before removed it, and GEKKO only makes it once
        os.makedirs(folder, exist_ok=True)
        # self.model.options.SOLVER = 3  # 1 APOPT, 2 BPOPT, 3 IPOPT
        # self.model.options.IMODE = 5   # simultaneous estimation
        try:
            self.model.solve(disp=self.Debug_Solver, debug=True)
            self.model.cleanup()
        finally:
            if os.path.isdir(folder) and os.path.isfile(
                os.path.join(folder, "apopt.opt")
            ):
                print("DELETE: " + folder)
                # shutil.rmtree(folder)

    def _solve_cplex(self) -> None:
        """Call CPLEX solver API."""
        self._apply_objectives()
        # Set up solver
        ll = "Normal" if self.Debug_Solver else "Quiet"
        wl = 0  # WarningLevel 0-off 3-all warnings
        # self.model.export_model()

        def solve(model: Any) -> Any:  # noqa: ANN401
            return model.solve(LogVerbosity=ll, WarningLevel=wl)

        self._solution = solve(self.model)
        # self._solution.print_solution()
        if not self._solution.is_solution():
            raise Exception(
                "No solution found"
                + self._describe_given_rates()
                + self._describe_sysref_limit()
                + self._describe_missing_dividers()
                + self.clock._describe_no_solution()
            )
        self._solution = settle_last_objectives(
            self.model,
            self._objective_in_model,
            collect_objectives(self),
            self._solution,
            solve,
        )

    def _given_rates(self) -> Dict[str, Union[int, float]]:
        """Clocks of the system whose rate is given and not solved for.

        Returns:
            Dict[str, Union[int, float]]: Rate in hertz by the name the
            clock has in ``output_clocks`` of a solution.
        """
        return {
            name: rate
            for source in (self.clock, *self._plls, *self._plls_sysref)
            for name, rate in source._given_rates().items()
        }

    def _describe_given_rates(self) -> str:
        """List the clocks whose rate is given, for a failed solve.

        Returns:
            str: A sentence to append, empty when every clock is solved for.
        """
        given = self._given_rates()
        if not given:
            return ""
        return (
            ". These clocks have a rate that is given, and the solver cannot "
            "change it: "
            + ", ".join(f"{name} {rate} Hz" for name, rate in given.items())
        )

    def solve(
        self,
        out_clock_constraints: dict = None,
        constrain: Optional[Callable[[ClocksBundle], None]] = None,
    ) -> Dict:
        """Define clocking requirements and run the active solver.

        For richer constraints than equality (range bounds, rate equality
        between two clocks, allowed-value lists), pass a ``constrain`` callback
        that receives the :class:`ClocksBundle` returned by
        :meth:`initialize`. Or call :meth:`initialize` yourself, add
        constraints, then call :meth:`do_solve`.

        The solver model of the first call is kept for the next ones, with
        the constraints added to it. It is built again when a PLL was
        added, a converter profile changed or a setting of ``self.fpga``,
        a setting of a converter that lists what its model reads, such as
        the sample rate of an AD9680, the ``instances`` of a converter, or
        the ``sysref_source`` or ``sysref_ratios`` of a link changed since.
        After a changed
        setting the clock constraints are added to the new model as well,
        and one on a clock that is gone (the SYSREF or the FPGA device clock
        of a link that no longer takes it from the clock chip) raises; after
        an added PLL or a
        changed converter profile the ones that were not added as
        persistent are gone. What was written to ``self.model`` directly
        is gone with any rebuild, and a :class:`ClocksBundle` returned
        before it no longer takes constraints.

        Args:
            out_clock_constraints: Optional dict of exact target rates keyed by
                clock name (the keys exposed by :meth:`initialize`). Values may
                be a number or ``{"rate": number}``.
            constrain: Optional callback invoked with the
                :class:`ClocksBundle` after constraints have been wired but
                before the solver runs. Use it to add custom range / equality
                / OR constraints via ``clocks.constrain(...)`` or by passing
                solver expressions directly to ``self.model``.

        Returns:
            Dict: Dictionary containing all clocking configuration for all components
        """
        self._invalidate_changed_configuration()
        if not self._initialized:
            clocks = self.initialize(out_clock_constraints)
        else:
            clocks = self._last_clocks
            if out_clock_constraints:
                self._apply_out_clock_constraints(clocks, out_clock_constraints)
        if constrain is not None:
            constrain(clocks)
        return self.do_solve()

    def export_config(
        self, *, format: str, solution: Optional[Dict] = None
    ) -> Union["JifDtContract", "XgtWizardConfig"]:
        """Export a solved system through a versioned interchange contract.

        Args:
            format: Interchange format. ``"adi.jif-dt"`` produces the
                pyadi-dt handoff contract; ``"adi.xgt-wizard"`` produces
                the ADI HDL repo xgt_wizard (adi_xcvr_project) parameters.
            solution: Existing :meth:`solve` result. When omitted, solve the
                current system before exporting it.

        Returns:
            Detached :class:`adijif.jif_dt.JifDtContract` or
            :class:`adijif.fpgas.xilinx.xgt_wizard.XgtWizardConfig`
            snapshot.

        Raises:
            ValueError: If ``format`` is not a supported export format.
        """
        if format == "adi.jif-dt":
            from adijif.jif_dt import JifDtContract

            exporter = JifDtContract.from_system_solution
        elif format == "adi.xgt-wizard":
            from adijif.fpgas.xilinx.xgt_wizard import XgtWizardConfig

            exporter = XgtWizardConfig.from_system_solution
        else:
            raise ValueError(f"unsupported export format: {format}")

        solved = self.solve() if solution is None else solution
        return exporter(self, solved)

    def _apply_out_clock_constraints(
        self, clocks: ClocksBundle, out_clock_constraints: dict
    ) -> None:
        """Apply equality constraints from ``out_clock_constraints`` to clocks.

        Accepted value forms per key:
        - number (float/int): treated as a target rate.
        - dict with ``"rate"`` key: target rate.

        Unknown clock names are skipped with a printed warning. Unknown value
        types are skipped with a printed warning. This preserves the
        pre-existing behavior of the ``out_clock_constraints`` kwarg. With
        ``strict_clock_constraints`` set, both raise instead, and a key may
        also be the name a clock has in a solution's ``output_clocks``. A
        rate is then any real number (numpy scalars included, ``bool``
        excluded), bare or under ``"rate"``; without strict mode a bare
        value has to be a ``float`` or an ``int`` and the value under
        ``"rate"`` is not looked at: one that is not a number goes to the
        solver as it is.

        The constraints last as long as the solver model, as they always
        did; use :meth:`ClocksBundle.constrain` with ``persistent=True`` for
        constraints that have to outlive a model reset.

        Args:
            clocks: Clocks of the initialized system.
            out_clock_constraints: Target rate per clock name.

        Raises:
            KeyError: Strict mode and a key names no clock.
            ValueError: Strict mode and a value is not a rate, or a clock
                already has a different equality. The message names
                :meth:`clear_clock_constraints` and a model reset as the
                ways to solve with the new rate.
        """
        strict = self.strict_clock_constraints
        rates: List[Tuple[str, Union[int, float]]] = []
        for occ, value in out_clock_constraints.items():
            if strict:
                try:
                    name = clocks.resolve_name(occ)
                except KeyError:
                    raise KeyError(
                        f"Unknown clock name '{occ}' in clock constraints. "
                        f"Valid names: {clocks.valid_names()}"
                    ) from None
            elif occ in clocks.keys():
                name = occ
            else:
                print(f"Input constraint {occ} not used")
                continue

            in_dict = isinstance(value, dict) and "rate" in value
            rate = value["rate"] if in_dict else value
            if strict:
                if not _is_number(rate):
                    raise ValueError(
                        f"Clock constraint for '{occ}' must be a rate in "
                        f"hertz or a dict whose 'rate' is one, got {value!r}"
                    )
            elif not in_dict and type(value) not in [float, int]:
                print(f"Input constraint {occ} ignored. Bad type")
                continue
            rates.append((name, rate))

        # Nothing is added when strict mode rejects an entry
        for name, rate in rates:
            if _is_number(rate):
                try:
                    clocks.constrain(name, equal_to=rate, persistent=False)
                except _EqualityConflict as conflict:
                    # constrain() points to its replace argument, which
                    # solve() and initialize() do not have
                    if conflict.existing.persistent:
                        advice = (
                            "The earlier constraint is persistent and "
                            "stays with the system. Call "
                            "clear_clock_constraints() on the system, "
                            "which removes every clock constraint, before "
                            "solving with the new rate."
                        )
                    else:
                        advice = (
                            "The earlier constraint is still in the "
                            "solver model, which is kept from one solve "
                            "to the next. Before solving with the new "
                            "rate call clear_clock_constraints() on the "
                            "system, which removes every clock "
                            "constraint, or _model_reset(), which starts "
                            "a new model and keeps only the persistent "
                            "ones."
                        )
                    raise ValueError(f"{conflict.statement} {advice}") from None
            else:
                # Only without strict mode. Hand it to the solver, which
                # refuses it as it always did; constrain() would read a
                # string as the name of another clock.
                self.clock._add_equation([clocks[name] == rate])

    def _invalidate_changed_configuration(self) -> None:
        """Rebuild the model when a setting it was built from has changed.

        Covers converters that track editable profile state, the number
        of chips of every converter and the settings its class lists, the
        source and the ratios of SYSREF and the lowest lane rate of every
        link,
        the FPGA settings, and the settings of a clock chip or PLL that
        lists them: they are read while the model is built, so one changed
        after a solve would otherwise be ignored without notice. An
        unchanged system keeps its model, and with it the constraints that
        live with the model.

        After a changed setting the clock constraints move to the new
        model: the caller did not ask for a reset. The settings leave the
        clocks the system has as they were, except that a link whose
        ``sysref_source`` is not ``"clock"`` has no SYSREF clock, and one whose
        ``device_clock_source`` leaves out ``"external"`` no FPGA device
        clock; a constraint on such a clock is reported. A changed
        converter profile drops the ones that are not persistent, as it
        always did; it can change the rates and the links the constraints
        were written for.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        signature = tuple(
            conv._configuration_signature()
            if hasattr(conv, "_configuration_signature")
            else None
            for conv in converters
        )
        settings = self._settings_signatures()
        built_with = getattr(self, "_settings_signature", settings)
        if self._initialized:
            if signature != getattr(self, "_converter_signature", signature):
                self._model_reset(reason="a converter profile changed")
            elif settings != built_with:
                self._model_reset(
                    reason=self._describe_changes(built_with, settings),
                    keep_clock_constraints=True,
                )
        self._converter_signature = signature
        self._settings_signature = settings

    def _settings_signatures(self) -> Dict[str, Optional[tuple]]:
        """Snapshot of the settings of the parts and the links.

        Returns:
            Dict[str, Optional[tuple]]: Signature by the kind of component,
            as :meth:`_describe_changes` names it.
        """
        clock = getattr(self.clock, "_configuration_signature", None)
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        return {
            "Converter": tuple(
                setting
                for conv in converters
                for setting in (
                    (
                        f"{conv.name}.instances",
                        (
                            conv.instances,
                            *(
                                link.instances
                                for _, link in self._links_of(conv)
                            ),
                        ),
                    ),
                    *(
                        (
                            f"{conv.name}.{name}",
                            _freeze_setting(getattr(conv, name)),
                        )
                        for name in conv._model_settings
                    ),
                )
            ),
            "Link": tuple(
                (f"{name}.{setting}", value)
                for name, link in self._named_links()
                for setting, value in (
                    ("sysref_source", link.sysref_source),
                    (
                        "sysref_ratios",
                        (link._set_sysref_ratios, link._sysref_ratios),
                    ),
                    (
                        "bit_clock_min",
                        _freeze_setting(link.bit_clock_min_available),
                    ),
                )
            ),
            "FPGA": self._fpga_configuration_signature(),
            "Clock chip": clock() if clock is not None else None,
            "PLL": tuple(
                (f"{pll.name}.{setting} of {pll._connected_to_output}", value)
                for pll in (*self._plls, *self._plls_sysref)
                for setting, value in pll._configuration_signature()
            ),
        }

    def _describe_changes(
        self,
        before: Dict[str, Optional[tuple]],
        after: Dict[str, Optional[tuple]],
    ) -> str:
        """Say which settings differ between two snapshots.

        Args:
            before: Snapshot the model was built with.
            after: Snapshot of the settings as they are now.

        Returns:
            str: ``FPGA setting changed: force_qpll``, for example.
        """
        return "; ".join(
            f"{kind} setting changed: "
            + ", ".join(self._changed_settings(before.get(kind), after[kind]))
            for kind in after
            if before.get(kind) != after[kind]
        )

    @staticmethod
    def _changed_settings(
        before: Optional[tuple], after: Optional[tuple]
    ) -> List[str]:
        """Name the settings that differ between two signatures.

        Args:
            before: Signature the model was built with.
            after: Signature of the settings as they are now.

        Returns:
            List[str]: Names of the settings whose value differs, in the
            order of the signature.
        """
        old, new = dict(before or ()), dict(after or ())
        names = list(new) + [name for name in old if name not in new]
        missing = object()
        return [
            name
            for name in names
            if old.get(name, missing) != new.get(name, missing)
        ]

    def _links(self) -> List[convc]:
        """List the converter object of every link, in build order.

        Returns:
            List[convc]: The converters of the system, with a part that
            has several links replaced by its sub-converters.
        """
        return [link for _, link in self._named_links()]

    def _named_links(self) -> List[Tuple[str, convc]]:
        """List every link with the name its clocks start with.

        Returns:
            List[Tuple[str, convc]]: ``("AD9680", ad9680)`` for a part that
            is its own link, ``("adc", ad9081.adc)`` for one of several.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        return [link for conv in converters for link in self._links_of(conv)]

    @staticmethod
    def _links_of(conv: convc) -> List[Tuple[str, convc]]:
        """List the links of one converter as :meth:`_named_links` does.

        Args:
            conv: Converter of the system.

        Returns:
            List[Tuple[str, convc]]: Name and converter object per link.
        """
        if conv._nested:
            return [(name, getattr(conv, name)) for name in conv._nested]
        return [(conv.name, conv)]

    def _check_lanes(self, links: List[convc]) -> None:
        """Check that the links fit on the transceivers of the FPGA.

        Every chip of a converter has lanes of its own, also where several
        share one FPGA link.

        Args:
            links: Converter object of every link counted.

        Raises:
            Exception: The ADC links or the DAC links need more lanes than
                the FPGA has, or a link is of neither kind.
        """
        needed = {"adc": 0, "dac": 0}
        for link in links:
            ctype = link.converter_type.lower()
            if ctype not in needed:
                raise Exception(f"Unknown converter type: {ctype}")
            needed[ctype] += link.instances * link.L
        if max(needed.values()) <= self.fpga.max_serdes_lanes:
            return
        text = (
            f"Max SERDES lanes exceeded. {self.fpga.max_serdes_lanes} "
            "only available"
        )
        several = [
            f"{link.instances} x {link.L} for {link.name}"
            for link in links
            if link.instances > 1
        ]
        if several:
            text += (
                f", and the ADC links need {needed['adc']} and the DAC links "
                f"{needed['dac']} (instances x L: {', '.join(several)})"
            )
        raise Exception(text)

    def _check_converter_names(self) -> None:
        """Refuse converters whose clocks and results share a name.

        The clocks and the results of a converter are kept under its name,
        those of a part with several links under the attribute of each
        link (``adc``, ``dac``), and the transceiver settings under the
        name of the converter object of the link. Where two of them are
        the same, one would overwrite the other in the solution.

        Raises:
            ValueError: Two converters have one name, two links of
                different parts are the same attribute, or two link
                objects have one name.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        twice = self._repeated(conv.name for conv in converters)
        if twice:
            raise ValueError(
                f"Duplicate converter names found: {', '.join(twice)}. The "
                "clocks and the results of a converter are kept under its "
                "name, so each needs one of its own: set converter.name "
                "before the system is solved"
            )
        named = [
            (name, link, conv)
            for conv in converters
            for name, link in self._links_of(conv)
        ]
        twice = self._repeated(name for name, _, _ in named)
        if twice:
            parts = list(
                dict.fromkeys(
                    conv.name for name, _, conv in named if name in twice
                )
            )
            raise ValueError(
                f"{' and '.join(parts)} both have the links "
                f"{', '.join(twice)}. The clocks and the results of such a "
                "link are kept under that name (adc_sysref, fpga_adc), "
                "which the name of the converter is not part of, so one "
                "system cannot hold both. For identical chips on one FPGA "
                "link use one converter and set its instances; otherwise "
                "solve the parts apart, or build the system from models of "
                "a single link, such as adrv9009_rx and adrv9009_tx, each "
                "with a name of its own"
            )
        twice = self._repeated(link.name for _, link, _ in named)
        if twice:
            raise ValueError(
                f"Duplicate converter names found: {', '.join(twice)}. The "
                "transceiver settings of a link are kept under the name of "
                "its converter object, for a part with several links that "
                "of converter.adc or converter.dac: give each one of its own"
            )

    @staticmethod
    def _repeated(names: Iterable[str]) -> List[str]:
        """List the names that come more than once.

        Args:
            names: Names in any order.

        Returns:
            List[str]: Each repeated name once, in the order of the input.
        """
        return [name for name, count in Counter(names).items() if count > 1]

    def _scope_variable_names(self) -> None:
        """Give each converter solver variables with names of their own.

        A converter that is alone in the system keeps the short names.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        for conv in converters:
            scope = conv.name if len(converters) > 1 else ""
            conv._variable_scope = scope
            for _, link in self._links_of(conv):
                link._variable_scope = scope

    def _check_sysref_plls(self) -> None:
        """Refuse a SYSREF PLL that has no clock to make.

        Only the links that take SYSREF, and an FPGA that gets one, ask
        such a PLL for a clock, and its output divider is in no equation
        without one.

        Raises:
            ValueError: No link a SYSREF PLL is attached to takes SYSREF.
        """
        for pll in self._plls_sysref:
            if pll._feeds_fpga and self._fpga_gets_sysref:
                continue
            attached = [
                (name, link)
                for name, link in self._named_links()
                if name in pll._connected_to_output
            ]
            if attached and not any(link._takes_sysref for _, link in attached):
                sources: Dict[str, List[str]] = {}
                for name, link in attached:
                    sources.setdefault(link.sysref_source, []).append(name)
                raise ValueError(
                    f"The SYSREF PLL {pll.name} has no clock to make: "
                    "sysref_source is "
                    + " and ".join(
                        f"{source!r} for {', '.join(names)}"
                        for source, names in sources.items()
                    )
                    + ". Set it to 'clock' for one of them, or build the "
                    "system without the PLL."
                )

    def _check_sysref_of_the_fpga(self) -> None:
        """Refuse a link whose SYSREF no part of the model makes.

        Raises:
            ValueError: ``sysref_source`` of a link is ``"fabric"``, and
                the FPGA is left out of the solve or its class has no
                SYSREF.
        """
        links = [
            name
            for name, link in self._named_links()
            if link.sysref_source == "fabric"
        ]
        if not links or (self.enable_fpga_clocks and self.fpga.makes_sysref):
            return
        why = (
            f"the model of {self.fpga.name} makes none"
            if self.enable_fpga_clocks
            else "enable_fpga_clocks is off"
        )
        raise ValueError(
            f"sysref_source is 'fabric' for {', '.join(links)}: the FPGA "
            f"makes that SYSREF from its device clock, and {why}"
        )

    def _check_one_sysref(self) -> None:
        """Refuse different SYSREFs for the links of a part that has one.

        Raises:
            ValueError: The links take it from different places, or the FPGA
                makes it at different rates.
        """
        converters = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        for conv in converters:
            if not conv._one_sysref:
                continue
            links: Dict[str, List[Tuple[str, convc]]] = {}
            for name, link in self._links_of(conv):
                if link.sysref_source != "none":
                    links.setdefault(link.sysref_source, []).append(
                        (name, link)
                    )
            if len(links) > 1:
                raise ValueError(
                    f"{conv.name} has one SYSREF for its links, and "
                    "sysref_source is "
                    + " and ".join(
                        f"{source!r} for {', '.join(name for name, _ in some)}"
                        for source, some in links.items()
                    )
                    + ". Give the links that take it the same source"
                )
            if "fabric" in links:
                self.fpga._check_one_sysref(conv.name, links["fabric"])

    def _fpga_configuration_signature(self) -> Optional[tuple]:
        """Snapshot of the FPGA settings as the model build reads them.

        Returns:
            Optional[tuple]: Signature of ``self.fpga`` for the links of
            this system, or None for an FPGA object that has none.
        """
        if not hasattr(self.fpga, "_configuration_signature"):
            return None
        return self.fpga._configuration_signature(self._links())

    def initialize(self, out_clock_constraints: dict = None) -> ClocksBundle:
        """Wire all inter-component clock constraints into the solver model.

        Returns a :class:`ClocksBundle` (a dict subclass) mapping each
        inter-component clock name to the solver expression that represents
        its rate. Use the bundle to add custom constraints before calling
        :meth:`do_solve`. See :class:`ClocksBundle` for the canonical clock
        names and :meth:`ClocksBundle.constrain` for the helper API.

        Calling this method a second time without first calling
        :meth:`_model_reset` will not re-wire constraints; the cached bundle
        from the first call is returned. Use :meth:`solve` instead if you
        want a single end-to-end call.

        When the wiring raises, for example on an FPGA setting the board
        cannot do, the model is reset before the error is passed on. The
        system is then as it was before the call: correct the setting and
        solve again on the same object. The clock constraints the wiring
        started with stay: the persistent ones, and after a changed FPGA,
        clock chip, ``instances``, ``sysref_source`` or ``sysref_ratios``
        setting the others as well.

        Args:
            out_clock_constraints: Dict of exact target rates of generated
                clocks. Must be dict of values or dict of dicts that contain
                a ``rate`` field.

        Returns:
            ClocksBundle: Mapping of clock name to solver expression for all
            clocks that flow between high-level components.

        Raises:
            Exception: FPGA and Converter disabled
        """
        self._invalidate_changed_configuration()
        if self._initialized and self._last_clocks is not None:
            if out_clock_constraints:
                self._apply_out_clock_constraints(
                    self._last_clocks, out_clock_constraints
                )
            return self._last_clocks

        try:
            clocks = self._wire_model()
        except Exception:
            # Leave an unwired model behind, not a half-wired one: wiring
            # it a second time would fail on the variables already in it.
            # The constraints on record are the ones this wiring was to
            # carry, so they wait for the next one.
            self._model_reset(keep_clock_constraints=True)
            raise

        self._last_clocks = clocks
        self._initialized = True

        # Add user explicit constraints
        if out_clock_constraints:
            self._apply_out_clock_constraints(clocks, out_clock_constraints)

        return clocks

    def _wire_model(self) -> ClocksBundle:
        """Write the constraints of every component into the solver model.

        The model is half wired when this raises; :meth:`initialize` resets
        it then.

        Returns:
            ClocksBundle: Clocks that flow between the components, with the
            persistent constraints of an earlier model applied.

        Raises:
            Exception: FPGA and Converter disabled
        """
        if not self.enable_converter_clocks and not self.enable_fpga_clocks:
            raise Exception("Converter and/or FPGA clocks must be enabled")

        # Reset per-component objective accumulators so re-solving a system
        # is idempotent. User objectives registered via system.add_objective
        # persist across solves.
        self.fpga._objectives = []
        self.clock._objectives = []
        for pll in self._plls + self._plls_sysref:
            pll._objectives = []
        convs_iter = (
            self.converter
            if isinstance(self.converter, list)
            else [self.converter]
        )
        for conv in convs_iter:
            conv._objectives = []
        self._objectives = []

        clock_names: List[str] = []
        config = {}
        self._clock_solution_names = {}
        if self.enable_converter_clocks:
            convs: List[convc] = (
                self.converter
                if isinstance(self.converter, list)
                else [self.converter]
            )

            # A per-converter FPGA setting keyed by anything but a link of
            # this system would be ignored by every link. Checked before
            # anything is written to the model.
            self.fpga._check_link_settings(self._links())
            for conv in convs:
                conv._check_instances()
            self._check_lanes(self._links())
            self._check_converter_names()
            self._check_plls_have_their_converter()
            self._scope_variable_names()
            self._check_sysref_of_the_fpga()
            self._check_one_sysref()
            self._check_sysref_for_the_fpga()
            self._check_sysref_plls()
            self._prepare_sysref()

            # Setup clock chip
            if self.vcxo is None and self.clock.is_a_part:
                raise ValueError(
                    f"The {self.clock.name} needs the rate of its VCXO: the "
                    "vcxo of the system is None, which only a fixed_clock has"
                )
            self.clock.setup_constraints(self.vcxo)

            # Initialize loop variables for clock constraints
            self.fpga.configs = []  # reset
            sysref_requests = {}
            sys_refs = []  # DEBUG ONLY
            sys_ref_names = []  # DEBUG ONLY

            # Setup external sysref PLLs
            for pll in self._plls_sysref:
                if isinstance(pll._ref, clockc):
                    # Get reference clock for PLL from clock chip
                    config, clock_names = self._get_ref_clock(
                        pll, config, clock_names
                    )
                    pll.setup_constraints(config[pll.name + "_ref_clk"])
                else:  # Assume its a int or float constant or arb_source
                    pll.setup_constraints(pll._ref)
                # Connect BSYNC reference if applicable
                if hasattr(pll, "_bsync_reference") and pll._bsync_reference:
                    if isinstance(pll._bsync_reference, clockc):
                        # Request a clock for BSYNC reference from clock chip
                        # THIS IS NOT THE REFERENCE FOR THE SYSREF PLL ITSELF
                        config, clock_names = self._get_ref_clock_bsync(
                            pll, config, clock_names
                        )
                        pll._setup_bsync_reference(
                            config[pll.name + "_bsync_reference"]
                        )
                    else:  # Assume its a int or float constant or arb_source
                        pll._setup_bsync_reference(pll._bsync_reference)

            for conv in convs:
                # Check to make sure static configurations are in range
                conv.validate_config()

                # Setup converter
                clks = conv.get_required_clocks()  # type: ignore
                if not conv._nested:
                    assert len(clks) == 2, "Converter must have 2 clocks"

                # Check if converter uses external PLL
                uses_external_pll_clock_source = False
                for pll in self._plls:
                    if pll._connected_to_output == conv.name:
                        uses_external_pll_clock_source = True
                        # Give clock chip output as PLL's reference
                        # TODO: Check if this is handled somewhere else

                        if isinstance(pll._ref, clockc):
                            # Ask clock chip for PLL reference clock
                            config, clock_names = self._get_ref_clock(
                                pll, config, clock_names
                            )
                            pll.setup_constraints(config[pll.name + "_ref_clk"])

                        else:
                            assert isinstance(
                                pll._ref, (int, float, rangec, arb_sourcec)
                            ), (
                                "PLL reference must be clock object, constant, range, or arb_source"
                            )
                            pll.setup_constraints(pll._ref)

                        # Give PLL's output as converter's reference
                        config[conv.name + "_ref_clk_from_ext_pll"] = (
                            pll.request_clock_constraint(
                                conv.name + "_ref_clk_from_ext_pll"
                            )
                        )
                        self.clock._connect_rates(
                            config[conv.name + "_ref_clk_from_ext_pll"],
                            clks[0],
                            conv.name + "_ref_clk_from_ext_pll",
                        )

                if not uses_external_pll_clock_source:
                    # Connect clock chip to converter as clock source
                    # for direct clocking or converter PLL source
                    config, clock_names = self._get_ref_clock(
                        conv, config, clock_names
                    )
                    self.clock._connect_rates(
                        config[conv.name + "_ref_clk"],
                        clks[0],
                        conv.name + "_ref_clk",
                    )

                # Setup sysref clocks (clock-chip or external sysref PLL).
                # Must run regardless of whether converter ref clk uses an external PLL.
                config, sys_ref_names = self._get_sysref_clock(
                    conv, config, sys_ref_names
                )

                # Converter sysref (handles both clock-chip and external PLL paths)
                sys_refs = self._apply_sysref_constraint(
                    conv, clks, config, sys_refs
                )

                sysref_requests.update(
                    (name, sysref)
                    for (name, link), sysref in zip(  # noqa: B905
                        self._links_of(conv), clks[1:]
                    )
                    if link._takes_sysref
                )

                # Ask the clock chip for the reference of every link, and
                # for the device clock of those that can take it from there
                config, clock_names = self._get_ref_clock_fpga(
                    conv, config, clock_names
                )

                # Setup fpga
                for name, link in self._links_of(conv):
                    self.fpga.get_required_clocks(
                        link,
                        config[name + "_fpga_ref_clk"],
                        config.get(name + "_fpga_device_clk"),
                    )

            if self._fpga_gets_sysref:
                config = self._get_sysref_clock_fpga(config, sysref_requests)

            # self.clock._clk_names = clock_names
            # FIXME: THIS IS TEMP HACK TO TEST
            # if self.plls_sysref:
            #     self._plls_sysref[0]._clk_names = sys_ref_names

            self._apply_objectives()

        clocks = ClocksBundle(
            config, owner=self, solution_names=self._clock_solution_names
        )

        # The constraints an earlier model handed on: the persistent ones,
        # and all that could move when the system rebuilt on its own
        clocks._restore()
        return clocks

    def _check_settings_of_the_model(self) -> None:
        """Refuse to solve a model that was built from other settings.

        The model is not built again here: between :meth:`initialize` and
        :meth:`do_solve` the caller adds to it, and a rebuild would lose
        that.

        Raises:
            RuntimeError: A setting of ``self.fpga``, ``self.clock`` or a
                converter that the model build reads, the ``instances`` of a
                converter, or the ``sysref_source`` or ``sysref_ratios`` of
                a link, was changed since :meth:`initialize` built the
                model.
        """
        built_with = getattr(self, "_settings_signature", None)
        if not self._initialized or built_with is None:
            return
        now = self._settings_signatures()
        if now == built_with:
            return
        kinds = [kind for kind in now if now[kind] != built_with.get(kind)]
        changed = [
            name
            for kind in kinds
            for name in self._changed_settings(built_with.get(kind), now[kind])
        ]
        raise RuntimeError(
            f"{' and '.join(kinds)} setting changed after initialize() "
            "built the solver "
            f"model: {', '.join(changed)}. do_solve() solves that model as "
            "it is, so the change would not be in the result. Call "
            "initialize() again and then do_solve(), or call solve(): "
            "both build the model again and keep the clock constraints. "
            "Objectives, and anything written to the model directly, "
            "have to be added again."
        )

    def do_solve(self) -> Dict:
        """Solve actual solver on model which has been fully configured.

        The model is solved as :meth:`initialize` built it. An FPGA
        setting changed since then is not in it, nor are the ``instances``
        of a converter, the ``sysref_source`` and ``sysref_ratios`` of a
        link or a setting of a converter or a clock chip that lists what
        its model reads, so this raises instead of returning a result
        without the change.

        A SYSREF above the limit of its part, which other chips than an
        AD9528 can make, is a ``UserWarning`` that names both.

        Returns:
            Dict: Dictionary containing all clocking configuration for all components

        Raises:
            Exception: Solver invalid
            RuntimeError: A setting of ``self.fpga``, ``self.clock`` or a
                converter, the ``instances`` of a converter, or the ``sysref_source`` or
                ``sysref_ratios`` of a link, was changed after
                :meth:`initialize` built the model. Call
                :meth:`initialize` or :meth:`solve` again.
            SolutionVerificationError: The returned solution breaks a clock
                rule; raised by :meth:`verify_solution`.
        """
        self._check_settings_of_the_model()

        # Call solvers
        if self.solver == "gekko":
            self._solve_gekko()
        elif self.solver == "CPLEX":
            self._solve_cplex()
        else:
            raise Exception("Unknown solver {}".format(self.solver))

        # Organize data, then make sure the engine kept to the rules
        config = self._get_configs()
        self.verify_solution(config)
        note = sysref_above_the_limit(self, config)
        if note:
            warnings.warn(note, stacklevel=2)
        return config

    def determine_clocks(self) -> List:
        """Defined clocking requirements and search over all possible dividers.

        Raises:
            Exception: No valid configurations found

        Returns:
            List: List of valid configurations for all clocking components
        """
        # Extract dependent rates from converter
        rates = self.converter.device_clock_available()  # type: ignore

        out = []
        for rate in rates:
            rate = np.array(rate, dtype=int)

            # Search across clock chip settings for supported modes
            clk_configs = self.clock.find_dividers(
                self.vcxo, rate, find=self.configs_to_find
            )

            # Find FPGA PLL settings that meet Lane rate
            # requirements based on available reference clocks
            valid_clock_configs = []
            for clk_config in clk_configs:
                refs = self.clock.list_available_references(clk_config)
                for ref in refs:
                    try:
                        info = self.fpga.determine_pll(
                            self.converter.bit_clock,
                            ref,  # type: ignore
                        )
                        break
                    except:  # noqa: B036, B001
                        ref = False
                        continue

                if ref:
                    clk_config["fpga_pll_config"] = info
                    valid_clock_configs.append(clk_config)

            if not valid_clock_configs:
                continue
                # raise Exception("No valid configurations possible for FPGA")

            # Check available output dividers for sysref required
            complete_clock_configs = []
            for clk_config in valid_clock_configs:
                refs = self.clock.list_available_references(clk_config)
                try:
                    sysref_rate = self._determine_sysref(refs)
                    clk_config["sysref_rate"] = sysref_rate
                    complete_clock_configs.append(clk_config)
                except:  # noqa: B036, B001, S112
                    continue

            if not complete_clock_configs:
                continue
                # raise Exception("No valid configurations possible for sysref")
            out.append({"Converter": rate, "ClockChip": complete_clock_configs})

        if not out:
            raise Exception(
                "No valid configurations possible converter sample rate"
            )

        return out

    def _determine_sysref(
        self, refs: Union[List[int], List[float]]
    ) -> Optional[Union[int, float]]:
        """Find possible sysrefs based on required clocks and JESD configs.

        Args:
            refs (List[int],List[float]): List of system device clocks

        Raises:
            Exception: No valid configurations found

        Returns:
            int/float: Sysref rate in samples per second, or None for a
            converter that takes no SYSREF from a clock
        """
        if not self.converter._takes_sysref:  # type: ignore
            return None
        lmfc = self.converter.multiframe_clock  # type: ignore
        div = self.sysref_min_div

        while div < self.sysref_max_div:
            sysref_rate = lmfc / div
            if sysref_rate in refs:
                # vco_div = cfs[0]['vco']/sysref/cfs[0]['m1']
                # print("FOUND")
                break
            else:
                sysref_rate = False
            div *= 2

        if not sysref_rate:
            raise Exception("No possible sysref found")

        return sysref_rate
