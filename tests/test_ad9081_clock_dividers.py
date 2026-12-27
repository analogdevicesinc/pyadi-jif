"""The dividers of the clock tree of an AD9081: l, d, m_vco, n_vco and r.

UG-1578, Rev. A, "Clock Multiplier"::

    DAC clock = device clock / R * M * N / D      ADC clock = DAC clock / L

with M 5, 7, 8 or 11, N 2 to 50, and R, D and L 1 to 4. The phase detector
runs at 25 to 750 MHz, the VCO at 5.8 to 12 GHz, the DAC clock runs from 2.9 to
12 GHz (adi_ad9081.h:284-285 at Linux 4b2e305bc496, for every part of the
family) and the ADC clock ends at 4 GHz, on an AD9082 at 6 GHz.
"""

import copy

import pytest

import adijif
from adijif.solvers import CpoModel
from adijif.sys.verification import check_converter_clock_tree

from .common import skip_solver

DIVIDERS = ("l", "d", "m_vco", "n_vco", "r")


def receiver(sample_clock=500e6, part="ad9081_rx", **settings):
    """Receiver with a decimation of 8 in total."""
    skip_solver("CPLEX")
    device = getattr(adijif, part)()
    device.sample_clock = sample_clock
    assert device.decimation == 8
    for name, value in settings.items():
        setattr(device, name, value)
    return device


def solve(device, clock=None):
    """Settings of a part alone, ``None`` when there are none."""
    found = device.get_required_clocks()[0]
    if clock is not None:
        device._add_equation([found == clock])
    solution = device.model.solve(LogVerbosity="Quiet")
    if not solution.is_solution():
        return None
    return device.get_config(solution)


@pytest.mark.parametrize("part", ["ad9081_rx", "ad9081_tx", "ad9081", "ad9082"])
def test_a_new_part_has_every_divider_to_choose_from(part):
    device = getattr(adijif, part)()
    assert device.l == device.r == device.d == [1, 2, 3, 4]
    assert device.m_vco == [5, 7, 8, 11]
    assert device.n_vco == [*range(2, 51)]


@pytest.mark.parametrize(
    "name, value",
    [("l", 5), ("d", 0), ("m_vco", 6), ("n_vco", [2, 51]), ("r", 5)],
)
def test_a_divider_the_part_does_not_have_is_refused(name, value):
    device = adijif.ad9081_rx()
    with pytest.raises(Exception, match=f"invalid for {name}"):
        setattr(device, name, value)
    with pytest.raises(ValueError, match=f"{name} takes a divider"):
        setattr(device, name, [])


@pytest.mark.parametrize("name", DIVIDERS)
def test_a_setting_belongs_to_one_part_and_is_taken_back_with_none(name):
    one, other = adijif.ad9081_rx(), adijif.ad9081_rx()
    given = [getattr(one, name)[1]]
    setattr(one, name, given)
    given.append("later")
    getattr(one, name).append("later")
    assert getattr(one, name) == [getattr(other, name)[1]]
    setattr(one, name, None)
    assert getattr(one, name) == getattr(other, name)


def test_the_adc_clock_is_a_third_of_the_pll_output():
    # 4 GHz * 3 = 12 GHz, which leaves D = 1. 12 GHz / 375 MHz is 32, and
    # only 8 * 4 makes that
    found = solve(receiver(l=3, r=1), 375e6)
    assert found == {
        "clocking_option": "integrated_pll",
        "pll_config": {"m_vco": 8, "n_vco": 4, "r": 1, "d": 1},
        "l": 3,
    }


def test_the_reference_divider_is_the_one_that_is_set():
    # 375 MHz / 2 * 64 = 12 GHz, and 64 is 8 * 8
    found = solve(receiver(l=3, r=2), 375e6)
    assert found["pll_config"] == {"m_vco": 8, "n_vco": 8, "r": 2, "d": 1}


def test_the_feedback_dividers_are_the_ones_that_are_set():
    # 4 GHz * 2 = 8 GHz = device clock * 5 * 10: 160 MHz
    device = receiver(l=2, r=1, d=1, m_vco=5, n_vco=10)
    clock = device.get_required_clocks()[0]
    solution = device.model.solve(LogVerbosity="Quiet")
    assert solution.get_value("integer_ad9081_ref_clk") == 160e6
    assert device.get_config(solution)["pll_config"] == {
        "m_vco": 5,
        "n_vco": 10,
        "r": 1,
        "d": 1,
    }
    assert clock is device.config["ad9081_ref_clk"]


