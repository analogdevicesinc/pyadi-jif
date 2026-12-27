"""K, N and HD of the AD9084 and the AD9088.

The spreadsheet of the modes has none of the three. The expected values are
worked out here from the framing rules of JESD204, and are those of the
device profiles for the modes that have one.
"""

import pytest

import adijif
from adijif.converters.ad9084 import ad9084_rx, ad9084_tx, ad9088_rx, ad9088_tx
from adijif.converters.ad9084_util import (
    _load_rx_config_modes,
    _load_tx_config_modes,
)

from .common import skip_solver

_PARTS = (ad9084_rx, ad9084_tx, ad9088_rx, ad9088_tx)


@pytest.mark.parametrize(
    "part, mode, F, Np, K, HD",
    [
        # K = 256 * E / F. Profiles of the release: modes 47, 26, 4 and 48
        (ad9084_rx, "47", 1, 16, 256, 1),
        (ad9084_rx, "26", 2, 16, 128, 0),
        (ad9084_tx, "4", 8, 16, 32, 0),
        # E = 3. Two samples of 12 bits are three octets, but one lane has
        # both, so none is split
        (ad9084_rx, "48", 3, 12, 256, 0),
        # examples/triton
        (ad9084_rx, "11", 4, 16, 64, 0),
        # No profile: one sample in one octet, and 16 bits of 12 bit samples
        (ad9084_rx, "49", 1, 8, 256, 0),
        (ad9084_rx, "36", 2, 12, 128, 1),
        (ad9088_rx, "0", 32, 16, 8, 0),
    ],
)
def test_defaults_of_a_204c_mode(part, mode, F, Np, K, HD):
    device = part(solver="CPLEX")
    device.set_quick_configuration_mode(mode, "jesd204c")
    found = {k: getattr(device, k) for k in ("F", "Np", "K", "N", "HD")}
    assert found == {"F": F, "Np": Np, "K": K, "N": Np, "HD": HD}


def _set_mode(device, mode, jesd_class):
    """Set a mode, at the rate that makes 8.25 Gbps or 8 Gbps lanes."""
    device.set_quick_configuration_mode(mode, jesd_class)
    bits = device.M * device.Np * (5 / 4 if jesd_class == "jesd204b" else 1)
    device.sample_clock = 8e9 * device.L / bits


@pytest.mark.parametrize("part", _PARTS)
@pytest.mark.parametrize("jesd_class", ["jesd204b", "jesd204c"])
def test_every_mode_can_be_set_and_has_a_whole_multiframe(part, jesd_class):
    device = part(solver="CPLEX")
    modes = part.quick_configuration_modes[jesd_class]
    assert modes
    for mode, row in modes.items():
        _set_mode(device, mode, jesd_class)
        assert device._check_valid_jesd_mode() == mode
        octets = row["K"] * row["F"]
        if jesd_class == "jesd204c":
            # The fewest whole multiblocks that hold whole frames
            assert octets in (256, 768), mode
            assert octets == 256 or row["F"] % 3 == 0, mode
        else:
            assert row["K"] == 32 and 17 <= octets <= 1024, mode
        assert row["N"] == row["Np"]
        # A lane has 8 * F bits of a frame. Whole samples are not split
        assert row["HD"] == (0 if 8 * row["F"] % row["Np"] == 0 else 1), mode


def test_lemc_is_the_one_of_the_link_core():
    # drivers/jesd204/jesd204-core.c: lane rate / (66 * 32 * E)
    for mode, rate, lane_rate, E in (
        ("26", 1.25e9, 20.625e9, 1),
        ("4", 312.5e6, 20.625e9, 1),
        ("48", 2.7e9, 16.70625e9, 3),
    ):
        rx = ad9084_rx(solver="CPLEX")
        rx.sample_clock = rate
        rx.set_quick_configuration_mode(mode, "jesd204c")
        assert rx.bit_clock == pytest.approx(lane_rate)
        lemc = lane_rate / (66 * 32 * E)
        assert rx.multiframe_clock == pytest.approx(lemc)


def test_k_n_and_hd_are_not_part_of_the_mode():
    rx = ad9084_rx(solver="CPLEX")
    _set_mode(rx, "26", "jesd204c")
    # Two multiblocks to a multiframe, and 12 bit samples with tail bits
    rx.K, rx.N, rx.HD = 256, 12, 1
    assert rx._check_valid_jesd_mode() == "26"


def test_a_k_that_does_not_fill_multiblocks_is_refused():
    rx = ad9084_rx(solver="CPLEX")
    _set_mode(rx, "26", "jesd204c")
    rx.K = 64
    with pytest.raises(ValueError, match="128 octets.*multiple of 128"):
        rx.validate_config()
    _set_mode(rx, "26", "jesd204b")
    assert rx.K == 32
    rx.K = 8
    with pytest.raises(ValueError, match="K=8 with F=2 is no multiframe"):
        rx.validate_config()
    rx.K = 64
    with pytest.raises(ValueError, match="32 frames at most"):
        rx.validate_config()


def test_a_mode_table_belongs_to_its_caller():
    for load in (_load_rx_config_modes, _load_tx_config_modes):
        first = load("AD9084")
        first["jesd204c"]["47"]["K"] = 1
        del first["jesd204b"]["47"]
        first["jesd204c"]["mine"] = {}
        for again in (load("AD9084"), load("AD9088")):
            assert again["jesd204c"]["47"]["K"] == 256
            assert "47" in again["jesd204b"]
            assert "mine" not in again["jesd204c"]
        assert ad9084_rx.quick_configuration_modes["jesd204c"]["47"]["K"] == 256


def _system(part="ad9084_rx"):
    system = adijif.system(part, "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("vck190")
    return system


def test_a_framing_changed_after_a_solve_is_solved():
    skip_solver("CPLEX")
    system = _system()
    system.converter.set_quick_configuration_mode("47", "jesd204c")
    system.converter.clocking_option = "direct"
    system.add_pll_inline("adf4382", 125e6, system.converter)
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)

    def lemc_and_sysref():
        config = system.solve()
        sysref = config["clock_ext_pll_sysref_adf4030"]["output_clocks"]
        lemc = config["jesd_AD9084_RX"]["multiframe_clock"]
        return lemc, sysref["AD9084_RX_sysref"]["rate"]

    # 2.5 GSPS / 256
    lemc, sysref = lemc_and_sysref()
    assert lemc == 9_765_625
    assert lemc % sysref == 0
    # Mode 26 has half the lanes and K = 128. At half the rate the lanes and
    # the LEMC are the same
    system.converter.set_quick_configuration_mode("26", "jesd204c")
    system.converter.sample_clock = 1.25e9
    system.converter.datapath.fddc_decimations = [4] * 8
    lemc, sysref = lemc_and_sysref()
    assert lemc == 9_765_625
    assert lemc % sysref == 0
    system.converter.K = 256
    lemc, sysref = lemc_and_sysref()
    assert lemc == 4_882_812.5
    assert lemc % sysref == 0


def test_the_signature_of_the_combined_part_has_both_links():
    part = adijif.ad9084(solver="CPLEX")
    seen = {part._configuration_signature()}
    part.adc.K = 128
    seen.add(part._configuration_signature())
    part.dac.K = 128
    seen.add(part._configuration_signature())
    part.dac.datapath.cduc_interpolation = 2
    seen.add(part._configuration_signature())
    assert len(seen) == 4
