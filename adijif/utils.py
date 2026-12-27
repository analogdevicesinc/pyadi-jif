"""Collection of utility scripts for specialized checks."""

import copy
import math
import operator
import warnings
from functools import wraps
from typing import Any, Callable, List, Optional

import numpy as np

import adijif.fpgas.xilinx.sevenseries as xp
import adijif.fpgas.xilinx.ultrascaleplus as us
from adijif.converters.converter import converter
from adijif.fpgas.fpga import fpga
from adijif.solvers import CpoModel, cplex_solver, integer_var  # type: ignore


def _preserve_converter_jesd_state(func: Callable) -> Callable:
    """Restore caller-owned JESD state after a converter utility returns."""

    @wraps(func)
    def wrapper(conv: converter, *args: Any, **kwargs: Any) -> Any:
        original_config = conv.get_current_jesd_mode_settings()
        original_jesd_class = conv.jesd_class
        original_sample_clock = conv.sample_clock
        try:
            return func(conv, *args, **kwargs)
        finally:
            conv.jesd_class = original_jesd_class
            for attr, value in original_config.items():
                setattr(conv, attr, value)
            conv.sample_clock = original_sample_clock

    return wrapper


def get_jesd_mode_from_params(conv: converter, **kwargs: int) -> List[dict]:
    """Find the JESD mode that matches the supplied parameters.

    Args:
        conv (converter): Converter object of desired device
        kwargs: Parameters and values to match against

    Raises:
        Exception: Converter does not have specified JESD property

    Returns:
        List[dict]: JESD mode that matches the supplied parameters
    """
    results = []
    needed = len(kwargs.items())

    # Remove JESD modes if not needed
    if any(i == "jesd_class" for i in kwargs.items()):
        modes = conv.quick_configuration_modes[kwargs["jesd_class"]]
        modes = {kwargs["jesd_class"]: modes}
    else:
        modes = conv.quick_configuration_modes

    modes = copy.deepcopy(modes)

    for standard in modes:
        for mode in modes[standard]:
            found = 0
            settings = modes[standard][mode]
            for key, value in kwargs.items():
                if key not in settings:
                    raise Exception(f"{key} not in JESD Configs")
                if isinstance(value, list):
                    for v in value:
                        if settings[key] == v:
                            found += 1
                else:
                    if settings[key] == value:
                        found += 1
            if found == needed:
                results.append(
                    {"mode": mode, "jesd_class": standard, "settings": settings}
                )

    if not results:
        raise Exception(f"No JESD mode found for {kwargs}")

    return results


