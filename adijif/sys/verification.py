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

import math
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from numbers import Real
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

from adijif.fpgas.fpga import fpga_link_size
from adijif.gekko_trans import _exceeds, _fraction_noise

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
        unit: What ``expected`` and ``actual`` count. ``Hz``, except for a
            rule about the size of a link. Empty for a divider.
    """

    clock: str
    expected: float
    actual: float
    rule: str
    relation: str = "=="
    unit: str = "Hz"

    def __str__(self) -> str:
        """Describe the violation in one line.

        Returns:
            str: Clock name, expected and returned rate, and the rule.
        """
        unit = f" {self.unit}" if self.unit else ""
        return (
            f"{self.clock}: expected {self.relation} {self.expected}"
            f"{unit}, got {self.actual}{unit} ({self.rule})"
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
        "ad9516": lambda c: c["vcxo"] / c["vco_divider"],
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


def _link_names(system: "systemc") -> List[str]:
    """Name every link has in a configuration, as in ``jesd_<name>``.

    Args:
        system: Solved system.

    Returns:
        List[str]: The name of the converter, or of each part of one that
        holds several links.
    """
    names: List[str] = []
    converters = system.converter
    for conv in converters if isinstance(converters, list) else [converters]:
        names.extend(conv._nested if conv._nested else [conv.name])
    return names


def _sysref_generator_source(clock: Any, cfg: Dict) -> float:
    """Rate the K divider of the AD9528 SYSREF generator divides.

    The input of the generator is the input of the PLL2 phase detector, or
    the VCXO itself (``sysref_external``), which the doubler and R1 of PLL2
    have no part in. A fixed divider by two follows.

    Args:
        clock: The AD9528.
        cfg: Its solved configuration.

    Returns:
        float: Rate in hertz behind the divider by two.
    """
    source = cfg["vcxo"] / 2
    if clock.sysref_external:
        return source
    return source * (2 if clock.use_vcxo_double else 1) / cfg["r1"]


def _sysref_generator_violations(
    system: "systemc", cfg: Dict
) -> List[Violation]:
    """Check the outputs that carry SYSREF of the AD9528 generator.

    There is one generator with one K divider, and every output has its
    rate.

    Args:
        system: Solved system.
        cfg: Clock chip section of the configuration.

    Returns:
        List[Violation]: One entry per output and rule that is not met. An
        output with a wrong K is listed whatever the difference in rate.
    """
    clock = system.clock
    made = {
        name: output
        for name, output in cfg["output_clocks"].items()
        if output.get("source") == "sysref_generator"
    }
    if not made and "k" not in cfg:
        return []
    source = _sysref_generator_source(clock, cfg)
    lowest, highest = min(clock.k_available), max(clock.k_available)

    def nearest(k: Any) -> int:
        """Find the K divider the chip can hold that is closest to a value."""
        whole = round(k) if _is_number(k) else lowest
        return min(max(whole, lowest), highest)

    shared = cfg.get("k")
    found = [("sysref", cfg.get("sysref"), shared)]
    found += [
        (name, output.get("rate"), output.get("k_divider"))
        for name, output in made.items()
    ]
    violations: List[Violation] = []
    for name, rate, k in found:
        expected = source / nearest(k)
        actual = rate if _is_number(rate) else float("nan")
        why = f"SYSREF generator: {source} Hz / K divider {k}"
        if k != nearest(k):
            why += f", which is no whole number of {lowest} to {highest}"
        elif abs(actual - expected) <= min(TOLERANCE_HZ, expected * 1e-6):
            if k == shared:
                continue
            why += f", and the one K divider of the chip is {shared}"
            expected = source / nearest(shared)
        violations.append(Violation(name, expected, actual, why))
    return violations


def _multiframe_violations(system: "systemc", config: Dict) -> List[Violation]:
    """Check that each SYSREF divides the multiframe clock of its link.

    That holds whatever chip makes it, the clock chip or a SYSREF PLL, and
    with which of its dividers. The counter in the FPGA has a check of its
    own, :func:`check_fpga_sysref`.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per link whose LMFC (LEMC) is no whole
        multiple of the SYSREF an output of the solution has for it, or one
        its ``sysref_ratios`` was set to leave out.
    """
    links = dict(system._named_links())
    violations: List[Violation] = []
    rates = output_clock_rates(config)
    for link in _link_names(system):
        name = f"{link}_sysref"
        lmfc = config.get(f"jesd_{link}", {}).get("multiframe_clock")
        rate = rates.get(name)
        if not _is_number(lmfc) or not _is_number(rate) or rate <= 0:
            continue
        fraction = lmfc / max(1, round(lmfc / rate))
        if abs(rate - fraction) > fraction * 1e-9:
            violations.append(
                Violation(
                    name,
                    fraction,
                    rate,
                    f"SYSREF divides the multiframe clock of {lmfc} Hz",
                )
            )
        elif not links[link]._takes_sysref_ratio(lmfc / rate):
            offered = links[link].sysref_ratios
            closest = min(offered, key=lambda ratio: abs(ratio - lmfc / rate))
            violations.append(
                Violation(
                    name,
                    lmfc / closest,
                    rate,
                    f"sysref_ratios of the link: {lmfc} Hz over one of"
                    f" {[*offered]}",
                )
            )
    return violations


def check_given_rates(system: "systemc", config: Dict) -> List[Violation]:
    """Check the clocks whose rate is given and not solved for.

    A clock from outside the board (``external_clock``) has no dividers its
    rate could be worked out from. What is reported has to be the rate it
    was given.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per output with another rate.
    """
    rates = output_clock_rates(config)
    return [
        Violation(name, given, rates[name], "the rate is given")
        for name, given in system._given_rates().items()
        if name in rates and abs(rates[name] - given) > TOLERANCE_HZ
    ]


def check_clock_chip_outputs(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check each clock chip output against the chip's own arithmetic.

    An output at ``rate`` behind ``divider`` needs ``rate * divider`` to be
    the rate that feeds the output dividers, which follows from the
    reference and the PLL dividers in the same configuration. An output
    with the SYSREF of a generator (AD9528) has no channel divider and is
    held against the K divider of the generator. The SYSREF of a link has
    to divide its multiframe clock, whether a clock chip or a SYSREF PLL
    makes it, and a SYSREF rate set on the clock chip has to be there as
    well.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per output whose rate and divider do not
        fit the rest of the clock chip configuration, or whose rate does
        not fit the link.
    """
    cfg = config.get("clock")
    if not isinstance(cfg, dict):
        return []
    outputs = cfg.get("output_clocks")
    if not isinstance(outputs, dict):
        return []
    violations = _multiframe_violations(system, config)
    source = _divider_source_rate(system.clock, cfg)
    if source is None:
        return violations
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
    if any(cls.__name__ == "ad9528" for cls in type(system.clock).__mro__):
        violations += _sysref_generator_violations(system, cfg)
        violations += _requested_sysref_violations(system, cfg)
    if any(cls.__name__ == "ad9516" for cls in type(system.clock).__mro__):
        violations += _distribution_violations(system.clock, cfg)
    return violations


