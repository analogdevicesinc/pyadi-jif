"""Where the device clock of each FPGA link comes from.

``fpga.device_clock_source`` is ``"external"`` (an output of the clock
chip), ``"link_clock"`` or ``"ref_clock"``, for every link or per link. The
link clock is lane rate / 40 (JESD204B); the device clock is the link clock
times 4 bytes over the bytes the transport layer takes per clock, which are
4, or F where F is larger.
"""

import copy

import pytest

import adijif
from adijif.draw import Node
from adijif.sys.verification import (
    SolutionVerificationError,
    check_fpga_device_clock,
)

from .common import skip_solver


def ad9680(source=None, clock="hmc7044", kit="zcu102"):
    """AD9680, M2 L4 F1 at 1 GSPS: lane rate 10 Gbps, link clock 250 MHz."""
    skip_solver("CPLEX")
    system = adijif.system("ad9680", clock, "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name(kit)
    system.converter.sample_clock = 1e9
    system.converter.set_quick_configuration_mode(str(0x88))
    if source is not None:
        system.fpga.device_clock_source = source
    return system


def adrv9009_rx(source=None):
    """ADRV9009 RX, M4 L1 F8 at 122.88 MSPS.

    Lane rate 122.88 MHz * 4 * 16 * 10/8 = 9830.4 Mbps, link clock
    245.76 MHz. F = 8 is two words of the link layer, so the device clock
    is half of it.
    """
    skip_solver("CPLEX")
    system = adijif.system("adrv9009_rx", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    rx = system.converter
    rx.sample_clock = 122.88e6
    (mode,) = [
        mode
        for mode, row in rx.quick_configuration_modes["jesd204b"].items()
        if (row["M"], row["L"], row["F"], row["S"], row["Np"])
        == (4, 1, 8, 1, 16)
    ]
    rx.set_quick_configuration_mode(mode, "jesd204b")
    if source is not None:
        system.fpga.device_clock_source = source
    return system


def daq2():
    """AD9680 and AD9144 at 1 GSPS: two links with a clock of 250 MHz."""
    skip_solver("CPLEX")
    system = adijif.system(["ad9680", "ad9144"], "ad9523_1", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    adc, dac = system.converter
    adc.sample_clock = dac.sample_clock = 1e9
    adc.set_quick_configuration_mode(str(0x88))
    dac.set_quick_configuration_mode("4", "jesd204b")
    return system


def rates(config):
    """Rate of every output of the clock chip by name."""
    outputs = config["clock"]["output_clocks"]
    return {name: output["rate"] for name, output in outputs.items()}


# -- the setting ------------------------------------------------------------


def test_the_clock_chip_is_the_source_by_default():
    fpga = adijif.xilinx()
    assert fpga.device_clock_source == ["external"]
    assert fpga._takes_device_clock(adijif.ad9680())


def test_the_setting_reads_back_as_lists():
    fpga = adijif.xilinx()
    adc, dac = adijif.ad9680(), adijif.ad9144()
    fpga.device_clock_source = "link_clock"
    assert fpga.device_clock_source == ["link_clock"]
    given = ["external", "link_clock"]
    fpga.device_clock_source = {adc: "ref_clock", dac: given}
    given.append("nothing")
    assert fpga.device_clock_source == {
        adc: ["ref_clock"],
        dac: ["external", "link_clock"],
    }


@pytest.mark.parametrize("value", ["clock", ["external", "clock"], None, []])
@pytest.mark.parametrize("per_link", [False, True])
def test_an_unknown_source_is_refused(value, per_link):
    fpga = adijif.xilinx()
    before = fpga.device_clock_source
    with pytest.raises(Exception, match="Invalid device clock source"):
        fpga.device_clock_source = (
            {adijif.ad9680(): value} if per_link else value
        )
    assert fpga.device_clock_source == before


@pytest.mark.parametrize(
    "key, message",
    [
        ("AD9680", "is not a converter object"),
        (adijif.ad9081, "is a part with several links.*adc.*dac"),
    ],
)
def test_a_wrong_key_is_refused(key, message):
    key = key() if isinstance(key, type) else key
    with pytest.raises(ValueError, match="device_clock_source key.*" + message):
        adijif.xilinx().device_clock_source = {key: "link_clock"}


def test_a_key_that_is_no_link_of_the_system_is_refused():
    system = ad9680()
    system.fpga.device_clock_source = {adijif.ad9680(): "link_clock"}
    with pytest.raises(ValueError, match="another converter object"):
        system.initialize()


# -- the clock that is asked for --------------------------------------------


def test_the_default_asks_the_clock_chip_as_before():
    config = ad9680().solve()
    assert rates(config)["zcu102_AD9680_device_clk"] == 250e6
    fpga = config["fpga_AD9680"]
    assert fpga["device_clock_source"] == "external"
    assert "device_clock_rate" not in fpga


@pytest.mark.parametrize("source", ["link_clock", "ref_clock"])
def test_a_device_clock_from_inside_needs_no_output(source):
    system = ad9680(source)
    clocks = system.initialize()
    assert "AD9680_fpga_device_clk" not in clocks
    config = system.do_solve()
    assert set(rates(config)) == {
        "AD9680_ref_clk",
        "AD9680_sysref",
        "zcu102_AD9680_ref_clk",
    }
    fpga = config["fpga_AD9680"]
    assert fpga["device_clock_source"] == source
    assert fpga["device_clock_rate"] == 250e6
    assert fpga["transport_samples_per_clock"] == 4


def test_a_list_with_the_clock_chip_in_it_keeps_the_output():
    config = ad9680(["external", "link_clock"]).solve()
    assert "zcu102_AD9680_device_clk" in rates(config)


def test_one_link_of_two():
    # The link that is left out has the default
    system = daq2()
    adc, _ = system.converter
    system.fpga.device_clock_source = {adc: "link_clock"}
    config = system.solve()
    found = rates(config)
    assert "zcu102_AD9680_device_clk" not in found
    assert found["zcu102_AD9144_device_clk"] == 250e6
    assert config["fpga_AD9680"]["device_clock_source"] == "link_clock"
    assert config["fpga_AD9680"]["device_clock_rate"] == 250e6
    assert config["fpga_AD9144"]["device_clock_source"] == "external"
    assert "device_clock_rate" not in config["fpga_AD9144"]


def test_one_link_of_a_part_with_two():
    skip_solver("CPLEX")
    system = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.device_clock_source = {system.converter.dac: "link_clock"}
    clocks = system.initialize()
    assert "adc_fpga_device_clk" in clocks
    assert "dac_fpga_device_clk" not in clocks


# -- with a gearbox: the device clock is not the link clock -----------------


def test_the_gearbox_halves_the_device_clock():
    config = adrv9009_rx().solve()
    assert config["jesd_ADRV9009_RX"]["bit_clock"] == 9830.4e6
    assert rates(config)["zcu102_ADRV9009_RX_device_clk"] == 122.88e6
    assert config["fpga_ADRV9009_RX"]["use_gearbox"] is True


def test_the_link_clock_is_no_device_clock_behind_a_gearbox():
    with pytest.raises(Exception, match="122880000.0 != .* 245760000.0"):
        adrv9009_rx("link_clock").solve()


def test_the_reference_has_the_rate_of_the_device_clock():
    # It was tied to an output of the clock chip and to no rate
    config = adrv9009_rx("ref_clock").solve()
    assert rates(config)["zcu102_ADRV9009_RX_ref_clk"] == 122.88e6
    assert config["fpga_ADRV9009_RX"]["device_clock_rate"] == 122.88e6


@pytest.mark.parametrize(
    "relation, ref",
    [
        ("ref_clock_eq_device_clock", 250e6),
        ("ref_clock_2x_device_clock", 500e6),
    ],
)
@pytest.mark.parametrize("source", ["external", "link_clock"])
def test_the_relation_to_the_reference_holds_for_every_source(
    relation, ref, source
):
    system = ad9680(source)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    system.fpga.device_clock_and_ref_clock_relation = relation
    assert rates(system.solve())["zcu102_AD9680_ref_clk"] == ref


# -- without a system -------------------------------------------------------


def test_a_clock_chip_source_needs_a_clock():
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("vcu118")
    ref = adijif.types.arb_source("FPGA_REF")
    with pytest.raises(Exception, match="AD9680.*no clock was given"):
        fpga.get_required_clocks(adijif.ad9680(), ref(fpga.model))


# -- a change after a solve -------------------------------------------------


def test_a_change_after_a_solve_builds_the_model_again():
    system = ad9680()
    assert "zcu102_AD9680_device_clk" in rates(system.solve())
    system.fpga.device_clock_source = {system.converter: "link_clock"}
    assert "zcu102_AD9680_device_clk" not in rates(system.solve())
    system.fpga.device_clock_source = "external"
    assert "zcu102_AD9680_device_clk" in rates(system.solve())


def test_a_change_before_do_solve_is_refused():
    system = ad9680()
    system.initialize()
    system.fpga.device_clock_source = "link_clock"
    with pytest.raises(RuntimeError, match="device_clock_source"):
        system.do_solve()


def test_a_constraint_on_a_device_clock_that_is_gone_is_reported():
    system = ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_fpga_device_clk", equal_to=250e6)
    system.do_solve()
    system.fpga.device_clock_source = "link_clock"
    with pytest.raises(KeyError, match="AD9680_fpga_device_clk.*no longer"):
        system.solve()


# -- the check after a solve ------------------------------------------------


@pytest.mark.parametrize(
    "source, output",
    [
        ("external", "zcu102_AD9680_device_clk"),
        ("ref_clock", "zcu102_AD9680_ref_clk"),
    ],
)
def test_the_check_finds_a_device_clock_of_another_rate(source, output):
    system = ad9680(source)
    config = system.solve()
    assert check_fpga_device_clock(system, config) == []
    config["clock"]["output_clocks"][output]["rate"] = 125e6
    (violation,) = check_fpga_device_clock(system, config)
    assert (violation.clock, violation.expected, violation.actual) == (
        output,
        250e6,
        125e6,
    )


def test_the_check_reads_the_reported_rate_and_the_link_clock():
    system = ad9680("link_clock")
    solved = system.solve()
    config = copy.deepcopy(solved)
    config["fpga_AD9680"]["device_clock_rate"] = 125e6
    with pytest.raises(SolutionVerificationError, match="device_clock_rate"):
        system.verify_solution(config)
    config = copy.deepcopy(solved)
    # Two words per clock: the link clock is then no device clock
    config["fpga_AD9680"]["transport_samples_per_clock"] = 8
    violations = check_fpga_device_clock(system, config)
    assert {violation.expected for violation in violations} == {125e6}
    assert len(violations) == 2


# -- the consumers ----------------------------------------------------------


@pytest.mark.drawing
@pytest.mark.parametrize("source", ["external", "link_clock", "ref_clock"])
def test_a_system_is_drawn_with_the_source(source, monkeypatch):
    drawn = {}
    add_connection = Node.add_connection

    def spy(self, connection):
        to = connection["to"].name
        drawn.setdefault(to, []).append(
            (connection["from"].name, connection.get("rate"))
        )
        return add_connection(self, connection)

    monkeypatch.setattr(Node, "add_connection", spy)
    system = ad9680(source)
    assert system.draw(system.solve())
    ((made_by, rate),) = [
        item for item in drawn["JESD204-Transport-IP"] if item[1] is not None
    ]
    assert rate == 250e6
    assert (made_by == "OUTCLKSEL-Mux") == (source == "link_clock")
    assert ("OUTCLKSEL-Mux", 250e6) in drawn["JESD204-Link-IP"]


def test_the_exports_go_without_the_output():
    system = ad9680("link_clock")
    solution = system.solve()
    contract = system.export_config(format="adi.jif-dt", solution=solution)
    text = str(contract.to_dict())
    assert "zcu102_AD9680_device_clk" not in text
    assert "'device_clock_rate': 250000000.0" in text
    assert system.export_config(format="adi.xgt-wizard", solution=solution)
