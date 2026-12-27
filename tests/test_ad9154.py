"""The AD9154: the DACs and the modes of an AD9144 with lower limits.

Numbers of the data sheet, Rev. D: Table 2 and Table 4 for the rates at
1.3 V, Table 23 for the on-chip PLL, Tables 26, 27, 34 and 35 for the modes.
"""

import pytest

import adijif
from adijif.converters import supported_parts
from adijif.utils import find_extreme_rate, get_max_sample_rates

from .common import skip_solver

# M, L, S, F by mode; HD is 1 where F is 1
SINGLE = {
    "0": (4, 8, 1, 1),
    "1": (4, 8, 2, 2),
    "2": (4, 4, 1, 2),
    "3": (4, 2, 1, 4),
    "4": (2, 4, 1, 1),
    "5": (2, 4, 2, 2),
    "6": (2, 2, 1, 2),
    "7": (2, 1, 1, 4),
    "9": (1, 2, 1, 1),
    "10": (1, 1, 1, 2),
}
DUAL = ("4", "5", "6", "7", "9", "10")


def part(mode="0", rate=1e9, interpolation=2, name="ad9154", **settings):
    device = getattr(adijif, name)()
    device.set_quick_configuration_mode(mode)
    device.sample_clock = rate
    device.interpolation = interpolation
    for key, value in settings.items():
        setattr(device, key, value)
    return device


def test_the_part_is_known_by_its_name():
    assert adijif.AD9154 is adijif.ad9154
    assert "ad9154" in supported_parts
    device = adijif.ad9154()
    assert device.name == "AD9154"
    # A part loads with a mode and a rate that it has
    device.validate_config()


def test_the_modes_of_the_data_sheet():
    modes = adijif.ad9154.quick_configuration_modes["jesd204b"]
    assert set(modes) == {*SINGLE, *(f"{mode}-DL" for mode in DUAL)}
    for name, mode in modes.items():
        m, lanes, s, f = SINGLE[name.removesuffix("-DL")]
        assert (mode["M"], mode["L"], mode["S"], mode["F"]) == (m, lanes, s, f)
        assert mode["HD"] == (1 if f == 1 else 0)
        assert (mode["Np"], mode["CS"]) == (16, 0)
        assert mode["DualLink"] is name.endswith("-DL")


@pytest.mark.parametrize("mode", SINGLE)
def test_k_of_every_mode(mode):
    device = part(mode, rate=250e6, interpolation=1, K=32)
    device.validate_config()
    device.K = 16
    if mode in ("0", "4", "9"):
        with pytest.raises(AssertionError, match="K must be 32"):
            device.validate_config()
    else:
        device.validate_config()


def test_samples_have_16_bits():
    # Registers N and NP "must be set to 16"
    for name, value in (("N", 14), ("Np", 8), ("CS", 1)):
        with pytest.raises(Exception, match=name):
            setattr(adijif.ad9154(), name, value)


@pytest.mark.parametrize(
    "interpolation, highest",
    # Table 2: 1096, 2192, 2400 and 2400 MSPS
    [(1, 1096e6), (2, 2192e6), (4, 2400e6), (8, 2400e6)],
)
def test_the_highest_dac_clock_of_every_interpolation(interpolation, highest):
    device = part("0", highest / interpolation, interpolation)
    device.validate_config()
    assert device.converter_clock == highest
    # One part in a million more
    device.sample_clock = highest / interpolation * (1 + 1e-6)
    with pytest.raises(Exception, match="too fast|too high"):
        device.validate_config()


@pytest.mark.parametrize(
    "name, highest",
    # MSPS with an interpolation of 1, 2, 4 and 8: what the link takes, or
    # the DAC clock of 2.8, 2.25 and 2.4 GHz over the interpolation
    [
        ("ad9144", (1060, 1060, 700, 350)),
        ("ad9152", (2250, 1125, 562.5, 281.25)),
        ("ad9154", (1096, 1096, 600, 300)),
    ],
)
def test_the_highest_rate_of_the_link_follows_the_interpolation(name, highest):
    for interpolation, rate in zip((1, 2, 4, 8), highest, strict=True):
        device = part("4", 100e6, interpolation, name=name)
        assert device.sample_clock_max == rate * 1e6
    # The class has no interpolation
    assert getattr(adijif, name).sample_clock_max == highest[0] * 1e6
    # An object can still have a limit of its own
    device.sample_clock_max = 200e6
    assert device.sample_clock_max == 200e6


