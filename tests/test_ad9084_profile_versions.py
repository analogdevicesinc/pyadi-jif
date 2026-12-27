"""Device profiles of version 10.1, the ones Kuiper 2026_R1 ships.

The profiles of the release are not copied into the repository. The input
of the tests is the profile of version 9.1.0 that is here, with the changes
between the two versions applied. Set ``ADIJIF_LINUX_DIR`` to a clone of the
ADI Linux repository that has the commit of the release, and the seven
profiles themselves are read from it.
"""

import copy
import json
import os
import subprocess
from pathlib import Path

import pytest

import adijif
from adijif.converters.ad9084_util import parse_json_config

_V9 = json.loads(
    (
        Path(__file__).parent
        / "apollo_profiles"
        / "ad9084_profiles"
        / "id00_stock_mode.json"
    ).read_text()
)
_LINUX = "4b2e305bc496"


def _version_10(patch=2):
    """The profile of version 9 as version 10 names its fields.

    See struct adi_apollo_top and its parts in drivers/iio/trx-rf/ad9088/
    public/inc/apollo_cpu_device_profile_types.h at Linux 4b2e305bc496.
    """
    profile = copy.deepcopy(_V9)
    top = profile["profile_cfg"]
    top["profile_version"] = {"major": 10, "minor": 1, "patch": patch}
    top["cfg_version"] = top.pop("config_version", None)
    clock = profile["clk_cfg"]
    clock["is_dual_clk"] = clock.pop("single_dual_clk_sel")
    clock["dev_clk_freq_Hz"] = clock.pop("dev_clk_freq_kHz") * 1000
    for new, old in (("adc_cfg", "adc_config"), ("dac_cfg", "dac_config")):
        if old in profile:
            profile[new] = profile.pop(old)
    return profile


@pytest.fixture
def write(tmp_path):
    def _write(profile):
        path = tmp_path / "profile.json"
        path.write_text(json.dumps(profile))
        return str(path)

    return _write


def _m4_l4(profile):
    """Make it the framing of mode 26: 4 lanes, F = 2 and K = 128."""
    profile["rx_path"][0]["rx_fddc"][0]["drc_ratio"] = 2
    profile["tx_path"][0]["tx_fduc"][0]["drc_ratio"] = 4
    for rtx, cfg in (("jtx", "tx_link_cfg"), ("jrx", "rx_link_cfg")):
        profile[rtx][0][cfg][0].update(
            l_minus1=3,
            f_minus1=1,
            k_minus1=127,
            high_dens=False,
            quick_mode_id=26,
        )
    return profile


def test_a_version_10_profile_reads_as_the_same_one_of_version_9(write):
    old = parse_json_config(write(_V9))
    assert old == parse_json_config(write(_version_10()))
    assert old["device_clock_Hz"] == 20_000_000_000
    assert old["jesd_settings"]["jtx"] == {
        **{"L": 8, "F": 1, "M": 4, "S": 1, "HD": 1},
        **{"K": 256, "N": 16, "Np": 16, "CS": 0},
    }
    assert old["jesd_links"]["jrx"] == {
        "E": 1,
        "subclass": 0,
        "link_in_use": True,
        "quick_mode_id": 47,
    }


def test_the_settings_of_the_link_are_applied(write):
    system = adijif.system("ad9084", "hmc7044", "xilinx", 125e6)
    system.converter.apply_profile_settings(write(_m4_l4(_version_10())))
    for link in (system.converter.adc, system.converter.dac):
        found = {k: getattr(link, k) for k in ("L", "F", "K", "N", "HD", "CS")}
        assert found == {"L": 4, "F": 2, "K": 128, "N": 16, "HD": 0, "CS": 0}
        # 20 GHz / 16, and 20.625 Gbps / (66 * 32)
        assert link.sample_clock == 1.25e9
        assert link.multiframe_clock == 9_765_625
        # The driver takes the subclass from the device tree
        assert link.sysref_source == "clock"


def test_the_profile_wins_over_the_table(write):
    # 12 bit samples in 16, two control bits, and two multiblocks
    profile = _m4_l4(_version_10())
    profile["jtx"][0]["tx_link_cfg"][0].update(
        k_minus1=255, e_minus1=1, n_minus1=11, cs=2, high_dens=True
    )
    rx = adijif.ad9084_rx(solver="CPLEX")
    rx.apply_profile_settings(write(profile))
    assert (rx.K, rx.N, rx.CS, rx.HD) == (256, 12, 2, 1)
    assert rx._check_valid_jesd_mode() == "26"