def _distribution_violations(clock: Any, cfg: Dict) -> List[Violation]:
    """Check the dividers, the outputs and the limits of an AD9516.

    Its five channel dividers have two outputs each, and the last two of
    them have two stages. Each output makes one clock, the one that
    ``clock.outputs`` gives it where that has one.

    Args:
        clock: The AD9516.
        cfg: Its solved configuration, with a ``vcxo`` and a
            ``vco_divider``.

    Returns:
        List[Violation]: One entry per divider that no setting allows, per
        output with another clock or another divider than it can have, and
        per rate above its limit.
    """
    violations: List[Violation] = []
    unknown = float("nan")

    def differs(
        what: str, expected: Any, actual: Any, why: str, relation: str = "=="
    ) -> None:
        violations.append(
            Violation(what, expected, actual, why, relation, unit="")
        )

    for name, allowed in clock._divider_choices().items():
        value = cfg.get(name)
        if value is not None and value not in allowed:
            nearest = min(allowed, key=lambda choice: abs(choice - value))
            why = f"the setting {name} of the {clock.name}"
            relation = "==" if len(allowed) == 1 else "in"
            differs(f"divider {name}", nearest, value, why, relation)

    limits = [
        ("CLK", cfg["vcxo"], clock.clk_max, "clk_max"),
        (
            "input of the channel dividers",
            cfg["vcxo"] / cfg["vco_divider"],
            clock.channel_divider_max,
            "channel_divider_max",
        ),
    ]
    made: Dict[str, str] = {out: name for name, out in clock.outputs.items()}
    seen = set()
    for name, entry in cfg["output_clocks"].items():
        out = entry.get("output")
        if out not in clock.output_names:
            why = f"output of the {clock.name} that makes it"
            differs(name, unknown, unknown, why, "in")
            continue
        number = clock.output_names.index(out)
        wanted = clock.outputs.get(name, out)
        if wanted != out:
            why = f"the setting outputs has {wanted} for it, not {out}"
            differs(name, clock.output_names.index(wanted), number, why)
        elif made.get(out, name) != name or out in seen:
            why = f"{out} makes {made.get(out)}"
            differs(name, unknown, number, why)
        seen.add(out)
        made[out] = name
        stages = clock._stages_of(out)
        values = [cfg.get(stage, unknown) for stage in stages]
        if len(values) > 1 and values[0] == 1 and values[1] != 1:
            why = f"{stages[1]} is not used without {stages[0]}"
            differs(f"divider {stages[1]}", 1, values[1], why)
        total = math.prod(values)
        if entry.get("divider") != total:
            why = f"{' * '.join(stages)}, of {out}"
            differs(name, total, entry.get("divider", unknown), why)
        limit, setting = clock._limit_of(out)
        limits.append((f"{name} ({out})", entry["rate"], limit, setting))
    for what, rate, limit, setting in limits:
        if _exceeds(rate, limit):
            why = f"{setting} of the {clock.name}"
            violations.append(Violation(what, limit, rate, why, "<="))
    return violations


