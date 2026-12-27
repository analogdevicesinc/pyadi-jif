"""The JESD mode resolver of adijif.boards."""

import pytest

import adijif
from adijif.boards.jesd_modes import matching_modes, resolve_mode

AD9680_FULL = {"M": 2, "L": 4, "F": 1, "S": 1, "Np": 16, "HD": 1}
AD9144_MODE4 = {"M": 2, "L": 4, "F": 1, "S": 1, "Np": 16, "HD": 1}


def test_ad9680_full_rate_mode():
    assert resolve_mode(adijif.ad9680, "jesd204b", AD9680_FULL) == "136"


def test_columns_the_table_lacks_are_not_compared():
    # The AD9680 table has no K, N or CS column
    params = dict(AD9680_FULL, K=32, N=14, CS=2)
    assert resolve_mode(adijif.ad9680, "jesd204b", params) == "136"


def test_none_values_are_not_compared():
    params = dict(AD9680_FULL, HD=None)
    assert "136" in matching_modes(adijif.ad9680, "jesd204b", params)


def test_a_tie_is_an_error_that_names_the_modes():
    assert matching_modes(adijif.ad9144, "jesd204b", AD9144_MODE4) == [
        "4",
        "4-DL",
    ]
    with pytest.raises(ValueError, match="4, 4-DL") as info:
        resolve_mode(adijif.ad9144, "jesd204b", AD9144_MODE4)
    assert "mode_hint" in str(info.value)


def test_a_hint_breaks_the_tie():
    single = resolve_mode(
        adijif.ad9144, "jesd204b", AD9144_MODE4, {"DualLink": False}
    )
    dual = resolve_mode(
        adijif.ad9144, "jesd204b", AD9144_MODE4, {"DualLink": True}
    )
    assert (single, dual) == ("4", "4-DL")


def test_no_mode_is_an_error():
    params = dict(AD9680_FULL, L=3)
    with pytest.raises(ValueError, match="no jesd204b mode"):
        resolve_mode(adijif.ad9680, "jesd204b", params)


def test_unknown_class_lists_the_choices():
    with pytest.raises(ValueError, match="Choices: jesd204b"):
        resolve_mode(adijif.ad9680, "jesd204c", AD9680_FULL)


def test_unknown_hint_column_lists_the_columns():
    with pytest.raises(ValueError, match="no column 'DualLink'"):
        resolve_mode(adijif.ad9680, "jesd204b", AD9680_FULL, {"DualLink": 0})


def test_nested_part_tables():
    # A nested converter keeps a table per direction
    params = {"M": 8, "L": 4, "F": 4, "S": 1, "Np": 16}
    modes = matching_modes(adijif.ad9081_rx, "jesd204b", params)
    assert "10.0" in modes


def test_rows_that_are_equal_in_every_column_are_one_mode():
    # The AD9371 observation table lists one framing under two keys, 10
    # and 16, with no column that tells them apart. No hint could pick
    # one, and none is needed: either key sets the same values.
    obs = adijif.ad9371().obs
    table = obs.quick_configuration_modes["jesd204b"]
    assert table["10"] == table["16"]
    params = {"M": 2, "L": 2, "F": 2, "S": 1, "Np": 16, "K": 32}
    assert matching_modes(obs, "jesd204b", params) == ["10", "16"]
    assert resolve_mode(obs, "jesd204b", params) == "10"


def test_rows_that_differ_in_a_column_stay_a_tie():
    # AD9081 RX modes 15.11 and 15.0 share the framing and differ in the
    # decimations they allow: a hint on a column that differs picks one
    params = {"M": 6, "L": 6, "F": 4, "S": 2, "Np": 16, "K": 32}
    with pytest.raises(ValueError, match="mode_hint"):
        resolve_mode(adijif.ad9081_rx, "jesd204b", params)
    table = adijif.ad9081_rx.quick_configuration_modes["jesd204b"]
    hint = {"global_index": table["15.0"]["global_index"]}
    assert resolve_mode(adijif.ad9081_rx, "jesd204b", params, hint) == "15.0"
