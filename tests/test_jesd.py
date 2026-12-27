# flake8: noqa
import math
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


# -- the highest lane rate of a part ---------------------------------------


class _FastAdc(adijif.ad9680):
    """A JESD204B part that goes up to 16 Gbps. Four lanes, two converters
    and 16 bits make a lane rate of ten times the sample rate."""

    bit_clock_max_available = {"jesd204b": 16e9}
    converter_clock_max = sample_clock_max = 1.7e9


def _at(part, rate):
    part.sample_clock = rate
    return part


@pytest.mark.parametrize("rate", [1.3e9, 1.6e9, math.nextafter(1.6e9, 2e9)])
def test_a_jesd204b_link_runs_up_to_the_limit_of_its_part(rate):
    link = _at(_FastAdc(), rate)
    link.validate_config()
    assert link.get_jesd_config()["bit_clock"] == pytest.approx(10 * rate)


@pytest.mark.parametrize(
    "link, rate, limit",
    [
        # 10 bits on the lane per sample. A third of a hertz is above
        (_FastAdc(), 1.6e9 + 1 / 3 * 10, "JESD204B .limit: 16000000000"),
        (adijif.ad9680(), 1.2501e9, "JESD204B .limit: 12500000000"),
        # Two times 16 bits on four lanes: 8.25 bits per sample
        (adijif.ad9081_rx(), 3.01e9, "JESD204C .limit: 24750000000"),
        (adijif.ad9084_rx(), 3.42e9, "JESD204C .limit: 28210000000"),
    ],
)
def test_a_lane_rate_above_the_limit_of_the_part_is_refused(link, rate, limit):
    if "jesd204c" in link.available_jesd_modes:
        mode = next(
            name
            for name, mode in link.quick_configuration_modes["jesd204c"].items()
            if (mode["M"], mode["L"], mode["Np"]) == (2, 4, 16)
        )
        link.set_quick_configuration_mode(mode, "jesd204c")
    _at(link, rate)
    for check in (link._check_valid_jesd_mode, link.get_jesd_config):
        with pytest.raises(Exception, match=f"too high for {limit}"):
            check()


def test_a_rate_a_float_step_below_the_minimum_is_at_it():
    link = adijif.ad9680()
    # One converter on one lane: 20 bits per sample
    link.set_quick_configuration_mode("1")
    link.sample_clock = math.nextafter(312.5e6, 0)
    link.validate_config()
    # The ADC clock of 300 MHz
    link.bit_clock_min = 5e9
    link.sample_clock = math.nextafter(300e6, 0)
    link.validate_config()
