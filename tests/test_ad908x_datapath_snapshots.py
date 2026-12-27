"""Regression tests for AD908x datapath configuration snapshots."""

import pytest

import adijif

from .common import skip_solver

DATAPATH_CASES = [
    (adijif.ad9081_rx, "cddc", "decimations", "cddc_decimations"),
    (adijif.ad9081_tx, "fduc", "enabled", "fduc_enabled"),
    (adijif.ad9209_rx, "cddc", "decimations", "cddc_decimations"),
    (adijif.ad9084_rx, "cddc", "decimations", "cddc_decimations"),
    (adijif.ad9084_tx, "fduc", "enabled", "fduc_enabled"),
    (adijif.ad9088_rx, "fddc", "source", "fddc_source"),
    (adijif.ad9088_tx, "fduc", "enabled", "fduc_enabled"),
]


@pytest.mark.parametrize("device_type,stage,field,attribute", DATAPATH_CASES)
def test_datapath_get_config_returns_independent_snapshot(
    device_type, stage, field, attribute
):
    """Mutating a returned configuration must not alter the converter datapath."""
    device = device_type(solver="gekko")
    expected = list(getattr(device.datapath, attribute))

    config = device.datapath.get_config()
    config[stage][field][0] = "changed"

    assert getattr(device.datapath, attribute) == expected


def test_datapath_snapshots_do_not_alias_each_other():
    """Separate snapshots must not share nested lists."""
    device = adijif.ad9084_rx(solver="gekko")

    first = device.datapath.get_config()
    second = device.datapath.get_config()
    first["cddc"]["decimations"][0] = 99

    assert second["cddc"]["decimations"][0] != 99


def _receive_only(part):
    """8.25 Gbps: 250 MSPS * 8 * 16 bits / 4 lanes * 66/64, ADC at 3 GHz."""
    system = adijif.system(part, "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.set_quick_configuration_mode("10.0", "jesd204c")
    system.converter.datapath.cddc_decimations = [3] * 4
    system.converter.datapath.fddc_decimations = [4] * 8
    system.converter.sample_clock = 250e6
    return system


@pytest.mark.parametrize("part", ["ad9081_rx", "ad9082_rx", "ad9209_rx"])
def test_the_solution_of_a_receiver_alone_has_its_datapath(part):
    """As the one of a transceiver has it for each of its sides."""
    skip_solver("CPLEX")
    system = _receive_only(part)
    config = system.solve()
    found = config[f"datapath_{system.converter.name}"]
    assert found["cddc"]["decimations"] == [3] * 4
    assert found["fddc"]["decimations"] == [4] * 8


@pytest.mark.parametrize("part", ["ad9081_tx", "ad9082_tx"])
def test_the_solution_of_a_transmitter_alone_has_its_datapath(part):
    """250 MSPS * 6 * 4 is a DAC clock of 6 GHz."""
    skip_solver("CPLEX")
    system = adijif.system(part, "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.set_quick_configuration_mode("9", "jesd204c")
    system.converter.sample_clock = 250e6
    config = system.solve()
    found = config["datapath_AD9081_TX"]
    assert found["cduc"]["interpolation"] == 6
    assert found["fduc"]["interpolation"] == 4


def test_a_solution_has_no_datapath_of_a_part_that_states_none():
    """The AD9680 has no model of its data path."""
    skip_solver("CPLEX")
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.converter.sample_clock = 1e9
    system.converter.set_quick_configuration_mode(str(0x88))
    assert not [key for key in system.solve() if key.startswith("datapath")]


@pytest.mark.parametrize(
    "part, coarse, fine",
    [
        # The parts as they start: 2.5 GSPS * 4 * 2 is an ADC clock of 20 GHz
        ("ad9084_rx", {"decimations": [4] * 4}, {"decimations": [2] * 8}),
        ("ad9088_rx", {"decimations": [4] * 8}, {"decimations": [2] * 16}),
        # 1.25 GSPS * 4 * 4 is a DAC clock of 20 GHz
        ("ad9084_tx", {"interpolation": 4}, {"interpolation": 4}),
    ],
)
def test_the_solution_of_one_side_of_an_apollo_has_its_datapath(
    part, coarse, fine
):
    """As the one of the combined part has it for each of its sides."""
    skip_solver("CPLEX")
    system = adijif.system(part, "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("vck190")
    system.fpga.ref_clock_constraint = "Unconstrained"
    side = system.converter
    side.clocking_option = "direct"
    system.add_pll_inline("adf4382", 125e6, side)
    if part == "ad9084_tx":
        side.set_quick_configuration_mode("26", "jesd204c")
        side.sample_clock = 1.25e9
        side.datapath.cduc_interpolation = 4
        side.datapath.fduc_interpolation = 4
        side.datapath.fduc_enabled = [True] * 8
    found = system.solve()[f"datapath_{side.name}"]
    names = ("cduc", "fduc") if part == "ad9084_tx" else ("cddc", "fddc")
    for name, expected in zip(names, (coarse, fine), strict=True):
        assert {key: found[name][key] for key in expected} == expected