def test_settings_that_do_not_make_the_device_clock_have_no_solution():
    # 8 GHz / 40 is 200 MHz
    settings = {"l": 2, "r": 1, "d": 1, "m_vco": 8, "n_vco": 5}
    assert solve(receiver(**settings), 200e6) is not None
    assert solve(receiver(**settings), 250e6) is None


@pytest.mark.parametrize(
    "adc_clock, divider, makes",
    [
        (1.5e9, 1, False),  # below the 2.9 GHz a DAC clock starts at
        (1.5e9, 2, True),
        (1.5e9, 4, True),
        (3e9, 1, True),
        (3e9, 4, True),  # 12 GHz
        (4e9, 4, False),  # 16 GHz
    ],
)
def test_the_pll_output_of_a_receiver_has_the_limits_of_a_dac_clock(
    adc_clock, divider, makes
):
    found = solve(receiver(adc_clock / 8, l=divider))
    assert (found is not None) == makes
    if makes:
        assert found["l"] == divider
        assert 5.8e9 <= adc_clock * divider * found["pll_config"]["d"] <= 12e9


@pytest.mark.parametrize(
    "part, adc_clock, refused",
    [
        ("ad9081_rx", 4.4e9, True),
        ("ad9081_rx", 4e9, False),
        ("ad9082_rx", 4.4e9, False),
        ("ad9082_rx", 6.4e9, True),
    ],
)
def test_the_adc_clock_keeps_its_own_limit(part, adc_clock, refused):
    device = receiver(adc_clock / 8, part)
    if refused:
        with pytest.raises(ValueError, match="The ADC clock .* ends at"):
            device.get_required_clocks()
    else:
        assert solve(device) is not None


@pytest.mark.parametrize("clocking", ["integrated_pll", "direct"])
@pytest.mark.parametrize(
    "part, adc_clock, highest",
    [
        # AD9081 and AD9209 data sheets: 4 GSPS, AD9082: 6 GSPS
        ("ad9081_rx", 6e9, 4),
        ("ad9209", 6e9, 4),
        ("ad9082_rx", 6e9, None),
        ("ad9082_rx", 6.4e9, 6),
    ],
)
def test_the_adc_clock_ends_with_and_without_the_pll(
    part, adc_clock, highest, clocking
):
    device = receiver(adc_clock / 8, part, clocking_option=clocking)
    if highest is None:
        assert solve(device) is not None
        return
    with pytest.raises(ValueError, match=f"The ADC clock .* at {highest} GHz"):
        device.get_required_clocks()


@pytest.mark.parametrize("clocking", ["integrated_pll", "direct"])
@pytest.mark.parametrize("part, refused", [("ad9081", True), ("ad9082", False)])
def test_the_adc_clock_of_a_combined_part_ends_too(part, refused, clocking):
    # 6 GHz and a DAC clock of 12 GHz
    skip_solver("CPLEX")
    device = getattr(adijif, part)(CpoModel(), solver="CPLEX")
    device.clocking_option = clocking
    device.adc.sample_clock = 6e9 / device.adc.decimation
    device.dac.sample_clock = 12e9 / device.dac.interpolation
    if not refused:
        assert device._check_converter_clocks() == (6e9, 12e9)
        return
    with pytest.raises(ValueError, match="AD9081_RX ends at 4 GHz.* 6 GHz"):
        device.get_required_clocks()


@pytest.mark.parametrize("clocking", ["integrated_pll", "direct"])
def test_an_adc_clock_a_float_step_above_its_limit_is_at_it(clocking):
    # A lane rate worked back into a sample clock leaves 18 times that at
    # 4000000000.0000005 Hz. 3 * 4 GHz is then the highest DAC clock
    skip_solver("CPLEX")
    device = adijif.ad9081_rx()
    device.clocking_option = clocking
    device.set_quick_configuration_mode("7.0", "jesd204b")
    device.datapath.cddc_decimations = [6] * 4
    device.datapath.fddc_decimations = [3] * 8
    device.sample_clock = 4e9 / 18
    device.bit_clock = device.bit_clock
    assert 4e9 < device.converter_clock < 4e9 + 1e-5
    device.l = 3
    assert solve(device)["l"] == 3


