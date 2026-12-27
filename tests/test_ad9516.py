"""AD9516: a clock distribution with five dividers for ten outputs.

The numbers are worked out by hand from the data sheet of the AD9516-1, Rev.
C: the rate on CLK over the VCO divider, over one channel divider of 1 to 32
for OUT0 to OUT5 or two of them for OUT6 to OUT9.
"""

import os
import subprocess
from fractions import Fraction

import pytest

import adijif
from adijif.sys.verification import check_clock_chip_outputs

from .common import skip_solver

# What the AD9144 and AD9154 boards run past the data sheet
AT_2_GHZ = {"channel_divider_max": 2e9, "lvpecl_max": 2e9}
BOARD = {"A": "OUT1", "B": 6, "C": "out9"}
REGISTERS = {
    "vco_divider": 1,
    "d0": 1,
    "d1": 24,
    "d2": 1,
    "d3_1": 8,
    "d3_2": 8,
    "d4_1": 8,
    "d4_2": 1,
}


def chip(solver="CPLEX", **settings):
    skip_solver(solver)
    clock = adijif.ad9516(solver=solver)
    for name, value in settings.items():
        setattr(clock, name, value)
    return clock


def solve(clock, vcxo, **rates):
    clock.set_requested_clocks(vcxo, list(rates.values()), list(rates))
    clock.solve()
    return clock.get_config()


def made(config):
    """Rate, divider and output of every clock."""
    return {
        name: (out["rate"], out["divider"], out["output"])
        for name, out in config["output_clocks"].items()
    }


# -- rates and outputs --------------------------------------------------------


def test_the_board_of_the_ad9144():
    clock = chip(outputs=BOARD, **REGISTERS, **AT_2_GHZ)
    # A fourth clock at 250 MHz fits on OUT8 only, next to OUT9
    config = solve(clock, 2e9, A=2e9, B=31.25e6, C=250e6, D=250e6)
    assert made(config) == {
        "A": (2e9, 1, "OUT1"),
        "B": (31.25e6, 64, "OUT6"),
        "C": (250e6, 8, "OUT9"),
        "D": (250e6, 8, "OUT8"),
    }
    assert {name: config[name] for name in REGISTERS} == REGISTERS
    assert config["vcxo"] == 2e9


def test_the_solver_finds_dividers_and_outputs():
    clock = chip()
    config = solve(clock, 1e9, a=1e9, b=250e6, c=7.8125e6)
    rates = {name: out[:1] for name, out in made(config).items()}
    assert rates == {"a": (1e9,), "b": (250e6,), "c": (7.8125e6,)}
    # 128 is more than one stage of 32, so it is on OUT6 to OUT9. 1 GHz is
    # above the 800 MHz of these
    assert config["output_clocks"]["c"]["divider"] == 128
    assert config["output_clocks"]["c"]["output"] in clock.output_names[6:]
    assert config["output_clocks"]["a"]["output"] in clock.output_names[:6]


def test_dividers_without_a_clock_are_left_out_unless_they_are_given():
    config = solve(chip(outputs={"a": 0}, d1=24), 1e9, a=250e6)
    assert set(config) == {"vcxo", "vco_divider", "d0", "d1", "output_clocks"}
    assert config["d1"] == 24


def test_the_two_outputs_of_a_pair_have_one_rate():
    assert solve(chip(outputs={"a": 0, "b": 1}), 1e9, a=250e6, b=250e6)
    with pytest.raises(Exception, match="five different rates at most"):
        solve(chip(outputs={"a": 0, "b": 1}), 1e9, a=250e6, b=500e6)


def test_five_different_rates_at_most():
    rates = [1.2e9, 600e6, 400e6, 300e6, 240e6]
    config = solve(chip(), 1.2e9, **{f"c{i}": r for i, r in enumerate(rates)})
    pairs = {
        int(out["output"][3:]) // 2 for out in config["output_clocks"].values()
    }
    assert pairs == {0, 1, 2, 3, 4}
    rates.append(200e6)
    with pytest.raises(ValueError, match="five channel dividers.*need 6.*200"):
        solve(chip(), 1.2e9, **{f"c{i}": r for i, r in enumerate(rates)})


