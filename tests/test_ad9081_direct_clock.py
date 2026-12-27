"""An AD9081 that runs directly on its device clock, without its PLL.

The device clock is then the DAC clock, above 3 GHz and up to 12 GHz. At
3 GHz and below adi_ad9081_device_clk_config_set() turns the PLL on: it
reads the choice from the rate (AD9081_REF_CLK_FREQ_HZ_MAX,
adi_ad9081_device.c:593 at Linux 4b2e305bc496). The ADC clock is that divided by 1 to 4, and the two sides share one SERDES PLL, so the
lane rate of the DAC link is a power of 2 times that of the ADC link.
adi_ad9081_device_clk_config_set() refuses another ADC clock divider with
the PLL bypassed as well.
"""

import pytest
from docplex.cp.model import CpoModel
from gekko import GEKKO

import adijif

from .common import skip_solver


def mxfe(solver="CPLEX", dac=(12, 4), adc=(4, 4), part="ad9081"):
    """AD9081 with both links at 250 MSPS, M 8, L 4 and Np 16.

    250 MSPS * 8 * 16 bits / 4 lanes * 66/64 = 8.25 Gbps on both. The DAC
    and ADC clocks are 250 MHz times the interpolation and the decimation.
    """
    skip_solver(solver)
    model = CpoModel() if solver == "CPLEX" else GEKKO(remote=False)
    part = getattr(adijif, part)(model, solver=solver)
    part.clocking_option = "direct"
    part.adc.set_quick_configuration_mode("10.0", "jesd204c")
    part.dac.set_quick_configuration_mode("9", "jesd204c")
    part.adc.sample_clock = part.dac.sample_clock = 250e6
    part.adc.datapath.cddc_decimations = [adc[0]] * 4
    part.adc.datapath.fddc_decimations = [adc[1]] * 8
    part.adc.datapath.fddc_enabled = [True] * 8
    part.dac.datapath.cduc_interpolation = dac[0]
    part.dac.datapath.fduc_interpolation = dac[1]
    part.dac.datapath.fduc_enabled = [True] * 8
    assert part.adc.bit_clock == part.dac.bit_clock == 8.25e9
    return part


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
@pytest.mark.parametrize("part", ["ad9081", "ad9082"])
def test_the_device_clock_is_the_dac_clock(part, solver):
    clocks = mxfe(solver, part=part).get_required_clocks()
    assert clocks[0] == 12e9  # 250 MSPS * 48


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
@pytest.mark.parametrize(
    ("adc", "ratio"),
    [
        ((2, 1), 24),  # beyond the 4 the divider has
        ((4, 8), 1.5),
    ],
)
def test_the_adc_clock_is_the_dac_clock_over_1_to_4(adc, ratio, solver):
    part = mxfe(solver, adc=adc)
    assert 48 / part.adc.decimation == ratio
    with pytest.raises(Exception, match="ratio is not integer|DAC clock/L"):
        part.get_required_clocks()


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
@pytest.mark.parametrize(
    ("dac", "adc", "ghz", "part"),
    [
        ((2, 4), (2, 4), "2", "ad9081"),
        # The driver runs the PLL at 3 GHz, though it is a DAC clock
        ((6, 2), (3, 4), "3", "ad9081"),
        # An ADC clock of 4.5 GHz, which is too fast for an AD9081
        ((12, 6), (6, 3), "18", "ad9082"),
    ],
    ids=["below", "pll", "above"],
)
def test_the_device_clock_has_the_limits_of_a_bypassed_pll(
    dac, adc, ghz, part, solver
):
    part = mxfe(solver, dac=dac, adc=adc, part=part)
    text = f"of {ghz} GHz.*above 3 GHz and up to 12 GHz"
    with pytest.raises(ValueError, match=text):
        part.get_required_clocks()


@pytest.mark.parametrize("sample_clock", [250_000_000, 250_000_000.5])
def test_the_pll_is_bypassed_from_the_next_whole_hertz(sample_clock):
    # The driver compares whole hertz: 250 MSPS and 250.0000005 MSPS times
    # 12 are 3 GHz and 3 GHz + 6 Hz
    part = mxfe(dac=(6, 2), adc=(3, 4))
    part.adc.sample_clock = part.dac.sample_clock = sample_clock
    if sample_clock == 250_000_000:
        with pytest.raises(ValueError, match="of 3 GHz"):
            part.get_required_clocks()
    else:
        assert part.get_required_clocks()[0] == 3_000_000_006


def test_both_links_take_their_lane_rate_from_one_pll():
    part = mxfe()
    part.get_required_clocks()
    solution = part.model.solve(LogVerbosity="Quiet")
    assert part.get_config(solution) == {
        "clocking_option": "direct",
        "serdes_pll_div": 1,
    }