@_preserve_converter_jesd_state
def get_max_sample_rates(
    conv: converter, fpga: Optional[fpga] = None, limits: Optional[dict] = None
) -> dict:
    """Determine the maximum sample rates for the device.

    Determine the maximum sample rate across all values of M (number of
    virtual converters and supplied limits

    No system is solved. Of the FPGA two numbers are used: its
    ``max_serdes_lanes``, and the highest lane rate its QPLL0 can make.
    That rate follows ``fpga.qpll_clkout_rate`` when it is set for every
    link (one rate or a list): a GTY pinned to HALF (2) stops at 16.375
    Gbps. The settings that choose or restrict the PLL of a link are not
    taken into account: ``sys_clk_select``, ``force_cpll``,
    ``force_qpll``, ``force_qpll1``, ``force_lcpll``, ``force_rpll``,
    ``disable_qpll1``, a ``qpll_clkout_rate`` given as a dict per link,
    ``xcvr_pll_dividers``, ``xcvr_pll_fractional_n``, ``shared_quads``, and
    likewise ``out_clk_select`` and ``ref_clock_constraint``. With one of those
    set, a rate returned here can be one that a system with that FPGA
    cannot solve; :func:`find_extreme_rate` with a clock chain applies
    them all.

    ``M`` and ``L`` are those of one chip. Where several share the FPGA
    link (``conv.instances``) the lanes of all of them have to fit.

    A mode is left out that the part doesn't have with the interpolation that
    is set (AD9172).

    Args:
        conv (converter): Converter object of desired device
        fpga (Optional[fpga]): FPGA object of desired fpga device
        limits (Optional[dict]): Limits to apply to the device and JESD mode

    Raises:
        Exception: Converter does not have specified property
        Exception: Numeric limits must be described in a nested dict
        AttributeError: FPGA object does not have specified property
        ValueError: ``fpga.qpll_clkout_rate`` is set for every link and
            the transceiver has none of its rates

    Returns:
        dict: Dictionary of maximum sample rates per M
    """
    if fpga:
        max_lanes = fpga.max_serdes_lanes
        max_lane_rate = _fpga_max_lane_rate(fpga)
    else:
        max_lanes = None
        max_lane_rate = None

    if limits:
        assert isinstance(limits, dict), "limits must be a dictionary"

    results = []
    # Loop across enabled channel counts
    for channels in conv.M_available:
        sample_rates = []
        mode_vals = []
        standards = []
        modes = conv.quick_configuration_modes
        # Cycle through all modes to determine
        for standard in modes:
            for mode in modes[standard]:
                if modes[standard][mode]["M"] not in [channels]:
                    continue
                # Set mode
                conv.set_quick_configuration_mode(mode, standard)
                try:
                    conv._check_settings_of_the_mode()
                except ValueError:
                    continue
                if max_lanes:
                    if conv.instances * conv.L > max_lanes:
                        continue

                # Set bit_clock
                max_bit_clock = conv.bit_clock_max
                if max_lane_rate:
                    max_bit_clock = min(max_lane_rate, max_bit_clock)

                conv.sample_clock = conv.sample_clock_max
                max_bit_clock_at_max_adc_rate = conv.bit_clock

                # Update model with valid max so we can get true sample clock
                conv.bit_clock = min(
                    max_bit_clock,
                    max_bit_clock_at_max_adc_rate,
                )
                # The lane rate is set through the sample clock, and the
                # round trip can come back one float step above the limit
                # (16375000000.000002 for 16.375 Gbps), a rate the FPGA
                # model refuses. Take the sample clock down until it fits.
                while conv.bit_clock > max_bit_clock:
                    conv.sample_clock = math.nextafter(conv.sample_clock, 0)

                # Apply extra checks
                b = False
                if limits:
                    for limit in limits:
                        if not hasattr(conv, limit):
                            raise AttributeError(
                                f"converter does not have property {limit}"
                            )
                        if isinstance(limits[limit], str):
                            if getattr(conv, limit) != limits[limit]:
                                b = True
                                break
                        elif isinstance(limits[limit], dict):
                            ld = limits[limit]
                            for lc in ld:
                                comparisons = {
                                    ">": operator.gt,
                                    "<": operator.lt,
                                    "<=": operator.le,
                                    ">=": operator.ge,
                                    "==": operator.eq,
                                }
                                if lc in comparisons:
                                    attr = getattr(conv, limit)
                                    if not comparisons[lc](
                                        attr, limits[limit][lc]
                                    ):
                                        b = True
                                        break
                            if b:
                                break

                        else:
                            raise Exception(
                                "Numeric limits must be described in a nested dict"
                            )
                if b:
                    continue

                # Collect sample rate
                sr = min(conv.sample_clock, conv.converter_clock_max)
                sample_rates.append(sr)
                mode_vals.append(mode)
                standards.append(standard)

        if not sample_rates:
            continue

        i = np.argmax(sample_rates)
        mode = mode_vals[i]
        standard = standards[i]
        conv.set_quick_configuration_mode(mode, standard)
        conv.sample_clock = sample_rates[i]
        results.append(
            {
                "sample_clock": conv.sample_clock,
                "bit_clock": conv.bit_clock,
                "L": conv.L,
                "M": conv.M,
                "quick_configuration_mode": mode,
                "jesd_class": standard,
            }
        )
    return results


