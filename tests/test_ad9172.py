"""The AD9172: two DACs behind two interpolation stages and a PLL.

Numbers of the data sheet, Rev. C: Table 15 for the modes, Table 13 for the
interpolation pairs and the rates, Tables 2, 3, 7 and 8 for the limits, and
the equation of the on-chip PLL::

    DAC clock = 8 * n_div * reference / m_div / vco_div

One lane carries M / L * Np * 10 / 8 bits for a sample, 20 in mode 4.
"""

import copy
import math

import pytest

import adijif
from adijif.converters import supported_parts
from adijif.solvers import integer_var
from adijif.sys.verification import check_converter_clock_tree
from adijif.utils import find_extreme_rate, get_max_sample_rates

from .common import skip_solver

GHZ = 1e9
MHZ = 1e6

# Table 15: L, M, F, S, Np
TABLE_15 = {
    "0": (1, 2, 4, 1, 16),
    "1": (2, 4, 4, 1, 16),
    "2": (3, 6, 4, 1, 16),
    "3": (2, 2, 2, 1, 16),
    "4": (4, 4, 2, 1, 16),
    "5": (1, 2, 3, 1, 12),
    "6": (2, 4, 3, 1, 12),
    "7": (1, 4, 8, 1, 16),
    "8": (4, 2, 1, 1, 16),
    "9": (4, 2, 2, 2, 16),
    "10": (8, 2, 1, 2, 16),
    "11": (8, 2, 2, 4, 16),
    "12": (8, 2, 3, 8, 12),
    "18": (4, 1, 1, 2, 16),
    "19": (4, 1, 2, 4, 16),
    "20": (8, 1, 1, 4, 16),
    "21": (8, 1, 2, 8, 16),
}

# Table 13: channel and main interpolation by mode
TABLE_13 = {
    "0": {(2, 8), (4, 6), (4, 8), (6, 6), (6, 8)},
    "1": {(4, 6), (4, 8), (6, 6), (6, 8)},
    "2": {(4, 6), (4, 8), (6, 6), (6, 8)},
    "3": {(1, 8), (2, 6), (2, 8), (3, 6), (3, 8)},
    "4": {(2, 6), (2, 8), (3, 6), (3, 8), (4, 8)},
    "5": {(2, 6), (3, 6), (3, 8)},
    "6": {(3, 6), (3, 8)},
    "7": {(8, 6), (8, 8)},
    "8": {(1, 2), (1, 4), (1, 6), (1, 8), (1, 12)},
    "9": {(1, 2), (1, 4), (1, 6), (1, 8), (1, 12)},
    **{mode: {(1, 1)} for mode in ("10", "11", "12", "18", "19", "20", "21")},
}


def part(dac_clock=11.79648e9, mode="4", channel=4, main=8, **settings):
    """An AD9172 with a DAC clock, in hertz."""
    device = adijif.ad9172(solver=settings.pop("solver", "CPLEX"))
    device.set_quick_configuration_mode(mode)
    device.datapath.channel_interpolation = channel
    device.datapath.main_interpolation = main
    device.sample_clock = dac_clock / channel / main
    for name, value in settings.items():
        setattr(device, name, value)
    return device


def dividers(device, reference=None):
    """m_div, n_div and vco_div of a part alone, None without a solution."""
    skip_solver("CPLEX")
    clock = device.get_required_clocks()[0]
    if reference is not None:
        device._add_equation(
            [clock >= reference * (1 - 1e-9), clock <= reference * (1 + 1e-9)]
        )
    solution = device.model.solve(LogVerbosity="Quiet")
    if not solution.is_solution():
        return None
    return tuple(device.get_config(solution)["pll_config"].values())