def test_gekko_works_the_serdes_pll_out_without_a_variable():
    part = mxfe("gekko")
    # 2 * 8.25 Gbps for the DAC link
    part.dac.sample_clock = 500e6
    part.dac.datapath.cduc_interpolation = 6
    part.get_required_clocks()
    assert part.get_config() == {
        "clocking_option": "direct",
        "serdes_pll_div": 2,
    }
    part.dac.sample_clock = 750e6
    part.dac.datapath.cduc_interpolation = 4
    with pytest.raises(ValueError, match="one SERDES PLL"):
        part.get_required_clocks()


def test_a_transmitter_alone_runs_on_its_dac_clock():
    skip_solver("CPLEX")
    part = adijif.ad9081_tx()
    part.clocking_option = "direct"
    part.sample_clock = 250e6
    assert part.interpolation == 24
    assert part.get_required_clocks()[0] == 6e9


@pytest.mark.parametrize("divider", [1, 2, 3])
def test_a_receiver_alone_divides_its_device_clock(divider):
    skip_solver("CPLEX")
    part = adijif.ad9081_rx()
    part.clocking_option = "direct"
    part.sample_clock = 500e6
    assert part.decimation == 8  # an ADC clock of 4 GHz
    clock = part.get_required_clocks()[0]
    part._add_equation([clock == divider * 4e9])
    solution = part.model.solve(LogVerbosity="Quiet")
    assert solution.get_value("l") == divider


def test_a_receiver_alone_has_no_device_clock_beyond_12_ghz():
    skip_solver("CPLEX")
    part = adijif.ad9081_rx()
    part.clocking_option = "direct"
    part.sample_clock = 500e6
    clock = part.get_required_clocks()[0]
    part._add_equation([clock == 16e9])  # 4 * 4 GHz
    assert not part.model.solve(LogVerbosity="Quiet").is_solution()


def test_a_receiver_alone_has_no_device_clock_the_driver_runs_the_pll_on():
    # An ADC clock of 1.5 GHz: 3 GHz is out, 4.5 and 6 GHz are left
    skip_solver("CPLEX")
    part = adijif.ad9081_rx()
    part.clocking_option = "direct"
    part.sample_clock = 187.5e6
    assert part.decimation == 8
    clock = part.get_required_clocks()[0]
    part.model.minimize(clock)
    solution = part.model.solve(LogVerbosity="Quiet")
    assert solution.get_value("l") == 3
    part.sample_clock = 160e6  # 1.28 GHz, 5.12 GHz at the most
    part.model = CpoModel()
    part.get_required_clocks()
    assert part.model.solve(LogVerbosity="Quiet").get_value("l") in (3, 4)


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
def test_a_receiver_alone_with_one_divider_left(solver):
    # 8 * 100 MSPS = 800 MHz: only times 4 is above 3 GHz
    skip_solver(solver)
    part = adijif.ad9081_rx(solver=solver)
    part.clocking_option = "direct"
    part.sample_clock = 100e6
    clock = part.get_required_clocks()[0]
    if solver == "CPLEX":
        solution = part.model.solve(LogVerbosity="Quiet")
        assert solution.get_value("l") == 4
    else:
        part.model.Obj(clock)
        part.model.solve(disp=False)
        assert part.config["l"].value == 4


def test_a_receiver_alone_that_reaches_no_device_clock():
    # 8 * 80 MSPS = 640 MHz, times 4 at the most
    skip_solver("CPLEX")
    part = adijif.ad9081_rx()
    part.clocking_option = "direct"
    part.sample_clock = 80e6
    with pytest.raises(ValueError, match="2.56 GHz.*above 3 GHz"):
        part.get_required_clocks()


def test_gekko_is_refused_for_the_pll_before_the_rates_are_compared():
    # Links that no SERDES PLL serves as well: with the PLL on, the solver
    # is what has to change first
    part = mxfe("gekko")
    part.clocking_option = "integrated_pll"
    part.dac.sample_clock = 750e6
    part.dac.datapath.cduc_interpolation = 4
    with pytest.raises(Exception, match="AD9081.*on-chip PLL.*CPLEX"):
        part.get_required_clocks()


@pytest.mark.parametrize("part", ["ad9081", "ad9082"])
def test_the_part_names_the_clock_after_its_own_option(part):
    device = mxfe(part=part)
    assert device.get_required_clock_names()[0] == f"{part}_dac_clock"
    device.clocking_option = "integrated_pll"
    assert device.get_required_clock_names()[0] == f"{part}_pll_ref"


def test_a_system_solves_with_a_clock_chip_at_the_dac_rate():
    # 3.072 GHz is a rate the HMC7044 makes (its VCO ends at 3.2 GHz) and
    # the part runs directly on: a DAC clock of 256 MHz * 12
    skip_solver("CPLEX")
    system = adijif.system("ad9081", "hmc7044", "xilinx", 102.4e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter = mxfe(dac=(6, 2), adc=(3, 4))
    part.adc.sample_clock = part.dac.sample_clock = 256e6
    system._model_reset()
    config = system.solve()
    outputs = config["clock"]["output_clocks"]
    assert outputs["AD9081_ref_clk"]["rate"] == 3.072e9
    assert config["converter"]["serdes_pll_div"] == 1
