"""The highest SYSREF the AD9371 takes.

The device trees of the ADRV9371 and ADRV9375 boards state
``adi,jesd204-max-sysref-frequency-hz = <78125>`` (UG-992, Minimum Delay
Requirements Between SYSREF Pulses; zynqmp-zcu102-rev10-adrv9371-jesd204-fsm.dts
:84-85). The generator of an AD9528 is held to it. A channel divider mostly makes
no rate that low, so a system with one is solved and says so.
"""

import warnings
from pathlib import Path

import pytest

import adijif
from adijif.jif_dt import JifDtContract

from .common import skip_solver

LIMIT = 78125


def build(part, clock="ad9528", rate=245.76e6, **settings):
    """The part at one rate; a multiframe is 32 samples, so 7.68 MHz."""
    skip_solver("CPLEX")
    system = adijif.system(part, clock, "xilinx", 122.88e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for link in system._links():
        link.sample_clock = rate
    for name, value in settings.items():
        setattr(system.clock, name, value)
    return system


def rates(config):
    outputs = config["clock"]["output_clocks"]
    return {out["rate"] for name, out in outputs.items() if "sysref" in name}


def solve(system):
    """Configuration, and the warnings of the solve."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        config = system.solve()
    return config, [str(w.message) for w in caught if w.category is UserWarning]


PARTS = [
    ("ad9371_rx", 122.88e6),
    ("ad9371_obs", 245.76e6),
    ("ad9371_tx", 245.76e6),
    ("ad9371", 122.88e6),
    ("adrv9371_rx", 245.76e6),
    ("adrv9371_tx", 245.76e6),
    ("adrv9371", 245.76e6),
]


@pytest.mark.parametrize("part, rate", PARTS)
def test_the_generator_is_held_to_the_limit(part, rate):
    # 3.84 MHz / 50 = 7.68 MHz / 100 = 122.88 MHz / 2 / 800. A 99th of
    # 7.68 MHz is nearer to the limit and no whole number of hertz
    config, said = solve(build(part, rate=rate))
    assert rates(config) == {76800}
    assert config["clock"]["k"] == 800
    assert said == []


PROFILES = sorted((Path(__file__).parent / "ad9371_profiles").glob("*.txt"))


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.stem)
def test_links_with_other_multiframe_clocks_share_a_rate_within_the_limit(
    profile,
):
    # The receiver of some profiles has a quarter of the multiframe clock of
    # the transmitter. The rate has to divide all of them and 61.44 MHz
    system = build("ad9371")
    system.converter.apply_profile_settings(str(profile))
    clocks = {int(link.multiframe_clock) for link in system._links()}
    highest = max(
        rate
        for rate in range(1, LIMIT + 1)
        if not any(clock % rate for clock in (*clocks, 61_440_000))
    )
    config, said = solve(system)
    assert (rates(config), said) == ({highest}, [])


def test_the_export_takes_the_rate():
    system = build("adrv9371_rx")
    contract = JifDtContract.from_system_solution(system, system.solve())
    found = {
        item.rate_hz
        for item in contract.clock_requirements
        if item.role == "converter-sysref"
    }
    assert found == {76800}


def test_a_rate_that_is_no_whole_number_when_there_is_no_other():
    # 122.88 MHz / 7 / 2 / k and 7.68 MHz have no whole number in common
    config, _ = solve(build("adrv9371_rx", r1=7))
    (rate,) = rates(config)
    assert rate == pytest.approx(7.68e6 / 7 / 15)


@pytest.mark.parametrize("sysref", [76800, 60e3, 7500])
def test_a_rate_within_the_limit_can_be_asked_for(sysref):
    config, said = solve(build("adrv9371", sysref=sysref))
    assert (rates(config), said) == ({sysref}, [])


@pytest.mark.parametrize("part, rate", PARTS)
def test_a_rate_above_the_limit_is_refused_with_both_numbers(part, rate):
    system = build(part, rate=rate, sysref=3.84e6)
    with pytest.raises(ValueError, match="3840000 Hz.*78125 Hz at most"):
        system.solve()
    system.clock.sysref = None
    assert rates(system.solve()) == {76800}


def test_other_ways_to_ask_for_more_name_the_limit():
    system = build("adrv9371")
    clocks = system.initialize()
    clocks.constrain("adc_sysref", equal_to=3.84e6)
    with pytest.raises(Exception, match="No solution.*78125 Hz.*adc, dac"):
        system.do_solve()
    with pytest.raises(Exception, match="No solution.*78125 Hz"):
        build("adrv9371", r1=1, k=16).solve()


def test_a_failed_solve_with_another_reason_does_not_name_the_limit():
    # 125 MHz makes no 122.88 MHz, whatever SYSREF is
    skip_solver("CPLEX")
    system = adijif.system("ad9371_rx", "ad9528", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 122.88e6
    clocks = system.initialize()
    clocks.constrain("AD9371_RX_sysref", max=70e3)
    with pytest.raises(Exception, match="^No solution found$"):
        system.do_solve()


@pytest.mark.parametrize(
    "asked, named",
    [
        ({"min": 80e3}, True),
        # 7.68 MHz / 99 is 77.6 kHz, the next one 78.4 kHz is above the limit
        ({"min": 78e3}, True),
        ({"min": 77.7e3, "max": 80e3}, True),
        ({"min": 30e3}, False),
        ({"choices": [60e3, 3.84e6]}, True),
        ({"equal_to": "adc_fpga_ref_clk"}, True),
        ({"equal_to": 60.1e3}, False),
        ({"max": 10.0}, False),
    ],
)
def test_only_a_constraint_that_asks_for_more_names_the_limit(asked, named):
    system = build("adrv9371")
    clocks = system.initialize()
    clocks.constrain("adc_sysref", **asked)
    # No solution whatever the constraint on SYSREF is
    clocks.constrain("adc_fpga_ref_clk", equal_to=100e6)
    with pytest.raises(Exception, match="^No solution found") as error:
        system.do_solve()
    assert (f"{LIMIT} Hz" in str(error.value)) is named


def test_a_given_k_names_the_limit_whatever_the_generator_divides():
    # 122.88 MHz / 2 / 400 is 153.6 kHz. R1 is not in the path here
    system = build("adrv9371", sysref_external=True, r1=2, k=400)
    with pytest.raises(Exception, match="No solution.*held to 78125 Hz"):
        system.solve()


def test_a_bound_no_shared_rate_within_the_limit_reaches_names_it():
    # 122.88 MHz / 7 / 2 and a multiframe clock of 7.68 MHz share
    # 1.0971 MHz / n: 73.1 kHz, and 78.4 kHz above the limit
    system = build("adrv9371", r1=7)
    system.initialize().constrain("adc_sysref", min=74e3)
    with pytest.raises(Exception, match="No solution.*held to 78125 Hz"):
        system.do_solve()


def test_a_constraint_on_the_sysref_of_the_fpga_names_the_limit():
    # It is the same generator with the same K
    system = build("adrv9371")
    system.fpga.request_sysref = True
    clocks = system.initialize()
    clocks.constrain("fpga_sysref", equal_to=3.84e6)
    with pytest.raises(Exception, match="No solution.*held to 78125 Hz"):
        system.do_solve()


def test_a_given_rate_above_the_limit_names_it():
    skip_solver("CPLEX")
    system = adijif.system("adrv9371_rx", "fixed_clock", "xilinx", None)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 245.76e6
    system.clock.rates = {
        "ADRV9371_RX_ref_clk": 122.88e6,
        "ADRV9371_RX_sysref": 3.84e6,
        "zcu102_ADRV9371_RX_ref_clk": 122.88e6,
        "zcu102_ADRV9371_RX_device_clk": 122.88e6,
    }
    with pytest.raises(Exception, match="No solution.*held to 78125 Hz"):
        system.solve()
    system.clock.rates["ADRV9371_RX_sysref"] = 60e3
    assert rates(system.solve()) == {60e3}


def test_the_highest_whole_rate_comes_after_an_objective_of_a_user():
    system = build("adrv9371_rx")
    clocks = system.initialize()
    system.add_objective(
        clocks["ADRV9371_RX_fpga_ref_clk"], sense="max", tier=1
    )
    assert rates(system.do_solve()) == {76800}


def test_another_part_on_the_generator_gets_the_same_rate():
    # LMFC 38.4 MHz: 76.8 kHz is a 500th of it
    skip_solver("CPLEX")
    system = adijif.system(
        ["ad9680", "adrv9371_rx"], "ad9528", "xilinx", 122.88e6
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter[0].sample_clock = 1228.8e6
    system.converter[1].sample_clock = 245.76e6
    config, said = solve(system)
    assert (rates(config), said) == ({76800}, [])


def test_a_part_without_a_limit_keeps_the_highest_rate():
    config, said = solve(build("adrv9009", rate=122.88e6))
    assert (rates(config), said) == ({3.84e6}, [])


def test_a_multiframe_clock_beyond_1024_times_the_limit():
    # The divisors begin at the limit, so there is one for any LMFC
    link = adijif.ad9371_rx()
    link.sample_clock, link.K = 122.88e6, 1
    link._sysref_from_generator, link._generator_sysref_max = True, LIMIT
    divisors = link._lmfc_divisors([1])
    assert divisors[0] == 1573 and len(divisors) == 1024
    # LMFC 7.8125 MHz: the 100th is the limit itself
    link.sample_clock = 7.8125e6
    assert link._lmfc_divisors([1])[0] == 100


# -- a SYSREF that is not held to it --------------------------------------


@pytest.mark.parametrize("part, rate", PARTS)
@pytest.mark.parametrize("clock", ["hmc7044", "ad9523_1", "ad9528"])
def test_a_channel_divider_above_the_limit_is_a_warning(part, rate, clock):
    settings = {"sysref_from": "channel_divider"} if clock == "ad9528" else {}
    config, said = solve(build(part, clock, rate, **settings))
    (rate,) = rates(config)
    assert rate > LIMIT
    (text,) = said
    assert f"{rate:.0f} Hz" in text and "limit 78125 Hz" in text


def test_there_is_one_warning_per_solve():
    system = build("adrv9371", "hmc7044")
    for _ in range(2):
        _, said = solve(system)
        assert len(said) == 1


def test_a_pinned_rate_of_a_channel_divider_is_a_warning():
    system = build("adrv9371", sysref_from="channel_divider", sysref=7.68e6)
    config, said = solve(system)
    assert rates(config) == {7.68e6}
    (text,) = said
    assert "7680000 Hz for adc (ADRV9371_RX), dac (ADRV9371_TX)" in text


def test_a_sysref_of_the_fpga_above_the_limit_is_a_warning():
    system = build("adrv9371_rx")
    system.converter.sysref_source = "fabric"
    config, said = solve(system)
    rate = config["fpga_ADRV9371_RX"]["sysref_rate"]
    assert f"{rate:.12g} Hz for ADRV9371_RX, limit 78125 Hz" in said[0]
    system.converter.sysref_source = "none"
    assert solve(system)[1] == []


def test_a_sysref_pll_above_the_limit_is_a_warning():
    system = build("adrv9371_rx")
    system.add_pll_sysref("adf4030", 122.88e6, system.converter, system.fpga)
    config, said = solve(system)
    pll = config["clock_ext_pll_sysref_adf4030"]["output_clocks"]
    rate = pll["ADRV9371_RX_sysref"]["rate"]
    assert rate > LIMIT
    assert len(said) == 1 and f"{rate:.12g} Hz for ADRV9371_RX" in said[0]


# -- the search for a rate ------------------------------------------------


def search(clock, part="adrv9371_rx"):
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zc706")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        best = adijif.utils.find_extreme_rate(
            getattr(adijif, part)(),
            clock=getattr(adijif, clock)(),
            fpga=fpga,
            vcxo=122.88e6,
        )
    said = [str(w.message) for w in caught if w.category is UserWarning]
    return best, [text for text in said if "SYSREF" in text]


def test_a_search_with_the_generator_is_held_to_the_limit():
    best, said = search("ad9528")
    assert "_note" not in best and said == []
    assert best["clock_config"]["sysref"] <= LIMIT


def test_a_search_with_a_channel_divider_says_it_once():
    best, said = search("hmc7044")
    rate = best["clock_config"]["output_clocks"]["ADRV9371_RX_sysref"]["rate"]
    assert rate > LIMIT
    assert len(said) == 1 and "limit 78125 Hz" in said[0]


def test_a_search_without_a_result_does_not_name_the_limit():
    # 125 MHz makes none of the rates of the profiles
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zc706")
    with pytest.raises(Exception) as error:
        adijif.utils.find_extreme_rate(
            adijif.ad9371_rx(), clock=adijif.ad9528(), fpga=fpga, vcxo=125e6
        )
    text = "No feasible JESD configuration found for AD9371_RX"
    assert str(error.value) == text