def _requested_sysref_violations(
    system: "systemc", cfg: Dict
) -> List[Violation]:
    """Check SYSREF of an AD9528 against the rate set as ``clock.sysref``.

    Args:
        system: Solved system.
        cfg: Clock chip section of the configuration.

    Returns:
        List[Violation]: One entry per SYSREF with another rate.
    """
    clock = system.clock
    wanted = clock._sysref
    if wanted is None:
        return []
    if clock.sysref_from == "generator":
        rates = {"sysref": cfg.get("sysref")}
    else:
        rates = {
            f"{link}_sysref": cfg["output_clocks"][f"{link}_sysref"]["rate"]
            for link in (*_link_names(system), system.fpga.name)
            if f"{link}_sysref" in cfg["output_clocks"]
        }
    return [
        Violation(
            name,
            wanted,
            rate if _is_number(rate) else float("nan"),
            "clock.sysref asks for this rate",
        )
        for name, rate in rates.items()
        if not _is_number(rate)
        or abs(rate - wanted) > clock._sysref_tolerance(wanted)
    ]


def _link_clock(jesd_cfg: Dict) -> Optional[float]:
    """Rate of the link clock of a link.

    Args:
        jesd_cfg: The ``jesd_<name>`` section of a solved configuration.

    Returns:
        Optional[float]: Lane rate / 40 (JESD204B) or lane rate / 66
        (JESD204C) in hertz, None when the section has no lane rate.
    """
    bit_clock = jesd_cfg.get("bit_clock")
    if not _is_number(bit_clock):
        return None
    return bit_clock / (40 if jesd_cfg.get("jesd_class") == "jesd204b" else 66)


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
    no relation). A JESD204C link on a GTH has an output clock of twice the
    link clock, so these two then ask for a reference of 2 and 4 times the
    link clock. The select only holds for a link whose link clock is the
    output clock of the transceiver, not for one with ``link_clock_source``
    ``device_clock``. Whatever the rule, the reference has to be within
    ``ref_clock_min`` and ``ref_clock_max`` of the FPGA.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per reference clock and rate it should
        have had, and per limit it is beyond.
    """
    fpga = system.fpga
    if not hasattr(fpga, "ref_clock_constraint"):
        return []
    outputs = config.get("clock", {}).get("output_clocks")
    if not isinstance(outputs, dict):
        return []

    violations: List[Violation] = []
    for name in _link_names(system):
        fpga_cfg = config.get(f"fpga_{name}")
        jesd_cfg = config.get(f"jesd_{name}")
        clock = f"{fpga.name}_{name}_ref_clk"
        ref = outputs.get(clock, {}).get("rate")
        if not isinstance(fpga_cfg, dict) or not isinstance(jesd_cfg, dict):
            continue
        link_clock = _link_clock(jesd_cfg)
        if not _is_number(ref):
            continue
        for relation, limit, met in (
            (
                ">=",
                fpga.ref_clock_min,
                ref >= fpga.ref_clock_min - TOLERANCE_HZ,
            ),
            (
                "<=",
                fpga.ref_clock_max,
                ref <= fpga.ref_clock_max + TOLERANCE_HZ,
            ),
        ):
            if not met:
                setting = (
                    "ref_clock_min" if relation == ">=" else "ref_clock_max"
                )
                why = f"{setting} of the {fpga.transceiver_type}"
                violations.append(Violation(clock, limit, ref, why, relation))
        if link_clock is None:
            continue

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
        if fpga_cfg.get("link_clock_source") == "device_clock":
            select = None
        times = {"XCVR_REFCLK": 1, "XCVR_REFCLK_DIV2": 2}.get(select)
        if times is not None:
            times *= fpga._get_out_clk_ratio(jesd_cfg.get("jesd_class"))
            multiple = "link clock" if times == 1 else f"{times} * link clock"
            rules.setdefault(link_clock * times, []).append(
                f"out_clk_select {select}: reference == {multiple}"
            )

        for expected, why in rules.items():
            if abs(ref - expected) > TOLERANCE_HZ:
                violations.append(
                    Violation(clock, expected, ref, "; ".join(why))
                )
    return violations


def check_fpga_device_clock(system: "systemc", config: Dict) -> List[Violation]:
    """Check the device clock of each FPGA link at the source it comes from.

    The device clock runs at the sample rate over the samples the transport
    layer takes per clock. The clock that is there has to have that rate:
    the output of the clock chip (``external``), the link clock
    (``link_clock``), which is lane rate / 40 or lane rate / 66, or the
    transceiver reference (``ref_clock``). Of a clock generator in the
    ``fabric`` only the rate it should make is known, and nothing of how it
    does. Where the link clock comes from the same source, that has to have
    the rate of the link clock too, unless it is such a generator.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per link whose device clock has another
        rate, and per link that reports another rate for it.
    """
    outputs = config.get("clock", {}).get("output_clocks")
    if not isinstance(outputs, dict):
        return []

    violations: List[Violation] = []
    for name in _link_names(system):
        fpga_cfg = config.get(f"fpga_{name}")
        jesd_cfg = config.get(f"jesd_{name}")
        if not isinstance(fpga_cfg, dict) or not isinstance(jesd_cfg, dict):
            continue
        sample_clock = jesd_cfg.get("sample_clock")
        samples = fpga_cfg.get("transport_samples_per_clock")
        if not _is_number(sample_clock) or not _is_number(samples):
            continue
        expected = sample_clock / samples

        source = fpga_cfg.get("device_clock_source")
        clock, actual = f"device clock of {name}", None
        if source == "external":
            clock = f"{system.fpga.name}_{name}_device_clk"
            actual = outputs.get(clock, {}).get("rate")
        elif source == "ref_clock":
            clock = f"{system.fpga.name}_{name}_ref_clk"
            actual = outputs.get(clock, {}).get("rate")
        elif source == "link_clock":
            actual = _link_clock(jesd_cfg)
        why = f"device clock of {name} from {source}"
        found = {why: (clock, actual)}
        same = fpga_cfg.get("link_clock_source") == "device_clock"
        if same and source != "fabric":
            found[f"device clock of {name} as its link clock"] = (
                f"link clock of {name}",
                _link_clock(jesd_cfg),
            )
        if "device_clock_rate" in fpga_cfg:
            found[f"device_clock_rate reported for {name}"] = (
                f"device clock of {name}",
                fpga_cfg["device_clock_rate"],
            )
        for why, (clock, actual) in found.items():
            if _is_number(actual) and abs(actual - expected) > TOLERANCE_HZ:
                violations.append(
                    Violation(
                        clock,
                        expected,
                        actual,
                        f"{why}: {sample_clock} Hz / {samples} samples per "
                        "clock",
                    )
                )
    return violations


def _violations_of_the_sysref_to_the_fpga(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check the output with SYSREF for the FPGA against the links.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per link whose SYSREF has another rate
        and per link whose LMFC (LEMC) it does not divide. A SYSREF that
        was asked for and is not in the configuration has the rate nan.
    """
    if not system._fpga_gets_sysref:
        return []
    rates = output_clock_rates(config)
    output = f"{system.fpga.name}_sysref"
    actual = rates.get(output, float("nan"))
    violations: List[Violation] = []
    for name, link in system._named_links():
        if not link._takes_sysref:
            continue
        wanted = rates.get(f"{name}_sysref")
        if _is_number(wanted) and not (
            abs(actual - wanted) <= min(TOLERANCE_HZ, wanted * 1e-6)
        ):
            why = f"SYSREF of the FPGA has the rate of {name}_sysref"
            violations.append(Violation(output, wanted, actual, why))
        lmfc = config.get(f"jesd_{name}", {}).get("multiframe_clock")
        if not _is_number(lmfc) or not actual > 0:
            continue
        fraction = lmfc / max(1, round(lmfc / actual))
        if abs(actual - fraction) > fraction * 1e-9:
            why = f"SYSREF divides the multiframe clock of {name}, {lmfc} Hz"
            violations.append(Violation(output, fraction, actual, why))
    return violations