@pytest.mark.parametrize(
    "major, code, decimation",
    [
        *((10, code, dec) for code, dec in enumerate((1, 2, 3, 4, 6))),
        (10, 6, 12),
        *((9, code, dec) for code, dec in enumerate((1, 2, 3, 4, 6, 12))),
    ],
)
def test_coarse_decimation_codes(write, major, code, decimation):
    profile = _version_10() if major == 10 else copy.deepcopy(_V9)
    profile["rx_path"][0]["rx_cddc"][0]["drc_ratio"] = code
    found = parse_json_config(write(profile))
    assert found["datapath"]["cddc_decimation"] == decimation


@pytest.mark.parametrize(
    "masks, sources",
    [
        # fduc_cduc_summer has bit n for FDUC n, and a mask for each CDUC
        ([1, 2, 0, 0], [1, 2, 0, 0]),
        # M4_L8_NP12_16p2_6x1 of the release: FDUC 0 and FDUC 2
        ([1, 4, 0, 0], [1, 0, 2, 0]),
        # Two channels in one CDUC
        ([3, 12, 0, 0], [1, 1, 2, 2]),
    ],
)
def test_the_fine_transmit_crossbar_is_applied(write, masks, sources):
    profile = _version_10()
    crossbar = profile["tx_path"][0]["tx_mux_summer_xbar"]
    crossbar["fduc_cduc_summer"] = masks
    part = adijif.ad9084(solver="CPLEX")
    part.apply_profile_settings(write(profile))
    fine = part.dac.datapath.get_config()["fduc"]
    # Side B, the last four, is not in the model of one link
    assert fine["sources"] == sources + [0] * 4
    assert fine["enabled"] == [source > 0 for source in sources + [0] * 4]
    # 20 GHz over 4 and 2
    assert part.dac.datapath.interpolation_overall == 8
    assert part.dac.converter_clock == 20e9


def test_a_fine_path_with_two_coarse_ones_warns(write):
    profile = _version_10()
    crossbar = profile["tx_path"][0]["tx_mux_summer_xbar"]
    crossbar["fduc_cduc_summer"] = [1, 3, 0, 0]
    with pytest.warns(UserWarning, match=r"CDUCs \[1, 2\] from FDUC 0"):
        found = parse_json_config(write(profile))
    assert found["datapath"]["fduc_source"] == [1, 2, 0, 0, 0, 0, 0, 0]


def test_a_profile_without_the_crossbar_keeps_the_one_of_the_model(write):
    for edit in (
        lambda tx: tx.pop("tx_mux_summer_xbar"),
        lambda tx: tx["tx_mux_summer_xbar"].update(fduc_cduc_summer=[0] * 4),
    ):
        profile = _version_10()
        edit(profile["tx_path"][0])
        path = write(profile)
        assert "fduc_source" not in parse_json_config(path)["datapath"]
        tx = adijif.ad9084_tx(solver="CPLEX")
        # Nothing stays of a profile that has one
        tx.apply_profile_settings(write(_version_10()))
        assert tx.datapath.fduc_source == [1, 2, 0, 0, 0, 0, 0, 0]
        path = write(profile)
        tx.apply_profile_settings(path)
        assert tx.datapath.fduc_source == [1, 1, 2, 2, 3, 3, 4, 4]
        assert tx.datapath.fduc_enabled == [True] * 8


def test_a_code_version_10_does_not_have_is_refused(write):
    profile = _version_10()
    profile["rx_path"][0]["rx_cddc"][0]["drc_ratio"] = 5
    with pytest.raises(ValueError, match="5 is no CDDC drc_ratio"):
        parse_json_config(write(profile))


@pytest.mark.parametrize(
    "version, accepted",
    [
        ((9, 1, 0), True),
        ((9, 1, 1), False),
        ((10, 0, 0), False),
        ((10, 1, 0), True),
        ((10, 1, 7), True),
        ((10, 2, 0), False),
        ((11, 1, 0), False),
    ],
)
def test_versions(write, version, accepted):
    profile = _version_10() if version[0] >= 10 else copy.deepcopy(_V9)
    major, minor, patch = version
    profile["profile_cfg"]["profile_version"] = {
        "major": major,
        "minor": minor,
        "patch": patch,
    }
    path = write(profile)
    if not accepted:
        with pytest.raises(KeyError, match="9.1.0 and 10.1.x"):
            parse_json_config(path)
    assert parse_json_config(path, bypass_version_check=True)


