"""``sysref_ratios``: the LMFC over SYSREF a link leaves to the solver.

The LMFC is sample rate / (S * K). The AD9680 of these tests has S 1 and K 32
at 1 GSPS, so 31.25 MHz, and an eighth of it is 3.90625 MHz: 3 GHz of a
HMC7044 over 768, or 125 MHz / 2 of an AD9528 over 16.
"""

import pytest

import adijif
from adijif.solvers import GEKKO, CpoModel
from adijif.sys.verification import check_clock_chip_outputs

from .common import skip_solver

LMFC = 31.25e6


def build(clock="hmc7044", ratios=None, vcxo=125e6, **settings):
    skip_solver("CPLEX")
    system = adijif.system("ad9680", clock, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.sysref_ratios = ratios
    for name, value in settings.items():
        setattr(system.clock, name, value)
    return system


def sysrefs(config):
    return {
        name: output["rate"]
        for key, section in config.items()
        if key.startswith("clock")
        for name, output in section["output_clocks"].items()
        if "sysref" in name
    }


# -- the setting ------------------------------------------------------------

SQUARES = [n * n for n in range(1, 21)]
POWERS = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024]


@pytest.mark.parametrize(
    "part, ratios",
    [
        ("ad9680", SQUARES[:10]),
        ("adrv9009_rx", SQUARES[:19]),
        ("adrv9009_tx", SQUARES[:19]),
        ("adrv9371_rx", SQUARES[:19]),
        ("adrv9371_tx", SQUARES[:19]),
        ("ad9084_rx", SQUARES),
        ("ad9088_tx", SQUARES),
        ("ad9144", [*range(1, 21)]),
        ("ad9152", [*range(1, 21)]),
        ("ad9154", [*range(1, 21)]),
        ("ad9172", [*range(1, 21)]),
        ("ad9371_obs", [*range(1, 65)]),
        ("ad9081_rx", POWERS),
        ("ad9082_tx", POWERS),
    ],
)
def test_the_default_of_every_part_is_what_it_was(part, ratios):
    # Nothing prefers a SYSREF, so another list moves it for no reason
    assert getattr(adijif, part)().sysref_ratios == tuple(ratios)


@pytest.mark.parametrize(
    "part, ratios",
    [
        ("adrv9009", [*range(1, 20)]),
        ("adrv9371", [*range(1, 20), 32, 64, 128, 256]),
        ("ad9371", [*range(1, 65)]),
        ("ad9081", POWERS),
        ("ad9084", SQUARES),
    ],
)
def test_the_links_of_a_part_have_a_setting_each(part, ratios):
    part = getattr(adijif, part)()
    for link in part.nested_links:
        assert getattr(part, link).sysref_ratios == tuple(ratios)
    part.adc.sysref_ratios = [8]
    assert part.adc.sysref_ratios == (8,)
    assert part.dac.sysref_ratios == tuple(ratios)
    with pytest.raises(AttributeError, match="adc.sysref_ratios, .*dac.sysref"):
        part.sysref_ratios = [8]
    with pytest.raises(AttributeError, match="several links"):
        part.sysref_ratios  # noqa: B018


@pytest.mark.parametrize("get", [lambda p: p, lambda p: p.framer0])
def test_the_adrv9042_has_a_setting_of_its_own(get):
    part = get(adijif.adrv9042())
    with pytest.raises(AttributeError, match="Set sysref_dividers"):
        part.sysref_ratios = [8]


def test_a_list_is_kept_sorted_and_for_one_object():
    link, other = adijif.ad9680(), adijif.ad9680()
    link.sysref_ratios = [16, 8, 8, 3]
    assert link.sysref_ratios == (3, 8, 16)
    link.sysref_ratios = 8
    assert link.sysref_ratios == (8,)
    link.sysref_ratios = range(2, 5)
    assert link.sysref_ratios == (2, 3, 4)
    assert other.sysref_ratios == tuple(SQUARES[:10])
    link.sysref_ratios = None
    assert link.sysref_ratios == other.sysref_ratios


@pytest.mark.parametrize(
    "value",
    [0, -1, 1.5, 8.0, True, "8", [], [0], [8, -8], [8, "4"], [True], {}],
)
def test_a_ratio_is_a_whole_number_of_one_or_more(value):
    link = adijif.ad9680()
    link.sysref_ratios = [2]
    with pytest.raises(ValueError, match="whole numbers of 1 or more"):
        link.sysref_ratios = value
    assert link.sysref_ratios == (2,)


