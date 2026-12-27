"""Tests for the versioned pyadi-jif -> pyadi-dt producer contract."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import warnings
from copy import deepcopy
from fractions import Fraction
from types import SimpleNamespace

import pytest

from adijif import boards
from adijif.jif_dt import JifDtContract, _check_board_topology
from adijif.system import system as System

from .common import skip_solver


def _fake_system_and_solution():
    converter = SimpleNamespace(
        name="AD9680", converter_type="ADC", N=14, _nested=None
    )
    system = SimpleNamespace(
        converter=converter,
        fpga=SimpleNamespace(name="zc706"),
        clock=SimpleNamespace(name="HMC7044"),
        solver="CPLEX",
    )
    solution = {
        "jesd_AD9680": {
            "bit_clock": 10_000_000_000.0,
            "sample_clock": 1_000_000_000,
            "F": 1,
            "HD": 1,
            "K": 32,
            "L": 4,
            "M": 2,
            "Np": 16,
            "S": 1,
            "CS": 0,
            "jesd_class": "jesd204b",
        },
        "fpga_AD9680": {"type": "qpll", "sys_clk_select": "XCVR_QPLL0"},
        "clock": {
            "output_clocks": {
                "AD9680_ref_clk": {"rate": 1_000_000_000.0, "divider": 3},
                "AD9680_sysref": {"rate": 31_250_000.0, "divider": 96},
                "zc706_AD9680_ref_clk": {"rate": 250_000_000.0, "divider": 12},
                "zc706_AD9680_device_clk": {
                    "rate": 250_000_000.0,
                    "divider": 12,
                },
            }
        },
    }
    return system, solution


def test_system_solution_exports_semantic_contract_without_physical_channels():
    system, solution = _fake_system_and_solution()
    contract = JifDtContract.from_system_solution(system, solution)
    payload = contract.to_dict()

    assert payload["schema"] == "adi.jif-dt"
    assert payload["version"] == "1.0"
    assert payload["jesd_links"][0]["id"] == "ad9680.rx"
    assert payload["jesd_links"][0]["lane_rate_hz"] == 10_000_000_000
    assert {clock["id"] for clock in payload["clock_requirements"]} == {
        "ad9680.device-clock",
        "ad9680.sysref",
        "ad9680.fpga-ref",
        "ad9680.fpga-link",
    }
    assert all(
        "output_index" not in clock for clock in payload["clock_requirements"]
    )
    assert all(
        "dt_label" not in clock for clock in payload["clock_requirements"]
    )


def test_export_is_a_detached_deterministic_json_snapshot():
    system, solution = _fake_system_and_solution()
    contract = JifDtContract.from_system_solution(system, solution)
    before = contract.to_json()

    solution["fpga_AD9680"]["type"] = "cpll"
    solution["clock"]["output_clocks"]["AD9680_ref_clk"]["divider"] = 999

    assert contract.to_json() == before
    assert json.loads(before)["jesd_links"][0]["fpga_config"]["type"] == "qpll"


def test_export_rejects_fractional_hertz_and_unsupported_topology():
    system, solution = _fake_system_and_solution()
    fractional = deepcopy(solution)
    fractional["jesd_AD9680"]["bit_clock"] = 10_000_000_000.5
    with pytest.raises(ValueError, match="integral Hz"):
        JifDtContract.from_system_solution(system, fractional)

    system.converter = [system.converter]
    with pytest.raises(ValueError, match="one non-nested converter"):
        JifDtContract.from_system_solution(system, solution)


def _with_sysref(solution, rate, divider, **more):
    clocks = solution["clock"]["output_clocks"]
    clocks["AD9680_sysref"] = {"rate": rate, "divider": divider, **more}


def test_a_sysref_that_is_not_whole_is_rounded_and_says_so():
    # 2.5 GHz / 2304, the LEMC of 9765625 Hz over 9
    system, solution = _fake_system_and_solution()
    _with_sysref(solution, 2.5e9 / 2304, 2304)
    solution["clock"]["output_clocks"]["zc706_sysref"] = {
        "rate": 2.5e9 / 2304,
        "divider": 2304,
    }
    with pytest.warns(UserWarning) as caught:
        contract = JifDtContract.from_system_solution(system, solution)
    (warning,) = caught
    for clock in ("ad9680.sysref", "ad9680.fpga-sysref"):
        text = f"{clock} is 1085069.4444444445 Hz and exported as 1085069"
        assert text in str(warning.message)
    clocks = {clock.id: clock for clock in contract.clock_requirements}
    for name in ("ad9680.sysref", "ad9680.fpga-sysref"):
        assert (clocks[name].rate_hz, clocks[name].divider) == (1085069, 2304)
        exact = contract.metadata["exact_rate_hz"][name]
        assert exact == pytest.approx(9765625 / 9, abs=1e-6)
    json.loads(contract.to_json())


def test_the_warning_says_where_a_whole_sysref_exists():
    for lmfc, whole in ((9765625.0, True), (4882812.5, False)):
        system, solution = _fake_system_and_solution()
        solution["jesd_AD9680"]["multiframe_clock"] = lmfc
        _with_sysref(solution, lmfc / 9, 2304)
        with pytest.warns(UserWarning, match="ad9680.sysref") as caught:
            JifDtContract.from_system_solution(system, solution)
        text = str(caught[0].message)
        assert ("The LMFC of 9765625.0 Hz is whole" in text) is whole
        assert ("clocks.constrain" in text) is whole


def test_only_a_sysref_with_a_divider_is_rounded():
    for name, clock in (
        # Nothing else in the contract says the rate of these
        ("AD9680_sysref", {"rate": 1085069.4, "divider": None}),
        ("AD9680_ref_clk", {"rate": 1e9 / 3, "divider": 9}),
        ("zc706_AD9680_ref_clk", {"rate": 1e9 / 3, "divider": 9}),
        ("zc706_AD9680_device_clk", {"rate": 1e9 / 3, "divider": 9}),
    ):
        system, solution = _fake_system_and_solution()
        solution["clock"]["output_clocks"][name] = clock
        with pytest.raises(ValueError, match=f"{name}.* integral Hz"):
            JifDtContract.from_system_solution(system, solution)
    # Without a rounded rate there is nothing to add, or to warn of
    system, solution = _fake_system_and_solution()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        contract = JifDtContract.from_system_solution(system, solution)
    assert "exact_rate_hz" not in contract.metadata


def test_a_generated_sysref_names_the_settings_that_can_help():
    for lmfc, says, says_not in (
        (9765625.0, "Ask for another rate with clock.sysref,", "No divider"),
        # Not whole, so nothing that divides it is
        (4882812.5, "No divider of the LMFC of 4882812.5 Hz", "clock.sysref,"),
    ):
        system, solution = _fake_system_and_solution()
        solution["jesd_AD9680"]["multiframe_clock"] = lmfc
        _with_sysref(solution, lmfc / 3, None, source="sysref_generator")
        with pytest.raises(ValueError) as error:
            JifDtContract.from_system_solution(system, solution)
        assert says in str(error.value) and says_not not in str(error.value)
        assert "sysref_from = 'channel_divider'" in str(error.value)


# LEMC of mode 47: sample rate * 12 bits * 4 / 8 lanes, in blocks of 64 bits
# and 32 blocks to a multiblock of 256 octets
@pytest.mark.parametrize(
    ("sample_clock", "cddc", "lemc"),
    [(2.5e9, 4, 9765625.0), (1.25e9, 8, 4882812.5)],
)
def test_an_ad9084_can_be_exported(sample_clock, cddc, lemc):
    skip_solver("CPLEX")
    system = System("ad9084_rx", "hmc7044", "xilinx", 125e6)
    system.fpga.setup_by_dev_kit_name("vcu118")
    system.fpga.ref_clock_constraint = "Unconstrained"
    converter = system.converter
    converter.clocking_option = "direct"
    converter.datapath.cddc_decimations = [cddc] * 4
    converter.sample_clock = sample_clock
    system.add_pll_inline("adf4382", system.vcxo, converter)
    solution = system.solve()
    assert solution["jesd_AD9084_RX"]["multiframe_clock"] == lemc

    vco = solution["clock"]["vco"]
    rate = solution["clock"]["output_clocks"]["AD9084_RX_sysref"]["rate"]
    warns = pytest.warns(UserWarning, match=f"{rate!r} Hz and exported as")
    with contextlib.nullcontext() if rate == int(rate) else warns as caught:
        contract = system.export_config(format="adi.jif-dt", solution=solution)
    # The warning is about the line that asks for the export
    assert not caught or caught[0].filename == __file__
    sysref = next(
        clock
        for clock in contract.clock_requirements
        if clock.role == "converter-sysref"
    )
    # VCO over divider is the exact rate, and the LEMC is a multiple of it
    assert abs(sysref.rate_hz - Fraction(vco) / sysref.divider) <= 0.5
    ratio = Fraction(lemc) * sysref.divider / Fraction(vco)
    assert ratio.denominator == 1
    exact = contract.metadata.get("exact_rate_hz", {}).get(sysref.id)
    if vco % sysref.divider:
        assert exact == pytest.approx(vco / sysref.divider, abs=1e-6)
    else:
        assert exact is None
    if lemc % 1:
        assert exact is not None


def test_board_slot_with_two_chips_is_not_one_converter():
    preset = boards.get_preset("daq2", "zcu102")
    system, _ = _fake_system_and_solution()
    for instances in (1, 2):
        slot = dataclasses.replace(
            preset.board.converters[0], instances=instances
        )
        spec = dataclasses.replace(preset.board, converters=(slot,), plls=())
        changed = dataclasses.replace(preset, board=spec)
        system.board = SimpleNamespace(preset=changed)
        assert changed.converters == (slot,)
        if instances == 1:
            _check_board_topology(system)
            continue
        with pytest.raises(ValueError) as info:
            _check_board_topology(system)
        assert "the board has 2: adc (ad9680)" in str(info.value)


def test_metadata_without_a_board_names_the_solver_only():
    system, solution = _fake_system_and_solution()

    contract = JifDtContract.from_system_solution(system, solution)

    assert contract.metadata == {"solver": "CPLEX"}


def test_system_rejects_unknown_export_format_before_solving():
    fake = object.__new__(System)
    with pytest.raises(ValueError, match="unsupported export format"):
        fake.export_config(format="raw-dict")