def test_a_third_clock_of_one_rate_takes_another_divider():
    # Three times 1.2 GHz are two pairs, and there are four other rates
    rates = [1.2e9, 1.2e9, 1.2e9, 600e6, 400e6, 300e6, 240e6]
    with pytest.raises(ValueError, match="need 6"):
        solve(chip(), 1.2e9, **{f"c{i}": r for i, r in enumerate(rates)})
    solve(chip(), 1.2e9, **{f"c{i}": r for i, r in enumerate(rates[:-1])})


def test_thirds_of_a_hertz():
    # The same rate, rounded differently, is one rate
    third = 1e9 / 3
    clock = chip()
    rates = {"a": third, "b": float(Fraction(10**9, 3)) * (1 + 1e-15)}
    config = solve(clock, 1e9, **rates, c=1e9, d=500e6, e=250e6, f=125e6)
    assert config["output_clocks"]["a"]["rate"] == pytest.approx(third)
    assert config["output_clocks"]["b"]["divider"] == 3
    # On CLK, and exactly at a limit
    fast = 1.6e9 / 3
    clock = chip(lvpecl_max=fast, lvds_max=fast, vco_divider=1)
    config = solve(clock, 1.6e9, a=fast)
    assert config["output_clocks"]["a"]["divider"] == 3
    clock = chip(channel_divider_max=third, vco_divider=1)
    config = solve(clock, third, a=third / 7)
    assert config["output_clocks"]["a"]["divider"] == 7


@pytest.mark.parametrize("step", [1 + 4e-16, 1 - 4e-16])
def test_a_rounding_step_from_the_rate_on_clk(step):
    third = 1e9 / 3
    assert third * step != third
    config = solve(chip(), third, a=third * step)
    assert config["output_clocks"]["a"]["divider"] == 1
    # The same at the limit of the output and of CLK
    limits = dict.fromkeys(
        ("clk_max", "channel_divider_max", "lvpecl_max"), third
    )
    config = solve(chip(**limits, outputs={"a": 0}), third * step, a=third)
    assert config["output_clocks"]["a"]["divider"] == 1


def test_a_rate_between_two_dividers_is_refused():
    with pytest.raises(ValueError, match="whole numbers"):
        solve(chip(), 1e9, a=300e6)
    with pytest.raises(ValueError, match="whole numbers"):
        solve(chip(), 1e9, a=1.5e9)


# -- the cascaded stages ------------------------------------------------------


@pytest.mark.parametrize("total", [33, 64, 512, 961, 1024])
def test_products_of_two_stages(total):
    config = solve(
        chip(outputs={"a": 7}, vco_divider=1), 1.6e9, a=1.6e9 / total
    )
    assert config["d3_1"] * config["d3_2"] == total
    assert config["output_clocks"]["a"]["divider"] == total


@pytest.mark.parametrize("total", [37, 34 * 31, 1023 + 2])
def test_not_every_number_is_a_product_of_two_stages(total):
    # 37 is a prime above 32, 1054 = 34 * 31 = 2 * 17 * 31 is above 1024
    with pytest.raises(Exception, match="Solution Not Found"):
        solve(chip(vco_divider=1), 1.6e9, a=1.6e9 / total)


def test_a_prime_above_32_can_not_come_from_the_vco_divider_either():
    # 74 = 2 * 37
    with pytest.raises(Exception, match="Solution Not Found"):
        solve(chip(), 1.6e9, a=1.6e9 / 74)
    # 62 = 2 * 31 can, from an LVPECL output
    config = solve(chip(outputs={"a": 0}), 1.6e9, a=1.6e9 / 62)
    assert (config["vco_divider"], config["d0"]) == (2, 31)


def test_the_first_stage_is_the_one_in_use():
    # "Do not bypass X.1 and use X.2", so 7 is 7 * 1
    clock = chip(outputs={"a": 6}, vco_divider=1)
    config = solve(clock, 700e6, a=100e6)
    assert (config["d3_1"], config["d3_2"]) == (7, 1)
    with pytest.raises(ValueError, match="d3_2 of 7 needs a d3_1"):
        solve(chip(d3_1=1, d3_2=7), 700e6, a=100e6)


# -- limits -------------------------------------------------------------------


def test_2_ghz_is_beyond_the_data_sheet():
    with pytest.raises(ValueError, match="1600000000.*lvpecl_max"):
        solve(chip(), 2e9, a=2e9)
    # With the VCO divider bypassed the channel dividers get the 2 GHz
    with pytest.raises(ValueError, match="channel_divider_max"):
        solve(chip(vco_divider=1, lvpecl_max=2e9), 2e9, a=2e9)
    assert solve(chip(**AT_2_GHZ), 2e9, a=2e9)["vco_divider"] == 1
    # Within the limits the VCO divider is in use
    assert solve(chip(), 2e9, a=500e6)["vco_divider"] in (2, 4)
    assert solve(chip(), 2.4e9, a=1.2e9)["vco_divider"] == 2