# -- the solve --------------------------------------------------------------


@pytest.mark.parametrize(
    "ratios, rates",
    [
        (8, {LMFC / 8}),
        ([8], {LMFC / 8}),
        ([6, 8], {LMFC / 6, LMFC / 8}),
        # Square numbers are the product of one variable in the model
        ([4, 16], {LMFC / 4, LMFC / 16}),
        ([2, 4, 16], {LMFC / 2, LMFC / 4, LMFC / 16}),
    ],
)
@pytest.mark.parametrize("clock", ["hmc7044", "ad9523_1"])
def test_a_channel_divider_makes_one_of_the_ratios(clock, ratios, rates):
    config = build(clock, ratios).solve()
    (rate,) = sysrefs(config).values()
    assert any(rate == pytest.approx(r, rel=1e-9) for r in rates)


@pytest.mark.parametrize("sysref_from", ["generator", "channel_divider"])
def test_an_ad9528_holds_to_the_list_with_either_source(sysref_from):
    # The generator took the highest rate, LMFC / 1, whatever the part offers
    config = build("ad9528", [8, 16], sysref_from=sysref_from).solve()
    (rate,) = sysrefs(config).values()
    assert rate in (LMFC / 8, LMFC / 16)
    if sysref_from == "generator":
        # The highest of them: 62.5 MHz over 16
        assert rate == LMFC / 8
        assert config["clock"]["r1"] * config["clock"]["k"] == 16


def test_the_generator_keeps_every_ratio_without_a_list():
    system = build("ad9528")
    config = system.solve()
    assert set(sysrefs(config).values()) == {LMFC}
    assert system.converter._lmfc_divisors() == [*range(1, 1025)]