def check_fpga_sysref(system: "systemc", config: Dict) -> List[Violation]:
    """Check the SYSREF the FPGA makes and the one it gets.

    A counter on the device clock of a link makes the first
    (``sysref_source`` ``"fabric"``). Its rate is that clock over
    ``fpga.sysref_period``, and has to divide the LMFC or LEMC. The second
    is an output of the clock chip or a SYSREF PLL (``fpga.request_sysref``)
    with the rate of every link that takes SYSREF. A part with one SYSREF
    for all of its links has one rate for them, whoever makes it.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per SYSREF at another rate, and per one
        that does not divide the LMFC or LEMC.
    """
    violations = _violations_of_the_sysref_to_the_fpga(system, config)
    violations += _violations_of_one_sysref(system, config)
    for name, link in system._named_links():
        fpga_cfg = config.get(f"fpga_{name}")
        jesd_cfg = config.get(f"jesd_{name}")
        if (
            link.sysref_source != "fabric"
            or not isinstance(fpga_cfg, dict)
            or not isinstance(jesd_cfg, dict)
        ):
            continue
        clock = f"SYSREF of {name}"
        # A solution that does not say it is one without SYSREF
        actual = fpga_cfg.get("sysref_rate", 0)
        period = system.fpga._get_for_converter("sysref_period", link)
        device_clock = (
            jesd_cfg["sample_clock"] / fpga_cfg["transport_samples_per_clock"]
        )
        if abs(device_clock / period - actual) > TOLERANCE_HZ:
            violations.append(
                Violation(
                    clock,
                    device_clock / period,
                    actual,
                    f"sysref_period: device clock {device_clock} Hz / {period}",
                )
            )
        multiframe = jesd_cfg["multiframe_clock"]
        n = max(1, round(multiframe / actual)) if actual else 1
        if actual and abs(multiframe / n - actual) > TOLERANCE_HZ:
            violations.append(
                Violation(
                    clock,
                    multiframe / n,
                    actual,
                    f"SYSREF has to divide the LMFC or LEMC {multiframe} Hz",
                )
            )
    return violations