class _InfeasibleMode(Exception):
    """Internal sentinel: this mode cannot be made feasible. Skip it."""


class _RefusedMode(_InfeasibleMode):
    """Internal sentinel: a part refuses its settings with this mode.

    The error of the part is the argument. What it refuses can depend on
    the framing (a gearbox, the length of a multiframe), so another mode
    can still do. If none does, the caller gets to see the error.
    """


class _CrashedMode(_InfeasibleMode):
    """Internal sentinel: the code of a model failed with this mode.

    The error is the argument. It says nothing about the mode: a model that
    needs the sample clock as a number fails where the search has a variable.
    """


def _skipped(error: Exception) -> _InfeasibleMode:
    """Sort the error that kept a mode from being solved.

    Args:
        error: What was raised while the mode was set, built or solved.

    Returns:
        _InfeasibleMode: ``_RefusedMode`` for a ``ValueError``, how a part
            refuses a setting. The sentinel itself for a bare ``Exception``
            and an assertion: the solver has no solution, or a model says
            in the older way that it cannot do the mode. ``_CrashedMode``
            for anything else.
    """
    if isinstance(error, ValueError):
        return _RefusedMode(error)
    if type(error) is Exception or isinstance(error, AssertionError):
        return _InfeasibleMode(error)
    return _CrashedMode(error)


def _first_reason(what: str, skipped: List[tuple]) -> str:
    """Count the modes that share a fate and say why, for the first.

    Args:
        what: What happened to them, after their number.
        skipped: JESD class, mode and error of every one.

    Returns:
        str: The sentence, empty without one.
    """
    if not skipped:
        return ""
    jesd_class, mode, error = skipped[0]
    kind = "" if isinstance(error, ValueError) else type(error).__name__ + ": "
    return (
        f" {len(skipped)} {what}, the first, mode {mode!r} ({jesd_class}), "
        f"because: {kind}{error}"
    )


def _no_mode_left(
    conv: converter,
    tried: int,
    refused: List[tuple],
    crashed: List[tuple],
    infeasible: List[tuple],
) -> Exception:
    """Make the error of a search without a result.

    Args:
        conv: Converter that was searched.
        tried: Number of modes tried.
        refused: JESD class, mode and error of every mode a part refused.
        crashed: The same for the modes a model failed on.
        infeasible: The same for the modes without a solution, those that
            have a reason.

    Returns:
        Exception: A ``RuntimeError`` that names the error of the model code
            where there was one. Else, where modes were refused, the error
            of the part if it says the same for all of these, or a
            ``ValueError`` that names the first. A bare ``Exception`` when
            no mode has a solution.
    """
    if crashed:
        error = RuntimeError(
            f"The search over the JESD modes of {conv.name} found nothing, "
            f"and that does not say there is nothing. Of {tried} modes"
            + _first_reason("stopped with an error in a model", crashed)
            + ("." if refused else "")
            + _first_reason("are refused", refused)
        )
        error.__cause__ = crashed[0][2]
        return error
    if refused:
        if len({str(item[2]) for item in refused}) == 1:
            return refused[0][2]
        return ValueError(
            f"No JESD mode of {conv.name} can be solved with these settings. "
            f"Of {tried} modes" + _first_reason("are refused", refused)
        )
    text = f"No feasible JESD configuration found for {conv.name}"
    for jesd_class, mode, error in infeasible:
        if str(error) and str(error) != "No solution found":
            text += f". Mode {mode!r} ({jesd_class}): {error}"
            break
    return Exception(text)