@pytest.mark.parametrize("part", ["ad9081", "ad9082"])
@pytest.mark.parametrize("side", ["adc", "dac"])
@pytest.mark.parametrize("name", DIVIDERS)
def test_a_side_of_a_combined_part_has_no_dividers_to_set(part, side, name):
    # They were taken and had no effect
    device = getattr(adijif, part)()
    value = 5 if name == "m_vco" else 2
    with pytest.raises(ValueError) as error:
        setattr(getattr(device, side), name, value)
    text = str(error.value)
    assert f"on the {part.upper()} itself" in text
    assert f"sys.converter.{name}" in text
    setattr(device, name, value)
    assert getattr(device, name) == value


def test_a_bypassed_pll_leaves_the_divider_of_the_adc_clock():
    device = receiver(l=2, clocking_option="direct")
    assert solve(device, 8e9) == {"clocking_option": "direct", "l": 2}
    device = receiver(100e6, l=[1, 3], clocking_option="direct")
    with pytest.raises(ValueError, match="2.4 GHz.*above 3 GHz"):
        device.get_required_clocks()


def test_a_transmitter_has_the_pll_and_no_adc_clock():
    # 250 MSPS * 24 = 6 GHz = 240 MHz * 5 * 5
    skip_solver("CPLEX")
    device = adijif.ad9081_tx()
    device.sample_clock = 250e6
    assert device.interpolation == 24
    device.m_vco, device.n_vco, device.r, device.d = 5, 5, 1, 1
    assert solve(device, 240e6) == {
        "clocking_option": "integrated_pll",
        "pll_config": {"m_vco": 5, "n_vco": 5, "r": 1, "d": 1},
    }


@pytest.mark.parametrize(
    "dac_clock, makes", [(5.76e9, False), (5.8e9, True), (12e9, True)]
)
def test_the_vco_starts_at_5p8_ghz(dac_clock, makes):
    skip_solver("CPLEX")
    device = adijif.ad9081_tx()
    device.sample_clock = dac_clock / 24
    device.d = 1
    assert (solve(device) is not None) == makes