@pytest.mark.parametrize("name", ["ad9144", "ad9152", "ad9154"])
@pytest.mark.parametrize("interpolation", [1, 2, 4, 8])
def test_a_search_returns_a_rate_that_the_part_takes(name, interpolation):
    skip_solver("CPLEX")
    device = part("4", 100e6, interpolation, name=name)
    limit = {"ad9144": 2.8e9, "ad9152": 2.25e9, "ad9154": 2.4e9}[name]
    found = [
        find_extreme_rate(device, target=target, sense=sense)
        for target in ("sample", "lane")
        for sense in ("max", "min")
    ]
    found += [
        {**item, "mode": item["quick_configuration_mode"]}
        for item in get_max_sample_rates(device)
    ]
    assert len(found) >= 6
    for item in found:
        device.set_quick_configuration_mode(item["mode"])
        device.sample_clock = item["sample_clock"]
        device.validate_config()
        assert item["sample_clock"] * interpolation <= limit
    # Mode 4 on four lanes takes 10 bits per sample: 12.4 and 10.96 Gbps are
    # above what the DAC clock leaves with 4 and 8
    if interpolation > 2:
        assert found[0]["sample_clock"] == limit / interpolation


def _searched(device, sense):
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    # No rule of the transceiver reference bounds the lanes from below
    fpga.ref_clock_constraint = "Unconstrained"
    return find_extreme_rate(
        device,
        target="sample",
        sense=sense,
        mode="4",
        fpga=fpga,
        clock=adijif.hmc7044(),
        vcxo=122.88e6,
    )


