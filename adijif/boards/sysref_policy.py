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
    (which binds ``adi,ad9680``, line 1678) returns from
    ``ad9208_request_clks`` before it looks up ``adc_sysref`` when the node
    is a jesd204 device (lines 744-745), and only enables the clock
    otherwise (lines 751-757). ``ad9144_update_sysref`` in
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

``ad9528``
    ``drivers/iio/frequency/ad9528.c``: the SYSREF generator divides
    ``vco / (2 * M1 * N2)``, which is VCXO / 2 without the doubler and R1
    (``sysref_src_pll2``, line 1077), by K. ``adi,sysref-k-div`` is only
    the value at probe (lines 1079-1080 and 1161).
    ``ad9528_jesd204_link_supported`` (lines 1292-1331) reduces the LMFC or
    LEMC rate of every link, in whole hertz, with
    ``ad9528_lmfc_lemc_validate`` (lines 1245-1290), and
    ``ad9528_jesd204_link_pre_setup`` (lines 1371-1414) takes
    ``adi,jesd204-desired-sysref-frequency-hz`` when it divides the result,
    or halves the result while it is above
    ``adi,jesd204-max-sysref-frequency-hz``, and writes
    ``K = sysref_src_pll2 / result``, rounded and limited to 1..65535.
    A link of subclass 0 whose rate does not validate is no error (line
    1327): the result stays as it was. The other drivers have no such
    exception.

``adf4030``
    ``drivers/iio/frequency/adf4030.c``: ``adf4030_jesd204_link_supported``
    (lines 1153-1185) sets the BSYNC rate to the LMFC or LEMC rate of the
    link, in micro-hertz, through ``adf4030_set_odiva_freq`` (lines
    297-318). ``adf4030_compute_odiv`` (lines 274-295) refuses a rate
    outside 0.65 MHz to 200 MHz, one the VCO rate is no multiple of, and a
    divider outside 10..4095.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from math import gcd
from typing import Any, Callable, Mapping, Sequence

from adijif.boards.types import JESD_ENCODINGS, LinkSetup, Number, SysrefPolicy

MICROHZ_PER_HZ = 1_000_000

HMC7044_OUT_DIV_MIN = 1
HMC7044_OUT_DIV_MAX = 4094  # hmc7044.c:245
AD9528_K_DIV_MAX = 65535  # ad9528.c:1259 and 1398
ADF4030_BSYNC_HZ_MIN = 650_000  # adf4030.c:146
ADF4030_BSYNC_HZ_MAX = 200_000_000  # adf4030.c:147
ADF4030_O_DIV_MIN = 10  # adf4030.c:152
ADF4030_O_DIV_MAX = 4095  # adf4030.c:153
_INT_MAX = 2**31 - 1

# The classes a LinkSetup can have, with the encoding of
# jesd204_link_get_rate (jesd204-core.c:229-252). The driver also knows
# 204C with 8B10B and with 64B80B. No board of a release uses them and
# the converter models have no name for them.
_ENCODING = JESD_ENCODINGS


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
        jesd_class: ``"jesd204b"`` or ``"jesd204c"`` (64B66B), as in
            :attr:`adijif.boards.types.LinkSetup.jesd_class`.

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
    if jesd_class == "jesd204c":
        bkw = 66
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