def test_a_profile_without_a_clock_or_with_a_wrong_multiframe(write):
    profile = _version_10()
    del profile["clk_cfg"]["dev_clk_freq_Hz"]
    with pytest.raises(KeyError, match="dev_clk_freq_Hz"):
        parse_json_config(write(profile))
    profile = _version_10()
    profile["jrx"][0]["rx_link_cfg"][0]["k_minus1"] = 127
    with pytest.raises(ValueError, match="K=128 and F=1 of jrx"):
        parse_json_config(write(profile))
    profile = _version_10()
    profile["jtx"][0]["common_link_cfg"]["ver"] = 0
    with pytest.raises(ValueError, match="it is a JESD204B profile"):
        parse_json_config(write(profile))


def test_a_link_that_is_not_in_use(write):
    # An ADC only profile: the settings of the DAC link are zeros
    profile = _version_10()
    profile["jrx"][0]["common_link_cfg"]["ver"] = 0
    profile["jrx"][0]["rx_link_cfg"][0].update(
        link_in_use=False,
        **dict.fromkeys(("l_minus1", "m_minus1", "k_minus1", "e_minus1"), 0),
    )
    path = write(profile)
    rx = adijif.ad9084_rx(solver="CPLEX")
    rx.apply_profile_settings(path)
    assert (rx.L, rx.K) == (8, 256)
    with pytest.raises(ValueError, match="does not use the JESD204 link"):
        adijif.ad9084_tx(solver="CPLEX").apply_profile_settings(path)


@pytest.mark.parametrize(
    "name, converter_clock, lane_rate, rate, framing",
    [
        # framing: mode, F, K, N, HD, E
        ("M4_L1_NP16_20p0_4x16", 20e9, 20.625e9, 312.5e6, (4, 8, 32, 16, 0, 1)),
        ("M4_L4_NP16_20p0_4x4", 20e9, 20.625e9, 1.25e9, (26, 2, 128, 16, 0, 1)),
        (
            "M4_L8_NP12_16p2_6x1",
            16.2e9,
            16.70625e9,
            2.7e9,
            (48, 3, 256, 12, 0, 3),
        ),
        ("M4_L8_NP16_20p0_4x2", 20e9, 20.625e9, 2.5e9, (47, 1, 256, 16, 1, 1)),
        (
            "M4_L8_NP16_20p0_4x4",
            20e9,
            10.3125e9,
            1.25e9,
            (47, 1, 256, 16, 1, 1),
        ),
        ("M4_L8_NP16_8p0_2x2", 8e9, 16.5e9, 2e9, (47, 1, 256, 16, 1, 1)),
        ("M4_L8_NP16_8p0_4x2", 8e9, 8.25e9, 1e9, (47, 1, 256, 16, 1, 1)),
    ],
)
def test_the_profiles_of_the_release(
    tmp_path, name, converter_clock, lane_rate, rate, framing
):
    linux = os.environ.get("ADIJIF_LINUX_DIR")
    if not linux:
        pytest.skip(
            "ADIJIF_LINUX_DIR names no clone of the ADI Linux repository"
        )
    shown = subprocess.run(  # noqa: S603
        ["git", "-C", linux, "show", f"{_LINUX}:firmware/204C_{name}.json"],  # noqa: S607
        capture_output=True,
        check=True,
    )
    path = tmp_path / f"204C_{name}.json"
    path.write_bytes(shown.stdout)
    settings = parse_json_config(str(path))
    assert settings["common_lane_rate_Hz"] == lane_rate
    part = adijif.ad9084(solver="CPLEX")
    part.apply_profile_settings(str(path))
    mode, F, K, N, HD, E = framing
    for rtx, link in (("jtx", part.adc), ("jrx", part.dac)):
        assert settings["jesd_links"][rtx]["quick_mode_id"] == mode
        assert settings["jesd_links"][rtx]["E"] == E
        # The table has the same K, N and HD before the profile is applied
        row = link.quick_configuration_modes["jesd204c"][str(mode)]
        assert (row["F"], row["K"], row["N"], row["HD"]) == (F, K, N, HD)
        assert (link.F, link.K, link.N, link.HD) == (F, K, N, HD)
        assert link._check_valid_jesd_mode() == str(mode)
        assert link.converter_clock == converter_clock
        assert link.sample_clock == rate
        assert link.bit_clock == pytest.approx(lane_rate)
    second = 2 if name == "M4_L8_NP12_16p2_6x1" else 1
    sources = [1, 0, 0, 0, 0, 0, 0, 0]
    sources[second] = 2
    assert part.dac.datapath.fduc_source == sources
