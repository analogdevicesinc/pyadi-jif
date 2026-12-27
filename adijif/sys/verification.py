"""Checks run on a solved configuration before it is returned.

A solver result is only as good as the engine behind it. IBM CP Optimizer
can return a solution for a model that holds two different equalities on the
same float expression, meeting one of them and breaking the other. Each check
here takes the values a solve returned and works a rule out again in plain
Python, so a broken rule is reported instead of handed to the caller.

A check is a callable ``check(system, config) -> List[Violation]``. The
checks a system runs are the entries of ``system.solution_checks``, which
starts as a copy of :data:`DEFAULT_CHECKS`.
"""

from dataclasses import dataclass
from numbers import Real
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

if TYPE_CHECKING:
    from adijif.system import system as systemc

TOLERANCE_HZ = 1.0
"""Largest difference, in hertz, between a returned rate and its rule."""


@dataclass(frozen=True)
class Violation:
    """One rule that a returned value does not meet.

    Attributes:
        clock: Name of the clock the rule is about.
        expected: Rate in hertz the rule asks for (the bound for ``>=`` and
            ``<=``, the nearest allowed rate for ``in``).
        actual: Rate in hertz the solve returned.
        rule: What asks for the expected rate.
        relation: ``"=="``, ``">="``, ``"<="`` or ``"in"``.
    """

    clock: str
    expected: float
    actual: float
    rule: str
    relation: str = "=="

    def __str__(self) -> str:
        """Describe the violation in one line.

        Returns:
            str: Clock name, expected and returned rate, and the rule.
        """
        return (
            f"{self.clock}: expected {self.relation} {self.expected} Hz, "
            f"got {self.actual} Hz ({self.rule})"
        )


class SolutionVerificationError(Exception):
    """A solver result breaks a rule it was required to meet.

    Attributes:
        violations: Every :class:`Violation` found in the result.
    """

    def __init__(self, violations: List[Violation]) -> None:
        """Build the error from the violations found.

        Args:
            violations: Violations found in the solved configuration.
        """
        self.violations = list(violations)
        lines = "\n".join(f"  - {v}" for v in self.violations)
        super().__init__(
            "The solver returned a solution that breaks "
            f"{len(self.violations)} clock rule(s):\n{lines}\n"
            "The model most likely holds two contradicting constraints on "
            "the same clock (a pinned rate on top of a built-in rule such "
            "as the FPGA ref_clock_constraint)."
        )


SolutionCheck = Callable[["systemc", Dict], List[Violation]]


def _is_number(value: Any) -> bool:
    return isinstance(value, Real) and not isinstance(value, bool)


def output_clock_rates(config: Dict) -> Dict[str, float]:
    """Collect the rate of every output clock in a solved configuration.

    Args:
        config: Configuration as returned by ``system.solve``.

    Returns:
        Dict[str, float]: Rate in hertz per output clock name, over the clock
        chip and every external PLL.
    """
    rates: Dict[str, float] = {}
    for section in config.values():
        if not isinstance(section, dict):
            continue
        outputs = section.get("output_clocks")
        if not isinstance(outputs, dict):
            continue
        for name, output in outputs.items():
            if isinstance(output, dict) and _is_number(output.get("rate")):
                rates[name] = output["rate"]
    return rates