def rational_best_approximation(
    numerator: int, denominator: int, max_numerator: int, max_denominator: int
) -> tuple[int, int]:
    """Kernel ``rational_best_approximation`` (``lib/math/rational.c``).

    Args:
        numerator: Numerator of the fraction to approximate.
        denominator: Its denominator.
        max_numerator: Largest numerator of the result.
        max_denominator: Largest denominator of the result.

    Returns:
        tuple[int, int]: Numerator and denominator of the closest fraction
        within the limits, found through the continued fraction as the
        kernel does (lines 36-107).
    """
    n, d = numerator, denominator
    n0, d1 = 0, 0
    n1, d0 = 1, 1
    while d:
        dp = d
        a = n // d
        n, d = dp, n % d
        n2 = n0 + a * n1
        d2 = d0 + a * d1
        if n2 > max_numerator or d2 > max_denominator:
            limits = []
            if d1:
                limits.append((max_denominator - d0) // d1)
            if n1:
                limits.append((max_numerator - n0) // n1)
            t = min(limits)
            if not d1 or 2 * t > a or (2 * t == a and d0 * dp > d1 * d):
                n1 = n0 + t * n1
                d1 = d0 + t * d1
            break
        n0, n1 = n1, n2
        d0, d1 = d1, d2
    return n1, d1


def _ad9528_validate(
    current: int, source_hz: int, dividend: int, divisor: int
) -> int:
    """``ad9528_lmfc_lemc_validate``: fold one link rate into the result.

    Args:
        current: Result so far (``jdev_lmfc_lemc_gcd``), 0 at the start.
        source_hz: Rate into the K divider (``sysref_src_pll2``).
        dividend: ``source_hz`` for the first link, the result so far for
            the others.
        divisor: LMFC or LEMC rate of the link in whole hertz.

    Returns:
        int: New result in hertz.

    Raises:
        ValueError: The driver rejects the link (``-EINVAL``).
    """
    if divisor > dividend:
        _, best_den = rational_best_approximation(
            dividend, divisor, AD9528_K_DIV_MAX, AD9528_K_DIV_MAX
        )
        divisor //= best_den
    gcd_val = gcd(dividend, divisor)
    if gcd_val >= _div_round_closest(source_hz, AD9528_K_DIV_MAX):
        return gcd_val
    rem = _rem(dividend, divisor)
    rem_l = _rem(dividend, divisor - 1)
    rem_u = _rem(dividend, divisor + 1)
    if rem_l > rem and rem_u > rem:
        return min(current, divisor) if current else divisor
    raise ValueError(
        f"The AD9528 driver rejects a link rate of {divisor} Hz with"
        f" {source_hz} Hz into the SYSREF generator"
    )


@dataclass(frozen=True)
class Ad9528Sysref:
    """SYSREF the AD9528 driver ends up with."""

    rate_hz: Fraction
    """Rate of the SYSREF generator: its input over K."""

    k_divider: int
    """K the driver writes when the links start."""

    source_hz: int
    """Rate into the K divider (``sysref_src_pll2``) as the driver holds
    it, in whole hertz."""

    __hash__ = None  # type: ignore[assignment]


def ad9528_sysref(
    vcxo_hz: int,
    link_rates_hz: Sequence[int],
    *,
    m1: int,
    n2: int,
    r1: int = 1,
    doubler: bool = False,
    max_sysref_hz: int | None = None,
    desired_sysref_hz: int = 0,
    subclasses: Sequence[int] | None = None,
) -> Ad9528Sysref:
    """SYSREF rate the AD9528 driver sets when the links start.

    Args:
        vcxo_hz: ``adi,vcxo-freq``.
        link_rates_hz: LMFC or LEMC rate of each link in whole hertz, in
            the order the links are started: :func:`link_lmfc_lemc_uhz`
            divided by 1e6, rounded down.
        m1: ``adi,pll2-vco-div-m1``.
        n2: ``adi,pll2-n2-div``.
        r1: ``adi,pll2-r1-div``.
        doubler: ``adi,pll2-freq-doubler-enable`` is present.
        max_sysref_hz: ``adi,jesd204-max-sysref-frequency-hz``. Without the
            property the driver uses ``INT_MAX``.
        desired_sysref_hz: ``adi,jesd204-desired-sysref-frequency-hz``.
        subclasses: JESD204 subclass of each link, in the order of the
            rates. A subclass 0 link the driver cannot validate does not
            count, one it can takes part like any other. Every link is
            subclass 1 when omitted.

    Returns:
        Ad9528Sysref: Rate, K and the rate into the K divider.

    Raises:
        ValueError: No link is given, the driver rejects a link, or every
            link is one it leaves out.
    """
    if not link_rates_hz:
        raise ValueError("At least one link rate is needed")
    ndiv = m1 * n2
    vco = vcxo_hz * (2 if doubler else 1) * ndiv // r1  # ad9528.c:1051-1053
    source = vco // (ndiv * 2)  # ad9528.c:1077
    if subclasses is None:
        subclasses = (1,) * len(link_rates_hz)
    result = 0
    links = zip(link_rates_hz, subclasses, strict=True)
    for index, (rate, subclass) in enumerate(links):
        # The first link is held against the generator input, the others
        # against the result, also when that is still 0
        dividend = result if index else source
        try:
            result = _ad9528_validate(result, source, dividend, rate)
        except ValueError:
            if subclass != 0:  # ad9528.c:1327
                raise

    ceiling = _INT_MAX if max_sysref_hz is None else max_sysref_hz
    if desired_sysref_hz and result % desired_sysref_hz == 0:
        result = desired_sysref_hz
    else:
        while result > ceiling and _rem(result, result >> 1) == 0:
            result >>= 1
    if not result:
        raise ValueError("The AD9528 driver: no link leaves a SYSREF rate")
    k_divider = _div_round_closest(source, result)
    k_divider = max(1, min(AD9528_K_DIV_MAX, k_divider))
    exact = Fraction(vcxo_hz * (2 if doubler else 1), r1 * 2)
    return Ad9528Sysref(
        rate_hz=exact / k_divider, k_divider=k_divider, source_hz=source
    )


@dataclass(frozen=True)
class Adf4030Sysref:
    """SYSREF the ADF4030 driver ends up with."""

    rate_hz: Fraction
    """BSYNC rate: the VCO rate over the output divider."""

    o_divider: int
    """Output divider (ODIVA)."""

    __hash__ = None  # type: ignore[assignment]


def adf4030_sysref(vco_hz: int, link_rates_uhz: Sequence[int]) -> Adf4030Sysref:
    """SYSREF rate the ADF4030 driver sets when the links start.

    Args:
        vco_hz: ``adi,vco-frequency-hz``.
        link_rates_uhz: LMFC or LEMC rate of each link in micro-hertz, in
            the order the links are started. See
            :func:`link_lmfc_lemc_uhz`. The driver sets the rate of each in
            turn, so the last one stays.

    Returns:
        Adf4030Sysref: Rate and output divider.

    Raises:
        ValueError: No link is given, or the driver rejects a rate
            (``-EINVAL`` from ``adf4030_compute_odiv``).
    """
    if not link_rates_uhz:
        raise ValueError("At least one link rate is needed")
    divider = 0
    for rate_uhz in link_rates_uhz:
        whole = rate_uhz // MICROHZ_PER_HZ
        if not ADF4030_BSYNC_HZ_MIN <= whole <= ADF4030_BSYNC_HZ_MAX:
            raise ValueError(
                f"The ADF4030 driver rejects a BSYNC rate of {whole} Hz: it"
                f" has to be between {ADF4030_BSYNC_HZ_MIN} and"
                f" {ADF4030_BSYNC_HZ_MAX} Hz"
            )
        divider, rem = divmod(vco_hz * MICROHZ_PER_HZ, rate_uhz)
        if rem:
            raise ValueError(
                f"The ADF4030 driver rejects a BSYNC rate of {rate_uhz} uHz:"
                f" it does not divide the VCO rate of {vco_hz} Hz"
            )
        if not ADF4030_O_DIV_MIN <= divider <= ADF4030_O_DIV_MAX:
            raise ValueError(
                f"The ADF4030 driver rejects a BSYNC rate of {rate_uhz} uHz:"
                f" the divider {divider} is outside"
                f" {ADF4030_O_DIV_MIN}..{ADF4030_O_DIV_MAX}"
            )
    return Adf4030Sysref(rate_hz=Fraction(vco_hz, divider), o_divider=divider)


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


def _in_start_order(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> list[LinkSetup]:
    """Links of a variant in the order the drivers start them.

    Args:
        params: Optionally ``links`` (names in start order, default the
            variant's order).
        links: Links of the variant.

    Returns:
        list[LinkSetup]: The links.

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
    return [by_name[name] for name in order]


def _link_rates_uhz(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> list[int]:
    """LMFC or LEMC rate of the links of a variant, in start order.

    Args:
        params: Optionally ``links``, see :func:`_in_start_order`, and
            ``multiblocks_in_emb`` (E by link name).
        links: Links of the variant.

    Returns:
        list[int]: Rates in micro-hertz.
    """
    emb = params.get("multiblocks_in_emb", {})
    return [
        link_lmfc_lemc_uhz(
            link.sample_rate_hz,
            link.M,
            link.L,
            link.Np,
            link.F,
            link.K,
            link.jesd_class,
            emb.get(link.name, 0),
        )
        for link in _in_start_order(params, links)
    ]


def _needs(rule: str, params: Mapping[str, Any], *names: str) -> None:
    """Refuse a policy that lacks an input of its rule.

    Args:
        rule: Rule name.
        params: Inputs of the policy.
        names: Required input names.

    Raises:
        ValueError: An input is missing.
    """
    if any(name not in params for name in names):
        quoted = [repr(name) for name in names]
        listing = " and ".join(
            filter(None, (", ".join(quoted[:-1]), quoted[-1]))
        )
        raise ValueError(f"SYSREF rule {rule!r} needs {listing}")


def _rule_ad9528(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> Fraction:
    """Evaluate the ``ad9528`` rule.

    Args:
        params: ``vcxo_hz``, ``m1`` and ``n2``, and optionally ``r1``,
            ``doubler``, ``max_sysref_hz``, ``desired_sysref_hz``,
            ``links`` (names in start order, default the variant's order)
            and ``multiblocks_in_emb`` (E by link name).
        links: Links of the variant.

    Returns:
        Fraction: SYSREF rate in hertz.
    """
    _needs("ad9528", params, "vcxo_hz", "m1", "n2")
    rates = [rate // MICROHZ_PER_HZ for rate in _link_rates_uhz(params, links)]
    return ad9528_sysref(
        params["vcxo_hz"],
        rates,
        m1=params["m1"],
        n2=params["n2"],
        r1=params.get("r1", 1),
        doubler=params.get("doubler", False),
        max_sysref_hz=params.get("max_sysref_hz"),
        desired_sysref_hz=params.get("desired_sysref_hz", 0),
        subclasses=[link.subclass for link in _in_start_order(params, links)],
    ).rate_hz


def _rule_adf4030(
    params: Mapping[str, Any], links: Sequence[LinkSetup]
) -> Fraction:
    """Evaluate the ``adf4030`` rule.

    Args:
        params: ``vco_hz``, and optionally ``links`` (names in start
            order, default the variant's order) and ``multiblocks_in_emb``
            (E by link name).
        links: Links of the variant.

    Returns:
        Fraction: SYSREF rate in hertz.
    """
    _needs("adf4030", params, "vco_hz")
    return adf4030_sysref(
        params["vco_hz"], _link_rates_uhz(params, links)
    ).rate_hz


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
    _needs("hmc7044", params, "pll2_hz")
    rates = _link_rates_uhz(params, links)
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
    "ad9528": _rule_ad9528,
    "adf4030": _rule_adf4030,
}
"""Rules by name. The rule of a clock chip that several families use
belongs here, so that two families do not each register one."""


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


GENERATOR_RULES = ("ad9528",)
"""Rules of a clock chip that makes SYSREF with a generator and a divider of
its own, and whose model does so as well. The divider of such an output (K)
is compared with the one the solver found, which is no channel divider: the
solution has it as ``k_divider`` of the output and as ``k`` of the chip."""


def source_hz(policy: SysrefPolicy) -> Fraction | None:
    """Rate the SYSREF divider of a policy divides.

    Args:
        policy: Rule name and inputs.

    Returns:
        Fraction | None: Exact rate in hertz: the parent rate of a SYSREF
        output. ``None`` for a rule added with :func:`register_rule`.
    """
    params = policy.params
    if policy.rule == "ad9528":
        # vco / (2 * M1 * N2) with vco = vcxo * (2) * M1 * N2 / R1
        rate = Fraction(params["vcxo_hz"]) * (2 if params.get("doubler") else 1)
        return rate / (2 * params.get("r1", 1))
    key = {
        "dt_divider": "parent_hz",
        "hmc7044": "pll2_hz",
        "adf4030": "vco_hz",
    }.get(policy.rule)
    return None if key is None else Fraction(params[key])


_AD9528_INPUTS = {
    "vcxo": "vcxo_hz",
    "m1": "m1",
    "n2": "n2",
    "r1": "r1",
    "use_vcxo_double": "doubler",
}
"""Parameter of the ``ad9528`` rule by the name of the chip's setting."""


def chip_inputs(policy: SysrefPolicy) -> dict[str, Any]:
    """Values of the chip that makes SYSREF, as a policy repeats them.

    A policy is typed next to the settings of the clock chip and states
    some of them again. This names them as the chip's configuration and
    attributes do, so that the two can be compared.

    Args:
        policy: Rule name and inputs.

    Returns:
        dict[str, Any]: Value by name. Empty for a rule that repeats none.
    """
    params = policy.params
    if policy.rule == "ad9528":
        stated = {"r1": 1, "doubler": False, **params}
        found = {name: stated[key] for name, key in _AD9528_INPUTS.items()}
        return {**found, "use_vcxo_double": bool(stated["doubler"])}
    if policy.rule == "hmc7044":
        return {"vco": params["pll2_hz"]}
    if policy.rule == "adf4030":
        return {"vco": params["vco_hz"]}
    return {}


def with_chip_inputs(
    policy: SysrefPolicy, settings: Mapping[str, Any]
) -> SysrefPolicy:
    """The policy for other settings of the chip that makes SYSREF.

    A free solve can choose another reference divider than the design, and an
    override another reference. The driver works from what the chip is set
    to.

    Args:
        policy: Policy of a rule in :data:`GENERATOR_RULES`.
        settings: Settings by the names of :func:`chip_inputs`.

    Returns:
        SysrefPolicy: The policy with these settings. One that is what the
        policy states already keeps the exact value it has there.
    """
    stated = chip_inputs(policy)
    changed = {
        _AD9528_INPUTS[name]: value
        if name == "use_vcxo_double"
        else _exact(value)
        for name, value in settings.items()
        if float(value) != float(stated[name])
    }
    return SysrefPolicy(policy.rule, {**policy.params, **changed})


def _exact(value: Any) -> int | Fraction:
    """A solved number as the rules take it.

    Args:
        value: The number, a whole one possibly as a float.

    Returns:
        int | Fraction: The same number.
    """
    exact = Fraction(value)
    return int(exact) if exact.denominator == 1 else exact
