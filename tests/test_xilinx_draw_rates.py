"""Rates the FPGA diagram shows on the transceiver output.

With ``out_clk_select = "XCVR_PROGDIV_CLK"`` the diagram shows the
transceiver output going through the PLLCLKSEL mux to ProgDiv, and the
link clock coming out of ProgDiv. The transceiver output is the lane
rate: for a QPLL that reports its output rate, 2 * VCO / (clkout_rate *
D), which is the VCO / D at HALF rate and twice that at FULL rate.
"""

import pytest

import adijif
from adijif.draw import Node

from .common import skip_solver


def _ad9084_rx(converter_clock):
    """AD9084 RX (204C, M=4, L=8) on a GTY: lane rate = converter clock * 33 / 32."""
    vcxo = int(125e6)
    system = adijif.system(
        "ad9084_rx", "ltc6952", "xilinx", vcxo, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("vcu118")
    system.converter.sample_clock = int(converter_clock) / 8
    system.converter.datapath.cddc_decimations = [4] * 4
    system.converter.datapath.fddc_decimations = [2] * 8
    system.converter.datapath.fddc_enabled = [True] * 8
    system.converter.clocking_option = "direct"
    system.add_pll_inline("adf4382", vcxo, system.converter)
    system.clock.vco_min = int(2.8e9)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    mode = adijif.utils.get_jesd_mode_from_params(
        system.converter, M=4, L=8, S=1, Np=16, jesd_class="jesd204c"
    )
    system.converter.set_quick_configuration_mode(mode[0]["mode"], "jesd204c")
    return system


def _ad9680(kit):
    """AD9680 (204B, M=2, L=4) at 10 Gbps."""
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    system.converter.sample_clock = 1e9
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    return system


@pytest.fixture
def drawn(monkeypatch):
    """Rate of every connection the draw code adds, by the node it goes to.

    Taken where the connection is added: the node keeps the rate as a
    label rounded to two decimals ("20.62 GHz").
    """
    rates = {}
    add_connection = Node.add_connection

    def spy(self, connection):
        if "rate" in connection:
            rates.setdefault(connection["to"].name, []).append(
                connection["rate"]
            )
        return add_connection(self, connection)

    monkeypatch.setattr(Node, "add_connection", spy)
    return rates


def _solve_and_draw(system):
    cfg = system.solve()
    assert system.draw(cfg)
    name = system.converter.name
    return cfg["fpga_" + name], cfg["jesd_" + name]["bit_clock"]


@pytest.mark.drawing
def test_gty_qpll_at_full_rate_is_drawn_at_the_lane_rate(drawn):
    # 20.625 Gbps is above what HALF can do (16.375 Gbps): FULL, D = 1.
    # Used to be drawn at VCO / D, half the lane rate and half the link clock.
    skip_solver("CPLEX")
    system = _ad9084_rx(20e9)

    fpga, lane_rate = _solve_and_draw(system)

    assert lane_rate == 20.625e9
    assert (fpga["type"], fpga["clkout_rate"], fpga["d"]) == ("qpll", 1, 1)
    assert fpga["vco"] == 10.3125e9
    assert drawn["PLLCLKSEL-Mux"] == [20.625e9]
    assert drawn["OUTCLKSEL-Mux"] == [312.5e6] == [20.625e9 / 66]


@pytest.mark.drawing
def test_gty_qpll_at_half_rate_is_drawn_at_the_lane_rate(drawn):
    skip_solver("CPLEX")
    system = _ad9084_rx(14e9)

    fpga, lane_rate = _solve_and_draw(system)

    assert lane_rate == 14.4375e9
    assert (fpga["type"], fpga["clkout_rate"], fpga["d"]) == ("qpll", 2, 1)
    assert drawn["PLLCLKSEL-Mux"] == [14.4375e9]
    assert drawn["OUTCLKSEL-Mux"] == [218.75e6] == [14.4375e9 / 66]


@pytest.mark.drawing
@pytest.mark.parametrize(
    "clkout_rate, divider", [(2, 1), (1, 2)], ids=["HALF", "FULL"]
)
def test_gty_qpll_pinned_to_a_rate_is_drawn_at_the_lane_rate(
    drawn, clkout_rate, divider
):
    # The same 10 Gbps link and 10 GHz VCO at either output rate
    skip_solver("CPLEX")
    system = _ad9680("vcu118")
    system.fpga.force_qpll = True
    system.fpga.qpll_clkout_rate = clkout_rate

    fpga, lane_rate = _solve_and_draw(system)

    assert (fpga["clkout_rate"], fpga["d"], fpga["vco"]) == (
        clkout_rate,
        divider,
        10e9,
    )
    assert lane_rate == 10e9
    assert drawn["PLLCLKSEL-Mux"] == [10e9]
    assert drawn["OUTCLKSEL-Mux"] == [10e9 / 40]


@pytest.mark.parametrize(
    "fpga_config, lane_rate",
    [
        # UltraScale+ QPLL: 2 * VCO / (clkout_rate * D)
        ({"type": "qpll", "vco": 10e9, "d": 1, "clkout_rate": 2}, 10e9),
        ({"type": "qpll", "vco": 10e9, "d": 1, "clkout_rate": 1}, 20e9),
        ({"type": "qpll1", "vco": 10e9, "d": 2, "clkout_rate": 1}, 10e9),
        ({"type": "qpll1", "vco": 10e9, "d": 4, "clkout_rate": 2}, 2.5e9),
        # Versal LCPLL reports its output rate the same way
        ({"type": "lcpll", "vco": 10e9, "d": 2, "clkout_rate": 1}, 10e9),
        # The Versal RPLL and a CPLL have none, and make 2 * VCO / D (AM002,
        # UG476): a 10 Gbps lane runs from 5 GHz
        ({"type": "rpll", "vco": 5e9, "d": 1}, 10e9),
        ({"type": "rpll", "vco": 8e9, "d": 4}, 4e9),
        ({"type": "cpll", "vco": 5e9, "d": 1, "n1": 5, "n2": 4}, 10e9),
        ({"type": "cpll", "vco": 5e9, "d": 2, "n1": 5, "n2": 4}, 5e9),
        # The 7 series QPLL has no output rate setting: VCO / D
        ({"type": "qpll", "vco": 10e9, "d": 1}, 10e9),
        ({"type": "qpll", "vco": 10e9, "d": 2}, 5e9),
    ],
)
def test_qpll_output_is_drawn_from_the_reported_output_rate(
    drawn, fpga_config, lane_rate
):
    # Only the PHY, from a hand-made configuration
    fpga = adijif.xilinx()
    fpga.ic_diagram_node = Node("fpga")
    fpga_config = dict(
        fpga_config, m=1, n=40, progdiv=40, out_clk_select="XCVR_PROGDIV_CLK"
    )

    fpga._draw_phy({"clocks": {"FPGA_REF": 250e6}, "fpga": fpga_config})

    assert drawn["PLLCLKSEL-Mux"] == [lane_rate]
    assert drawn["OUTCLKSEL-Mux"] == [lane_rate / 40]


@pytest.mark.drawing
def test_an_rpll_is_drawn_at_the_lane_rate_and_by_its_name(drawn, monkeypatch):
    # It was drawn as a QPLL, with the VCO of 5 GHz and 125 MHz behind the
    # dividers
    skip_solver("CPLEX")
    names = []
    add_child = Node.add_child

    def spy(self, child):
        names.append(child.name)
        return add_child(self, child)

    monkeypatch.setattr(Node, "add_child", spy)
    system = _ad9680("vck190")
    system.fpga.force_rpll = True

    fpga, lane_rate = _solve_and_draw(system)

    assert (fpga["type"], fpga["vco"], fpga["d"]) == ("rpll", 5e9, 1)
    assert drawn["PLLCLKSEL-Mux"] == [10e9]
    assert drawn["OUTCLKSEL-Mux"] == [250e6]
    assert "RPLL" in names and "QPLL" not in names


@pytest.mark.parametrize(
    "divider, shown", [({"n": 41}, 41), ({"n": 41, "n_dot_frac": 41.25}, 41.25)]
)
def test_the_feedback_divider_is_drawn_with_its_fraction(
    monkeypatch, divider, shown
):
    values = {}
    add_child = Node.add_child

    def spy(self, child):
        values[child.name] = child
        return add_child(self, child)

    monkeypatch.setattr(Node, "add_child", spy)
    fpga = adijif.xilinx()
    fpga.ic_diagram_node = Node("fpga")
    config = {"type": "lcpll", "vco": 10.3125e9, "m": 1, "d": 1}
    config.update(progdiv=40, out_clk_select="XCVR_PROGDIV_CLK", **divider)

    fpga._draw_phy({"clocks": {"FPGA_REF": 250e6}, "fpga": config})

    assert values["N"].value == f"N = {shown}"