def test_clk_takes_2_4_ghz():
    with pytest.raises(ValueError, match="2400000000.*CLK.*clk_max"):
        solve(chip(), 2.5e9, a=250e6)
    assert solve(chip(clk_max=2.5e9), 2.5e9, a=250e6)


@pytest.mark.parametrize(
    "output, fastest, setting",
    [(0, 1.6e9, "lvpecl_max"), (6, 800e6, "lvds_max")],
)
def test_the_limit_of_an_output(output, fastest, setting):
    assert solve(chip(outputs={"a": output}), 1.6e9, a=fastest)
    clock = chip(outputs={"a": output}, clk_max=4e9)
    with pytest.raises(ValueError, match=setting):
        solve(clock, 2 * fastest, a=2 * fastest)


def test_a_cmos_output_makes_250_mhz():
    slow = {"outputs": {"a": 8}, "cmos_outputs": "OUT8"}
    assert solve(chip(**slow), 1e9, a=250e6)
    with pytest.raises(ValueError, match="OUT8.*250000000.*cmos_max"):
        solve(chip(**slow), 1e9, a=500e6)
    # OUT0 to OUT5 make 1 GHz only, so 500 MHz has to come from the others
    fixed = {"vco_divider": 1, "d0": 1, "d1": 1, "d2": 1}
    config = solve(chip(cmos_outputs=[6, 7, 8], **fixed), 1e9, a=500e6)
    assert config["output_clocks"]["a"]["output"] == "OUT9"
    with pytest.raises(Exception, match="cmos_max 250000000 Hz"):
        solve(chip(cmos_outputs=[6, 7, 8, 9], **fixed), 1e9, a=500e6)


def test_all_given_dividers_beyond_a_limit():
    clock = chip(outputs={"a": 6}, vco_divider=1, d3_1=1, d3_2=1)
    clock.setup_constraints(1e9)
    with pytest.raises(ValueError, match="OUT6.*lvds_max"):
        clock.request_clock_constraint("a")


@pytest.mark.parametrize("value", [0, -1, "1e9", None, float("nan")])
def test_a_limit_is_a_positive_rate(value):
    with pytest.raises(ValueError):
        chip(lvpecl_max=value)


# -- a reference that is not a number -----------------------------------------


def test_a_range_on_clk():
    vcxo = adijif.types.range(1_000_000_000, 1_300_000_000, 100_000_000, "clk")
    config = solve(chip(), vcxo, a=400e6)
    # Of 1, 1.1 and 1.2 GHz only the last is a multiple
    assert config["vcxo"] == 1.2e9
    assert config["vco_divider"] * config["output_clocks"]["a"]["divider"] == 3


def test_an_arbitrary_rate_on_clk_stays_within_the_limits():
    vcxo = adijif.types.arb_source("clk")
    config = solve(chip(), vcxo, a=400e6, b=100e6)
    assert config["vcxo"] <= 2.4e9 * (1 + 1e-9)
    assert config["vcxo"] / config["vco_divider"] <= 1.6e9 * (1 + 1e-9)
    assert config["output_clocks"]["a"]["rate"] == pytest.approx(400e6)


# -- GEKKO --------------------------------------------------------------------


def test_gekko_solves_clocks_that_have_an_output():
    clock = chip("gekko", outputs=BOARD)
    config = solve(clock, 1e9, A=1e9, B=31.25e6, C=250e6)
    assert made(config) == {
        "A": (1e9, 1, "OUT1"),
        "B": (31.25e6, 32, "OUT6"),
        "C": (250e6, 4, "OUT9"),
    }


def test_gekko_with_every_divider_given():
    # Nothing is left to solve, and GEKKO refuses a model without a variable
    given = {"outputs": {"a": 0}, "vco_divider": 1, "d0": 4}
    config = solve(chip("gekko", **given), 1e9, a=250e6)
    assert made(config) == {"a": (250e6, 4, "OUT0")}
    with pytest.raises(ValueError, match="250000000.0 Hz.* needs 200000000"):
        solve(chip("gekko", **given), 1e9, a=200e6)