def _fpga_max_lane_rate(fpga_obj: fpga) -> float:
    """Return the max lane rate the FPGA's QPLL can produce.

    With the output divider at 1 the lane rate is the QPLL VCO at HALF
    rate and twice the VCO at FULL rate. 7-Series and UltraScale(+) GTH
    have HALF only; UltraScale(+) GTY has FULL as well.

    The QPLL is QPLL0, whatever ``sys_clk_select``, the ``force_`` flags
    and ``disable_qpll1`` of the FPGA say. Its output rate follows
    ``qpll_clkout_rate`` when that is one rate or a list of rates for
    every link: the result is the lane rate of the fastest rate left. A
    dict, which sets the rate per link, is not looked at.

    Args:
        fpga_obj: FPGA object, set up for a dev kit.

    Returns:
        float: Lane rate in bits per second.

    Raises:
        ValueError: ``qpll_clkout_rate`` is set for every link and the
            transceiver has none of its rates, as in a solve.
        Exception: No QPLL model for the transceiver type (Versal).
    """
    trx_type = fpga_obj.transceiver_type
    family_digit = fpga_obj.trx_gen()
    pinned = getattr(fpga_obj, "qpll_clkout_rate", None)
    if isinstance(pinned, dict):
        pinned = None
    if family_digit == 2:
        if pinned is not None:
            raise ValueError(
                f"qpll_clkout_rate {pinned} cannot be applied: {trx_type} "
                "has no QPLL output rate setting. Leave it at None"
            )
        trx = xp.SevenSeries(parent=fpga_obj, transceiver_type=trx_type)
        return trx.plls["QPLL"].vco_max
    if family_digit in (3, 4):
        trx = us.UltraScalePlus(parent=fpga_obj, transceiver_type=trx_type)
        qpll = trx.plls["QPLL"]
        rates = qpll.QPLL_CLKOUTRATE_available
        if pinned is not None:
            available = rates
            wanted = pinned if isinstance(pinned, list) else [pinned]
            rates = [rate for rate in wanted if rate in available]
            if not rates:
                names = {1: "FULL", 2: "HALF"}
                raise ValueError(
                    f"qpll_clkout_rate {pinned} is not available on "
                    f"{trx_type}, which has "
                    + ", ".join(f"{rate} ({names[rate]})" for rate in available)
                )
        # f_LineRate = 2 * f_VCO / (QPLL_CLKOUTRATE * D)
        return qpll.vco_max * 2 // min(rates)
    raise Exception(f"Unsupported FPGA transceiver type: {trx_type}")


def _enumerate_modes(
    conv: converter, mode: Optional[str], jesd_class: Optional[str]
) -> List[tuple]:
    """Build the list of (jesd_class, mode) pairs to try."""
    if mode is not None:
        smode = str(mode)
        if jesd_class is not None:
            if smode not in conv.quick_configuration_modes[jesd_class]:
                raise ValueError(
                    f"Mode {smode!r} not found in {jesd_class} for {conv.name}"
                )
            return [(jesd_class, smode)]
        # Search for which JESD class contains this mode
        matches = [
            jc
            for jc in conv.quick_configuration_modes
            if smode in conv.quick_configuration_modes[jc]
        ]
        if not matches:
            raise ValueError(
                f"Mode {smode!r} not found in any JESD class for {conv.name}"
            )
        if len(matches) > 1:
            raise ValueError(
                f"Mode {smode!r} is ambiguous across {matches}; "
                "pass jesd_class explicitly."
            )
        return [(matches[0], smode)]
    return [
        (jc, m)
        for jc in conv.quick_configuration_modes
        for m in conv.quick_configuration_modes[jc]
    ]


