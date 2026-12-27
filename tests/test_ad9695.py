"""The AD9695: two ADCs with the clocks of an AD9680 and faster lanes.

Numbers of the data sheet, Rev. C: Table 5 for the clocks and the lane
rate, Table 35 for the output configurations with N' = 16, and register
0x0201 for the decimation.
"""

import pytest

import adijif
from adijif.converters import supported_parts
from adijif.freqplan.parts import ADAPTERS

from .common import skip_solver

# M, L, F, S, HD: the rows of Table 35
TABLE_35 = {
    (1, 1, 2, 1, 0),
    (1, 1, 4, 2, 0),
    (1, 2, 1, 1, 1),
    (1, 2, 2, 2, 0),
    (1, 4, 1, 2, 1),
    (1, 4, 2, 4, 0),
    (2, 1, 4, 1, 0),
    (2, 1, 8, 2, 0),
    (2, 2, 2, 1, 0),
    (2, 2, 4, 2, 0),
    (2, 4, 1, 1, 1),
    (2, 4, 2, 2, 0),
    (4, 1, 8, 1, 0),
    (4, 2, 4, 1, 0),
    (4, 2, 8, 2, 0),
    (4, 4, 2, 1, 0),
    (4, 4, 4, 2, 0),
    (8, 1, 16, 1, 0),
    (8, 2, 8, 1, 0),
    (8, 4, 4, 1, 0),
    (8, 4, 8, 2, 0),
}


def part(mode="M2L4Np16S1", rate=1.3e9, decimation=1, **settings):
    device = adijif.ad9695()
    device.set_quick_configuration_mode(mode)
    device.sample_clock = rate
    device.decimation = decimation
    for name, value in settings.items():
        setattr(device, name, value)
    return device


def bench(solver="CPLEX", carrier="zcu102", clock="hmc7044", **settings):
    skip_solver(solver)
    system = adijif.system("ad9695", clock, "xilinx", 125e6, solver=solver)
    system.fpga.setup_by_dev_kit_name(carrier)
    for name, value in settings.items():
        setattr(system.converter, name, value)
    return system


def test_the_part_is_registered():
    assert adijif.AD9695 is adijif.ad9695
    assert "ad9695" in supported_parts
    assert isinstance(
        adijif.system("ad9695", "hmc7044", "xilinx", 125e6).converter,
        adijif.ad9695,
    )
    # The frequency planner has no model of it
    assert "ad9695" not in ADAPTERS


def test_the_defaults_are_the_full_bandwidth_example():
    # Page 79: two 14-bit converters at 1300 MSPS, L 4, F 1, K 32, 13 Gbps
    device = adijif.ad9695()
    device.validate_config()
    assert (device.M, device.L, device.F, device.S) == (2, 4, 1, 1)
    assert (device.K, device.N, device.Np, device.CS) == (32, 14, 16, 0)
    assert device.HD == 1
    assert device.sample_clock == 1.3e9
    assert device.bit_clock == 13e9
    assert device.multiframe_clock == 40.625e6


def test_the_example_with_two_ddcs():
    # Page 80: 1300 MSPS over 4 is 325 MSPS, 6.5 Gbps on 4 lanes and 13 Gbps
    # on 2
    for mode, rate in (("M4L4Np16S2", 6.5e9), ("M4L2Np16S1", 13e9)):
        device = part(mode, 325e6, 4)
        device.validate_config()
        assert (device.F, device.bit_clock) == (4, rate)


def test_the_modes_are_those_of_table_35():
    modes = adijif.ad9695.quick_configuration_modes["jesd204b"]
    assert len(modes) == 21
    columns = ("M", "L", "F", "S", "HD")
    assert {tuple(m[c] for c in columns) for m in modes.values()} == TABLE_35
    for name, mode in modes.items():
        # Octets per frame and lane
        assert mode["M"] * mode["S"] * mode["Np"] == 8 * mode["L"] * mode["F"]
        assert name == f"M{mode['M']}L{mode['L']}Np16S{mode['S']}"
        # HD is for a sample that does not fit in the octets of a lane
        assert mode["HD"] == (mode["F"] == 1)


def test_the_keys_of_the_ad9680_are_not_settings_of_the_ad9695():
    with pytest.raises(Exception, match="Mode 136 not among"):
        adijif.ad9695().set_quick_configuration_mode(str(0x88))
    assert adijif.ad9680()._check_valid_jesd_mode() == str(0x88)


@pytest.mark.parametrize(
    "F, valid, invalid",
    [
        (1, [20, 24, 28, 32], [4, 16]),
        (2, [12, 16, 32], [4, 8]),
        (4, [8, 12, 32], [4]),
        (8, [4, 8, 32], []),
    ],
)
def test_the_frames_of_a_multiframe(F, valid, invalid):
    # Note 4 of Table 35
    mode, rate, decimation = {
        1: ("M2L4Np16S1", 1.3e9, 1),
        2: ("M2L2Np16S1", 650e6, 2),
        4: ("M2L1Np16S1", 325e6, 4),
        8: ("M4L1Np16S1", 162.5e6, 8),
    }[F]
    device = part(mode, rate, decimation)
    assert device.F == F
    for value in valid:
        device.K = value
        device.validate_config()
    for value in invalid:
        device.K = value
        with pytest.raises(AssertionError, match="Invalid K"):
            device.validate_config()


def test_the_resolution_goes_from_8_to_16_bits():
    device = adijif.ad9695()
    for bits in (8, 14, 16):
        device.N = bits
        device.validate_config()
    for bits in (7, 17):
        with pytest.raises(Exception, match="N not in range"):
            device.N = bits
    # Tables 36 and 37 are not in the model
    with pytest.raises(Exception, match="Np not in range"):
        device.Np = 12


