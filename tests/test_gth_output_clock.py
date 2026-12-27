"""The output clock of a GTH transceiver in 64B66B is twice the link clock.

The PCS of a GTH needs a clock of lane rate / 33 there. The ADI HDL makes
that the output clock and divides it by two for the link clock
(projects/scripts/adi_board.tcl:393-401 at HDL 4840c81f2, for transceiver
types 5 and 8: GTHE3 and GTHE4). Linux sets the output clock of
XCVR_PROGDIV_CLK to lane rate / 33 on them and to lane rate / 66 on the GTYE4
(axi_adxcvr.c:643-692 at 4b2e305bc496). That ratio is the ``progdiv`` of a
solution; the PROGDIV register of the transceiver has another value. For
8B10B, and on the other transceivers, the output clock is the link clock.
"""

import copy
from types import SimpleNamespace

import pytest
from docplex.cp.expression import integer_var

import adijif
from adijif.sys.verification import check_fpga_reference_rule

from .common import skip_solver

# Of the ADRV9025 with its JESD204C profile
LANE = 16220.16e6
LINK = 245.76e6


def ad9081_rx(kit="zcu102", select=None, constraint="Unconstrained"):
    """AD9081 RX, M8 L4 Np16 JESD204C at 491.52 MSPS.

    Lane rate 491.52 MHz * 8 / 4 * 16 * 66/64 = 16220.16 Mbps, link clock
    245.76 MHz (/ 66), and 491.52 MHz is lane rate / 33.
    """
    skip_solver("CPLEX")
    system = adijif.system("ad9081_rx", "hmc7044", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name(kit)
    rx = system.converter
    rx.clocking_option = "integrated_pll"
    rx.datapath.cddc_decimations = [4] * 4
    rx.datapath.fddc_decimations = [2] * 8
    rx.datapath.fddc_enabled = [True] * 8
    mode = next(
        mode
        for mode, row in rx.quick_configuration_modes["jesd204c"].items()
        if (row["M"], row["L"], row["Np"]) == (8, 4, 16)
    )
    rx.set_quick_configuration_mode(mode, "jesd204c")
    rx.sample_clock = 491.52e6
    assert rx.bit_clock == LANE
    if select is not None:
        system.fpga.out_clk_select = select
    system.fpga.ref_clock_constraint = constraint
    return system


def solve(system, reference=None):
    """Solve, with a reference: (fpga section, reference, configuration)."""
    pin = {"AD9081_RX_fpga_ref_clk": reference} if reference else None
    config = system.solve(pin)
    outputs = config["clock"]["output_clocks"]
    rate = outputs[f"{system.fpga.name}_AD9081_RX_ref_clk"]["rate"]
    return config["fpga_AD9081_RX"], rate, config


@pytest.mark.parametrize(
    "transceiver, in_64b66b",
    [
        ("GTHE3", 2),
        ("GTHE4", 2),
        ("GTYE4", 1),
        ("GTYE5", 1),
        ("GTYP", 1),
        ("GTXE2", 1),
        ("GTHE2", 1),
    ],
)
def test_which_transceivers_have_twice_the_link_clock(transceiver, in_64b66b):
    fpga = adijif.xilinx()
    fpga.transceiver_type = transceiver
    assert fpga._get_out_clk_ratio("jesd204c") == in_64b66b
    assert fpga._get_out_clk_ratio("jesd204b") == 1


def test_the_reference_is_twice_the_link_clock():
    # The ADRV9025 on zcu102 with its JESD204C profile
    fpga, _, config = solve(ad9081_rx(select="XCVR_REFCLK"), 2 * LINK)
    assert fpga["out_clk_select"] == "XCVR_REFCLK"
    outputs = config["clock"]["output_clocks"]
    # The device clock stays at the link clock
    assert outputs["zcu102_AD9081_RX_device_clk"]["rate"] == LINK
    # Without a pin it is found too
    assert solve(ad9081_rx(select="XCVR_REFCLK"))[1] == 2 * LINK


@pytest.mark.parametrize(
    "select, reference",
    [
        ("XCVR_REFCLK", LINK),
        ("XCVR_REFCLK_DIV2", LINK),
        ("XCVR_REFCLK_DIV2", 2 * LINK),
    ],
)
def test_another_reference_is_no_output_clock(select, reference):
    # 4 * LINK for XCVR_REFCLK_DIV2 is more than the transceiver takes
    refused = "No solution|breaks|No out_clk_select is left"
    with pytest.raises(Exception, match=refused):
        solve(ad9081_rx(select=select), reference)


def test_twice_the_output_clock_is_beyond_the_reference_input():
    # 2 * 16220.16 MHz / 33 = 983.04 MHz, and a GTHE4 takes up to 820 MHz
    system = ad9081_rx(select="XCVR_REFCLK_DIV2")
    with pytest.raises(ValueError, match="983.04 MHz, and the GTHE4 takes"):
        system.solve()
    # With another select allowed that one is taken
    system.fpga.out_clk_select = ["XCVR_REFCLK_DIV2", "XCVR_REFCLK"]
    fpga, rate, _ = solve(system)
    assert (fpga["out_clk_select"], rate) == ("XCVR_REFCLK", 2 * LINK)
    system.fpga.out_clk_select = ["XCVR_REFCLK_DIV2", "XCVR_PROGDIV_CLK"]
    fpga, rate, _ = solve(system)
    assert (fpga["out_clk_select"], fpga["progdiv"]) == ("XCVR_PROGDIV_CLK", 33)
    assert 60e6 <= rate <= 820e6


def test_twice_the_output_clock_up_to_the_limit():
    # 409.6 MSPS: 13516.8 Mbps, and 819.2 MHz is 2 / 33 of it
    system = ad9081_rx(select="XCVR_REFCLK_DIV2")
    system.converter.sample_clock = 409.6e6
    system.vcxo = 102.4e6
    fpga, rate, _ = solve(system)
    assert (fpga["out_clk_select"], rate) == ("XCVR_REFCLK_DIV2", 819.2e6)


def test_the_check_after_a_solve_knows_the_limits_of_the_reference():
    system = ad9081_rx(select="XCVR_PROGDIV_CLK")
    _, _, config = solve(system)
    assert check_fpga_reference_rule(system, config) == []
    output = config["clock"]["output_clocks"]["zcu102_AD9081_RX_ref_clk"]
    for rate, limit, relation in (
        (983.04e6, 820e6, "<="),
        (30.72e6, 60e6, ">="),
    ):
        output["rate"] = rate
        (violation,) = check_fpga_reference_rule(system, config)
        found = (violation.expected, violation.actual, violation.relation)
        assert found == (limit, rate, relation)


@pytest.mark.parametrize("reference", [LINK, 2 * LINK])
def test_the_programmable_divider_is_33(reference):
    fpga, _, _ = solve(ad9081_rx(select="XCVR_PROGDIV_CLK"), reference)
    assert fpga["progdiv"] == 33


@pytest.mark.parametrize("kit", ["vcu118", "vck190", "vpk180"])
def test_the_others_have_the_link_clock(kit):
    assert solve(ad9081_rx(kit, "XCVR_REFCLK"))[1] == LINK
    fpga, _, _ = solve(ad9081_rx(kit, "XCVR_PROGDIV_CLK"), 2 * LINK)
    assert fpga["progdiv"] == 66
    fpga, _, _ = solve(ad9081_rx(kit, "XCVR_REFCLK_DIV2"), 2 * LINK)
    assert fpga["out_clk_select"] == "XCVR_REFCLK_DIV2"


@pytest.mark.parametrize(
    "constraint, reference", [("CORE_CLOCK", LINK), ("CORE_CLOCK_DIV2", None)]
)
def test_a_reference_at_the_link_clock_needs_the_divider(constraint, reference):
    # The default: the reference is lane rate / 66, too low for the others
    system = ad9081_rx(constraint=constraint)
    fpga, rate, _ = solve(system)
    assert (fpga["out_clk_select"], fpga["progdiv"]) == ("XCVR_PROGDIV_CLK", 33)
    assert rate == (reference or LINK / 2)
    system = ad9081_rx(constraint=constraint, select="XCVR_REFCLK")
    with pytest.raises(ValueError, match=f"{constraint}: .*lane rate / 33"):
        system.solve()


@pytest.mark.parametrize(
    "select, reference, times2",
    [
        ("XCVR_REFCLK", 491_520_000, None),
        ("XCVR_REFCLK_DIV2", 983_040_000, None),
        ("XCVR_PROGDIV_CLK", 491_520_000, 66),
    ],
)
def test_the_rules_hold_for_a_lane_rate_still_to_be_solved(
    select, reference, times2
):
    # In a rate search the lane rate is a solver expression
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    fpga.ref_clock_constraint = "Unconstrained"
    fpga.out_clk_select = select
    lane_rate = integer_var(int(6e9), int(16_375e6), name="lane_rate")
    link = SimpleNamespace(
        name="link", jesd_class="jesd204c", bit_clock=lane_rate
    )
    config, _ = fpga._set_link_layer_requirements(link, reference, {})
    solution = fpga.model.solve(LogVerbosity="Quiet")
    if times2 is None:
        assert solution.get_value("lane_rate") == LANE
    else:
        assert solution.get_value(config["link_progdiv_times2"]) == times2


@pytest.mark.parametrize("source", ["external", "fabric"])
def test_the_link_clock_is_the_output_clock(source):
    system = ad9081_rx(select="XCVR_REFCLK")
    system.fpga.device_clock_source = source
    system.fpga.link_clock_source = "device_clock"
    with pytest.raises(ValueError, match="Set link_clock_source to out_clk"):
        system.solve()
    system.fpga.link_clock_source = "out_clk"
    assert solve(system)[1] == 2 * LINK


def test_the_check_after_a_solve_knows_the_ratio():
    system = ad9081_rx(select="XCVR_REFCLK")
    _, _, config = solve(system)
    assert check_fpga_reference_rule(system, config) == []
    for select, expected in (
        ("XCVR_REFCLK", 2 * LINK),
        ("XCVR_REFCLK_DIV2", 4 * LINK),
    ):
        other = copy.deepcopy(config)
        other["fpga_AD9081_RX"]["out_clk_select"] = select
        output = other["clock"]["output_clocks"]["zcu102_AD9081_RX_ref_clk"]
        output["rate"] = LINK
        (violation,) = check_fpga_reference_rule(system, other)
        assert violation.expected == expected


@pytest.mark.drawing
@pytest.mark.parametrize("select", ["XCVR_REFCLK", "XCVR_PROGDIV_CLK"])
def test_the_divider_is_drawn(select, monkeypatch):
    from adijif.draw import Node

    drawn = {}
    add_connection = Node.add_connection

    def spy(self, connection):
        drawn.setdefault(connection["to"].name, []).append(
            (connection["from"].name, connection.get("rate"))
        )
        return add_connection(self, connection)

    monkeypatch.setattr(Node, "add_connection", spy)
    system = ad9081_rx(select=select)
    system.fpga.device_clock_source = "link_clock"
    assert system.draw(solve(system, 2 * LINK)[2])
    assert drawn["OUTCLKSEL-Mux"][0][1] == 2 * LINK
    assert drawn["OUTCLK-Divider"] == [("OUTCLKSEL-Mux", 2 * LINK)]
    assert ("OUTCLK-Divider", LINK) in drawn["JESD204-Link-IP"]
    assert ("OUTCLK-Divider", LINK) in drawn["JESD204-Transport-IP"]