def check_user_clock_constraints(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check the returned rates against the constraints the user added.

    Covers every constraint added with ``ClocksBundle.constrain`` and every
    rate passed to ``solve`` or ``initialize``. A constraint against a raw
    solver expression has no value to compare with and is skipped, and so is
    a clock that the configuration does not report.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per constraint that is not met.
    """
    reported_names = system._clock_solution_names
    rates = output_clock_rates(config)
    violations: List[Violation] = []
    for record in system._clock_constraints:
        reported = reported_names.get(record.name, record.name)
        actual = rates.get(reported)
        if actual is None:
            continue
        label = record.name
        if reported != record.name:
            label = f"{record.name} ({reported})"
        rule = "user clock constraint"
        relation = "=="
        expected = record.value

        if record.kind == "choices":
            relation = "in"
            rule = f"user clock constraint, choices {list(record.value)}"
            expected = min(record.value, key=lambda c: abs(c - actual))
            met = abs(actual - expected) <= TOLERANCE_HZ
        elif isinstance(expected, str):
            rule = f"user clock constraint, equal to clock {expected}"
            expected = rates.get(reported_names.get(expected, expected))
            if expected is None:
                continue
            met = abs(actual - expected) <= TOLERANCE_HZ
        elif not record.is_numeric:
            continue
        elif record.kind == "min":
            relation = ">="
            met = actual >= expected - TOLERANCE_HZ
        elif record.kind == "max":
            relation = "<="
            met = actual <= expected + TOLERANCE_HZ
        else:
            met = abs(actual - expected) <= TOLERANCE_HZ

        if not met:
            violations.append(
                Violation(label, float(expected), actual, rule, relation)
            )
    return violations


def _divider_source_rate(clock: Any, cfg: Dict) -> Optional[float]:
    """Rate at the input of a clock chip's output dividers.

    Worked out from the values ``get_config`` returns, with the formula the
    model of each chip uses for an output.

    Args:
        clock: Clock chip object.
        cfg: Its solved configuration.

    Returns:
        Optional[float]: Rate in hertz, or None for a chip that is not
        listed here or whose configuration lacks a value.
    """
    formulas: Dict[str, Callable[[Dict], float]] = {
        "hmc7044": lambda c: c["vcxo"] * c["vcxo_doubler"] * c["n2"] / c["r2"],
        "ad9523_1": lambda c: c["vcxo"] / c["r2"] * c["n2"] / c["m1"],
        "ad9528": lambda c: c["vco"] / c["m1"],
        "ltc6952": lambda c: c["vcxo"] * c["n2"] / c["r2"],
        "ltc6953": lambda c: c["input_ref"],
    }
    for cls in type(clock).__mro__:
        formula = formulas.get(cls.__name__)
        if formula is None:
            continue
        try:
            source = formula(cfg)
        except (KeyError, TypeError, ZeroDivisionError):
            return None
        return source if _is_number(source) else None
    return None


def check_clock_chip_outputs(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check each clock chip output against the chip's own arithmetic.

    An output at ``rate`` behind ``divider`` needs ``rate * divider`` to be
    the rate that feeds the output dividers, which follows from the
    reference and the PLL dividers in the same configuration.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per output whose rate and divider do not
        fit the rest of the clock chip configuration.
    """
    cfg = config.get("clock")
    if not isinstance(cfg, dict):
        return []
    outputs = cfg.get("output_clocks")
    if not isinstance(outputs, dict):
        return []
    source = _divider_source_rate(system.clock, cfg)
    if source is None:
        return []
    violations: List[Violation] = []
    for name, output in outputs.items():
        rate, divider = output.get("rate"), output.get("divider")
        if not _is_number(rate) or not _is_number(divider) or not divider:
            continue
        expected = source / divider
        if abs(rate - expected) > TOLERANCE_HZ:
            violations.append(
                Violation(
                    name,
                    expected,
                    rate,
                    f"clock chip arithmetic: {source} Hz / divider {divider}",
                )
            )
    return violations


def check_fpga_reference_rule(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check the FPGA reference clock against the link clock rules.

    The link layer runs at lane rate / 40 (JESD204B) or lane rate / 66
    (JESD204C). Two rules of the Xilinx model tie the transceiver reference
    to it: the ``ref_clock_constraint`` setting (``CORE_CLOCK``: reference ==
    link clock, ``CORE_CLOCK_DIV2``: half of it) and the reported
    ``out_clk_select`` (``XCVR_REFCLK``: reference == link clock,
    ``XCVR_REFCLK_DIV2``: reference == 2 * link clock, ``XCVR_PROGDIV_CLK``:
    no relation).

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per reference clock and rate it should
        have had.
    """
    fpga = system.fpga
    if not hasattr(fpga, "ref_clock_constraint"):
        return []
    outputs = config.get("clock", {}).get("output_clocks")
    if not isinstance(outputs, dict):
        return []

    names: List[str] = []
    converters = system.converter
    for conv in converters if isinstance(converters, list) else [converters]:
        names.extend(conv._nested if conv._nested else [conv.name])

    violations: List[Violation] = []
    for name in names:
        fpga_cfg = config.get(f"fpga_{name}")
        jesd_cfg = config.get(f"jesd_{name}")
        clock = f"{fpga.name}_{name}_ref_clk"
        ref = outputs.get(clock, {}).get("rate")
        if not isinstance(fpga_cfg, dict) or not isinstance(jesd_cfg, dict):
            continue
        bit_clock = jesd_cfg.get("bit_clock")
        if not _is_number(ref) or not _is_number(bit_clock):
            continue
        if jesd_cfg.get("jesd_class") == "jesd204b":
            link_clock = bit_clock / 40
        else:
            link_clock = bit_clock / 66

        rules: Dict[float, List[str]] = {}
        constraint = fpga.ref_clock_constraint
        if constraint == "CORE_CLOCK":
            rules.setdefault(link_clock, []).append(
                "ref_clock_constraint CORE_CLOCK: reference == link clock"
            )
        elif constraint == "CORE_CLOCK_DIV2":
            rules.setdefault(link_clock / 2, []).append(
                "ref_clock_constraint CORE_CLOCK_DIV2: "
                "reference == link clock / 2"
            )
        select = fpga_cfg.get("out_clk_select")
        if select == "XCVR_REFCLK":
            rules.setdefault(link_clock, []).append(
                "out_clk_select XCVR_REFCLK: reference == link clock"
            )
        elif select == "XCVR_REFCLK_DIV2":
            rules.setdefault(link_clock * 2, []).append(
                "out_clk_select XCVR_REFCLK_DIV2: reference == 2 * link clock"
            )

        for expected, why in rules.items():
            if abs(ref - expected) > TOLERANCE_HZ:
                violations.append(
                    Violation(clock, expected, ref, "; ".join(why))
                )
    return violations


DEFAULT_CHECKS: List[SolutionCheck] = [
    check_user_clock_constraints,
    check_clock_chip_outputs,
    check_fpga_reference_rule,
]
"""Checks a new system runs after every solve, in this order."""