def test_the_lanes_go_from_1_6875_to_16_gbps():
    # M 2 needs 40 bits per sample of the link: 20 on each of 2 lanes, 10 on
    # each of 4
    part("M2L2Np16S1", 800e6).validate_config()
    with pytest.raises(Exception, match=r"too high.*limit: 16000000000"):
        part("M2L2Np16S1", 800.1e6).validate_config()
    part("M2L4Np16S1", 168.75e6, 8).validate_config()
    with pytest.raises(Exception, match="too slow"):
        part("M2L4Np16S1", 168.7e6, 8).validate_config()


def test_the_adc_clock_goes_from_240_mhz_to_1_4_ghz():
    part(rate=240e6).validate_config()
    part(rate=1.4e9).validate_config()
    with pytest.raises(Exception, match="too fast"):
        part(rate=1.401e9).validate_config()
    with pytest.raises(Exception, match="too slow"):
        part(rate=239e6).validate_config()
    # The limits are those of the ADC and not of the link
    part("M2L1Np16S1", 1.4e9 / 16, 16).validate_config()


@pytest.mark.parametrize(
    "mode, rate, valid, invalid",
    [
        # 6.5 Gbps and 13 Gbps
        ("M4L4Np16S1", 325e6, 4, None),
        ("M2L4Np16S1", 1.3e9, 1, None),
        # I and Q of four DDCs: 13 Gbps, and 10.4 Gbps from 1.3 GHz
        ("M8L4Np16S1", 325e6, 4, 1),
        ("M8L4Np16S1", 260e6, 4, 5),
        # At 3.375 Gbps and at 6.75 Gbps the faster range counts
        ("M2L1Np16S1", 84.375e6, 5, None),
        ("M2L1Np16S1", 84.3e6, 4, 5),
        ("M2L1Np16S1", 168.75e6, 3, None),
        ("M2L1Np16S1", 168e6, 2, 3),
        # A rate in thirds of a hertz: 3.4666 Gbps
        ("M2L1Np16S1", 1.3e9 / 15, 15, 3),
    ],
)
def test_the_decimation_goes_with_the_lane_rate(mode, rate, valid, invalid):
    part(mode, rate, valid).validate_config()
    if invalid:
        with pytest.raises(ValueError, match=f"no decimation of {invalid} for"):
            part(mode, rate, invalid).validate_config()


def test_the_input_clock_and_its_divider():
    # Table 5: up to 2.8 GHz. Register 0x0108: 1, 2 and 4
    assert adijif.ad9695().device_clock_available() == [1.3e9, 2.6e9]
    assert part(rate=700e6).device_clock_available() == [700e6, 1.4e9, 2.8e9]


def test_the_sysref_is_the_lmfc_over_any_whole_number():
    # "The period of the SYSREF signal must be an integer multiple of the
    # LMFC". The AD9680 has squares in the model
    assert adijif.ad9695().sysref_ratios == tuple(range(1, 21))
    system = bench(sysref_ratios=7)
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["AD9695_sysref"]["rate"] == pytest.approx(
        1.3e9 / 32 / 7, rel=1e-12
    )


def test_the_clocks_of_a_system():
    system = bench()
    config = system.solve()
    outputs = config["clock"]["output_clocks"]
    assert set(outputs) == {
        "AD9695_ref_clk",
        "AD9695_sysref",
        "zcu102_AD9695_ref_clk",
        "zcu102_AD9695_device_clk",
    }
    assert outputs["AD9695_ref_clk"]["rate"] == 1.3e9
    assert outputs["zcu102_AD9695_device_clk"]["rate"] == 325e6
    assert config["jesd_AD9695"]["bit_clock"] == 13e9
    assert config["jesd_AD9695"]["jesd_mode"] == "M2L4Np16S1"
    names = [v.name for v in system.model.get_all_variables()]
    assert "AD9695_lmfc_divisor_sysref" in names
    assert not any("AD9680" in name for name in names if name)


def test_the_transceivers_of_a_zc706_are_too_slow():
    # GTXE2 at 13 Gbps: 12.5 Gbps is what the fastest speed grade has
    with pytest.raises(Exception, match="(?i)lane rate|no solution|infeasible"):
        bench(carrier="zc706").solve()


def test_the_clocks_on_gekko():
    device = adijif.ad9695(solver="gekko")
    clock, sysref = device.get_required_clocks()
    assert clock == 1.3e9
    assert sysref is not None


def test_the_names_follow_the_part():
    device = adijif.ad9695()
    assert device.get_required_clock_names() == [
        "AD9695_ref_clk",
        "AD9695_sysref",
    ]
    assert adijif.ad9680().get_required_clock_names() == [
        "AD9680_ref_clk",
        "AD9680_sysref",
    ]


@pytest.mark.drawing
@pytest.mark.parametrize("name", ["ad9680", "ad9695"])
@pytest.mark.parametrize("renamed", [False, True])
def test_the_system_is_drawn(name, renamed):
    skip_solver("CPLEX")
    system = adijif.system(name, "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("vcu118")
    if renamed:
        system.converter.name = "FRONT_END"
    drawing = system.draw(system.solve())
    assert system.converter.name in drawing
    other = {"ad9680": "AD9695", "ad9695": "AD9680"}[name]
    assert other not in drawing


def test_the_export_names_the_part():
    system = bench()
    contract = adijif.JifDtContract.from_system_solution(system, system.solve())
    (link,) = contract.to_dict()["jesd_links"]
    assert "AD9695" in str(link)
