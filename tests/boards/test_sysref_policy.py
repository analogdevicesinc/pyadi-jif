"""The driver SYSREF rules, against values Kuiper 2026_R1 runs at.

The HMC7044 examples are AD9081 trees of the release: PLL2 rate and
``adi,jesd204-max-sysref-frequency-hz = <2000000>`` from the device tree,
SYSREF rate as the driver sets it when the links start.
"""

from fractions import Fraction

import pytest

from adijif.boards import sysref_policy
from adijif.boards.sysref_policy import (
    hmc7044_calc_out_div,
    hmc7044_sysref,
    link_lmfc_lemc_uhz,
)
from adijif.boards.types import LinkSetup, SysrefPolicy

MAX = 2_000_000


def _lmfc(fs, M, L, Np, F, K, jesd_class="jesd204b", E=0):
    return link_lmfc_lemc_uhz(fs, M, L, Np, F, K, jesd_class, E)


def test_dt_divider():
    assert sysref_policy.dt_divider(1e9, 128) == Fraction(7812500)
    policy = SysrefPolicy("dt_divider", {"parent_hz": 1e9, "divider": 128})
    assert sysref_policy.evaluate(policy, ()) == 7812500


def test_lmfc_in_microhertz():
    # 250 MSPS, M8 L4 Np16 F4 K32: lane 10 Gbps, LMFC 7.8125 MHz
    assert _lmfc(250e6, 8, 4, 16, 4, 32) == 7_812_500_000_000
    # 2 GSPS / 12, M8 L2 Np12 F6 K32: the rate is not a whole number of Hz
    assert _lmfc(Fraction(2_000_000_000, 12), 8, 2, 12, 6, 32) == (
        5_208_333_333_333
    )


def test_hmc7044_m8_l4():
    # zynqmp-zcu102-rev10-ad9081/m8_l4: PLL2 3 GHz, both links 250 MSPS
    rate = _lmfc(250e6, 8, 4, 16, 4, 32)
    found = hmc7044_sysref(3_000_000_000, [rate, rate], max_sysref_hz=MAX)
    assert found.applied
    assert found.divider == 1536
    assert found.rate_hz == Fraction(1953125)


def test_hmc7044_m4_l8():
    # zynqmp-zcu102-rev10-ad9081/m4_l8: 1.5 GSPS, M4 L8 F1 K32
    rate = _lmfc(1.5e9, 4, 8, 16, 1, 32)
    found = hmc7044_sysref(3_000_000_000, [rate, rate], max_sysref_hz=MAX)
    assert found.applied
    assert found.divider == 2048
    assert found.rate_hz == Fraction(1464843.75)


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_hmc7044_two_link_rates(order):
    # zynqmp-zcu102-rev10-ad9081/204b_txmode9_rxmode4: PLL2 2.4 GHz,
    # RX 25 MSPS M8 L2 F8, TX 100 MSPS M8 L4 F4. The order the links start
    # in does not change the result.
    rates = [_lmfc(25e6, 8, 2, 16, 8, 32), _lmfc(100e6, 8, 4, 16, 4, 32)]
    found = hmc7044_sysref(
        2_400_000_000, [rates[i] for i in order], max_sysref_hz=MAX
    )
    assert found.applied
    assert found.divider == 3072
    assert found.rate_hz == Fraction(781250)


def test_hmc7044_fractional_lmfc():
    # zynq-zc706-adv7511-ad9081/np12: Np 12, LMFC 5208333.33 Hz
    rate = _lmfc(Fraction(2_000_000_000, 12), 8, 2, 12, 6, 32)
    found = hmc7044_sysref(3_000_000_000, [rate, rate], max_sysref_hz=MAX)
    assert found.applied
    assert found.divider == 576
    assert found.rate_hz == Fraction(3_000_000_000, 576)


def test_hmc7044_without_a_ceiling():
    rate = _lmfc(250e6, 8, 4, 16, 4, 32)
    found = hmc7044_sysref(3_000_000_000, [rate])
    assert found.divider == 384
    assert found.rate_hz == Fraction(7812500)


def test_hmc7044_skip_calc_uses_the_desired_rate():
    rate = _lmfc(250e6, 8, 4, 16, 4, 32)
    found = hmc7044_sysref(
        3_000_000_000,
        [rate],
        desired_sysref_uhz=3_906_250_000_000,
        skip_calc=True,
    )
    assert found.applied
    assert found.divider == 768
    assert found.rate_hz == Fraction(3906250)
    with pytest.raises(ValueError, match="desired SYSREF rate"):
        hmc7044_sysref(3_000_000_000, [rate], skip_calc=True)


def test_hmc7044_request_the_chip_cannot_make():
    # 300 MHz from 2.1 GHz needs a divider of 7, which the chip does not
    # have. The driver logs an error and the device tree divider stays.
    rate = 300_000_000 * 1_000_000
    found = hmc7044_sysref(2_100_000_000, [rate], fallback_divider=1024)
    assert not found.applied
    assert found.divider == 1024
    assert found.rate_hz == Fraction(2_100_000_000, 1024)
    with pytest.raises(ValueError, match="no device tree divider"):
        hmc7044_sysref(2_100_000_000, [rate])
    with pytest.raises(ValueError, match="At least one link"):
        hmc7044_sysref(2_100_000_000, [])


def test_hmc7044_output_divider_rounding():
    # hmc7044_calc_out_div: 1, 3, 5 and even values up to 4094
    assert hmc7044_calc_out_div(3_000_000_000, 3_000_000_000) == 1
    assert hmc7044_calc_out_div(3_000_000_000, 1_000_000_000) == 3
    assert hmc7044_calc_out_div(3_000_000_000, 1_953_125) == 1536
    assert hmc7044_calc_out_div(3_000_000_000, 1) == 4094
    assert hmc7044_calc_out_div(3_000_000_000, 428_571_428) % 2 == 0


def test_hmc7044_rule_from_a_variant():
    link = {
        "slot": "mxfe",
        "jesd_class": "jesd204b",
        "M": 8,
        "L": 4,
        "F": 4,
        "S": 1,
        "Np": 16,
        "K": 32,
        "sample_rate_hz": 250e6,
    }
    links = (
        LinkSetup("rx", path="adc", **link),
        LinkSetup("tx", path="dac", **link),
    )
    policy = SysrefPolicy(
        "hmc7044", {"pll2_hz": 3_000_000_000, "max_sysref_hz": MAX}
    )
    assert sysref_policy.evaluate(policy, links) == 1953125
    bad = SysrefPolicy("hmc7044", {"pll2_hz": 3e9, "links": ("rx", "orx")})
    with pytest.raises(ValueError, match="Choices: rx, tx"):
        sysref_policy.evaluate(bad, links)


def test_unknown_rule_lists_the_choices():
    with pytest.raises(ValueError, match="Choices: dt_divider, hmc7044"):
        sysref_policy.evaluate(SysrefPolicy("ad9528"), ())


def test_register_rule():
    def rule(params, links):
        return Fraction(params["rate"])

    try:
        assert sysref_policy.register_rule("test_fixed", rule) is rule
        assert sysref_policy.register_rule("test_fixed", rule) is rule
        policy = SysrefPolicy("test_fixed", {"rate": 5})
        assert sysref_policy.evaluate(policy, ()) == 5
        with pytest.raises(ValueError, match="already registered"):
            sysref_policy.register_rule("test_fixed", lambda p, links: 0)
    finally:
        sysref_policy.RULES.pop("test_fixed", None)
