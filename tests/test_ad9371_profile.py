from __future__ import annotations

from pathlib import Path

import pytest

import adijif
from adijif.converters.ad9371_util import parse_ad9371_profile

from .common import skip_solver

PROFILES = Path(__file__).parent / "ad9371_profiles"
RX_JESD = {"M": 4, "L": 2, "S": 1, "Np": 16}
OBS_JESD = {"M": 2, "L": 2, "S": 1, "Np": 16}
TX_JESD = {"M": 4, "L": 4, "S": 1, "Np": 16}

EXPECTED = {
    "profile_TxBW100_ORxBW100_RxBW100.txt": (122_880_000, 10, 122_880_000, 4),
    "profile_TxBW100_ORxBW100_RxBW20.txt": (30_720_000, 40, 122_880_000, 4),
    "profile_TxBW100_ORxBW100_RxBW50.txt": (61_440_000, 20, 122_880_000, 4),
    "profile_TxBW200_ORxBW200_RxBW100.txt": (122_880_000, 10, 245_760_000, 2),
    "profile_TxBW50_ORxBW50_RxBW25.txt": (30_720_000, 40, 61_440_000, 8),
    "profile_TxBW50_ORxBW50_RxBW50.txt": (61_440_000, 20, 61_440_000, 8),
}


@pytest.mark.parametrize(("filename", "expected"), EXPECTED.items())
def test_parse_and_apply_canonical_ad9371_profiles(filename, expected):
    path = PROFILES / filename
    parsed = parse_ad9371_profile(path)
    assert parsed["profile"]["device"] == "AD9371"
    assert parsed["clocks"]["deviceClock_kHz"] == 122_880
    assert all(parsed[name] for name in ("rx", "obs", "tx"))

    model = adijif.ad9371()
    model.apply_profile_settings(
        str(path), rx_jesd=RX_JESD, tx_jesd=TX_JESD, obs_jesd=OBS_JESD
    )
    rx_rate, decimation, tx_rate, interpolation = expected
    assert model.adc.sample_clock == rx_rate
    assert model.adc.decimation == decimation
    assert model.dac.sample_clock == tx_rate
    assert model.dac.interpolation == interpolation
    assert model.obs.sample_clock == int(parsed["obs"]["iqRate_kHz"] * 1000)
    assert model.obs.decimation == int(
        parsed["obs"]["rxFirDecimation"]
        * parsed["obs"]["rxDec5Decimation"]
        * parsed["obs"]["rhb1Decimation"]
    )
    assert model.profile_device_clock == 122_880_000
    assert (
        model.adc.M,
        model.adc.L,
        model.adc.N,
        model.adc.Np,
        model.adc.CS,
    ) == (
        4,
        2,
        14,
        16,
        2,
    )
    assert (
        model.obs.M,
        model.obs.L,
        model.obs.N,
        model.obs.Np,
        model.obs.CS,
    ) == (
        2,
        2,
        14,
        16,
        2,
    )
    assert (
        model.dac.M,
        model.dac.L,
        model.dac.N,
        model.dac.Np,
        model.dac.CS,
    ) == (
        4,
        4,
        14,
        16,
        2,
    )
    model.adc.validate_config()
    model.obs.validate_config()
    model.dac.validate_config()


def test_ad9371_public_registration():
    assert adijif.AD9371 is adijif.ad9371
    assert adijif.AD9371_OBS is adijif.ad9371_obs
    assert adijif.AD9371_RX is adijif.ad9371_rx
    assert adijif.AD9371_TX is adijif.ad9371_tx
    assert (
        adijif.registry.get_component_class("converter", "ad9371")
        is adijif.ad9371
    )


def test_ad9371_profile_rejects_wrong_device(tmp_path):
    profile = tmp_path / "not-ad9371.txt"
    profile.write_text("<profile ADRV9009 version=0 name=test></profile>")
    with pytest.raises(ValueError, match="Not an AD9371 profile"):
        parse_ad9371_profile(profile)


