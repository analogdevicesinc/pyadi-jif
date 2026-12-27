"""The driver SYSREF rules, against values Kuiper 2026_R1 runs at.

The HMC7044 examples are AD9081 trees of the release: PLL2 rate and
``adi,jesd204-max-sysref-frequency-hz = <2000000>`` from the device tree,
SYSREF rate as the driver sets it when the links start.
"""

from fractions import Fraction

import pytest

from adijif.boards import sysref_policy
from adijif.boards.sysref_policy import (
    ad9528_sysref,
    adf4030_sysref,
    hmc7044_calc_out_div,
    hmc7044_sysref,
    link_lmfc_lemc_uhz,
    rational_best_approximation,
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
        sysref_policy.evaluate(SysrefPolicy("ad9523"), ())


# --- AD9528: the SYSREF generator divides VCXO / 2 by K, and the driver
# --- sets K when the links start


def _hz(*link):
    return _lmfc(*link) // 1_000_000


def test_ad9528_adrv9371_runs_below_the_static_divider():
    # ADRV9371 trees: VCXO 122.88 MHz, adi,sysref-k-div = <512> (120 kHz),
    # adi,jesd204-max-sysref-frequency-hz = <78125>. All links have an
    # LMFC of 3.84 MHz, which the driver halves down to 60 kHz.
    lmfc = _hz(122.88e6, 4, 2, 16, 4, 32)
    assert lmfc == 3_840_000
    found = ad9528_sysref(
        122_880_000, [lmfc, lmfc, lmfc], m1=3, n2=10, max_sysref_hz=78125
    )
    assert found.source_hz == 61_440_000
    assert found.k_divider == 1024
    assert found.rate_hz == Fraction(60_000)


def test_ad9528_desired_rate():
    # ADRV9025 trees: adi,jesd204-desired-sysref-frequency-hz = <1920000>
    lmfc = _hz(245.76e6, 4, 4, 16, 2, 32)
    assert lmfc == 7_680_000
    found = ad9528_sysref(
        122_880_000, [lmfc, lmfc], m1=3, n2=10, desired_sysref_hz=1_920_000
    )
    assert (found.k_divider, found.rate_hz) == (32, 1_920_000)
    # A desired rate that does not divide the common rate is ignored
    found = ad9528_sysref(
        122_880_000, [lmfc, lmfc], m1=3, n2=10, desired_sysref_hz=1_000_000
    )
    assert (found.k_divider, found.rate_hz) == (8, 7_680_000)


def test_ad9528_daq3():
    # DAQ3: 100 MHz VCXO, R1 3, M1 3, N2 37, adi,sysref-k-div = <128> and no
    # ceiling. Both links run at 3.7 GSPS / 3, M2 L4 F1 K32. The driver
    # holds every rate in whole hertz, and ends at K = 16.
    lmfc = _hz(Fraction(3_700_000_000, 3), 2, 4, 16, 1, 32)
    assert lmfc == 38_541_666
    found = ad9528_sysref(100_000_000, [lmfc, lmfc], m1=3, n2=37, r1=3)
    assert found.source_hz == 16_666_666
    assert found.k_divider == 16
    # The chip divides the exact rate: 100 MHz / 3 / 2 / 16
    assert found.rate_hz == Fraction(100_000_000, 96)
    # which is the LMFC over 37
    exact = Fraction(3_700_000_000, 3) * 2 * 16 * 10 / 8 / 4 / 320
    assert exact / found.rate_hz == 37


def test_ad9528_two_link_rates_meet_at_their_common_rate():
    # A second link at twice the LMFC of the first: the driver reduces the
    # larger rate by a best rational approximation before the gcd
    low = _hz(122.88e6, 4, 2, 16, 4, 32)
    high = _hz(245.76e6, 4, 4, 16, 2, 32)
    for rates in ([low, high], [high, low]):
        found = ad9528_sysref(122_880_000, rates, m1=3, n2=10)
        assert found.rate_hz == 3_840_000, rates
        assert found.k_divider == 16


def test_ad9528_doubler_and_r1():
    # vco = vcxo * 2 * ndiv / r1 and the generator takes vco / (2 * ndiv)
    found = ad9528_sysref(
        122_880_000, [3_840_000], m1=3, n2=10, r1=2, doubler=True
    )
    assert found.source_hz == 61_440_000
    found = ad9528_sysref(122_880_000, [3_840_000], m1=3, n2=10, doubler=True)
    assert found.source_hz == 122_880_000
    assert found.k_divider == 32


def test_ad9528_rejects_what_the_driver_rejects():
    with pytest.raises(ValueError, match="At least one link"):
        ad9528_sysref(122_880_000, [], m1=3, n2=10)
    # A rate that shares no usable factor with the generator input and is
    # not next to a divider of it
    with pytest.raises(ValueError, match="AD9528 driver rejects"):
        ad9528_sysref(122_880_000, [7], m1=3, n2=10)


def test_ad9528_forgives_a_subclass_0_link():
    # ad9528.c:1327 returns the error of a link unless it is subclass 0.
    # The link then leaves the common rate as it was; one that validates
    # still takes part in it.
    def found(rates, subclasses):
        return ad9528_sysref(
            122_880_000, rates, m1=3, n2=10, subclasses=subclasses
        ).rate_hz

    # 7 Hz is a rate the driver rejects
    assert found([3_840_000, 7], (1, 0)) == 3_840_000
    # First in line: the driver goes on from a common rate of 0
    assert found([7, 3_840_000], (0, 1)) == 3_840_000
    assert found([7_680_000, 3_840_000], (1, 0)) == 3_840_000
    for subclasses in ((1, 1), (0, 1), None):
        with pytest.raises(ValueError, match="AD9528 driver rejects"):
            found([3_840_000, 7], subclasses)
    with pytest.raises(ValueError, match="no link leaves a SYSREF rate"):
        found([7, 7], (0, 0))


def test_rational_best_approximation_is_the_kernel_one():
    # lib/math/rational.c: the examples of its header comment, and the
    # reduction the AD9528 driver asks for
    assert rational_best_approximation(31415, 10000, 255, 31) == (22, 7)
    assert rational_best_approximation(31415, 10000, 255, 255) == (245, 78)
    assert rational_best_approximation(16666666, 38541666, 65535, 65535) == (
        16,
        37,
    )
    assert rational_best_approximation(1, 2, 65535, 65535) == (1, 2)
    assert rational_best_approximation(3_840_000, 7_680_000, 65535, 65535) == (
        1,
        2,
    )
    assert rational_best_approximation(0, 5, 10, 10) == (0, 1)


def test_ad9528_rule_from_a_variant():
    link = {
        "slot": "trx",
        "jesd_class": "jesd204b",
        "M": 4,
        "L": 2,
        "F": 4,
        "S": 1,
        "Np": 16,
        "K": 32,
        "sample_rate_hz": 122.88e6,
    }
    links = (
        LinkSetup("rx", path="adc", **link),
        LinkSetup("tx", path="dac", **link),
    )
    params = {"vcxo_hz": 122_880_000, "m1": 3, "n2": 10}
    policy = SysrefPolicy("ad9528", {**params, "max_sysref_hz": 78125})
    assert sysref_policy.evaluate(policy, links) == 60_000
    assert sysref_policy.evaluate(SysrefPolicy("ad9528", params), links) == (
        3_840_000
    )
    # The rule hands the subclass of each link on: this one has an LMFC of
    # 7 Hz, which the driver rejects
    slow = {**link, "sample_rate_hz": 122.88e6 / 2**19}
    policy = SysrefPolicy("ad9528", params)
    off = LinkSetup("tx", path="dac", **slow, subclass=0)
    assert sysref_policy.evaluate(policy, (links[0], off)) == 3_840_000
    on = LinkSetup("tx", path="dac", **slow)
    with pytest.raises(ValueError, match="AD9528 driver rejects"):
        sysref_policy.evaluate(policy, (links[0], on))
    with pytest.raises(ValueError, match="needs 'vcxo_hz', 'm1' and 'n2'"):
        sysref_policy.evaluate(SysrefPolicy("ad9528", {"m1": 3}), links)


# --- ADF4030: the driver sets BSYNC to the LMFC or LEMC rate of the link


def test_adf4030_runs_at_the_lemc_rate():
    # Apollo trees: VCO 2.5 GHz, 204C links at 20.625 Gbps with E = 1: a
    # LEMC of 9.765625 MHz
    lemc = _lmfc(2.5e9, 4, 8, 16, 1, 32, "jesd204c", 1)
    assert lemc == 9_765_625_000_000
    found = adf4030_sysref(2_500_000_000, [lemc])
    assert found.o_divider == 256
    assert found.rate_hz == Fraction(9_765_625)
    # Links are started in turn and the last one stays
    other = _lmfc(2.5e9, 4, 8, 16, 1, 32, "jesd204c", 2)
    assert adf4030_sysref(2_500_000_000, [lemc, other]).o_divider == 512


@pytest.mark.parametrize(
    "rate_uhz, text",
    [
        (600_000_000_000, "between 650000 and 200000000 Hz"),
        (9_765_624_000_000, "does not divide"),
        (312_500_000_000_000, "between 650000"),
    ],
)
def test_adf4030_rejects_what_the_driver_rejects(rate_uhz, text):
    with pytest.raises(ValueError, match=text):
        adf4030_sysref(2_500_000_000, [rate_uhz])


def test_adf4030_divider_range():
    # 2.5 GHz / 9 is in the rate range and below the smallest divider
    with pytest.raises(ValueError, match="divider 4 is outside 10..4095"):
        adf4030_sysref(800_000_000, [200_000_000_000_000])


def test_adf4030_rule_from_a_variant():
    link = LinkSetup(
        "rx",
        "adc",
        "",
        jesd_class="jesd204c",
        M=4,
        L=8,
        F=1,
        S=1,
        Np=16,
        K=4,
        sample_rate_hz=1e9,
    )
    policy = SysrefPolicy(
        "adf4030", {"vco_hz": 2_500_000_000, "multiblocks_in_emb": {"rx": 4}}
    )
    assert sysref_policy.evaluate(policy, (link,)) == Fraction(976562.5)
    with pytest.raises(ValueError, match="needs 'vco_hz'"):
        sysref_policy.evaluate(SysrefPolicy("adf4030"), (link,))


def test_the_rate_a_rule_divides():
    # What the parent of a SYSREF output has to be, and which values of the
    # clock chip a policy repeats
    ad9528 = {"vcxo_hz": 122_880_000, "m1": 3, "n2": 10}
    policy = SysrefPolicy("ad9528", ad9528)
    assert sysref_policy.source_hz(policy) == 61_440_000
    assert sysref_policy.chip_inputs(policy) == {
        "vcxo": 122_880_000,
        "m1": 3,
        "n2": 10,
        "r1": 1,
        "use_vcxo_double": False,
    }
    policy = SysrefPolicy("ad9528", {**ad9528, "doubler": True, "r1": 3})
    assert sysref_policy.source_hz(policy) == 40_960_000
    policy = SysrefPolicy("hmc7044", {"pll2_hz": 3_000_000_000})
    assert sysref_policy.source_hz(policy) == 3_000_000_000
    assert sysref_policy.chip_inputs(policy) == {"vco": 3_000_000_000}
    policy = SysrefPolicy("adf4030", {"vco_hz": 2_500_000_000})
    assert sysref_policy.source_hz(policy) == 2_500_000_000
    assert sysref_policy.chip_inputs(policy) == {"vco": 2_500_000_000}
    policy = SysrefPolicy("dt_divider", {"parent_hz": 1e9, "divider": 128})
    assert sysref_policy.source_hz(policy) == 1_000_000_000
    assert sysref_policy.chip_inputs(policy) == {}
    # A rule a family registers states none
    assert sysref_policy.source_hz(SysrefPolicy("another")) is None
    assert sysref_policy.chip_inputs(SysrefPolicy("another")) == {}


def test_a_policy_for_other_settings_of_the_chip():
    # The rate the VCXO has exactly is no whole number of hertz
    exact = Fraction(1_000_000_000, 7)
    policy = SysrefPolicy("ad9528", {"vcxo_hz": exact, "m1": 3, "n2": 10})
    solved = {"vcxo": float(exact), "m1": 3, "n2": 10, "r1": 1.0}
    same = sysref_policy.with_chip_inputs(policy, solved)
    assert same.params == policy.params
    assert same.params["vcxo_hz"] is exact
    # What the chip is set to instead, with floats for whole numbers
    solved = {"vcxo": 40.96e6, "r1": 2.0, "use_vcxo_double": True}
    other = sysref_policy.with_chip_inputs(policy, solved)
    assert dict(other.params) == {
        **{"vcxo_hz": 40_960_000, "m1": 3, "n2": 10},
        **{"r1": 2, "doubler": True},
    }
    assert all(isinstance(value, int) for value in other.params.values())
    assert sysref_policy.source_hz(other) == 20_480_000
    # The first policy is as it was
    assert sysref_policy.source_hz(policy) == exact / 2


def test_the_class_names_are_those_of_a_link():
    # One table for the lane rate of a link and for the rules
    for name in ("jesd204c_8b10b", "jesd204c_64b80b", "jesd204a"):
        with pytest.raises(ValueError, match="Choices: jesd204b, jesd204c"):
            sysref_policy.link_lane_rate_hz(1e9, 2, 4, 16, name)
        with pytest.raises(ValueError, match="Choices: jesd204b, jesd204c"):
            LinkSetup(
                "rx", "adc", "", name, 2, 4, 1, 1, 16, 32, sample_rate_hz=1e9
            )
    link = LinkSetup(
        "rx", "adc", "", "jesd204c", 4, 8, 1, 1, 16, 4, sample_rate_hz=1e9
    )
    assert link.lane_rate_hz == sysref_policy.link_lane_rate_hz(
        1e9, 4, 8, 16, "jesd204c"
    )
    exact = sysref_policy.link_lmfc_lemc_hz(link)
    assert exact * 1_000_000 == _lmfc(1e9, 4, 8, 16, 1, 4, "jesd204c")
    assert sysref_policy.link_lmfc_lemc_hz(link, 4) * 1_000_000 == _lmfc(
        1e9, 4, 8, 16, 1, 4, "jesd204c", 4
    )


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
