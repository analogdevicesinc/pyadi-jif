# flake8: noqa
import pprint

import pytest

import adijif

from .common import skip_solver


@pytest.mark.parametrize(
    "attr", ["data_path_width", "K", "F", "L", "M", "N", "Np"]
)
def test_jesd_ints(attr):
    with pytest.raises(Exception, match=f"{attr} must be an integer"):
        cnv = adijif.ad9680()
        setattr(cnv, attr, 0.5)


@pytest.mark.parametrize("attr", ["K", "F", "L", "M", "N", "Np"])
def test_jesd_oor(attr):
    with pytest.raises(Exception, match=f"{attr} not in range for device"):
        cnv = adijif.ad9680()
        setattr(cnv, attr, 1024)


def test_jesd_hd_parameter():
    """Test HD (high density) parameter."""
    cnv = adijif.ad9680()

    # Test setting HD
    cnv.HD = 1
    assert cnv.HD == 1

    cnv.HD = 0
    assert cnv.HD == 0


def test_jesd_cs_parameter():
    """Test CS (control bits) parameter."""
    cnv = adijif.ad9680()

    # Test setting CS
    cnv.CS = 0
    assert cnv.CS == 0


def test_jesd_s_parameter():
    """Test S (samples per converter per frame) parameter."""
    cnv = adijif.ad9680()

    # Test setting S
    cnv.S = 1
    assert cnv.S == 1


def test_jesd_jesd_class():
    """Test jesd_class property."""
    cnv = adijif.ad9680()

    # Test setting jesd_class
    cnv.jesd_class = "jesd204b"
    assert cnv.jesd_class == "jesd204b"

    # cnv.jesd_class = "jesd204c"
    # assert cnv.jesd_class == "jesd204c"


def test_jesd_multiframe_clock():
    """Test multiframe_clock calculation."""
    cnv = adijif.ad9680()

    cnv.sample_clock = 1e9
    cnv.decimation = 1
    cnv.set_quick_configuration_mode(str(0x88), "jesd204b")

    # Multiframe clock should be calculated
    mfc = cnv.multiframe_clock
    assert mfc > 0
    assert isinstance(mfc, (int, float))


def test_jesd_bit_clock():
    """Test bit_clock calculation."""
    cnv = adijif.ad9680()

    cnv.sample_clock = 1e9
    cnv.decimation = 1
    cnv.set_quick_configuration_mode(str(0x88), "jesd204b")

    # Bit clock should be calculated
    bc = cnv.bit_clock
    assert bc > 0
    assert isinstance(bc, (int, float))


def test_jesd_sample_clock():
    """Test sample_clock calculation."""
    cnv = adijif.ad9680()

    cnv.sample_clock = 1e9
    assert cnv.sample_clock == 1e9


def test_jesd_device_clock():
    """Test device_clock calculation."""
    cnv = adijif.ad9680()

    cnv.sample_clock = 1e9
    cnv.decimation = 1
    cnv.set_quick_configuration_mode(str(0x88), "jesd204b")

    # Device clock should be calculated
    dc = cnv.device_clock
    assert dc > 0


def test_jesd_lane_rate():
    """Test lane_rate calculation."""
    cnv = adijif.ad9680()

    cnv.sample_clock = 1e9
    cnv.decimation = 1
    cnv.set_quick_configuration_mode(str(0x88), "jesd204b")

    # Lane rate should be calculated
    lr = cnv.bit_clock
    assert lr > 0


def _slow_ad9081_rx():
    """5.98125 Gbps: 2.9 GHz / 48 * 8 * 12 bits * 66 / 64 on one lane."""
    link = adijif.ad9081_rx()
    link.set_quick_configuration_mode("1.0", "jesd204c")
    link.datapath.cddc_decimations = [6] * 4
    link.datapath.fddc_decimations = [8] * 8
    link.sample_clock = 2.9e9 / 48
    return link


def test_the_lowest_lane_rate_can_be_lowered_for_one_object():
    """The limits of a part are one dict on its class."""
    link, other = _slow_ad9081_rx(), _slow_ad9081_rx()
    with pytest.raises(AssertionError, match="bit clock too slow"):
        link.validate_config()

    link.bit_clock_min = 5.98125e9

    link.validate_config()
    assert link.bit_clock_min == 5.98125e9
    for part in (other, adijif.ad9081_rx, adijif.ad9081_tx, adijif.ad9082_rx):
        assert part.bit_clock_min_available == {
            "jesd204b": 1.5e9,
            "jesd204c": 6e9,
        }
    with pytest.raises(AssertionError, match="bit clock too slow"):
        other.validate_config()


def test_a_lowest_lane_rate_is_that_of_the_class_in_use():
    link = _slow_ad9081_rx()
    link.bit_clock_min = 5.98125e9
    link.jesd_class = "jesd204b"
    assert link.bit_clock_min == 1.5e9
    link.jesd_class = "jesd204c"
    assert link.bit_clock_min == 5.98125e9


@pytest.mark.parametrize("value", [0, -1, "5e9", None, True, 24.76e9])
def test_a_lowest_lane_rate_is_a_rate_up_to_the_highest(value):
    link = _slow_ad9081_rx()
    with pytest.raises(ValueError, match="up to 24750000000.0 bps"):
        link.bit_clock_min = value
    assert link.bit_clock_min == 6e9


@pytest.mark.parametrize(
    "part, links",
    [
        ("ad9081", ["adc (AD9081_RX)", "dac (AD9081_TX)"]),
        ("ad9084", ["adc (AD9084_RX)", "dac (AD9084_TX)"]),
        ("ad9371", ["adc (", "obs (", "dac ("]),
        ("adrv9009", ["adc (", "dac ("]),
        ("adrv9042", ["framer0 (", "deframer0 ("]),
    ],
)
def test_a_part_with_several_links_has_no_lowest_lane_rate(part, links):
    # It was taken and no link followed it
    device = getattr(adijif, part)()
    before = [
        getattr(device, link).bit_clock_min for link in device.nested_links
    ]
    with pytest.raises(ValueError, match="several links") as error:
        device.bit_clock_min = 1.23e9
    assert all(link in str(error.value) for link in links)
    assert before == [
        getattr(device, link).bit_clock_min for link in device.nested_links
    ]


def test_a_lowest_lane_rate_set_after_a_solve_is_checked():
    skip_solver("CPLEX")
    system = adijif.system("ad9081_rx", "hmc7044", "xilinx", 100e6)
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    link = system.converter
    link.set_quick_configuration_mode("10.0", "jesd204c")
    link.datapath.cddc_decimations = [4] * 4
    link.sample_clock = 250e6
    assert system.solve()["jesd_AD9081_RX"]["bit_clock"] == 8.25e9

    link.bit_clock_min = 9e9

    with pytest.raises(AssertionError, match="bit clock too slow"):
        system.solve()