def _solve_one_mode(
    conv_template: converter,
    jesd_class: str,
    mode: str,
    target: str,
    sense: str,
    fpga_max_lane_rate: Optional[float],
    fpga_max_lanes: Optional[int],
) -> dict:
    """Solve for the extreme rate within a single JESD mode.

    Returns the result dict. Raises ``_InfeasibleMode`` if the mode cannot
    satisfy the requested constraints (lane count, empty bound range, or no
    solver solution).
    """
    conv = copy.deepcopy(conv_template)
    try:
        conv.set_quick_configuration_mode(mode, jesd_class)
        conv._check_settings_of_the_mode()
    except Exception as e:
        raise _skipped(e) from e

    lanes = conv.instances * conv.L
    if fpga_max_lanes is not None and lanes > fpga_max_lanes:
        raise _InfeasibleMode()

    bc_min = conv.bit_clock_min_available[jesd_class]
    bc_max = conv.bit_clock_max_available[jesd_class]
    if fpga_max_lane_rate is not None:
        bc_max = min(bc_max, fpga_max_lane_rate)

    # sample_clock = bit_clock * L * encoding_n / (encoding_d * M * Np)
    factor = (conv.L * conv.encoding_n) / (conv.encoding_d * conv.M * conv.Np)
    sc_min = bc_min * factor
    sc_max = bc_max * factor

    dev_sc_min = getattr(conv, "sample_clock_min", None)
    if dev_sc_min is not None:
        sc_min = max(sc_min, dev_sc_min)
    dev_sc_max = getattr(conv, "sample_clock_max", None)
    if dev_sc_max is not None:
        sc_max = min(sc_max, dev_sc_max)

    if sc_min > sc_max:
        raise _InfeasibleMode()

    model = CpoModel()
    sc_var = integer_var(int(sc_min), int(sc_max), name="sample_clock")
    conv._sample_clock = sc_var

    expr = conv.bit_clock if target == "lane" else conv.sample_clock
    if sense == "max":
        model.maximize(expr)
    else:
        model.minimize(expr)

    solution = model.solve(LogVerbosity="Quiet", WarningLevel=0)
    if not solution.is_solution():
        raise _InfeasibleMode()

    sc_value = solution.get_value(sc_var)
    bc_value = (
        (conv.M / conv.L)
        * conv.Np
        * (conv.encoding_d / conv.encoding_n)
        * sc_value
    )
    obj_value = bc_value if target == "lane" else float(sc_value)

    return {
        "sample_clock": float(sc_value),
        "bit_clock": float(bc_value),
        "mode": mode,
        "jesd_class": jesd_class,
        "M": conv.M,
        "L": conv.L,
        "Np": conv.Np,
        "F": conv.F,
        "S": conv.S,
        "K": conv.K,
        "clock_config": None,
        "fpga_config": None,
        "objective_value": float(obj_value),
    }


