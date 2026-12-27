"""The AD9209: four ADCs of an AD9081, and no transmit side.

Data sheet Rev. 0: ADCs up to 4 GSPS (table 6), JESD204B lanes up to 15.5
Gbps and JESD204C lanes of 6 to 24.75 Gbps (table 7), and an on-chip PLL with
the dividers of the AD9081 (table 5).
"""

import pytest

import adijif
from adijif.converters import supported_parts

from .common import skip_solver


def vck190(**settings):
    """AD9209-FMCA-EBZ: 4 ADCs at 4 GSPS over 8 lanes of 24.75 Gbps."""
    skip_solver("CPLEX")
    system = adijif.system("ad9209", "hmc7044", "xilinx", 100e6)
    system.fpga.setup_by_dev_kit_name("vck190")
    part = system.converter
    part.set_quick_configuration_mode("27.0", "jesd204c")
    part.datapath.cddc_decimations = [1] * 4
    part.datapath.fddc_decimations = [1] * 8
    part.sample_clock = 4e9
    for name, value in settings.items():
        setattr(part, name, value)
    return system


def test_the_part_is_one_link_with_two_names():
    assert adijif.ad9209 is adijif.ad9209_rx
    assert adijif.AD9209 is adijif.AD9209_RX is adijif.ad9209_rx
    assert "ad9209_rx" in supported_parts
    part = adijif.ad9209()
    assert part.name == "AD9209"
    assert part.converter_type == "adc"
    assert part.nested_links == []
    assert part.get_required_clock_names() == [
        "ad9209_ref_clk",
        "ad9209_sysref",
    ]


def test_the_defaults_are_a_valid_configuration():
    part = adijif.ad9209_rx()
    part.validate_config()
    part.clocking_option = "integrated_pll"
    skip_solver("CPLEX")
    part.get_required_clocks()
    assert part.model.solve(LogVerbosity="Quiet").is_solution()


def test_the_adcs_end_at_4_gsps():
    part = adijif.ad9209_rx()
    part.set_quick_configuration_mode("19.01", "jesd204c")
    part.datapath.cddc_decimations = [1] * 4
    part.datapath.fddc_decimations = [1] * 8
    part.sample_clock = 4e9
    part.validate_config()
    part.sample_clock = 4.1e9
    with pytest.raises(AssertionError, match="sample clock too fast"):
        part.validate_config()


def test_the_solution_of_the_evaluation_board():
    # 4 GSPS * 4 * 12 bits * 66 / 64 / 8 lanes = 24.75 Gbps. The PLL runs at
    # 3 * 4 GHz = 375 MHz * 32, which only 8 * 4 makes
    config = vck190(l=3, r=1).solve({"AD9209_ref_clk": 375e6})
    assert config["jesd_AD9209"]["bit_clock"] == 24.75e9
    assert config["converter_AD9209"] == {
        "clocking_option": "integrated_pll",
        "pll_config": {"m_vco": 8, "n_vco": 4, "r": 1, "d": 1},
        "l": 3,
    }
    assert config["datapath_AD9209"]["cddc"]["decimations"] == [1] * 4


def test_the_system_is_drawn_with_the_name_of_the_part():
    system = vck190()
    drawing = system.draw(system.solve())
    assert "AD9209" in drawing
    assert "AD9081" not in drawing


def test_the_export_names_the_part():
    system = vck190()
    contract = adijif.JifDtContract.from_system_solution(system, system.solve())
    (link,) = contract.to_dict()["jesd_links"]
    assert "AD9209" in str(link)