def transceiver(**settings):
    """AD9081 with an ADC clock of 3 GHz and a DAC clock of 12 GHz."""
    skip_solver("CPLEX")
    system = adijif.system("ad9081", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter
    part.adc.set_quick_configuration_mode("10.0", "jesd204c")
    part.dac.set_quick_configuration_mode("9", "jesd204c")
    part.adc.sample_clock = part.dac.sample_clock = 250e6
    part.adc.datapath.cddc_decimations = [3] * 4
    part.adc.datapath.fddc_decimations = [4] * 8
    part.adc.datapath.fddc_enabled = [True] * 8
    part.dac.datapath.cduc_interpolation = 12
    part.dac.datapath.fduc_interpolation = 4
    part.dac.datapath.fduc_enabled = [True] * 8
    for name, value in settings.items():
        setattr(part, name, value)
    return system


def test_a_transceiver_honours_the_dividers_too():
    # 12 GHz / 40 = 300 MHz, which the HMC7044 makes from 3 GHz
    config = transceiver(r=1, m_vco=5, n_vco=8).solve()
    found = config["converter"]["pll_config"]
    assert {key: found[key] for key in ("m_vco", "n_vco", "r", "d")} == {
        "m_vco": 5,
        "n_vco": 8,
        "r": 1,
        "d": 1,
    }
    outputs = config["clock"]["output_clocks"]
    assert outputs["AD9081_ref_clk"]["rate"] == 300e6


def test_the_rates_of_a_transceiver_say_its_adc_clock_divider():
    # 12 GHz / 3 GHz
    transceiver(l=4).solve()
    with pytest.raises(Exception, match=r"DAC clock/L where L=\[1, 2, 3\]"):
        transceiver(l=[1, 2, 3]).solve()


def test_a_divider_set_after_a_solve_is_applied():
    system = transceiver(r=1)
    system.solve({"AD9081_ref_clk": 375e6})
    # The constraint moves to the new model: 187.5 MHz * 64
    system.converter.r = 2
    config = system.solve()
    assert config["clock"]["output_clocks"]["AD9081_ref_clk"]["rate"] == 375e6
    found = config["converter"]["pll_config"]
    assert (found["r"], found["m_vco"] * found["n_vco"]) == (2, 64)


def test_an_unchanged_part_keeps_the_model():
    system = transceiver(r=[1, 2])
    system.solve()
    model = system.model
    system.converter.r = [1, 2]
    system.solve()
    assert system.model is model
    before = system._settings_signatures()
    for name, value in (("l", 4), ("d", 1), ("m_vco", 8), ("n_vco", 4)):
        setattr(system.converter, name, value)
    text = system._describe_changes(before, system._settings_signatures())
    assert text == (
        "Converter setting changed: AD9081.l, AD9081.d, AD9081.m_vco,"
        " AD9081.n_vco"
    )


# -- the check of a returned solution ---------------------------------------


@pytest.fixture(scope="module")
def solved():
    system = transceiver(r=1)
    return system, system.solve({"AD9081_ref_clk": 375e6})


def _broken(solved, **changes):
    """Violations with other dividers in the solution."""
    system, config = solved
    config = copy.deepcopy(config)
    config["converter"]["pll_config"].update(changes)
    return {
        item.clock: item for item in check_converter_clock_tree(system, config)
    }


def test_a_right_solution_passes(solved):
    # 12 GHz = 375 MHz * 8 * 4
    pll = solved[1]["converter"]["pll_config"]
    assert (pll["m_vco"], pll["n_vco"], pll["r"], pll["d"]) == (8, 4, 1, 1)
    assert _broken(solved) == {}


def test_dividers_that_do_not_make_the_device_clock_are_found(solved):
    (found,) = _broken(solved, n_vco=8).values()
    assert found.clock == "device clock of the AD9081"
    assert (found.expected, found.actual) == (187.5e6, 375e6)


def test_a_vco_beyond_its_limit_is_found(solved):
    found = _broken(solved, d=2, n_vco=8)
    assert list(found) == ["on-chip VCO of the AD9081"]
    assert found["on-chip VCO of the AD9081"].actual == 24e9
    assert found["on-chip VCO of the AD9081"].relation == "<="


def test_a_divider_that_is_not_the_one_set_is_found(solved):
    found = _broken(solved, r=2, n_vco=8)
    assert list(found) == ["divider r of the AD9081"]
    assert found["divider r of the AD9081"].expected == 1


def test_a_phase_detector_beyond_its_limit_is_found(solved):
    system, config = solved
    config = copy.deepcopy(config)
    config["clock"]["output_clocks"]["AD9081_ref_clk"]["rate"] = 1.5e9
    config["converter"]["pll_config"].update(m_vco=8, n_vco=1)
    found = [item.clock for item in check_converter_clock_tree(system, config)]
    assert "on-chip PFD of the AD9081" in found


def rx_system():
    """AD9081 receiver with an ADC clock of 3 GHz."""
    skip_solver("CPLEX")
    system = adijif.system("ad9081_rx", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter
    part.set_quick_configuration_mode("10.0", "jesd204c")
    part.datapath.cddc_decimations = [3] * 4
    part.sample_clock = 250e6
    return system


def test_the_check_reads_the_adc_clock_divider_of_a_receiver():
    system = rx_system()
    system.converter.l = 4
    config = system.solve()
    assert config["converter_AD9081_RX"]["l"] == 4
    assert check_converter_clock_tree(system, config) == []
    config["converter_AD9081_RX"]["l"] = 2
    found = [item.clock for item in check_converter_clock_tree(system, config)]
    assert found == [
        "divider l of the AD9081_RX",
        "device clock of the AD9081_RX",
    ]


@pytest.mark.parametrize("part", ["ad9081_rx", "ad9081"])
def test_the_check_finds_an_adc_clock_beyond_its_limit(part, monkeypatch):
    # Only the check stands between a wrong model and the solution
    system = transceiver() if part == "ad9081" else rx_system()
    config = system.solve()
    assert check_converter_clock_tree(system, config) == []

    monkeypatch.setattr(adijif.ad9081_rx, "converter_clock_max", 2.9e9)
    (found,) = check_converter_clock_tree(system, config)
    assert found.clock == f"ADC clock of the {system.converter.name}"
    assert (found.expected, found.actual) == (2.9e9, 3e9)
    assert found.relation == "<="


def test_the_check_of_a_bypassed_pll_compares_the_device_clock():
    skip_solver("CPLEX")
    system = adijif.system("ad9081_rx", "hmc7044", "xilinx", 128e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    part = system.converter
    part.clocking_option = "direct"
    part.set_quick_configuration_mode("10.0", "jesd204c")
    part.sample_clock = 192e6  # 1.536 GHz, half of 3.072 GHz
    config = system.solve()
    assert config["converter_AD9081_RX"]["l"] == 2
    config["clock"]["output_clocks"]["AD9081_RX_ref_clk"]["rate"] = 3.2e9
    (found,) = check_converter_clock_tree(system, config)
    assert (found.expected, found.actual) == (3.072e9, 3.2e9)
