"""What a reference of a board on a Versal carrier states.

No source of a release has the dividers of a Versal transceiver: the HDL
project gives the rates to the wizard of Vivado. The PLL and the output clock
are stated and compared, the VCO and the whole feedback divider are derived
and compared, and the split into M, N, D and CLKOUT_RATE is only shown.
"""

import pytest

from adijif.boards.reference import compared_derivations, gaps
from adijif.boards.types import Val

from . import synthetic

PLL = "XCVR_LCPLL"


def _derived(vco=10e9, sdm_data=0, **more):
    values = {"vco": vco, "sdm_data": sdm_data, **more}
    return {
        name: Val(value, "derived")
        for name, value in values.items()
        if value is not None
    }


# --- without a solver ------------------------------------------------------


def test_a_versal_reference_that_derives_the_vco_has_no_gap():
    preset = synthetic.bench_versal(PLL)
    assert gaps(preset) == {}
    assert compared_derivations(preset) == {
        "rx.fpga.vco",
        "rx.fpga.sdm_data",
        "tx.fpga.vco",
        "tx.fpga.sdm_data",
    }


def test_derived_values_of_other_carriers_stay_uncompared():
    assert compared_derivations(synthetic.bench_mxfe(True)) == frozenset()


@pytest.mark.parametrize("name", ["vco", "sdm_data"])
def test_a_versal_reference_without_a_derived_value_is_partial(name):
    preset = synthetic.bench_versal(None, fpga=_derived(**{name: None}))
    assert set(gaps(preset)) == {f"rx.fpga.{name}", f"tx.fpga.{name}"}
    assert preset.status == "partial"


def test_a_versal_reference_without_the_pll_is_partial():
    # Not the exemption an Intel carrier has
    preset = synthetic.bench_versal(None, xcvr_pll=None)
    assert set(gaps(preset)) == {"rx.xcvr_pll", "tx.xcvr_pll"}
    assert preset.status == "partial"


def test_a_versal_reference_without_the_output_clock_is_partial():
    preset = synthetic.bench_versal(None, out_clk=None)
    assert set(gaps(preset)) == {"rx.out_clk", "tx.out_clk"}


def test_a_pll_that_is_only_derived_is_a_gap():
    preset = synthetic.bench_versal(None, xcvr_pll=Val(PLL, "derived"))
    assert set(gaps(preset)) == {"rx.xcvr_pll", "tx.xcvr_pll"}


def test_a_vco_that_does_not_follow_is_a_gap():
    # 8.1 Gbps * 2 / 2 = 8.1 GHz and 8.1 Gbps * 4 / 2 = 16.2 GHz are both in
    # the 8 to 16.375 GHz of the LCPLL
    lane = Val(8.1e9, "hdl", cite="x")
    preset = synthetic.bench_versal(
        None, fpga=_derived(8.1e9), lane_rate_hz=lane
    )
    found = gaps(preset)
    assert set(found) == {"rx.fpga.vco", "tx.fpga.vco"}
    assert "8.1 GHz, 16.2 GHz" in found["rx.fpga.vco"]

    # A source that states the one the board has ends that
    stated = {**_derived(), "vco": Val(8.1e9, "hdl", cite="x")}
    preset = synthetic.bench_versal(None, fpga=stated, lane_rate_hz=lane)
    assert gaps(preset) == {}