def test_ad9371_profile_rejects_missing_section(tmp_path):
    profile = tmp_path / "incomplete.txt"
    profile.write_text(
        "<profile AD9371 version=0 name=test>"
        "<clocks><deviceClock_kHz=122880></clocks>"
        "<rx><iqRate_kHz=122880></rx>"
        "<tx><iqRate_kHz=122880></tx>"
        "</profile>"
    )
    with pytest.raises(ValueError, match="obs"):
        parse_ad9371_profile(profile)


def test_ad9371_profile_rejects_wrong_version(tmp_path):
    source = PROFILES / "profile_TxBW200_ORxBW200_RxBW100.txt"
    profile = tmp_path / "version.txt"
    profile.write_text(source.read_text().replace("version=0", "version=1", 1))
    with pytest.raises(ValueError, match="Unsupported AD9371 profile version"):
        parse_ad9371_profile(profile)


def test_ad9371_profile_rejects_missing_scalar_without_mutation(tmp_path):
    source = PROFILES / "profile_TxBW200_ORxBW200_RxBW100.txt"
    profile = tmp_path / "missing-scalar.txt"
    profile.write_text(
        source.read_text().replace("<txFirInterpolation=1>\n", "", 1)
    )
    model = adijif.ad9371()
    before = (
        model.adc.sample_clock,
        model.obs.sample_clock,
        model.dac.sample_clock,
    )
    with pytest.raises(ValueError, match="txFirInterpolation"):
        model.apply_profile_settings(str(profile))
    assert (
        model.adc.sample_clock,
        model.obs.sample_clock,
        model.dac.sample_clock,
    ) == before


def test_ad9371_defaults_are_mykonos_not_talise():
    model = adijif.ad9371()
    assert model._nested == ["adc", "obs", "dac"]
    assert model.adc.decimation == 10
    assert model.obs.decimation == 10
    assert model.dac.interpolation == 4
    for path in model._get_converters():
        assert (path.N, path.Np, path.CS, path.S, path.K) == (14, 16, 2, 1, 32)
        assert path.bit_clock_min == 614_400_000
        assert path.bit_clock_max == 6_144_000_000


def test_ad9371_profile_solve():
    skip_solver("CPLEX")
    system = adijif.system("ad9371", "ad9528", "xilinx", 122_880_000)
    system.converter.apply_profile_settings(
        str(PROFILES / "profile_TxBW200_ORxBW200_RxBW100.txt"),
        rx_jesd=RX_JESD,
        tx_jesd=TX_JESD,
    )
    system.fpga.setup_by_dev_kit_name("zc706")
    system.fpga.force_qpll = True
    config = system.solve()
    clocks = config["clock"]["output_clocks"]
    assert clocks["AD9371_ref_clk"]["rate"] == 122_880_000
    assert clocks["adc_sysref"]["rate"] == clocks["obs_sysref"]["rate"]
    assert clocks["obs_sysref"]["rate"] == clocks["dac_sysref"]["rate"]
    assert system.converter.adc.bit_clock == 4_915_200_000
    assert system.converter.obs.bit_clock == 4_915_200_000
    assert system.converter.dac.bit_clock == 4_915_200_000


# Regression cases retained from the original AD9371 profile contribution.
PROFILE_RX100 = str(PROFILES / "profile_TxBW100_ORxBW100_RxBW100.txt")
PROFILE_RX20 = str(PROFILES / "profile_TxBW100_ORxBW100_RxBW20.txt")
PROFILE_TX50 = str(PROFILES / "profile_TxBW50_ORxBW50_RxBW25.txt")


def test_parse_profile_header():
    parsed = parse_ad9371_profile(PROFILE_RX100)
    assert parsed["profile"]["device"] == "AD9371"
    assert parsed["profile"]["version"] == 0
    assert "Rx 100" in parsed["profile"]["name"]


def test_parse_profile_sections_present():
    parsed = parse_ad9371_profile(PROFILE_RX100)
    for section in ("clocks", "rx", "obs", "tx"):
        assert section in parsed, f"missing section {section}"


