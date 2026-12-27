"""What a reference of a board on a Versal carrier states.

No source of a release has the dividers of a Versal transceiver: the HDL
project gives the rates to the wizard of Vivado. The PLL and the output clock
are stated and compared, the VCO and the whole feedback divider are derived
and compared, and the split into M, N, D and CLKOUT_RATE is only shown.
"""

import dataclasses

import pytest

from adijif import boards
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


# --- the links of a quad ---------------------------------------------------

# The entries whose HDL project has a receive and a transmit protocol. Every
# one has as many receive as transmit lanes, both from lane 0 of the same
# quads, so each LCPLL that is on drives both links.
TWO_WAY = (
    "versal-vck190-reva-ad9081",
    "versal-vck190-reva-ad9081-204c-txmode22-rxmode23",
    "versal-vck190-reva-ad9081-204c-txmode23-rxmode25",
    "versal-vck190-reva-ad9082",
    "versal-vck190-reva-ad9082-204c-txmode22-rxmode23",
    "versal-vpk180-reva-ad9081",
    "versal-vpk180-reva-ad9082",
    "versal-vpk180-reva-ad9082/m1_l8",
    "versal_apollo/versal-vck190-reva-ad9084",
    "versal_apollo/versal-vpk180-reva-ad9084",
    "versal_apollo/versal-vpk180-reva-ad9084/m4_l1",
)


def test_the_links_of_a_versal_entry_share_their_lcplls():
    found = {
        entry.boot_dir: boards.from_kuiper(entry.boot_dir)
        for entry in boards.kuiper_entries()
        if entry.arch == "versal"
    }
    assert set(found) == {*TWO_WAY, "versal-vck190-reva-ad9209"}
    for boot_dir, preset in found.items():
        # INTF_CFG is RX in the project of the AD9209
        groups = (("rx", "tx"),) if boot_dir in TWO_WAY else ()
        assert preset.design.shared_quads == groups, boot_dir
        lanes = {link.L for link in preset.design.links}
        assert len(lanes) == 1, boot_dir


@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_a_shared_quad_reaches_the_fpga_at_both_pin_levels(pin):
    spec = synthetic.BENCH_MXFE
    (variant,) = spec.carriers["zcu102"]
    # The bench has one link on each QPLL, which one quad cannot run
    links = [dataclasses.replace(x, xcvr_pll="QPLL0") for x in variant.links]
    variant = dataclasses.replace(
        variant, links=links, shared_quads=[["rx", "tx"]]
    )
    assert variant.shared_quads == (("rx", "tx"),)
    carriers = {"zcu102": (variant,)}
    preset = synthetic.preset(
        dataclasses.replace(spec, carriers=carriers), "zcu102"
    )

    system = boards.build_preset(preset, pin=pin)

    converter = system.converter
    assert system.fpga.shared_quads == ((converter.adc, converter.dac),)


def test_a_shared_quad_names_links_of_the_variant():
    (variant,) = synthetic.BENCH_MXFE.carriers["zcu102"]
    with pytest.raises(ValueError, match="names 'orx'.*Choices: rx, tx"):
        dataclasses.replace(variant, shared_quads=(("rx", "orx"),))