def _solve_one_mode_with_clock(
    conv_template: converter,
    clock_template: object,
    fpga_template: fpga,
    vcxo: float,
    jesd_class: str,
    mode: str,
    target: str,
    sense: str,
) -> dict:
    """Solve for the extreme rate within a single mode using a full clock chain.

    Uses ``adijif.system`` to wire the clock chip, converter, and FPGA. The
    converter's ``_sample_clock`` is replaced with an integer variable so the
    solver chooses it under the user objective; range-validation hooks that
    can't tolerate a solver expression are bypassed (variable bounds enforce
    the same limits).

    Raises ``_InfeasibleMode`` when the mode cannot be solved,
    ``_RefusedMode``, which holds the ``ValueError``, when a part refuses
    its settings with the framing of the mode, and ``_CrashedMode``, which
    holds the error, when the code of a model fails. The solved configuration
    is checked with ``system.verify_solution`` like the result of any solve.
    """
    import adijif  # local: utils sits below system in the dependency graph
    from adijif.sys.verification import sysref_above_the_limit

    if conv_template.L > fpga_template.max_serdes_lanes:
        raise _InfeasibleMode()

    # One copy of all three, so that an FPGA setting keyed by the converter
    # ({conv: value}) is keyed by the copied converter in the copied FPGA
    conv_local, clock_local, fpga_local = copy.deepcopy(
        (conv_template, clock_template, fpga_template)
    )

    try:
        conv_local.set_quick_configuration_mode(mode, jesd_class)
    except Exception as e:
        raise _skipped(e) from e

    if conv_local.instances * conv_local.L > fpga_local.max_serdes_lanes:
        raise _InfeasibleMode()

    sys_obj = adijif.system(
        type(conv_local).__name__,
        type(clock_local).__name__,
        type(fpga_local).__name__,
        vcxo,
        solver="CPLEX",
    )
    # Override the system's freshly-constructed components with the user's
    # deep-copies, rebinding each to the system's shared solver model.
    sys_obj.converter = conv_local
    sys_obj.converter.model = sys_obj.model
    sys_obj.clock = clock_local
    sys_obj.clock.model = sys_obj.model
    sys_obj.fpga = fpga_local
    sys_obj.fpga.model = sys_obj.model

    bc_min = conv_local.bit_clock_min_available[jesd_class]
    bc_max = conv_local.bit_clock_max_available[jesd_class]
    fpga_cap = _fpga_max_lane_rate(fpga_local)
    bc_max = min(bc_max, fpga_cap)

    factor = (conv_local.L * conv_local.encoding_n) / (
        conv_local.encoding_d * conv_local.M * conv_local.Np
    )
    sc_min = bc_min * factor
    sc_max = bc_max * factor
    dev_sc_min = getattr(conv_local, "sample_clock_min", None)
    if dev_sc_min is not None:
        sc_min = max(sc_min, dev_sc_min)
    dev_sc_max = getattr(conv_local, "sample_clock_max", None)
    if dev_sc_max is not None:
        sc_max = min(sc_max, dev_sc_max)
    if sc_min > sc_max:
        raise _InfeasibleMode()

    sc_var = integer_var(int(sc_min), int(sc_max), name="sample_clock")
    sys_obj.converter._sample_clock = sc_var

    # Skip scalar-range validation hooks that can't handle a CpoExpr. The
    # integer_var bounds enforce the same limits at solve time.
    sys_obj.converter._skip_clock_validation = True
    sys_obj.converter._check_jesd_config = lambda: None
    sys_obj.converter._check_valid_internal_configuration = lambda: None

    expr_target = (
        sys_obj.converter.bit_clock
        if target == "lane"
        else sys_obj.converter.sample_clock
    )
    sys_obj.add_objective(
        expr_target,
        sense=sense,
        tier=0,
        name=f"find_extreme_rate.{target}_{sense}",
    )

    try:
        sys_obj.initialize()
        sys_obj._solve_cplex()
    except Exception as e:
        # A part refuses a setting with a ValueError. Some hold for every
        # mode: a PLL or QPLL output rate the transceiver lacks, settings
        # that contradict each other, a dict keyed by a converter that is
        # not the one searched. Then no mode is left, and the caller sees
        # this. Others depend on the framing, as a SYSREF period does on F
        # and K. "No solution found" is the answer of the solver. The rest
        # are errors of model code, such as one that cannot take a solver
        # expression as sample clock.
        raise _skipped(e) from e

    sc_value = sys_obj._solution.get_value(sc_var)
    # Rebind to a scalar so component get_config() calls (which compare
    # bit_clock to PLL outputs as plain numbers) work normally.
    sys_obj.converter._sample_clock = float(sc_value)
    full_config = sys_obj._get_configs()
    # _solve_cplex and _get_configs are what do_solve calls; so is this
    sys_obj.verify_solution(full_config)

    bc_value = (
        (conv_local.M / conv_local.L)
        * conv_local.Np
        * (conv_local.encoding_d / conv_local.encoding_n)
        * sc_value
    )
    obj_value = bc_value if target == "lane" else float(sc_value)

    return {
        "sample_clock": float(sc_value),
        "bit_clock": float(bc_value),
        "mode": mode,
        "jesd_class": jesd_class,
        "M": conv_local.M,
        "L": conv_local.L,
        "Np": conv_local.Np,
        "F": conv_local.F,
        "S": conv_local.S,
        "K": conv_local.K,
        "clock_config": full_config.get("clock"),
        "fpga_config": {
            k: v for k, v in full_config.items() if k.startswith("fpga_")
        },
        "objective_value": float(obj_value),
        "_note": sysref_above_the_limit(sys_obj, full_config),
    }