def test_gekko_does_not_choose_an_output():
    with pytest.raises(ValueError, match="GEKKO.*outputs.*for a"):
        solve(chip("gekko"), 1e9, a=1e9)


# -- settings -----------------------------------------------------------------


def test_outputs_are_named_in_several_ways():
    clock = chip(outputs={"a": 0, "b": "6", "c": "out9"})
    assert clock.outputs == {"a": "OUT0", "b": "OUT6", "c": "OUT9"}
    # A copy: a change goes through the setting
    clock.outputs["a"] = "OUT3"
    assert clock.outputs["a"] == "OUT0"


@pytest.mark.parametrize("bad", [10, -1, "OUT10", "CLK", "", True, None, 1.5])
def test_an_output_the_chip_does_not_have(bad):
    with pytest.raises(ValueError, match="no output"):
        chip(outputs={"a": bad})


def test_an_output_makes_one_clock():
    with pytest.raises(ValueError, match="OUT1 for a and for b"):
        chip(outputs={"a": 1, "b": "OUT1"})
    with pytest.raises(ValueError, match="dict"):
        chip(outputs=["a"])
    clock = chip()
    clock.setup_constraints(1e9)
    clock.request_clock_constraint("a")
    with pytest.raises(ValueError, match="has a clock a already"):
        clock.request_clock_constraint("a")


def test_the_output_of_a_name_nobody_asks_for_stays_free():
    # Only OUT9 is left for the clock
    others = {f"n{i}": i for i in range(9)}
    config = solve(chip(outputs=others), 1e9, a=125e6)
    assert config["output_clocks"]["a"]["output"] == "OUT9"
    with pytest.raises(ValueError, match="none is left for a"):
        solve(chip(outputs={**others, "n9": 9}), 1e9, a=125e6)


def test_ten_outputs():
    ten = {f"c{i}": 125e6 for i in range(10)}
    assert len(made(solve(chip(), 1e9, **ten))) == 10
    with pytest.raises(ValueError, match="none is left for c10"):
        solve(chip(), 1e9, **ten, c10=125e6)


def test_cmos_is_for_the_last_four_outputs():
    assert chip(cmos_outputs=[9, "out6"]).cmos_outputs == ["OUT6", "OUT9"]
    with pytest.raises(ValueError, match="OUT5 can't be CMOS"):
        chip(cmos_outputs=[5, 6])


@pytest.mark.parametrize(
    "name, bad", [("d0", 33), ("d3_2", 0), ("vco_divider", 7)]
)
def test_a_divider_out_of_range(name, bad):
    with pytest.raises(Exception, match=name):
        chip(**{name: bad})
    with pytest.raises(ValueError, match="needs a value"):
        chip(**{name: []})


@pytest.mark.parametrize("name", ["r2", "n2", "vco", "vco_min", "vcxo_doubler"])
def test_the_pll_is_not_modelled(name):
    with pytest.raises(AttributeError, match=f"no {name}.*on-chip PLL"):
        chip(**{name: 1})
    assert not hasattr(adijif.ad9516, name)


def test_one_rate_per_name():
    clock = chip()
    with pytest.raises(Exception, match="not the same size"):
        clock.set_requested_clocks(1e9, [1e9], ["a", "b"])
    with pytest.raises(Exception, match="must be called"):
        clock.get_config()


def test_the_names_of_the_caller_are_not_kept():
    names = ["a"]
    clock = chip()
    clock.set_requested_clocks(1e9, [1e9], names)
    names.append("b")
    assert clock._clk_names == ["a"]


# -- in a system --------------------------------------------------------------


