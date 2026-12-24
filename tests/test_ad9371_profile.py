from __future__ import annotations

from pathlib import Path

import pytest

import adijif
from adijif.converters.ad9371_util import (
    AD9371_OBS_MODES,
    ad9371_jesd_mode_combinations,
    ad9371_link_problems,
    parse_ad9371_profile,
)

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


def _ml(mode):
    return None if mode is None else (mode["M"], mode["L"])


def test_ad9371_observation_modes_are_one_channel_on_up_to_two_lanes():
    # MYKONOS_setupJesd204bObsRxFramer takes M=2 with L=1 or L=2 only.
    assert {_ml(m) for m in AD9371_OBS_MODES.values()} == {(2, 1), (2, 2)}
    model = adijif.ad9371()
    with pytest.raises(Exception, match="No JESD mode found"):
        model.apply_profile_settings(
            str(PROFILES / "profile_TxBW100_ORxBW100_RxBW100.txt"),
            rx_jesd=RX_JESD,
            tx_jesd=TX_JESD,
            obs_jesd={"M": 4, "L": 2, "S": 1, "Np": 16},
        )


def test_ad9371_mode_combinations_share_four_serializer_lanes():
    combinations = ad9371_jesd_mode_combinations()
    # RX M 2 or 4 on 1 or 2 lanes (4 lanes leave none for the observation
    # framer), observation RX M=2 on 1 or 2 lanes, TX M 2 or 4 on 1, 2 or 4.
    assert len(combinations) == 4 * 2 * 6
    assert all(c["rx"]["L"] + c["obs"]["L"] <= 4 for c in combinations)
    assert {"rx": (4, 2), "obs": (2, 2), "tx": (4, 4)} in [
        {k: _ml(v) for k, v in c.items()} for c in combinations
    ]
    assert all(
        c["rx"]["F"] == 2 * c["rx"]["M"] // c["rx"]["L"] for c in combinations
    )

    with_obs_off = ad9371_jesd_mode_combinations(obs_optional=True)
    off = [c for c in with_obs_off if c["obs"] is None]
    assert len(with_obs_off) == 48 + 36
    assert {_ml(c["rx"]) for c in off} == {
        (m, lanes) for m in (2, 4) for lanes in (1, 2, 4)
    }


@pytest.mark.parametrize(
    ("filename", "rx", "obs", "tx"),
    [
        # 122.88 MSPS on every link, high-speed clock 4915.2 MHz
        (
            "profile_TxBW100_ORxBW100_RxBW100.txt",
            {(4, 2), (2, 2), (2, 1)},
            {(2, 2), (2, 1)},
            {(4, 4), (4, 2), (2, 4), (2, 2), (2, 1)},
        ),
        # 245.76 MSPS observation RX and TX: one lane per converter pair at least
        (
            "profile_TxBW200_ORxBW200_RxBW100.txt",
            {(4, 2), (2, 2), (2, 1)},
            {(2, 2)},
            {(4, 4), (2, 4), (2, 2)},
        ),
    ],
)
def test_ad9371_mode_combinations_of_a_profile(filename, rx, obs, tx):
    model = adijif.ad9371()
    model.apply_profile_settings(
        str(PROFILES / filename),
        rx_jesd=RX_JESD,
        tx_jesd=TX_JESD,
        obs_jesd=OBS_JESD,
    )
    assert model.profile_hs_clock == 4_915_200_000
    assert model.link_problems() == []
    combinations = model.jesd_mode_combinations()
    assert {_ml(c["rx"]) for c in combinations} == rx
    assert {_ml(c["obs"]) for c in combinations} == obs
    assert {_ml(c["tx"]) for c in combinations} == tx
    assert len(combinations) == len(rx) * len(obs) * len(tx)


def test_ad9371_link_problems_name_the_broken_rule():
    m42, m44, m22, m21 = (
        {"M": 4, "L": 2},
        {"M": 4, "L": 4},
        {"M": 2, "L": 2},
        {"M": 2, "L": 1},
    )
    assert ad9371_link_problems(rx=m42, obs=m22, tx=m44) == []

    (lanes,) = ad9371_link_problems(rx=m44, obs=m22, tx=m44)
    assert "share 4 serializer lanes" in lanes

    # 245.76 MSPS on one lane is 9830.4 Mbps
    (rate,) = ad9371_link_problems(
        rx=m42, obs=m21, tx=m44, obs_sample_rate=245_760_000
    )
    assert "observation RX lane rate 9830.4 Mbps is outside" in rate

    # 4915.2 and 3072 Mbps
    (ratio,) = ad9371_link_problems(
        rx=m42,
        obs=m22,
        tx=m44,
        rx_sample_rate=122_880_000,
        obs_sample_rate=153_600_000,
    )
    assert "not whole multiples of one another" in ratio

    framer, deframer = ad9371_link_problems(
        rx=m42,
        obs=m22,
        tx=m44,
        rx_sample_rate=122_880_000,
        obs_sample_rate=122_880_000,
        tx_sample_rate=153_600_000,
        hs_clock=3 * 4_915_200_000,
    )
    assert "not 1, 2, 4 or 8 times the fastest framer lane rate" in framer
    assert "not a whole multiple of the TX lane rate" in deframer


def test_ad9371_validate_config_applies_the_cross_link_rules():
    model = adijif.ad9371()
    model.apply_profile_settings(
        str(PROFILES / "profile_TxBW100_ORxBW100_RxBW100.txt"),
        rx_jesd={"M": 4, "L": 4, "S": 1, "Np": 16},
        tx_jesd=TX_JESD,
        obs_jesd=OBS_JESD,
    )
    with pytest.raises(ValueError, match="share 4 serializer lanes"):
        model.validate_config()


# What the ADRV9371 reference design builds from its make variables alone.
REFERENCE_DESIGN_MODES = [
    (rx, obs, tx)
    for rx in ((4, 2), (2, 1))
    for obs in ((2, 2), (2, 1))
    for tx in ((4, 4), (2, 2))
]


@pytest.mark.parametrize(("rx", "obs", "tx"), REFERENCE_DESIGN_MODES)
def test_ad9371_reference_design_modes_solve_on_zc706(rx, obs, tx):
    skip_solver("CPLEX")

    def jesd(mode):
        return {"M": mode[0], "L": mode[1], "S": 1, "Np": 16}

    system = adijif.system("ad9371", "ad9528", "xilinx", 122_880_000)
    system.converter.apply_profile_settings(
        str(PROFILES / "profile_TxBW100_ORxBW100_RxBW100.txt"),
        rx_jesd=jesd(rx),
        obs_jesd=jesd(obs),
        tx_jesd=jesd(tx),
    )
    system.fpga.setup_by_dev_kit_name("zc706")
    # The design clocks its link layers from clock generators fed by the
    # reference clock, so that clock is not tied to the lane rate.
    system.fpga.ref_clock_constraint = "Unconstrained"
    config = system.solve()
    assert (
        config["clock"]["output_clocks"]["AD9371_ref_clk"]["rate"]
        == 122_880_000
    )
    for path, mode in (("adc", rx), ("obs", obs), ("dac", tx)):
        link = getattr(system.converter, path)
        assert (link.M, link.L) == mode
        assert link.bit_clock == 122_880_000 * 20 * mode[0] // mode[1]
        assert config[f"jesd_{path}"]["F"] == 2 * mode[0] // mode[1]