def test_a_list_is_held_to_the_limit_of_the_part():
    # LMFC 245.76 MHz / 32 = 7.68 MHz; 78125 Hz at most, which is a 98.3rd
    skip_solver("CPLEX")
    system = adijif.system("adrv9371_rx", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.sample_clock = 245.76e6
    system.converter.sysref_ratios = [64, 128, 256]
    assert set(sysrefs(system.solve()).values()) == {60e3}
    system.converter.sysref_ratios = [32, 64]
    with pytest.raises(ValueError, match=r"\[32, 64\].*within the 78125 Hz"):
        system.solve()
    # The clock constraints and the system survive it
    system.converter.sysref_ratios = [32, 256]
    assert set(sysrefs(system.solve()).values()) == {30e3}


def test_a_fixed_clock_is_held_to_the_list():
    rates = {
        "AD9680_ref_clk": 1e9,
        "AD9680_sysref": LMFC / 8,
        "zcu102_AD9680_ref_clk": 250e6,
        "zcu102_AD9680_device_clk": 250e6,
    }
    system = build("fixed_clock", vcxo=None, rates=rates)
    # 8 is no square, and the default list does not count here
    assert set(sysrefs(system.solve()).values()) == {LMFC / 8}
    system.converter.sysref_ratios = [8, 16]
    assert system.solve()
    system.converter.sysref_ratios = [4, 16]
    with pytest.raises(ValueError, match=r"over 8, and sysref_ratios .*4, 16"):
        system.solve()


# -- parts with several links -----------------------------------------------


def transceiver(part, rate):
    """Every link at one rate. A multiframe is 32 samples."""
    skip_solver("CPLEX")
    system = adijif.system(part, "hmc7044", "xilinx", 122.88e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for link in system._links():
        link.sample_clock = rate
    return system


@pytest.mark.filterwarnings("ignore:SYSREF is faster than the part takes")
@pytest.mark.parametrize("part", ["adrv9009", "adrv9371"])
def test_each_link_of_a_transceiver_follows_its_list(part):
    # LMFC 3.84 MHz
    system = transceiver(part, 122.88e6)
    system.converter.adc.sysref_ratios = [2]
    system.converter.dac.sysref_ratios = [3]
    found = sysrefs(system.solve())
    assert found["adc_sysref"] == pytest.approx(1.92e6, rel=1e-9)
    assert found["dac_sysref"] == pytest.approx(1.28e6, rel=1e-9)


def test_the_ad9084_follows_the_list_of_each_link():
    part = adijif.ad9084(model=CpoModel())
    part.clocking_option = "direct"
    part.adc.sysref_ratios = [8]
    part.dac.sysref_ratios = [4]
    part.get_required_clocks()
    domains = {
        variable.get_name(): variable.get_domain()
        for variable in (
            part.config["adc_lmfc_divisor_sysref"],
            part.config["dac_lmfc_divisor_sysref"],
        )
    }
    # 8 itself, and 2 of the square
    assert domains == {
        "adc_lmfc_divisor_sysref": (8,),
        "dac_lmfc_divisor_sysref": (2,),
    }


def test_the_ad9371_has_one_sysref_for_the_lists_of_all_links():
    # LMFC 122.88 MHz / 32 and 245.76 MHz / 32: 3.84 and 7.68 MHz
    system = transceiver("ad9371", 245.76e6)
    system.converter.adc.sample_clock = 122.88e6
    slow, fast = system.converter.adc, system.converter.dac
    assert (slow.multiframe_clock, fast.multiframe_clock) == (3.84e6, 7.68e6)
    fast.sysref_ratios = [6, 8]
    with pytest.warns(UserWarning, match="limit 78125 Hz"):
        rates = set(sysrefs(system.solve()).values())
    assert len(rates) == 1 and rates <= {1.28e6, 960e3}
    slow.sysref_ratios = [4]
    with pytest.warns(UserWarning, match="limit 78125 Hz"):
        assert set(sysrefs(system.solve()).values()) == {960e3}
    slow.sysref_ratios = [5]
    with pytest.raises(ValueError, match="sysref_ratios that are set"):
        system.solve()


def test_the_links_on_one_sysref_pll_share_a_ratio_of_both_lists():
    # The two LMFCs are the same, so the PLL followed the first link alone
    system = transceiver("adrv9009", 122.88e6)
    system.add_pll_sysref("adf4030", 122.88e6, system.converter, system.fpga)
    system.converter.adc.sysref_ratios = [1, 2, 3]
    system.converter.dac.sysref_ratios = [3, 5]
    found = sysrefs(system.solve())
    assert set(found) == {"adc_sysref", "dac_sysref"}
    assert set(found.values()) == {1.28e6}


# -- a change after a solve -------------------------------------------------


def test_a_list_set_after_a_solve_builds_the_model_again():
    system = build(ratios=[4])
    clocks = system.initialize()
    clocks.constrain("zcu102_AD9680_ref_clk", min=200e6)
    assert set(sysrefs(system.solve()).values()) == {LMFC / 4}
    system.converter.sysref_ratios = [8]
    with pytest.raises(RuntimeError, match="AD9680.sysref_ratios"):
        system.do_solve()
    config = system.solve()
    assert set(sysrefs(config).values()) == {LMFC / 8}
    # The constraint is still there
    outputs = config["clock"]["output_clocks"]
    assert outputs["zcu102_AD9680_ref_clk"]["rate"] >= 200e6
    system.converter.sysref_ratios = None
    (rate,) = sysrefs(system.solve()).values()
    assert LMFC / rate in SQUARES[:10]


def test_an_unchanged_list_keeps_the_model():
    system = build(ratios=[4])
    system.solve()
    model = system.model
    system.converter.sysref_ratios = [4]
    system.solve()
    assert system.model is model


# -- the check after a solve ------------------------------------------------


def test_the_check_knows_the_list():
    system = build(ratios=[8])
    config = system.solve()
    assert check_clock_chip_outputs(system, config) == []
    output = config["clock"]["output_clocks"]["AD9680_sysref"]
    output["rate"], output["divider"] = LMFC / 4, output["divider"] // 2
    (violation,) = check_clock_chip_outputs(system, config)
    assert (violation.expected, violation.actual) == (LMFC / 8, LMFC / 4)
    assert "sysref_ratios" in str(violation)


# -- GEKKO ------------------------------------------------------------------


@pytest.mark.parametrize("ratios", [[8], [4, 16], [2, 4, 6, 8, 10, 12], None])
def test_gekko_takes_any_list(ratios):
    skip_solver("gekko")
    link = adijif.ad9680(solver="gekko")
    link.model = GEKKO(remote=False)
    link.sysref_ratios = ratios
    _, sysref = link.get_required_clocks()
    assert sysref is not None


def test_gekko_lists_the_rates_of_a_transceiver():
    # 122.88 MHz / 32 = 3.84 MHz, a seventh of which is no whole number
    link = adijif.adrv9009_rx(solver="gekko")
    link.sysref_ratios = [2, 7, 8]
    assert link.multiframe_clock == 3.84e6
    assert link._whole_sysrefs() == [1.92e6, 480e3]
    link.sysref_ratios = [7]
    with pytest.raises(ValueError, match="none of its sysref_ratios"):
        link._whole_sysrefs()