def ad9144_system(**settings):
    """AD9144 at 1 GSPS of a 1 GHz clock, within the data sheet."""
    skip_solver("CPLEX")
    system = adijif.system("ad9144", "ad9516", "xilinx", 1e9, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.interpolation = 1
    system.converter.set_quick_configuration_mode("4", "jesd204b")
    for name, value in settings.items():
        setattr(system.clock, name, value)
    return system


def test_a_system_and_its_checks():
    system = ad9144_system(outputs={"AD9144_ref_clk": 1})
    config = system.solve()
    clocks = config["clock"]["output_clocks"]
    assert clocks["AD9144_ref_clk"]["output"] == "OUT1"
    assert clocks["AD9144_ref_clk"]["rate"] == 1e9
    assert len({out["output"] for out in clocks.values()}) == len(clocks)
    assert check_clock_chip_outputs(system, config) == []


def test_a_setting_changed_after_a_solve_counts():
    system = ad9144_system(outputs={"AD9144_ref_clk": 1})
    system.solve()
    system.clock.outputs = {"AD9144_ref_clk": 4}
    clocks = system.solve()["clock"]["output_clocks"]
    assert clocks["AD9144_ref_clk"]["output"] == "OUT4"
    system.clock.lvpecl_max = 900e6
    with pytest.raises(ValueError, match="lvpecl_max"):
        system.solve()
    system.clock.lvpecl_max = 1.6e9
    system.clock.d2 = 2
    with pytest.raises(Exception, match="The reason can be the AD9516"):
        system.solve()


def _tampered(change):
    system = ad9144_system(outputs={"AD9144_ref_clk": 1}, d1=24)
    config = system.solve()
    change(config["clock"])
    return check_clock_chip_outputs(system, config)


def _out(config, name="AD9144_ref_clk"):
    return config["output_clocks"][name]


@pytest.mark.parametrize(
    "change, expected",
    [
        # The rate is not that of the divider
        (lambda c: _out(c).update(rate=500e6), "divider"),
        # The entry and the setting of the divider have two numbers
        (lambda c: _out(c).update(divider=2, rate=500e6), "d0, of OUT1"),
        # A divider that the setting rules out
        (lambda c: c.update(d1=3), "the setting d1"),
        (lambda c: c.update(d0=33), "the setting d0"),
        # Another output than the one of the board
        (lambda c: _out(c).update(output="OUT0"), "outputs has OUT1"),
        (lambda c: _out(c).update(output="OUT12"), "output of the AD9516"),
        # The clock of someone else, twice
        (
            lambda c: _out(c, "AD9144_sysref").update(output="OUT1"),
            "OUT1 makes",
        ),
        # The second stage without the first
        (
            lambda c: (
                c.update(d3_1=1, d3_2=4),
                _out(c, "AD9144_sysref").update(output="OUT6"),
            ),
            "d3_2 is not used without d3_1",
        ),
        # Too fast for CLK and for the channel dividers
        (lambda c: c.update(vcxo=2.5e9), "clk_max"),
        (lambda c: c.update(vcxo=2.5e9), "channel_divider_max"),
        (lambda c: _out(c).update(rate=1.7e9), "lvpecl_max"),
    ],
)
def test_the_checks_find_a_wrong_solution(change, expected):
    rules = [violation.rule for violation in _tampered(change)]
    assert any(expected in rule for rule in rules), rules


# -- register file ------------------------------------------------------------


def _rows(**registers):
    lines = ['"Addr(Hex)","Bin","Hex"', '"","",""']
    for address, value in registers.items():
        value = int(value, 16)
        lines.append(f'"{address[1:]}","{value:08b}","{value:02X}"')
    return "\n".join([*lines, '"Other Settings...",'])


# A made up set: CLK over 4 to every channel
FILE = {
    "x01E0": "02",
    "x01E1": "00",
    # OUT0 on, OUT1 to OUT5 off, OUT6 on as LVDS, OUT7 on as CMOS, the rest off
    "x00F0": "08",
    "x00F1": "0A",
    "x00F2": "0A",
    "x00F3": "0A",
    "x00F4": "0A",
    "x00F5": "0A",
    "x0140": "42",
    "x0141": "4A",
    "x0142": "43",
    "x0143": "43",
    # 3 + 1 + 2 = 6, bypassed, and 0 + 0 + 2 = 2
    "x0190": "31",
    "x0193": "BB",
    "x0194": "80",
    # (2 + 1 + 2) * (0 + 1 + 2), and the second stage bypassed behind 32
    "x0199": "21",
    "x019B": "01",
    "x019C": "00",
    "x019E": "FF",
    "x01A0": "11",
    "x01A1": "20",
}


def test_a_register_file(tmp_path):
    path = tmp_path / "board.stp"
    path.write_text(_rows(**FILE))
    found = adijif.ad9516.read_register_file(path)
    assert found == {
        "dividers": {
            "vco_divider": 4,
            "d0": 6,
            "d1": 1,
            "d2": 2,
            "d3_1": 5,
            "d3_2": 3,
            "d4_1": 32,
            "d4_2": 1,
        },
        # OUT1 to OUT5 are off here. That a driver switches one on later is
        # not in the file, and the documentation says so
        "outputs_on": ["OUT0", "OUT6", "OUT7"],
        "cmos_outputs": ["OUT7"],
    }
    clock = chip(outputs={"a": 7}, clk_max=2.4e9)
    for name, value in found["dividers"].items():
        setattr(clock, name, value)
    clock.cmos_outputs = found["cmos_outputs"]
    config = solve(clock, 2.4e9, a=40e6)
    assert config["output_clocks"]["a"]["divider"] == 15


def test_the_last_row_of_a_register_counts(tmp_path):
    path = tmp_path / "board.stp"
    path.write_text(_rows(**FILE) + '\r\n"0190","","00"\r\n')
    # A row without its value in binary is none, as for the driver
    assert adijif.ad9516.read_register_file(path)["dividers"]["d0"] == 6
    path.write_text(_rows(**FILE) + '\r\n"0190","00000000","00"\r\n')
    assert adijif.ad9516.read_register_file(str(path))["dividers"]["d0"] == 2


def test_numbers_as_the_driver_reads_them(tmp_path):
    # sscanf("%x") takes a prefix, spaces in front, and no closing quote
    path = tmp_path / "board.stp"
    path.write_text(
        _rows(**FILE)
        + '\r\n"0190","00000000","0x33"\r\n"0x0193","0x0","0X11"'
        + '\r\n"0194","00000000","0"\r\n" 0196"," 0"," 22\r\n'
    )
    found = adijif.ad9516.read_register_file(path)["dividers"]
    # 3 + 3 + 2, 1 + 1 + 2 and 2 + 2 + 2
    assert (found["d0"], found["d1"], found["d2"]) == (8, 4, 6)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"x01E1": "02"}, "from the VCO"),
        ({"x01E1": "03"}, "from the VCO"),
        ({"x01E0": "05"}, "holds the VCO divider"),
        ({"x0192": "02"}, "OUT0 and OUT1 to CLK around the dividers"),
        # The first stage bypassed, the second dividing by 3 and by 4
        ({"x019C": "10"}, "d3_1 of divider 3 .* d3_2 divides by 3"),
        ({"x01A1": "10"}, "d4_1 of divider 4 .* d4_2 divides by 4"),
        ({"x0233": "00"}, "0x233"),
    ],
)
def test_a_register_file_the_model_can_not_have(tmp_path, change, message):
    path = tmp_path / "board.stp"
    path.write_text(_rows(**{**FILE, **change}))
    with pytest.raises(ValueError, match=message):
        adijif.ad9516.read_register_file(path)