def bench(**settings):
    skip_solver("CPLEX")
    system = adijif.system("ad9172", "hmc7044", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for name, value in settings.items():
        setattr(system.converter, name, value)
    return system


# -- the part ---------------------------------------------------------------


def test_the_part_is_registered():
    assert adijif.AD9172 is adijif.ad9172
    assert "ad9172" in supported_parts
    assert isinstance(bench().converter, adijif.ad9172)


def test_the_defaults_are_those_of_the_evaluation_board():
    device = adijif.ad9172()
    device.validate_config()
    assert device._check_valid_jesd_mode() == "4"
    assert device.clocking_option == "integrated_pll"
    assert (device.channel_interpolation, device.main_interpolation) == (4, 8)
    # 368.64 MSPS * 32, 368.64 MSPS * 20 bits, and / 32 frames
    assert device.converter_clock == 11.79648e9
    assert device.bit_clock == 7.3728e9
    assert device.multiframe_clock == 11.52e6


def test_the_modes_are_those_of_table_15():
    modes = adijif.ad9172.quick_configuration_modes
    assert set(modes) == {"jesd204b"}
    columns = ("L", "M", "F", "S", "Np")
    found = {
        name: tuple(mode[column] for column in columns)
        for name, mode in modes["jesd204b"].items()
    }
    assert found == TABLE_15
    for mode in modes["jesd204b"].values():
        # Octets per frame and lane
        assert mode["M"] * mode["S"] * mode["Np"] == 8 * mode["L"] * mode["F"]
        assert mode["N"] == mode["Np"]
        assert (mode["K"], mode["HD"], mode["CS"]) == (32, 1, 0)


def test_a_dual_link_mode_is_not_in_the_model():
    # Mode 22 is in Table 16 only
    with pytest.raises(Exception, match="Mode 22 not among"):
        adijif.ad9172().set_quick_configuration_mode("22")


# -- the interpolation ------------------------------------------------------


@pytest.mark.parametrize("mode", TABLE_15)
def test_a_mode_has_the_pairs_of_table_13(mode):
    device = adijif.ad9172()
    device.set_quick_configuration_mode(mode)
    allowed = set()
    for channel in device.datapath.channel_interpolations_available:
        for main in device.datapath.main_interpolations_available:
            device.datapath.channel_interpolation = channel
            device.datapath.main_interpolation = main
            try:
                device._check_settings_of_the_mode()
            except ValueError as error:
                assert "Table 13" in str(error)
            else:
                allowed.add((channel, main))
    assert allowed == TABLE_13[mode]


def test_a_pair_of_another_mode_is_refused_with_those_there_are():
    # 48 is the product of 6 * 8, which mode 1 has and mode 4 does not
    device = part(channel=6, main=8)
    message = (
        r"no channel interpolation of 6 with a main interpolation of 8 in mode"
        r" 4\..* 2 \* 6, 2 \* 8, 3 \* 6, 3 \* 8, 4 \* 8"
    )
    with pytest.raises(ValueError, match=message):
        device.validate_config()
    # A rate search asks for the clocks only
    with pytest.raises(ValueError, match=message):
        device.get_required_clocks()


def test_the_same_product_can_be_allowed_as_another_pair():
    # 24 is 3 * 8 in mode 4, not 4 * 6
    part(9 * GHZ, channel=3, main=8).validate_config()
    with pytest.raises(ValueError, match="no channel interpolation of 4"):
        part(9 * GHZ, channel=4, main=6).validate_config()


def test_the_product_is_not_a_setting():
    device = adijif.ad9172()
    assert device.interpolation == 32
    with pytest.raises(AttributeError, match="datapath.main_interpolation"):
        device.interpolation = 32


def test_an_interpolation_the_stages_do_not_have():
    device = adijif.ad9172()
    with pytest.raises(TypeError):
        device.datapath.channel_interpolation = 5
    with pytest.raises(TypeError):
        device.datapath.main_interpolation = 3
    # A typing error is no new setting
    with pytest.raises(TypeError):
        device.datapath.interpolation = 32


def test_the_datapath_belongs_to_one_part():
    one, other = adijif.ad9172(), adijif.ad9172()
    one.datapath.channel_interpolation = 2
    assert other.datapath.channel_interpolation == 4


# -- the rates --------------------------------------------------------------


@pytest.mark.parametrize(
    "mode, pair, rate",
    [
        # Table 13: the data rate 15.4 Gbps per lane leaves ...
        ("0", (2, 8), 385 * MHZ),
        ("3", (1, 8), 770 * MHZ),
        ("5", (2, 6), 15.4e9 / 30),
        ("7", (8, 6), 192.5 * MHZ),
        ("8", (1, 4), 1540 * MHZ),
        ("11", (1, 1), 3080 * MHZ),
        ("19", (1, 1), 3080 * MHZ),
        ("21", (1, 1), 6160 * MHZ),
        # ... and what it states apart from the lanes
        ("4", (4, 8), 385 * MHZ),
        ("12", (1, 1), 4100 * MHZ),
        # Table 3: 11.79 GHz for lanes above 11 Gbps
        ("4", (2, 8), 11.79e9 / 16),
        ("8", (1, 8), 11.79e9 / 8),
        # 1.575 GHz where the channels are added: 1.575 GHz / 3
        ("4", (3, 6), 525 * MHZ),
        # 12.6 GHz, at 10.5 Gbps
        ("3", (3, 8), 525 * MHZ),
        ("8", (1, 12), 1050 * MHZ),
    ],
)
def test_the_highest_rate_of_a_mode(mode, pair, rate):
    device = part(8 * GHZ, mode, *pair, clocking_option="direct")
    assert device.sample_clock_max == pytest.approx(rate, rel=1e-12)
    device.sample_clock = device.sample_clock_max
    device.validate_config()
    device.sample_clock = rate * 1.0001
    with pytest.raises(Exception, match="too high|ends at|takes up to"):
        device.validate_config()


def test_the_pll_ends_before_the_dac():
    # 12.42 GHz / 24
    device = part(12.42 * GHZ, channel=3)
    assert device.sample_clock_max == 517.5 * MHZ
    device.validate_config()
    device.sample_clock = 520 * MHZ
    with pytest.raises(ValueError, match="12.42 GHz, the limit of the on-chip"):
        device.validate_config()
    device.clocking_option = "direct"
    device.validate_config()


@pytest.mark.parametrize(
    "settings, message",
    [
        ({"dac_clock": 2.9 * GHZ}, "starts at 2.91 GHz"),
        (
            {
                "dac_clock": 12.7 * GHZ,
                "channel": 3,
                "clocking_option": "direct",
            },
            "ends at 12.6 GHz, the limit of the part",
        ),
        # 11.8 GHz / 16 * 20 bits is 14.75 Gbps
        (
            {"dac_clock": 11.8 * GHZ, "channel": 2},
            "ends at 11.79 GHz with lanes above 11 Gbps, and they run at 14.75",
        ),
        # 9.6 GHz / 6 is 1.6 GHz at the node
        (
            {"dac_clock": 9.6 * GHZ, "channel": 3, "main": 6},
            "9.45 GHz, the limit of 1.575 GHz at the summing node",
        ),
        # 12.4 GHz / 32
        ({"dac_clock": 12.4 * GHZ}, "up to 385 MSPS in this mode"),
    ],
)
def test_a_rate_beyond_a_limit_says_which(settings, message):
    with pytest.raises(ValueError, match=message):
        part(**settings).validate_config()


def test_a_float_step_above_a_limit_is_at_it():
    for clock in (2.91 * GHZ, 12.6 * GHZ):
        device = part(clock, "8", 1, 12, clocking_option="direct")
        for towards in (0, math.inf):
            device.sample_clock = math.nextafter(clock / 12, towards)
            if clock == 2.91 * GHZ:
                # 242.5 MSPS * 10 bits is below 3 Gbps
                device._check_rates()
            else:
                device.validate_config()
            assert (
                device.converter_clock_min
                <= device.get_required_clocks()[0]
                <= device.converter_clock_max
            )


def test_the_lanes_go_from_3_to_15p4_gbps():
    # 150 MSPS * 20 bits, and 1540 MSPS * 10 bits
    part(150 * MHZ * 32, clocking_option="direct").validate_config()
    with pytest.raises(Exception, match="too slow"):
        part(149 * MHZ * 32, clocking_option="direct").validate_config()
    part(6.16 * GHZ, "8", 1, 4).validate_config()
    with pytest.raises(Exception, match="too high"):
        part(6.18 * GHZ, "8", 1, 4).validate_config()


# -- the on-chip PLL --------------------------------------------------------


@pytest.mark.parametrize(
    "settings, reference, found",
    [
        # 368.64 MHz * 8 * 4
        ({}, 368.64e6, (1, 4, 1)),
        # 500 MHz * 8 * 3 = 12 GHz, over 2 for a DAC clock of 6 GHz
        ({"dac_clock": 6 * GHZ, "channel": 3}, 500e6, (1, 3, 2)),
        # 281.25 MHz * 8 * 4 = 9 GHz, over 3 for 3 GHz
        (
            {"dac_clock": 3 * GHZ, "mode": "3", "channel": 1},
            281.25e6,
            (1, 4, 3),
        ),
        # The phase detector ends at 225 MHz with the VCO at 10 GHz, so
        # 250 MHz * 8 * 5 is out
        ({"dac_clock": 10 * GHZ, "channel": 2}, 250e6, (2, 10, 1)),
        # 2 GHz / 4 * 8 * 3 = 12 GHz
        ({"dac_clock": 12 * GHZ, "n_div": 3}, 2e9, (4, 3, 1)),
        # A sample clock in thirds of a hertz: 32 GHz / 3 / 48
        ({"dac_clock": 32e9 / 3}, 32e9 / 144, (1, 6, 1)),
    ],
)
def test_the_dividers_for_a_reference(settings, reference, found):
    if found[0] == 2:
        # (4, 20) and others make it too: hold the reference divider
        settings = {**settings, "m_div": 2}
    elif "n_div" not in settings:
        settings = {**settings, "m_div": 1}
    assert dividers(part(**settings), reference) == found


def test_every_divider_starts_free_and_can_be_pinned():
    device = adijif.ad9172()
    assert device.m_div == [1, 2, 3, 4]
    assert device.n_div == [*range(2, 51)]
    assert device.vco_div == [1, 2, 3]
    for n_div in (4, 8, 12, 16):
        # 368.64 MHz * n_div / 4: the reference divider follows
        device = part(n_div=n_div)
        assert dividers(device, 368.64e6) == (n_div // 4, n_div, 1)
    device.n_div = None
    assert device.n_div == [*range(2, 51)]


@pytest.mark.parametrize(
    "name, value",
    [
        ("m_div", 5),
        ("m_div", 0),
        ("n_div", 1),
        ("n_div", [4, 51]),
        ("vco_div", 4),
    ],
)
def test_a_divider_the_part_does_not_have_is_refused(name, value):
    with pytest.raises(Exception, match=f"invalid for {name}"):
        setattr(adijif.ad9172(), name, value)


def test_pins_that_do_not_make_the_reference_have_no_solution():
    # 11.79648 GHz / 8 / 5
    assert dividers(part(m_div=1, n_div=5), 368.64e6) is None


@pytest.mark.parametrize(
    "settings, message",
    [
        # Between the ranges of the dividers of the VCO
        (
            {"dac_clock": 7 * GHZ, "channel": 3, "main": 6},
            "makes no DAC clock of 7",
        ),
        (
            {"dac_clock": 4.2 * GHZ, "mode": "3", "channel": 1},
            "of 4.2 GHz.*'direct'",
        ),
        ({"vco_div": 2}, "needs vco_div 1 for a DAC clock of 11.7965 GHz"),
        # 12.4 GHz / 8 / 2 is 775 MHz
        (
            {"dac_clock": 12.4 * GHZ, "channel": 3, "n_div": 2},
            "takes n_div 3 to 50.*",
        ),
        # The phase detector at 225 MHz or less: 10 GHz / 8 / 6
        (
            {"dac_clock": 10 * GHZ, "channel": 2, "n_div": [2, 3, 4, 5]},
            "n_div 6 to",
        ),
        # The phase detector may run at 11.2 GHz / 8 / 50 = 28 MHz, but the
        # reference may not
        (
            {"dac_clock": 11.2 * GHZ, "n_div": 50, "m_div": 1},
            "no dividers left.*from 30 MHz to 2 GHz",
        ),
    ],
)
def test_a_dac_clock_the_pll_cannot_make_says_why(settings, message):
    with pytest.raises(ValueError, match=message):
        part(**settings).get_required_clocks()
    # The pages take the valid modes from here
    with pytest.raises(ValueError, match=message):
        part(**settings).validate_config()


def test_the_pll_needs_cplex_and_the_direct_clock_does_not():
    skip_solver("gekko")
    with pytest.raises(Exception, match="needs the CPLEX solver"):
        part(solver="gekko").get_required_clocks()
    device = part(6 * GHZ, channel=3, solver="gekko", clocking_option="direct")
    clock, sysref = device.get_required_clocks()
    assert clock == 6 * GHZ
    assert sysref is not None


def test_the_device_clocks_there_are():
    device = part(12 * GHZ, m_div=1, n_div=[3, 4, 6])
    assert device.device_clock_available() == [250e6, 375e6, 500e6]
    assert device.device_clock_ranges() == (250e6, 500e6)
    device.clocking_option = "direct"
    assert device.device_clock_available() == [12 * GHZ]
    # 12 GHz / 8 / 50 = 30 MHz, and 12 GHz / 8 / 3 * 4
    device = part(12 * GHZ)
    assert device.device_clock_ranges() == (30e6, 2e9)


# -- in a system ------------------------------------------------------------


@pytest.fixture(scope="module")
def solved():
    system = bench(m_div=1)
    return system, system.solve({"AD9172_ref_clk": 368.64e6})


def test_the_solution_has_both_factors_and_the_dividers(solved):
    config = solved[1]
    assert config["converter_AD9172"] == {
        "clocking_option": "integrated_pll",
        "interpolation": 32,
        "pll_config": {"m_div": 1, "n_div": 4, "vco_div": 1},
    }
    assert config["datapath_AD9172"] == {
        "channel_interpolation": 4,
        "main_interpolation": 8,
    }
    assert config["jesd_AD9172"]["jesd_mode"] == "4"


def test_a_direct_clock_has_no_dividers():
    # 2.94912 GHz is what the HMC7044 has at most of a 122.88 MHz VCXO
    system = bench(clocking_option="direct")
    system.converter.datapath.channel_interpolation = 2
    system.converter.datapath.main_interpolation = 6
    system.converter.sample_clock = 245.76e6
    config = system.solve()
    clock = config["clock"]["output_clocks"]["AD9172_ref_clk"]
    assert clock == {"rate": 2.94912e9, "divider": 1}
    assert "pll_config" not in config["converter_AD9172"]
    assert check_converter_clock_tree(system, config) == []
    clock["rate"] = 1.47456e9
    (found,) = check_converter_clock_tree(system, config)
    assert (found.expected, found.actual) == (2.94912e9, 1.47456e9)


@pytest.mark.drawing
def test_a_direct_clock_from_a_pll_beside_the_clock_chip():
    # 375 MSPS * 32. An ADF4382 makes the 12 GHz, and the clock chip the rest
    skip_solver("CPLEX")
    system = adijif.system("ad9172", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.clocking_option = "direct"
    system.converter.sample_clock = 375e6
    system.add_pll_inline("adf4382", 125e6, system.converter)
    config = system.solve()
    pll = config["clock_ext_pll_adf4382"]["output_clocks"]
    assert pll["AD9172_ref_clk_from_ext_pll"]["rate"] == 12 * GHZ
    assert "AD9172_ref_clk" not in config["clock"]["output_clocks"]
    system.verify_solution(config)
    assert check_converter_clock_tree(system, config) == []
    assert "AD9172" in system.draw(config)
    pll["AD9172_ref_clk_from_ext_pll"]["rate"] = 6 * GHZ
    (found,) = check_converter_clock_tree(system, config)
    assert (found.expected, found.actual) == (12 * GHZ, 6 * GHZ)


@pytest.mark.drawing
def test_the_on_chip_pll_behind_an_ad9516():
    # The clock chip divides 1474.56 MHz and has no PLL. 11.79648 GHz are
    # 8 * n_div 8 * 184.32 MHz, which is 1474.56 MHz over 8. The LMFC is
    # 368.64 MHz / 32 = 11.52 MHz
    skip_solver("CPLEX")
    system = adijif.system(
        "ad9172", "ad9516", "xilinx", 1474.56 * MHZ, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.m_div, system.converter.n_div = 1, 8
    config = system.solve()
    outputs = config["clock"]["output_clocks"]
    assert outputs["AD9172_ref_clk"]["rate"] == 184.32 * MHZ
    divider = outputs["AD9172_ref_clk"]["divider"]
    assert config["clock"]["vco_divider"] * divider == 8
    ratio = 11.52 * MHZ / outputs["AD9172_sysref"]["rate"]
    assert ratio == pytest.approx(round(ratio), rel=1e-12) and ratio >= 1
    pll = config["converter_AD9172"]["pll_config"]
    assert (pll["m_div"], pll["n_div"], pll["vco_div"]) == (1, 8, 1)
    drawing = system.draw(config)
    assert "AD9516" in drawing and "AD9172" in drawing


def _broken(solved, reference=None, **changes):
    system, config = solved
    config = copy.deepcopy(config)
    config["converter_AD9172"]["pll_config"].update(changes)
    if reference is not None:
        config["clock"]["output_clocks"]["AD9172_ref_clk"]["rate"] = reference
    return {
        item.clock: item for item in check_converter_clock_tree(system, config)
    }


def test_the_check_of_a_solution_knows_the_pll(solved):
    assert _broken(solved) == {}
    # 11.79648 GHz / 8 / 8
    (found,) = _broken(solved, n_div=8).values()
    assert found.clock == "device clock of the AD9172"
    assert (found.expected, found.actual) == (184.32e6, 368.64e6)
    found = _broken(solved, m_div=2, n_div=8)
    assert list(found) == ["divider m_div of the AD9172"]
    # 23.59296 GHz
    found = _broken(solved, vco_div=2, n_div=8)["on-chip VCO of the AD9172"]
    assert (found.relation, found.expected) == ("<=", 12.42e9)
    found = _broken(solved, 1474.56e6, n_div=1)["on-chip PFD of the AD9172"]
    assert (found.relation, found.expected) == ("<=", 770e6)


def test_the_check_has_the_lower_limit_of_the_phase_detector():
    system = bench()
    part = system.converter
    # 320 MSPS * 32 is 10.24 GHz, in the range where 225 MHz is the limit
    part.sample_clock = 320e6
    pll = {"m_div": 1, "n_div": 4, "vco_div": 1}
    reference, _, limits = part._on_chip_pll_rules(pll, 10.24e9, 320e6)
    assert reference == 320e6
    assert {name: limit for name, _, limit in limits}["on-chip PFD"] == (
        25e6,
        225e6,
    )
    limits = part._on_chip_pll_rules(pll, 11.2e9, 350e6)[2]
    assert {name: limit for name, _, limit in limits}["on-chip PFD"] == (
        25e6,
        770e6,
    )


@pytest.mark.parametrize(
    "change, name",
    [
        (lambda part: setattr(part, "n_div", 8), "n_div"),
        (
            lambda part: setattr(part.datapath, "channel_interpolation", 3),
            "channel_interpolation",
        ),
        (
            lambda part: setattr(part, "clocking_option", "direct"),
            "clocking_option",
        ),
        (lambda part: setattr(part, "sample_clock", 360e6), "sample_clock"),
    ],
)
def test_a_setting_changed_after_a_solve_makes_a_new_model(change, name):
    system = bench()
    system.solve()
    model = system.model
    system.solve()
    assert system.model is model
    before = system._settings_signatures()
    change(system.converter)
    text = system._describe_changes(before, system._settings_signatures())
    assert text == f"Converter setting changed: AD9172.{name}"


def test_a_changed_interpolation_is_solved_again():
    system = bench()
    system.solve()
    # 368.64 MSPS * 24 = 8.84736 GHz
    system.converter.datapath.channel_interpolation = 3
    config = system.solve()
    assert config["jesd_AD9172"]["converter_clock"] == 8.84736e9
    pll = config["converter_AD9172"]["pll_config"]
    reference = config["clock"]["output_clocks"]["AD9172_ref_clk"]["rate"]
    assert 8 * pll["n_div"] * reference / pll["m_div"] == pytest.approx(
        8.84736e9 * pll["vco_div"]
    )


def test_a_clock_in_thirds_of_a_hertz():
    # 333.33 MSPS * 32 is 10.67 GHz: 166.67 MHz * 8 * 8, 3 GHz / 18
    skip_solver("CPLEX")
    system = adijif.system("ad9172", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.sample_clock = 1e9 / 3
    system.converter.m_div = 1
    system.converter.n_div = 8
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["AD9172_ref_clk"]["rate"] == pytest.approx(
        1e9 / 6, rel=1e-12
    )


def test_the_names_follow_the_part():
    system = bench(name="tx_dac")
    config = system.solve()
    assert {"tx_dac_ref_clk", "tx_dac_sysref"} <= set(
        config["clock"]["output_clocks"]
    )
    names = [v.name for v in system.model.get_all_variables() if v.name]
    assert not any("AD9172" in name for name in names)
    drawing = system.draw(config)
    assert "tx_dac" in drawing
    assert "AD9172" not in drawing


@pytest.mark.drawing
def test_the_drawing_follows_the_clocking_option():
    clocks = {"AD9172_ref_clk": 368.64e6, "AD9172_sysref": 1.44e6}
    device = part(m_div=1)
    with pytest.raises(Exception, match="No solution to draw"):
        device.draw(clocks)
    assert dividers(device, 368.64e6) == (1, 4, 1)
    assert device.draw(clocks)
    names = {node.name for node in device.ic_diagram_node.children}
    assert {"PFD", "VCO", "VCO Divider"} <= names
    direct = part(6 * GHZ, channel=3, clocking_option="direct")
    clocks["AD9172_ref_clk"] = 6 * GHZ
    assert direct.draw(clocks)
    names = {node.name for node in direct.ic_diagram_node.children}
    assert names == {
        "JESD204 Deframer",
        "Channel Interpolation",
        "Main Interpolation",
        "DACs",
    }


# -- the search for a rate --------------------------------------------------


def searched(device, sense="maximize"):
    """Extreme sample clock of a part alone, as a search has it: a variable."""
    skip_solver("CPLEX")
    low = max(device.sample_clock_min, device.bit_clock_min / 20)
    device._sample_clock = integer_var(
        math.ceil(low), int(device.sample_clock_max), name="sample_clock"
    )
    device.get_required_clocks()
    getattr(device.model, sense)(device._sample_clock)
    solution = device.model.solve(
        LogVerbosity="Quiet",
        RelativeOptimalityTolerance=0,
        OptimalityTolerance=0,
    )
    pll = device.get_config(solution)["pll_config"]
    return solution.get_value(device._sample_clock), pll


@pytest.mark.parametrize(
    "settings, sense, rate",
    [
        # Ends of the ranges of the VCO divider: 6.21, 4.37 and 4.14 GHz / 24
        ({"vco_div": 2}, "maximize", 258.75e6),
        ({"vco_div": 2}, "minimize", 4.37e9 / 24),
        ({"vco_div": 3}, "maximize", 172.5e6),
        ({"vco_div": [2, 3]}, "maximize", 258.75e6),
        ({}, "maximize", 517.5e6),
        # 3 Gbps / 20 is 3.6 GHz, which leaves the divider to be found
        ({}, "minimize", 150e6),
    ],
)
def test_the_search_keeps_to_the_ranges_of_the_pll(settings, sense, rate):
    found, pll = searched(part(9 * GHZ, channel=3, **settings), sense)
    # In whole hertz
    assert found == pytest.approx(rate, abs=1)
    by = 3 if rate < 180e6 else 2 if rate < 260e6 else 1
    assert pll["vco_div"] == by


def test_the_search_keeps_to_the_limit_of_the_phase_detector():
    # With n_div 5 the phase detector runs above 225 MHz for a VCO from 9.96
    # to 10.87 GHz, so the rate ends below 9.96 GHz
    device = part(9 * GHZ, channel=2, n_div=5, vco_div=1)
    device.fast_lane_converter_clock_max = 10.8 * GHZ
    found, _ = searched(device)
    assert found == pytest.approx(9.96e9 / 16, abs=2)


def test_the_search_with_a_clock_chip_keeps_to_what_it_can_make():
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    fpga.ref_clock_constraint = "Unconstrained"
    found = find_extreme_rate(
        part(9 * GHZ, channel=4, m_div=1, n_div=4),
        target="sample",
        fpga=fpga,
        clock=adijif.hmc7044(),
        vcxo=122.88e6,
        mode="4",
    )
    reference = found["clock_config"]["output_clocks"]["AD9172_ref_clk"]
    # 32 * reference = 32 * sample clock, and not above 385 MHz
    assert reference["rate"] == pytest.approx(found["sample_clock"], abs=1)
    assert 368.64e6 <= found["sample_clock"] <= 385e6


def test_the_search_with_a_direct_clock():
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    fpga.ref_clock_constraint = "Unconstrained"
    device = part(2.95 * GHZ, channel=2, main=6, clocking_option="direct")
    # The DAC clock starts at 2.91 GHz, and the VCO of the clock chip ends
    # at 3.2 GHz
    for sense, low, high in (("min", 2.91e9, 2.91e9), ("max", 3.19e9, 3.2e9)):
        found = find_extreme_rate(
            device,
            target="sample",
            sense=sense,
            fpga=fpga,
            clock=adijif.hmc7044(),
            vcxo=122.88e6,
            mode="4",
        )
        clock = found["clock_config"]["output_clocks"]["AD9172_ref_clk"]
        assert clock["rate"] == pytest.approx(12 * found["sample_clock"])
        assert low <= clock["rate"] <= high


@pytest.mark.parametrize("main", [8, 6])
def test_a_direct_search_keeps_to_the_clock_of_fast_lanes(main):
    # Mode 4 with 20 bits on a lane: at 11 Gbps the DAC clock is 550 MHz *
    # 16 or * 12, and above that it ends at 11.79 GHz. The lanes end at
    # 770 MSPS
    device = part(4 * GHZ, channel=2, main=main, clocking_option="direct")
    skip_solver("CPLEX")
    device._sample_clock = integer_var(
        250_000_000, 800_000_000, name="sample_clock"
    )
    device.get_required_clocks()
    device.model.maximize(device._sample_clock)
    solution = device.model.solve(LogVerbosity="Quiet")
    found = solution.get_value(device._sample_clock)
    highest = min(11.79e9 / 2 / main, 770e6)
    assert found == pytest.approx(highest, abs=1e-4 * highest)


def _is_taken(device, found, mode):
    device.set_quick_configuration_mode(mode)
    device.sample_clock = found["sample_clock"]
    device.validate_config()


def test_a_search_leaves_out_the_modes_without_the_interpolation():
    # Table 13 has 4 * 8 for modes 0, 1, 2 and 4, and not for mode 7 or 3,
    # whose rates are higher
    skip_solver("CPLEX")
    for option in ("integrated_pll", "direct"):
        device = adijif.ad9172()
        device.clocking_option = option
        for target in ("sample", "lane"):
            with pytest.warns(UserWarning, match="13 are refused"):
                found = find_extreme_rate(device, target=target)
            assert found["mode"] in ("0", "1", "2", "4")
            _is_taken(device, found, found["mode"])
        with pytest.raises(ValueError, match="4 with a main .* 8 in mode 7"):
            find_extreme_rate(device, mode="7")
    # M 2, 4 and 6 are modes 0, 1 or 4, and 2. There is none with M 1
    rates = get_max_sample_rates(device)
    assert [rate["M"] for rate in rates] == [2, 4, 6]
    for rate in rates:
        _is_taken(device, rate, rate["quick_configuration_mode"])


def test_the_highest_rates_by_channel_count():
    device = adijif.ad9172()
    device.datapath.channel_interpolation = 1
    device.datapath.main_interpolation = 1
    device.clocking_option = "direct"
    rates = get_max_sample_rates(device)
    # Modes 20 and 21: 15.4 Gbps * 8 / 20 with one converter
    (one,) = (rate for rate in rates if rate["M"] == 1)
    assert one["sample_clock"] == pytest.approx(6.16e9)


def test_the_export_names_the_part(solved):
    contract = adijif.JifDtContract.from_system_solution(*solved)
    exported = contract.to_dict()
    (link,) = exported["jesd_links"]
    assert "AD9172" in str(link)
    rates = {
        item["role"]: item["rate_hz"] for item in exported["clock_requirements"]
    }
    assert 368.64e6 in rates.values()
