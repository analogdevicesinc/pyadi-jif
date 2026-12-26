"""SYSREF rates as the Linux clock drivers set them.

A device tree states a divider for every SYSREF output. On some clock chips
the driver keeps it; on others the driver takes part in the jesd204 state
machine and replaces it when the links start. A reference stores the rate
the board runs at, so each rule here repeats the arithmetic of one driver,
in integers where the driver uses integers.

All rules were read from the Linux tree at commit ``4b2e305bc496``, the one
Kuiper 2026_R1 is built from. They are derived from source and were not
observed on hardware.

``dt_divider`` (AD9523-1)
    ``drivers/iio/frequency/ad9523.c`` has no jesd204 device and no SYSREF
    code at all: the file does not contain the strings ``jesd204``,
    ``sysref`` or ``lmfc``. Every output keeps its ``adi,channel-divider``.
    The consumers do not change it either. ``drivers/iio/adc/ad9208.c``
    (which binds ``adi,ad9680``, line 1678) only enables the ``adc_sysref``
    clock (lines 751-757). ``ad9144_update_sysref`` in
    ``drivers/iio/frequency/ad9144.c`` (lines 417-460) returns early without
    a ``dac_sysref`` clock, and would keep a rate that divides the LMFC
    (``ad9144_check_sysref_rate``, lines 406-415).

``hmc7044``
    ``drivers/iio/frequency/hmc7044.c``: ``hmc7044_jesd204_link_supported``
    (lines 2046-2099) collects the LMFC or LEMC rate of every link in
    micro-hertz and reduces them with ``hmc7044_lmfc_lemc_validate`` (lines
    2008-2044). ``hmc7044_jesd204_link_pre_setup`` (lines 2253-2338) then
    halves the result while it is above
    ``adi,jesd204-max-sysref-frequency-hz`` and still divides exactly, and
    sets every SYSREF channel to the rounded rate through the clock
    framework (``hmc7044_calc_out_div``, lines 436-453). The link rates come
    from ``drivers/jesd204/jesd204-core.c``: ``jesd204_link_get_rate``
    (lines 219-264) and ``jesd204_link_get_lmfc_lemc_rate`` (lines 396-447).
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import gcd
from typing import Any, Callable, Mapping, Sequence

from adijif.boards.types import LinkSetup, Number, SysrefPolicy

MICROHZ_PER_HZ = 1_000_000

HMC7044_OUT_DIV_MIN = 1
HMC7044_OUT_DIV_MAX = 4094  # hmc7044.c:245
_INT_MAX = 2**31 - 1

_ENCODING = {
    "jesd204b": (10, 8),
    "jesd204c": (66, 64),
    "jesd204c_8b10b": (10, 8),
    "jesd204c_64b80b": (80, 64),
}


def _div_round_closest(a: int, b: int) -> int:
    """Kernel ``DIV_ROUND_CLOSEST`` for non-negative integers.

    Args:
        a: Dividend.
        b: Divisor.

    Returns:
        int: ``a / b`` rounded half up.
    """
    return (a + b // 2) // b


def _rem(dividend: int, divisor: int) -> int:
    """``hmc7044_get_rem``: the remainder, or 0 for a zero divisor.

    Args:
        dividend: Dividend.
        divisor: Divisor.

    Returns:
        int: Remainder.
    """
    return dividend % divisor if divisor else 0


def link_lane_rate_hz(
    sample_rate_hz: Number,
    M: int,
    L: int,
    Np: int,
    jesd_class: str = "jesd204b",
) -> int:
    """Lane rate as ``jesd204_link_get_rate`` returns it.

    The driver divides once, in integers, so the result is rounded down to
    a whole hertz.

    Args:
        sample_rate_hz: Sample rate of the link. Give a ``Fraction`` for a
            rate that is not a whole number of hertz: a converter driver
            passes the converter clock and a divider, and the driver's
            single division is then reproduced exactly.
        M: Converters.
        L: Lanes.
        Np: Bits per sample.
        jesd_class: ``"jesd204b"`` or ``"jesd204c"`` (64B66B). Also
            ``"jesd204c_8b10b"`` and ``"jesd204c_64b80b"``.

    Returns:
        int: Lane rate in hertz.

    Raises:
        ValueError: Unknown JESD class.
    """
    if jesd_class not in _ENCODING:
        raise ValueError(
            f"Unknown JESD class {jesd_class!r}."
            f" Choices: {', '.join(_ENCODING)}"
        )
    enc_n, enc_d = _ENCODING[jesd_class]
    rate = Fraction(sample_rate_hz) * M * Np * enc_n / (L * enc_d)
    return rate.numerator // rate.denominator


def link_lmfc_lemc_uhz(
    sample_rate_hz: Number,
    M: int,
    L: int,
    Np: int,
    F: int,
    K: int,
    jesd_class: str = "jesd204b",
    multiblocks_in_emb: int = 0,
) -> int:
    """LMFC (204B) or LEMC (204C) rate of a link in micro-hertz.

    This is ``jesd204_link_get_lmfc_lemc_rate`` together with the caller in
    the HMC7044 driver, which adds the remainder the function returns in
    micro-hertz to the whole hertz.

    Args:
        sample_rate_hz: Sample rate of the link, see
            :func:`link_lane_rate_hz`.
        M: Converters.
        L: Lanes.
        Np: Bits per sample.
        F: Octets per frame.
        K: Frames per multiframe.
        jesd_class: JESD class, see :func:`link_lane_rate_hz`.
        multiblocks_in_emb: E of a 204C link, when the converter driver
            sets it.

    Returns:
        int: Rate in micro-hertz, rounded down.
    """
    lane = link_lane_rate_hz(sample_rate_hz, M, L, Np, jesd_class)
    if jesd_class in ("jesd204c", "jesd204c_64b80b"):
        bkw = 66 if jesd_class == "jesd204c" else 80
        if multiblocks_in_emb:
            div = bkw * 32 * multiblocks_in_emb
        else:
            lane *= 8
            div = bkw * F * K
    else:
        div = 10 * F * K
    rate, rem = divmod(lane, div)
    return rate * MICROHZ_PER_HZ + rem * MICROHZ_PER_HZ // div


def link_lmfc_lemc_hz(link: LinkSetup, multiblocks_in_emb: int = 0) -> Fraction:
    """Exact LMFC or LEMC rate of a link.

    Args:
        link: Link of a design.
        multiblocks_in_emb: E of a 204C link, when it is set.

    Returns:
        Fraction: Rate in hertz.
    """
    if link.jesd_class == "jesd204c":
        if multiblocks_in_emb:
            return link.lane_rate_hz / (66 * 32 * multiblocks_in_emb)
        return link.lane_rate_hz * 8 / (66 * link.F * link.K)
    return link.lane_rate_hz / (10 * link.F * link.K)


def dt_divider(parent_hz: Number, divider: int) -> Fraction:
    """SYSREF of a clock chip whose driver keeps the device tree divider.

    Args:
        parent_hz: Rate the channel divider divides, in hertz.
        divider: ``adi,channel-divider`` of the SYSREF output.

    Returns:
        Fraction: SYSREF rate in hertz.
    """
    return Fraction(parent_hz) / divider


def hmc7044_calc_out_div(parent_hz: int, rate_hz: int) -> int:
    """Channel divider the HMC7044 driver picks for a requested rate.

    Args:
        parent_hz: PLL2 output rate in hertz.
        rate_hz: Requested output rate in hertz.

    Returns:
        int: Divider. Odd values other than 1, 3 and 5 are replaced by the
        nearest even one, and the result is limited to 1..4094.
    """
    div = _div_round_closest(parent_hz, rate_hz)
    if div not in (1, 3, 5) and div % 2:
        div = _div_round_closest(parent_hz, rate_hz * 2) * 2
    return max(HMC7044_OUT_DIV_MIN, min(HMC7044_OUT_DIV_MAX, div))


def _hmc7044_validate(
    current_uhz: int, pll2_hz: int, dividend: int, divisor: int
) -> int:
    """``hmc7044_lmfc_lemc_validate``: fold one link rate into the result.

    The driver compares a micro-hertz value with a limit in hertz. That is
    repeated here as it stands.

    Args:
        current_uhz: Result so far (``jdev_lmfc_lemc_gcd``), 0 at the start.
        pll2_hz: PLL2 output rate in hertz.
        dividend: PLL2 rate in micro-hertz for the first link, the result
            so far for the others.
        divisor: LMFC or LEMC rate of the link in micro-hertz.

    Returns:
        int: New result in micro-hertz.

    Raises:
        ValueError: The driver rejects the link (``-EINVAL``).
    """
    gcd_val = gcd(dividend, divisor)
    low = _div_round_closest(pll2_hz, HMC7044_OUT_DIV_MAX)
    if gcd_val >= low:
        return gcd_val
    rem = _rem(dividend, divisor)
    rem_l = _rem(dividend, divisor - 1)
    rem_u = _rem(dividend, divisor + 1)
    if rem_l >= rem and rem_u >= rem:
        return min(current_uhz, divisor) if current_uhz else divisor
    raise ValueError(
        f"The HMC7044 driver rejects a link rate of {divisor} uHz with"
        f" PLL2 at {pll2_hz} Hz"
    )


@dataclass(frozen=True)
class Hmc7044Sysref:
    """SYSREF the HMC7044 driver ends up with."""

    rate_hz: Fraction
    """Rate of the SYSREF outputs: PLL2 over the divider."""

    divider: int
    """Channel divider of the SYSREF outputs."""

    requested_uhz: int
    """Rate the driver asked the clock framework for, in micro-hertz,
    before it was rounded to whole hertz."""

    applied: bool
    """False when the clock framework could not give the rounded rate
    exactly. The driver then logs an error and the output keeps the device
    tree divider."""

    __hash__ = None  # type: ignore[assignment]


def hmc7044_sysref(
    pll2_hz: int,
    link_rates_uhz: Sequence[int],
    *,
    max_sysref_hz: int | None = None,
    desired_sysref_uhz: int = 0,
    skip_calc: bool = False,
    fallback_divider: int | None = None,
) -> Hmc7044Sysref:
    """SYSREF rate the HMC7044 driver sets when the links start.

    Args:
        pll2_hz: PLL2 output rate (``adi,pll2-output-frequency``).
        link_rates_uhz: LMFC or LEMC rate of each link in micro-hertz, in
            the order the links are started. See
            :func:`link_lmfc_lemc_uhz`.
        max_sysref_hz: ``adi,jesd204-max-sysref-frequency-hz``. Without the
            property the driver uses ``INT_MAX``.
        desired_sysref_uhz: ``adi,jesd204-desired-sysref-frequency-hz``
            times 1e6, or the ``-uhz`` property.
        skip_calc: ``adi,jesd204-skip-sysref-frequency-calc`` is present.
        fallback_divider: Device tree divider of the SYSREF channel, which
            stays in place when the driver's request cannot be met.

    Returns:
        Hmc7044Sysref: Rate, divider and whether the driver applied it.

    Raises:
        ValueError: No link is given, ``skip_calc`` is set without a
            desired rate, or the request fails and no
            ``fallback_divider`` is given.
    """
    if not link_rates_uhz:
        raise ValueError("At least one link rate is needed")
    if skip_calc and not desired_sysref_uhz:
        raise ValueError("skip_calc needs a desired SYSREF rate")
    max_uhz = (_INT_MAX if max_sysref_hz is None else max_sysref_hz) * (
        MICROHZ_PER_HZ
    )

    result = 0
    for index, link_rate in enumerate(link_rates_uhz):
        rate = desired_sysref_uhz if skip_calc else link_rate
        dividend = result if index else pll2_hz * MICROHZ_PER_HZ
        result = _hmc7044_validate(result, pll2_hz, dividend, rate)

    if desired_sysref_uhz and _rem(result, desired_sysref_uhz) == 0:
        result = desired_sysref_uhz
    else:
        while result > max_uhz and _rem(result, result >> 1) == 0:
            result >>= 1

    wanted_hz = _div_round_closest(result, MICROHZ_PER_HZ)
    divider = hmc7044_calc_out_div(pll2_hz, wanted_hz)
    applied = _div_round_closest(pll2_hz, divider) == wanted_hz
    if not applied:
        if fallback_divider is None:
            raise ValueError(
                f"The HMC7044 cannot make {wanted_hz} Hz from {pll2_hz} Hz"
                " and no device tree divider is given"
            )
        divider = fallback_divider
    return Hmc7044Sysref(
        rate_hz=Fraction(pll2_hz, divider),
        divider=divider,
        requested_uhz=result,
        applied=applied,
    )


def _rule_dt_divider(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> Fraction:
    """Evaluate the ``dt_divider`` rule.

    Args:
        params: ``parent_hz`` and ``divider``.
        links: Links of the variant (not used).

    Returns:
        Fraction: SYSREF rate in hertz.
    """
    return dt_divider(params["parent_hz"], params["divider"])


def _rule_hmc7044(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> Fraction:
    """Evaluate the ``hmc7044`` rule.

    Args:
        params: ``pll2_hz``, and optionally ``max_sysref_hz``,
            ``desired_sysref_uhz``, ``skip_calc``, ``dt_divider``,
            ``links`` (names in start order, default the variant's order)
            and ``multiblocks_in_emb`` (E by link name).
        links: Links of the variant.

    Returns:
        Fraction: SYSREF rate in hertz.

    Raises:
        ValueError: ``links`` names a link the variant does not have.
    """
    by_name = {link.name: link for link in links}
    order = params.get("links") or tuple(by_name)
    unknown = [name for name in order if name not in by_name]
    if unknown:
        raise ValueError(
            f"Unknown link {unknown[0]!r}. Choices: {', '.join(by_name)}"
        )
    emb = params.get("multiblocks_in_emb", {})
    rates = [
        link_lmfc_lemc_uhz(
            by_name[name].sample_rate_hz,
            by_name[name].M,
            by_name[name].L,
            by_name[name].Np,
            by_name[name].F,
            by_name[name].K,
            by_name[name].jesd_class,
            emb.get(name, 0),
        )
        for name in order
    ]
    return hmc7044_sysref(
        params["pll2_hz"],
        rates,
        max_sysref_hz=params.get("max_sysref_hz"),
        desired_sysref_uhz=params.get("desired_sysref_uhz", 0),
        skip_calc=params.get("skip_calc", False),
        fallback_divider=params.get("dt_divider"),
    ).rate_hz


Rule = Callable[[Mapping[str, Any], Sequence[LinkSetup]], Fraction]

RULES: dict[str, Rule] = {
    "dt_divider": _rule_dt_divider,
    "hmc7044": _rule_hmc7044,
}
"""Rules by name."""


def register_rule(name: str, rule: Rule) -> Rule:
    """Add the SYSREF rule of another clock driver.

    A family whose clock chip is not covered calls this from its design
    module, with a function that states the driver lines it repeats.

    Args:
        name: Rule name for :class:`adijif.boards.types.SysrefPolicy`.
        rule: ``rule(params, links)`` returning the SYSREF rate in hertz as
            a ``Fraction``.

    Returns:
        Rule: ``rule``, so the function can be used as a decorator target.

    Raises:
        ValueError: The name is taken by a different function.
    """
    if RULES.get(name, rule) is not rule:
        raise ValueError(f"SYSREF rule {name!r} is already registered")
    RULES[name] = rule
    return rule


def evaluate(policy: SysrefPolicy, links: Sequence[LinkSetup]) -> Fraction:
    """SYSREF rate a board runs at, from the policy of its variant.

    Args:
        policy: Rule name and inputs.
        links: Links of the variant.

    Returns:
        Fraction: SYSREF rate in hertz.

    Raises:
        ValueError: Unknown rule name.
    """
    if policy.rule not in RULES:
        raise ValueError(
            f"Unknown SYSREF rule {policy.rule!r}. Choices: {', '.join(RULES)}"
        )
    return RULES[policy.rule](policy.params, links)
