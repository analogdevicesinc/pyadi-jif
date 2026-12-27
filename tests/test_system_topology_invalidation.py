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