def _solve_at(device, sample_clock):
    """Solve a system like that of a search, at a rate that is given."""
    name = device.name.lower()
    system = adijif.system(name, "hmc7044", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.set_quick_configuration_mode("4")
    system.converter.interpolation = device.interpolation
    system.converter.clocking_option = device.clocking_option
    system.converter.sample_clock = sample_clock
    return system.solve()


@pytest.mark.parametrize("name", ["ad9144", "ad9152", "ad9154"])
@pytest.mark.parametrize("option", ["direct", "integrated_pll"])
def test_a_search_with_a_clock_chip(name, option):
    # The DAC clock over 4, and 1.44 Gbps over 10 bits on a lane. The VCO of
    # the HMC7044, 2.4 to 3.2 GHz, makes 1.6 GHz and nothing up to 2.25 GHz
    highest = {"ad9144": 700e6, "ad9152": 562.5e6, "ad9154": 600e6}[name]
    if (name, option) == ("ad9152", "direct"):
        highest = 400e6
    device = part("4", 100e6, 4, name=name, clocking_option=option)
    for sense, rate in (("max", highest), ("min", 144e6)):
        found = _searched(device, sense)
        # The solver stops within 1e-4 of the best rate
        assert found["sample_clock"] == pytest.approx(rate, rel=2e-4)
        clocks = found["clock_config"]["output_clocks"]
        reference = clocks[f"{device.name}_ref_clk"]["rate"]
        if option == "direct":
            assert reference == pytest.approx(found["sample_clock"] * 4)
        else:
            assert 35e6 <= reference <= 1e9
    # A system solves at the lowest rate that the search found
    _solve_at(device, found["sample_clock"])


@pytest.mark.parametrize(
    "name, dac_clock",
    # The lowest of the on-chip PLL, 420 MHz and 6.75 GHz / 16. The lanes take
    # 1.44 Gbps over 10 bits, a DAC clock of 288 MHz with 2
    [("ad9144", 420e6), ("ad9152", 421.875e6), ("ad9154", 420e6)],
)
def test_a_search_for_the_lowest_rate_of_the_on_chip_pll(name, dac_clock):
    device = part("4", 100e6, 2, name=name, clocking_option="integrated_pll")
    found = _searched(device, "min")["sample_clock"]
    assert found * 2 == pytest.approx(dac_clock, rel=2e-4)
    _solve_at(device, found)


def test_the_search_stays_out_of_the_gap_of_the_on_chip_pll():
    # The VCO of the AD9152 makes no DAC clock from 1537.5 to 1687.5 MHz
    device = part("4", 100e6, 4, name="ad9152")
    device.clocking_option = "integrated_pll"
    device.converter_clock_max = 1.6e9
    found = _searched(device, "max")["sample_clock"]
    assert (1 - 2e-4) * 1537.5e6 / 4 <= found <= 1537.5e6 / 4


def test_the_ad9144_goes_further():
    # 2.8 GSPS and 12.4 Gbps. 700 MSPS with an interpolation of 4 are
    # 2.8 GHz
    part("0", 700e6, 4, name="ad9144").validate_config()
    with pytest.raises(Exception, match="AD9154 takes 2400000000.0 Hz"):
        part("0", 700e6, 4).validate_config()
    # Mode 7: a lane has 40 bits for a sample of both converters
    part("7", 12.4e9 / 40, 1, name="ad9144").validate_config()
    with pytest.raises(Exception, match="(?i)bit.clock"):
        part("7", 12.4e9 / 40, 1).validate_config()


def test_the_lane_rate_range():
    # Mode 7: 40 bits per sample on the one lane
    for rate in (1.44e9, 10.96e9):
        part("7", rate / 40, 1).validate_config()
    for rate, message in ((1.43e9, "too slow"), (10.97e9, "too fast|too high")):
        with pytest.raises(Exception, match=message):
            part("7", rate / 40, 1).validate_config()


@pytest.mark.parametrize("name", ["ad9154", "ad9172", "ad9695"])
def test_a_new_part_has_parameters_that_it_can_have(name):
    device = getattr(adijif, name)()
    for key in ("M", "L", "F", "S", "K", "N", "Np", "CS"):
        value = getattr(device, key)
        assert value in getattr(device, f"{key}_available"), key
    # The bits of a sample and its control bits are within N'
    assert device.N + device.CS <= device.Np


def test_the_clocks_have_its_name():
    assert adijif.ad9154().get_required_clock_names() == [
        "ad9154_ref_clk",
        "ad9154_sysref",
    ]
    assert adijif.ad9144().get_required_clock_names() == [
        "ad9144_ref_clk",
        "ad9144_sysref",
    ]


def test_a_direct_clock_is_the_dac_clock():
    # 1.096 GSPS less a third of a hertz, 20 bits on a lane per sample
    rate = 1.096e9 - 1 / 3
    device = part("0", rate, 2)
    clock, sysref = device.get_required_clocks()
    assert clock == pytest.approx(2 * rate, rel=1e-12)
    assert device.bit_clock == pytest.approx(10 * rate, rel=1e-12)


@pytest.mark.parametrize("name", ["ad9144", "ad9154"])
@pytest.mark.parametrize(
    "dac_clock, factor",
    # LODivMode 1, 2 and 3 divide the VCO by 4, 8 and 16: 6 GHz at 1500, 750
    # MHz, and 6.72 GHz at 420 MHz
    [
        (2.4e9, 4),
        (1.5e9, 4),
        (1.4999e9, 8),
        (750e6, 8),
        (749e6, 16),
        (720e6, 16),
        (420e6, 16),
    ],
)
def test_the_vco_of_the_on_chip_pll(name, dac_clock, factor):
    device = part("6", dac_clock / 4, 4, name=name)
    device.clocking_option = "integrated_pll"
    device.get_required_clocks()
    assert device.config["lo_div_mode_p2"] == factor
    assert 6e9 <= dac_clock * factor <= 12e9


def test_a_dac_clock_the_on_chip_pll_cannot_make():
    device = part("6", 419e6 / 4, 4, clocking_option="integrated_pll")
    with pytest.raises(Exception, match="too slow"):
        device.get_required_clocks()
    device.sample_clock = 2.401e9 / 4
    with pytest.raises(Exception, match="too fast"):
        device.get_required_clocks()
    # A float step past a limit is at the limit
    device.sample_clock = 2.4e9 * (1 + 1e-15) / 4
    device.get_required_clocks()


def test_the_on_chip_pll_finds_its_reference():
    skip_solver("CPLEX")
    device = part("0", 1e9, 2, clocking_option="integrated_pll")
    clock, _ = device.get_required_clocks()
    # The PFD takes 35 to 80 MHz: 125 MHz / 2, and 2 GHz / (2 * 16) are both
    # 62.5 MHz
    device._add_equation([clock == 125e6])
    solution = device.model.solve(LogVerbosity="Quiet")
    config = device.get_config(solution)
    assert config["ref_div_factor"] == 2
    assert config["BCount"] == 16
    assert config["lo_div_mode"] == 1


@pytest.mark.parametrize("name", ["ad9144", "ad9154"])
@pytest.mark.parametrize(
    "dac_clock, reference, bcount, divider",
    # BCount starts at 6: 420 MHz / 12 is a phase detector at 35 MHz, the
    # lowest reference the Linux driver takes
    # (drivers/iio/frequency/ad9144.c:192). A reference of 80 MHz is divided
    # by 2: 960 MHz / 24 is 40 MHz
    [(420e6, 35e6, 6, 1), (420e6, 560e6, 6, 16), (960e6, 80e6, 12, 2)],
)
def test_the_phase_detector_at_its_limits(
    name, dac_clock, reference, bcount, divider
):
    skip_solver("CPLEX")
    device = part("6", dac_clock / 4, 4, name=name)
    device.clocking_option = "integrated_pll"
    clock, _ = device.get_required_clocks()
    device._add_equation([clock == reference])
    config = device.get_config(device.model.solve(LogVerbosity="Quiet"))
    assert (config["BCount"], config["ref_div_factor"]) == (bcount, divider)


@pytest.mark.parametrize("name", ["ad9144", "ad9152", "ad9154"])
@pytest.mark.parametrize(
    "dac_clock, mode",
    # LODivMode as register 0x08B[1:0] takes it: Table 23, and the Linux
    # driver (drivers/iio/frequency/ad9144.c:195-234)
    [(2e9, 1), (1e9, 2), (736e6, 3), (500e6, 3)],
)
def test_the_solution_has_the_mode_of_the_register(name, dac_clock, mode):
    skip_solver("CPLEX")
    device = part("6", dac_clock / 4, 4, name=name)
    device.clocking_option = "integrated_pll"
    device.get_required_clocks()
    config = device.get_config(device.model.solve(LogVerbosity="Quiet"))
    assert config["lo_div_mode"] == mode
    assert isinstance(config["lo_div_mode"], int)
    assert config["interpolation"] == 4


@pytest.mark.parametrize("option", ["direct", "integrated_pll"])
def test_the_clocks_of_a_system(option):
    skip_solver("CPLEX")
    system = adijif.system("ad9154", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.set_quick_configuration_mode("0")
    system.converter.sample_clock = 750e6
    system.converter.interpolation = 2
    system.converter.clocking_option = option
    config = system.solve()
    outputs = config["clock"]["output_clocks"]
    assert set(outputs) == {
        "AD9154_ref_clk",
        "AD9154_sysref",
        "zcu102_AD9154_ref_clk",
        "zcu102_AD9154_device_clk",
    }
    if option == "direct":
        assert outputs["AD9154_ref_clk"]["rate"] == 1.5e9
    # Mode 0: 750 MSPS * 4 * 20 / 8
    assert config["jesd_AD9154"]["bit_clock"] == 7.5e9
    lmfc = 750e6 / 32
    ratio = lmfc / outputs["AD9154_sysref"]["rate"]
    assert ratio == pytest.approx(round(ratio))
    assert 1 <= round(ratio) <= 20


@pytest.mark.drawing
def test_the_system_is_drawn():
    skip_solver("CPLEX")
    system = adijif.system("ad9154", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("vcu118")
    drawing = system.draw(system.solve())
    assert "AD9154" in drawing
    # Four DACs, as the AD9144
    assert "DAC3" in drawing
    assert "AD9144" not in drawing


def test_the_export_names_the_part():
    skip_solver("CPLEX")
    system = adijif.system("ad9154", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    contract = adijif.JifDtContract.from_system_solution(system, system.solve())
    (link,) = contract.to_dict()["jesd_links"]
    assert "AD9154" in str(link)
    assert link["parameters"]["N"] == 16
