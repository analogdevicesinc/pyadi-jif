"""Regression tests for system topology changes after initialization."""

from typing import Any

import pytest

import adijif

from .common import skip_solver


@pytest.mark.parametrize(
    "add_pll,expected_clocks",
    [
        (
            lambda system: system.add_pll_inline(
                "adf4382", system.clock, system.converter
            ),
            {"adf4382_ref_clk", "AD9680_ref_clk_from_ext_pll"},
        ),
        (
            lambda system: system.add_pll_sysref(
                "adf4030", system.clock, system.converter, system.fpga
            ),
            {"adf4030_ref_clk", "AD9680_sysref"},
        ),
    ],
)
def test_adding_pll_after_initialize_rebuilds_system_topology(
    add_pll, expected_clocks
):
    """A newly added PLL must appear in the next initialized clock bundle."""
    system: Any = adijif.system(
        "ad9680", "hmc7044", "xilinx", 125_000_000, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zc706")
    old_model = system.model
    old_clocks = system.initialize()

    add_pll(system)

    assert system.model is not old_model
    assert system._initialized is False
    assert system._last_clocks is None
    new_clocks = system.initialize()
    assert new_clocks is not old_clocks
    assert expected_clocks <= set(new_clocks)


def test_rejected_pll_change_preserves_initialized_topology():
    """Validation failures must not discard otherwise valid cached wiring."""
    system: Any = adijif.system(
        "ad9680", "hmc7044", "xilinx", 125_000_000, solver="CPLEX"
    )
    old_model = system.model
    system.fpga.setup_by_dev_kit_name("zc706")
    old_clocks = system.initialize()

    with pytest.raises(ValueError, match="Unknown pll"):
        system.add_pll_inline("not-a-pll", system.clock, system.converter)
    with pytest.raises(AssertionError, match="Converter or FPGA"):
        system.add_pll_sysref("adf4030", system.clock)

    assert system.model is old_model
    assert system._initialized is True
    assert system._last_clocks is old_clocks


@pytest.mark.parametrize("kind", ["inline", "sysref"])
def test_a_pll_is_added_to_a_converter_of_the_system(kind):
    # Its output is found by the name of the converter or the link. That of
    # any other object finds none, or the wrong one
    skip_solver("CPLEX")
    system = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    part = system.converter

    def add(converter):
        if kind == "inline":
            system.add_pll_inline("external_clock", 122.88e6, converter)
        else:
            system.add_pll_sysref("adf4030", system.clock, converter)

    with pytest.raises(ValueError, match="ADRV9009_RX is a link of ADRV9009"):
        add(part.adc)
    for stranger in (adijif.adrv9009(), adijif.ad9680()):
        with pytest.raises(
            ValueError, match=f"{stranger.name} is not a converter of this"
        ):
            add(stranger)
    assert system.plls == [] and system.plls_sysref == []
    add(part)
    assert len(system.plls) + len(system.plls_sysref) == 1


def test_a_refused_converter_leaves_the_solved_model():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zc706")
    system.solve()
    model = system.model
    with pytest.raises(ValueError, match="not a converter of this system"):
        system.add_pll_inline("external_clock", 1e9, adijif.ad9144())
    assert system.model is model


def test_a_pll_is_added_to_one_of_several_converters():
    skip_solver("CPLEX")
    system = adijif.system(["ad9680", "ad9144"], "hmc7044", "xilinx", 125e6)
    system.add_pll_inline("external_clock", 1e9, system.converter[1])
    with pytest.raises(ValueError, match="are: AD9680, AD9144"):
        system.add_pll_inline("external_clock", 1e9, adijif.ad9680())


def _with_pll(kind, part="ad9680", clock="hmc7044"):
    """A solved system with a PLL for its converter."""
    skip_solver("CPLEX")
    system = adijif.system(part, clock, "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zc706")
    if kind == "inline":
        system.add_pll_inline("external_clock", 1e9, system.converter)
    else:
        system.add_pll_sysref("adf4030", system.clock, system.converter)
    return system


@pytest.mark.parametrize(
    "kind, pll", [("inline", "external_clock"), ("sysref", "adf4030")]
)
def test_a_pll_whose_converter_was_replaced_is_named(kind, pll):
    # Used to end in "set_requested_clocks must be called before get_config"
    system = _with_pll(kind)
    system.solve()
    for other in (adijif.ad9144(), adijif.ad9081(), [adijif.ad9144()]):
        system.converter = other
        with pytest.raises(
            ValueError, match=f"{pll} was added for the converter AD9680"
        ) as error:
            system.solve()
        assert "not a converter of this system" in str(error.value)


@pytest.mark.parametrize("kind", ["inline", "sysref"])
def test_a_converter_can_be_replaced_by_one_of_the_same_name(kind):
    system = _with_pll(kind)
    before = system.solve()
    system.converter = adijif.ad9680()
    after = system.solve()
    names = {name for name in before if name.startswith("clock")}
    assert names == {name for name in after if name.startswith("clock")}
    assert len(names) == 2


def test_a_sysref_pll_has_to_feed_every_link_of_the_new_part():
    # Both parts name their links adc and dac, and the AD9371 has obs too
    skip_solver("CPLEX")
    system = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    system.add_pll_sysref("adf4030", system.clock, system.converter)
    system.converter = adijif.ad9371()
    with pytest.raises(ValueError, match="converter ADRV9009, which"):
        system._check_plls_have_their_converter()
    system.converter = adijif.adrv9371()
    system._check_plls_have_their_converter()


def test_a_link_enabled_after_the_sysref_pll_keeps_the_converter():
    # The links of an ADRV9042 are those that are enabled
    skip_solver("CPLEX")
    system = adijif.system("adrv9042", "ad9528", "xilinx", 122.88e6)
    part = system.converter
    system.add_pll_sysref("adf4030", system.clock, part)
    links = list(part._nested)
    part.obs.enabled = True
    assert part._nested != links
    system._check_plls_have_their_converter()


def test_a_sysref_pll_of_the_fpga_alone_needs_no_converter():
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
    system.add_pll_sysref("adf4030", system.clock, fpga=system.fpga)
    system.converter = adijif.ad9144()
    system._check_plls_have_their_converter()