def find_extreme_rate(
    conv: converter,
    *,
    target: str = "lane",
    sense: str = "max",
    fpga: Optional[fpga] = None,
    clock: Optional[object] = None,
    vcxo: Optional[float] = None,
    mode: Optional[str] = None,
    jesd_class: Optional[str] = None,
    solver: str = "CPLEX",
) -> dict:
    """Find the max or min lane rate or sample rate for a converter.

    Two modes:

    - **Constraint-only** (default): builds a small CPLEX model per JESD
      mode, bounds ``sample_clock`` by the JESD class and (if ``fpga`` is
      given) the FPGA's QPLL VCO cap, and optimizes the chosen target.
      The FPGA model is not built. The cap is the highest lane rate of
      QPLL0 and follows ``fpga.qpll_clkout_rate`` when that is set for
      every link (one rate or a list). ``sys_clk_select``, the ``force_``
      flags, ``disable_qpll1``, a ``qpll_clkout_rate`` dict,
      ``xcvr_pll_dividers``, ``xcvr_pll_fractional_n``, ``shared_quads``,
      ``out_clk_select`` and ``ref_clock_constraint`` are not taken into account, as in :func:`get_max_sample_rates`.
    - **Full clock chain** (when ``clock`` is supplied): also wires the
      clock chip through ``adijif.system`` so the solution must be
      reachable by the clock chip's dividers. Requires ``fpga`` and
      ``vcxo``.

    When ``mode`` is omitted, every mode in
    ``conv.quick_configuration_modes`` is tried and the best result is
    returned. A mode that a part refuses with its settings is left out,
    such as one whose multiframe ``fpga.sysref_period`` does not fit, and so
    is one the code of a model fails on. The best of the others is then the
    result, and one ``UserWarning`` counts the modes left out and gives the
    reason for the first: with another setting one of them can have a better
    rate. If no mode is left, the error of the part is raised, or one that
    names the error of the model. A mode without a solution is left out
    without a word. The input ``conv`` (and ``clock``, ``fpga``) is not
    mutated; each attempt runs on a deep copy.

    With a clock chain every setting of ``fpga`` is applied as in a system
    solve, a dict keyed by ``conv`` included, and each solved mode is
    checked with :meth:`adijif.system.verify_solution`. A SYSREF above the
    limit of the converter is a ``UserWarning``, as in a solve.

    Args:
        conv: Converter object to evaluate. Nested converters (MxFE /
            transceivers) are not supported -- pass the rx or tx side
            directly.
        target: ``"lane"`` to optimize ``bit_clock``, ``"sample"`` for
            ``sample_clock``.
        sense: ``"max"`` (default) or ``"min"``.
        fpga: Optional FPGA object. When supplied, its lane-count and
            QPLL-derived max lane rate bound the search. Required when
            ``clock`` is supplied. Its PLL settings are applied in full
            only with a clock chain; see the two modes above.
        clock: Optional clock chip. When supplied, the solver also
            satisfies the clock-chain dividers, and ``fpga`` and ``vcxo``
            are required.
        vcxo: VCXO frequency in Hz. Required when ``clock`` is supplied,
            unless that is a ``fixed_clock``.
        mode: Optional JESD quick-configuration mode key. If omitted, all
            modes are enumerated.
        jesd_class: ``"jesd204b"`` or ``"jesd204c"``. Required only when
            ``mode`` is set and ambiguous across classes.
        solver: Currently only ``"CPLEX"`` is supported.

    Returns:
        dict: Resulting configuration. Keys: ``sample_clock``, ``bit_clock``,
        ``mode``, ``jesd_class``, ``M``, ``L``, ``Np``, ``F``, ``S``, ``K``,
        ``clock_config``, ``fpga_config``, ``objective_value``.
        ``clock_config`` and ``fpga_config`` are populated only when the
        respective component is supplied. ``M`` and ``L`` are those of one
        chip. Where several share the FPGA link (``conv.instances``) the
        lanes of all of them have to fit.

    Raises:
        ValueError: Invalid ``target``, ``sense``, or mode arguments, or
            ``clock`` supplied without ``fpga``/``vcxo``. Also a
            ``fpga.qpll_clkout_rate`` for every link that the transceiver
            has none of, and with a clock chain any other setting that a
            part refuses with every mode that is left to try: one of
            ``fpga`` that its transceiver cannot do, that contradicts
            another one, or that is keyed by a converter other than
            ``conv``.
        NotImplementedError: ``solver != "CPLEX"`` or CPLEX is not installed.
        adijif.SolutionVerificationError: A solved mode of the clock chain
            breaks a clock rule.
        RuntimeError: No mode was solved, and the code of a model failed on
            at least one. The error it failed with is named and is the cause.
        Exception: No feasible mode found, or the converter is nested.
    """
    if target not in ("lane", "sample"):
        raise ValueError(f"target must be 'lane' or 'sample', got {target!r}")
    if sense not in ("max", "min"):
        raise ValueError(f"sense must be 'max' or 'min', got {sense!r}")
    if solver != "CPLEX":
        raise NotImplementedError(
            "find_extreme_rate currently only supports solver='CPLEX'"
        )
    if not cplex_solver:
        raise NotImplementedError(
            "find_extreme_rate requires CPLEX/docplex. "
            "Install with: pip install 'pyadi-jif[cplex]'"
        )
    if clock is not None:
        if fpga is None:
            raise ValueError(
                "find_extreme_rate requires fpga when clock is supplied "
                "(no-FPGA clock-chain solving is not supported)."
            )
        if vcxo is None and clock.is_a_part:
            raise ValueError("vcxo is required when clock is supplied")
    elif vcxo is not None:
        raise ValueError("vcxo is only meaningful when clock is supplied")
    if getattr(conv, "_nested", False):
        raise Exception(
            f"{conv.name} is a nested device; pass the rx or tx side "
            "(e.g. ad9081_rx) directly."
        )

    modes_to_try = _enumerate_modes(conv, mode, jesd_class)

    fpga_max_lane_rate = (
        _fpga_max_lane_rate(fpga)
        if (fpga is not None and clock is None)
        else None
    )
    fpga_max_lanes = (
        fpga.max_serdes_lanes if (fpga is not None and clock is None) else None
    )

    best: Optional[dict] = None
    refused: List[tuple] = []
    crashed: List[tuple] = []
    infeasible: List[tuple] = []
    for jc, m in modes_to_try:
        try:
            if clock is not None:
                result = _solve_one_mode_with_clock(
                    conv, clock, fpga, vcxo, jc, m, target, sense
                )
            else:
                result = _solve_one_mode(
                    conv,
                    jc,
                    m,
                    target,
                    sense,
                    fpga_max_lane_rate,
                    fpga_max_lanes,
                )
        except _InfeasibleMode as e:
            kinds = {_RefusedMode: refused, _CrashedMode: crashed}
            if e.args:
                kinds.get(type(e), infeasible).append((jc, m, e.args[0]))
            continue
        if best is None:
            best = result
            continue
        if sense == "max":
            if result["objective_value"] > best["objective_value"]:
                best = result
        else:
            if result["objective_value"] < best["objective_value"]:
                best = result

    if best is None:
        raise _no_mode_left(
            conv, len(modes_to_try), refused, crashed, infeasible
        )
    if refused or crashed:
        warnings.warn(
            f"The search left out some of the {len(modes_to_try)} JESD modes "
            f"of {conv.name}, and one of these could have a better rate."
            + _first_reason("are refused", refused)
            + ("." if refused and crashed else "")
            + _first_reason("stopped with an error in a model", crashed),
            stacklevel=2,
        )
    note = best.pop("_note", "")
    if note:
        warnings.warn(note, stacklevel=2)
    return best