def test_parse_profile_clocks():
    parsed = parse_ad9371_profile(PROFILE_RX100)
    clocks = parsed["clocks"]
    assert clocks["deviceClock_kHz"] == 122880
    assert clocks["clkPllVcoFreq_kHz"] == 9830400
    assert clocks["clkPllVcoDiv"] == 2
    assert clocks["clkPllHsDiv"] == 4


def test_parse_profile_skips_filter_blocks():
    """Filter coefficients and ADC profile arrays must not pollute the dict."""
    parsed = parse_ad9371_profile(PROFILE_RX100)
    for section in ("rx", "obs", "tx"):
        for key in parsed[section]:
            assert "filter" not in key.lower()
            assert "profile" not in key.lower()


def test_parse_profile_coerces_float():
    """dacDiv is 2.5 in the TX section — must round-trip as a float."""
    parsed = parse_ad9371_profile(PROFILE_RX100)
    assert isinstance(parsed["tx"]["dacDiv"], float)
    assert parsed["tx"]["dacDiv"] == 2.5


def test_parse_profile_file_input(tmp_path):
    """Copy TES text to a file before calling the public path-based parser."""
    profile = tmp_path / "profile.txt"
    profile.write_text(Path(PROFILE_RX100).read_text())
    parsed = parse_ad9371_profile(profile)
    assert parsed["profile"]["device"] == "AD9371"
    assert parsed["rx"]["iqRate_kHz"] == 122880


def test_parse_profile_rejects_missing_header(tmp_path):
    profile = tmp_path / "missing-header.txt"
    profile.write_text("not a profile")
    with pytest.raises(ValueError, match="Not an AD9371 profile"):
        parse_ad9371_profile(profile)


def test_apply_to_ad9371_rx():
    rx = adijif.ad9371_rx()
    rx.apply_profile_settings(PROFILE_RX100)
    assert rx.sample_clock == 122_880_000
    # rxFirDecimation=2 * rxDec5Decimation=5 * rhb1Decimation=1
    assert rx.decimation == 10


def test_apply_to_ad9371_tx():
    tx = adijif.ad9371_tx()
    tx.apply_profile_settings(PROFILE_RX100)
    assert tx.sample_clock == 122_880_000
    # txFirInterpolation=1 * thb1=2 * thb2=2 * txInputHb=1
    assert tx.interpolation == 4


def test_apply_low_rate_rx_profile():
    """RxBW20 profile drives RX at 30.72 MHz with decimation 40."""
    rx = adijif.ad9371_rx()
    rx.apply_profile_settings(PROFILE_RX20)
    assert rx.sample_clock == 30_720_000
    assert rx.decimation == 40


def test_apply_to_combined_ad9371():
    xc = adijif.ad9371()
    xc.apply_profile_settings(PROFILE_TX50)
    assert xc.adc.sample_clock == 30_720_000
    assert xc.adc.decimation == 40
    assert xc.dac.sample_clock == 61_440_000
    # txFirInterpolation=2 * thb1=2 * thb2=2 * txInputHb=1
    assert xc.dac.interpolation == 8


def test_solve_after_profile_apply():
    """After applying a profile, JESD mode + solve should succeed end-to-end."""
    skip_solver("CPLEX")
    sys = adijif.system(
        "ad9371_rx", "ad9528", "xilinx", 122.88e6, solver="CPLEX"
    )
    sys.converter.apply_profile_settings(PROFILE_RX100)
    # M=4, L=2, S=1, Np=16 keeps lane rate at 4.9152 GHz, under AD9371's cap
    sys.converter.apply_profile_settings(PROFILE_RX100, jesd=RX_JESD)
    sys.fpga.setup_by_dev_kit_name("zc706")
    sys.fpga.out_clk_select = "XCVR_REFCLK"
    sys.fpga.force_qpll = True
    sys.clock.d = list(range(1, 257))
    cfg = sys.solve()
    assert cfg["clock"]["r1"] == 1
    assert cfg["clock"]["n2"] == 6
