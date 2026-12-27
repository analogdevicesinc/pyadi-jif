"""Rates of the AD9680: the ADC clock has the limits, not the link.

The data sheet (Rev. E, table 4) gives 300 MSPS as the lowest and 1250 MSPS
as the highest rate of the ADC. The DDCs divide that before the link.
"""

import math

import pytest

import adijif
from adijif.utils import find_extreme_rate


def _link(decimation, rate, mode=0x91):
    link = adijif.ad9680()
    link.set_quick_configuration_mode(str(mode))
    link.decimation = decimation
    link.sample_clock = rate
    return link


def test_a_decimated_link_can_be_slower_than_the_adc():
    # The M4 L4 link of AD-FMCDAQ2-EBZ: 1 GSPS over 4, 5 Gbps per lane
    link = _link(4, 250e6)
    link.validate_config()
    assert (link.converter_clock, link.bit_clock) == (1e9, 5e9)


@pytest.mark.parametrize("decimation", [1, 2, 4, 8, 16])
def test_the_limits_of_the_link_are_those_of_the_adc_over_the_decimation(
    decimation,
):
    link = _link(decimation, 1e9 / decimation)
    assert link.sample_clock_min * decimation == 300e6
    assert link.sample_clock_max * decimation == 1250e6
    # The class has no decimation, and keeps the limits of the ADC
    assert adijif.ad9680.sample_clock_min == 300e6
    assert adijif.ad9680.sample_clock_max == 1250e6


@pytest.mark.parametrize(
    "decimation, rate, message",
    [
        # An ADC clock a hertz and a third past each limit
        (1, 300e6 - 4 / 3, "sample clock too slow|ADC rate too slow"),
        (4, 75e6 - 1 / 3, "sample clock too slow|ADC rate too slow"),
        (4, 312.5e6 + 1 / 3, "sample clock too fast|ADC rate too fast"),
        (16, 78.125e6 + 1 / 3, "sample clock too fast|ADC rate too fast"),
    ],
)
def test_the_adc_clock_keeps_its_limits(decimation, rate, message):
    # M4 on one lane keeps the lane rate high for the slow ones
    mode = 0x13 if rate < 100e6 else 0x91
    with pytest.raises(Exception, match=message):
        _link(decimation, rate, mode).validate_config()


@pytest.mark.parametrize("rate", [75e6, 312.5e6])
def test_a_float_step_past_a_limit_is_at_it(rate):
    away = 0 if rate == 75e6 else 1e9
    mode = 0x13 if rate == 75e6 else 0x91
    _link(4, math.nextafter(rate, away), mode).validate_config()


@pytest.mark.parametrize(
    "decimation, mode, slowest, fastest",
    [
        # M4 on four lanes is 20 bits on the lane per sample, so 3.125 Gbps
        # are 156.25 MSPS and 12.5 Gbps are 625 MSPS
        (1, 0x91, 300e6, 625e6),
        (4, 0x91, 156.25e6, 312.5e6),
        # M4 on one lane is 80 bits: 39.0625 and 156.25 MSPS
        (4, 0x13, 75e6, 156.25e6),
    ],
)
def test_a_rate_search_stays_within_the_adc_clock(
    decimation, mode, slowest, fastest
):
    pytest.importorskip("docplex")
    for sense, expected in (("min", slowest), ("max", fastest)):
        found = find_extreme_rate(
            _link(decimation, 300e6, mode),
            target="sample",
            sense=sense,
            mode=str(mode),
            jesd_class="jesd204b",
        )
        assert found["sample_clock"] == expected


def test_an_object_can_have_a_limit_of_its_own():
    link, other = _link(4, 74e6, 0x13), _link(4, 74e6, 0x13)
    link.sample_clock_min = 70e6
    assert (link.sample_clock_min, other.sample_clock_min) == (70e6, 75e6)