def sysref_above_the_limit(system: "systemc", config: Dict) -> str:
    """Name every SYSREF that is faster than its part takes.

    That is no violation. The generator of an AD9528 is held to the limit in
    the model; the dividers of other clock chips often do not reach so low,
    and a system with them would have no solution at all.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        str: One sentence with the rate and the limit of each, empty when
        all are within.
    """
    outputs = output_clock_rates(config)
    found: Dict[Any, List[str]] = {}
    for name, link in system._named_links():
        limit = link._sysref_max_hz
        rate = outputs.get(f"{name}_sysref")
        if link.sysref_source == "fabric":
            rate = (config.get(f"fpga_{name}") or {}).get("sysref_rate")
        elif not link._takes_sysref:
            continue
        if limit is None or not _is_number(rate):
            continue
        if rate > limit * (1 + 1e-9):
            what = name if name == link.name else f"{name} ({link.name})"
            found.setdefault((rate, limit), []).append(what)
    if not found:
        return ""
    return (
        "SYSREF is faster than the part takes: "
        + "; ".join(
            f"{rate:.12g} Hz for {', '.join(names)}, limit {limit} Hz"
            for (rate, limit), names in found.items()
        )
        + ". The solution is returned as it is"
    )


def _violations_of_one_sysref(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Compare the SYSREF rates of the links of a part that has one SYSREF.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per link with another rate than the
        first link of the part that takes SYSREF.
    """
    violations: List[Violation] = []
    outputs = output_clock_rates(config)
    converters = system.converter
    for conv in converters if isinstance(converters, list) else [converters]:
        if not conv._one_sysref:
            continue
        rates = {}
        for name, link in system._links_of(conv):
            if link.sysref_source == "clock":
                rates[name] = outputs.get(f"{name}_sysref")
            elif link.sysref_source == "fabric":
                fpga_cfg = config.get(f"fpga_{name}") or {}
                rates[name] = fpga_cfg.get("sysref_rate")
        # One that is missing is for the checks of the outputs to report
        known = [(name, rate) for name, rate in rates.items() if rate]
        for name, rate in known[1:]:
            first, expected = known[0]
            if abs(rate - expected) > TOLERANCE_HZ:
                violations.append(
                    Violation(
                        f"SYSREF of {name}",
                        expected,
                        rate,
                        f"{conv.name} has one SYSREF: that of {first}",
                    )
                )
    return violations


def check_fpga_link_size(system: "systemc", config: Dict) -> List[Violation]:
    """Check the converters and lanes of each FPGA link against its chips.

    An FPGA link over several identical chips (``converter.instances``) has
    the converters and the lanes of all of them. Both scale by the same
    number, or the lanes would run at another rate than those of a chip.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per number of converters or lanes that
        is not that of all chips together.
    """
    violations: List[Violation] = []
    converters = system.converter
    for conv in converters if isinstance(converters, list) else [converters]:
        chips = conv.instances
        for name in conv._nested if conv._nested else [conv.name]:
            fpga_cfg = config.get(f"fpga_{name}")
            jesd_cfg = config.get(f"jesd_{name}")
            if not isinstance(fpga_cfg, dict) or not isinstance(jesd_cfg, dict):
                continue
            size = fpga_link_size(fpga_cfg, jesd_cfg)
            for key, unit in (("M", "converters"), ("L", "lanes")):
                expected = chips * jesd_cfg[key]
                if size[key] != expected:
                    violations.append(
                        Violation(
                            f"FPGA link of {name}",
                            expected,
                            size[key],
                            f"{conv.name}.instances: {chips} chips with "
                            f"{jesd_cfg[key]} each",
                            unit=unit,
                        )
                    )
    return violations


def check_fpga_pll_dividers(system: "systemc", config: Dict) -> List[Violation]:
    """Check the transceiver PLL of each link against the dividers given.

    ``fpga.xcvr_pll_dividers`` says which of the sets with one VCO a link
    has. The rates of a solution with another set are right all the same.
    A fraction next to a feedback divider needs
    ``fpga.xcvr_pll_fractional_n``.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per divider with another value, or that
        the PLL of the solution does not have, and per fraction that no
        setting allows.
    """
    fpga = system.fpga
    if not hasattr(fpga, "xcvr_pll_dividers"):
        return []
    violations: List[Violation] = []
    for name, link in system._named_links():
        fpga_cfg = config.get(f"fpga_{name}")
        if not isinstance(fpga_cfg, dict):
            continue
        fraction = fpga_cfg.get("sdm_data", 0)
        if fraction and not fpga._allows_fractional_n(link):
            violations.append(
                Violation(
                    f"sdm_data of the transceiver PLL of {name}",
                    0,
                    fraction,
                    "the feedback divider is a whole number unless "
                    "xcvr_pll_fractional_n of the FPGA allows a fraction",
                    unit="",
                )
            )
        dividers = fpga._get_for_converter("xcvr_pll_dividers", link) or {}
        for divider, expected in dividers.items():
            actual = fpga_cfg.get(divider, float("nan"))
            if actual != expected:
                violations.append(
                    Violation(
                        f"divider {divider} of the transceiver PLL of {name}",
                        expected,
                        actual,
                        "xcvr_pll_dividers of the FPGA gives this divider",
                        unit="",
                    )
                )
    return violations


def check_fpga_pll_rates(system: "systemc", config: Dict) -> List[Violation]:
    """Check the arithmetic of the transceiver PLL of each link.

    The reference and the dividers in front of the VCO make its rate, and the
    dividers behind it the lane rate. The model of the FPGA has these rules
    too. Here they hold for a stored or edited configuration as well, also
    where nothing gives the dividers (``xcvr_pll_dividers``).

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per VCO that the reference and the
        dividers do not make, per lane rate that the VCO does not make, per
        fraction that does not make it exactly, and per feedback divider that
        is not its whole part and its fraction.
    """
    fpga = system.fpga
    lane_rate_of = getattr(fpga, "_lane_rate_of", None)
    if lane_rate_of is None:
        return []
    violations: List[Violation] = []
    rates = output_clock_rates(config)
    for name, link in system._named_links():
        pll = config.get(f"fpga_{name}")
        if not isinstance(pll, dict) or not all(
            _is_number(pll.get(key)) for key in ("vco", "m", "d")
        ):
            continue
        what = f"of the transceiver PLL of {name}"
        n = pll.get("n")
        if n is None and "n1" in pll and "n2" in pll:
            n = pll["n1"] * pll["n2"]
        divider = pll.get("n_dot_frac", n)
        if _is_number(n) and "n_dot_frac" in pll:
            parts = n + pll.get("sdm_data", 0) / 2 ** pll.get("sdm_width", 0)
            if parts != divider:
                violations.append(
                    Violation(
                        f"feedback divider {what}",
                        parts,
                        divider,
                        "n + sdm_data / 2**sdm_width",
                        unit="",
                    )
                )
        reference = rates.get(f"{fpga.name}_{name}_ref_clk")
        if _is_number(reference) and _is_number(divider):
            vco = reference * divider / pll["m"]
            if abs(vco - pll["vco"]) > TOLERANCE_HZ:
                violations.append(
                    Violation(
                        f"VCO {what}",
                        vco,
                        pll["vco"],
                        "transceiver reference * N / M",
                    )
                )
        lane_rate = lane_rate_of(pll)
        off = (
            _is_number(link.bit_clock)
            and abs(lane_rate - link.bit_clock) > TOLERANCE_HZ
        )
        if (
            pll.get("sdm_data")
            and not off
            and _is_number(link.bit_clock)
            and _is_number(divider)
            and reference is not None
        ):
            # The solver holds a rule within a tolerance of its own, and a
            # lane next to its rate slips. Hence in exact numbers, and with
            # room for a solution that is at the bound of the model
            behind = Fraction(pll["vco"] / lane_rate).limit_denominator(64)
            needed = Fraction(link.bit_clock) * behind * pll["m"]
            missed = Fraction(reference) * Fraction(divider) - needed
            bound = 2 * _fraction_noise(link.bit_clock, reference)
            if abs(missed) > bound:
                violations.append(
                    Violation(
                        f"VCO times M {what}",
                        float(needed),
                        float(needed + missed),
                        "a fraction in N has to make the lane rate exactly, "
                        f"and this one is {float(missed):.1e} Hz off",
                    )
                )
        if off:
            violations.append(
                Violation(
                    f"lane rate {what}",
                    link.bit_clock,
                    lane_rate,
                    "2 * VCO / D, less the divider at the output of the PLL",
                )
            )
    return violations


def check_fpga_shared_quads(system: "systemc", config: Dict) -> List[Violation]:
    """Check the QPLLs of the links that share a transceiver quad.

    ``fpga.shared_quads`` says which links do. Two of them on one kind of
    QPLL run from the same one: with one reference, M, N and output rate.
    The two QPLLs of a quad exclude each other, except on Versal. A CPLL
    belongs to a channel and is not compared.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per setting two links have differently.
    """
    fpga = system.fpga
    outputs = config.get("clock", {}).get("output_clocks")
    if not isinstance(outputs, dict):
        outputs = {}
    violations: List[Violation] = []
    pairs = {
        frozenset(map(id, pair)): pair
        for group in getattr(fpga, "shared_quads", ())
        for pair in combinations(group, 2)
    }
    # A link of a part with several has another name in a solution
    names = {id(link): name for name, link in system._named_links()}
    for links in pairs.values():
        first, second = (names.get(id(link), link.name) for link in links)
        a, b = (config.get(f"fpga_{name}") for name in (first, second))
        if not isinstance(a, dict) or not isinstance(b, dict):
            continue
        plls = a.get("type"), b.get("type")
        if "cpll" in plls:
            continue
        what = f"of the quad {first} and {second} share"
        why = "shared_quads of the FPGA: a quad has one setting for its QPLL"
        if plls[0] != plls[1]:
            if fpga.fpga_generation() != "Versal":
                violations.append(
                    Violation(f"QPLL {what}", plls[0], plls[1], why, unit="")
                )
            continue
        for key in ("m", "n", "clkout_rate", "sdm_data", "sdm_width"):
            if a.get(key) != b.get(key):
                violations.append(
                    Violation(
                        f"{key} of the {plls[0].upper()} {what}",
                        a.get(key, float("nan")),
                        b.get(key, float("nan")),
                        why,
                        unit="",
                    )
                )
        references = [
            outputs.get(f"{fpga.name}_{name}_ref_clk", {}).get("rate")
            for name in (first, second)
        ]
        if (
            all(map(_is_number, references))
            and abs(references[0] - references[1]) > TOLERANCE_HZ
        ):
            violations.append(Violation(f"reference {what}", *references, why))
    return violations


def check_converter_clock_tree(
    system: "systemc", config: Dict
) -> List[Violation]:
    """Check the clock tree of each converter that states its dividers.

    That is a part of the AD9081 family. Its device clock is the DAC clock,
    or goes through the on-chip PLL: DAC clock * D = VCO, and the VCO is the
    device clock / R * M * N. The solver has one expression for all of it, so
    each limit and each divider that is set is worked out again here.

    Args:
        system: Solved system.
        config: Configuration as returned by ``system.solve``.

    Returns:
        List[Violation]: One entry per rate off its rule or beyond its
        limits, and per divider that no setting allows.
    """
    violations: List[Violation] = []
    rates = output_clock_rates(config)
    converters = system.converter
    for conv in converters if isinstance(converters, list) else [converters]:
        if not hasattr(conv, "_dac_clock_of"):
            continue
        section = config.get(f"converter_{conv.name}", config.get("converter"))
        found = [rate for name, rate in rates.items() if conv._is_ref_clk(name)]
        if not isinstance(section, dict) or not found:
            continue
        reference, dac_clock = found[0], conv._dac_clock_of(section)
        pll = section.get("pll_config", {})
        for name, allowed in conv._clock_dividers().items():
            actual = pll.get(name, section.get(name))
            if actual is not None and actual not in allowed:
                nearest = min(allowed, key=lambda value: abs(value - actual))
                violations.append(
                    Violation(
                        f"divider {name} of the {conv.name}",
                        nearest,
                        actual,
                        f"the setting {name} of the converter allows {allowed}",
                        "==" if len(allowed) == 1 else "in",
                        unit="",
                    )
                )
        if not pll:
            limits = [("DAC clock", dac_clock, conv._dac_clock_limits())]
            expected, rule = dac_clock, "the on-chip PLL is bypassed"
        else:
            vco, pfd = dac_clock * pll["d"], reference / pll["r"]
            limits = [
                ("DAC clock", dac_clock, conv._dac_clock_limits()),
                ("on-chip VCO", vco, (conv.vco_min, conv.vco_max)),
                ("on-chip PFD", pfd, (conv.pfd_min, conv.pfd_max)),
            ]
            expected = vco * pll["r"] / (pll["m_vco"] * pll["n_vco"])
            rule = "DAC clock * D * R / (M * N) of the on-chip PLL"
        if abs(reference - expected) > TOLERANCE_HZ:
            violations.append(
                Violation(
                    f"device clock of the {conv.name}",
                    expected,
                    reference,
                    rule,
                )
            )
        receiver = conv._receiver()
        if receiver is not None:
            # The lowest rate is no limit of the model either
            limits.append(
                (
                    "ADC clock",
                    receiver.converter_clock,
                    (0, receiver.converter_clock_max),
                )
            )
        for name, rate, (low, high) in limits:
            if not low - TOLERANCE_HZ <= rate <= high + TOLERANCE_HZ:
                below = rate < low
                violations.append(
                    Violation(
                        f"{name} of the {conv.name}",
                        low if below else high,
                        rate,
                        "limit of the part",
                        ">=" if below else "<=",
                    )
                )
    return violations


DEFAULT_CHECKS: List[SolutionCheck] = [
    check_user_clock_constraints,
    check_given_rates,
    check_clock_chip_outputs,
    check_converter_clock_tree,
    check_fpga_reference_rule,
    check_fpga_device_clock,
    check_fpga_sysref,
    check_fpga_link_size,
    check_fpga_pll_dividers,
    check_fpga_pll_rates,
    check_fpga_shared_quads,
]
"""Checks a new system runs after every solve, in this order."""