def test_the_path_around_the_dividers_needs_the_vco_divider(tmp_path):
    # "If Register 0x1E1[1:0] = 01b, there is no effect"
    path = tmp_path / "board.stp"
    path.write_text(_rows(**{**FILE, "x0192": "02", "x01E1": "01"}))
    found = adijif.ad9516.read_register_file(path)["dividers"]
    assert (found["vco_divider"], found["d0"]) == (1, 6)


def test_a_file_without_registers(tmp_path):
    path = tmp_path / "board.stp"
    path.write_text("nothing\n")
    with pytest.raises(ValueError, match="no register"):
        adijif.ad9516.read_register_file(path)


@pytest.mark.skipif(
    not os.environ.get("ADIJIF_LINUX_DIR"), reason="needs a Linux checkout"
)
def test_the_register_file_of_the_ad9144_board(tmp_path):
    source = "4b2e305bc496:firmware/ad9144_fmc_ebz_ad9516.stp"
    command = ["git", "-C", os.environ["ADIJIF_LINUX_DIR"], "show", source]
    shown = subprocess.run(command, capture_output=True)  # noqa: S603
    if shown.returncode:
        pytest.skip(f"no {source} in the Linux checkout")
    path = tmp_path / "board.stp"
    path.write_bytes(shown.stdout)
    found = adijif.ad9516.read_register_file(path)
    assert found["dividers"] == REGISTERS
    # OUT1, the clock of the DAC, is one that the driver switches on
    assert found["outputs_on"] == ["OUT0", "OUT6", "OUT7", "OUT9"]
    assert found["cmos_outputs"] == []
    from adijif import boards

    for part in ("ad9144", "ad9154"):
        design = boards.from_kuiper(
            f"zynqmp-zcu102-rev10-{part}-fmc-ebz"
        ).design
        assert dict(design.clock_attrs) == found["dividers"]
