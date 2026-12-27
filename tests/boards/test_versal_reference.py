"""What a reference of a board on a Versal carrier states.

No source of a release has the dividers of a Versal transceiver: the HDL
project gives the rates to the wizard of Vivado. The PLL and the output clock
are stated and compared, the VCO and the whole feedback divider are derived
and compared, and the split into M, N, D and CLKOUT_RATE is only shown.
"""

import copy
import dataclasses

import pytest

from adijif import boards
from adijif.boards.reference import check, compared_derivations, gaps
from adijif.boards.types import Val

from ..common import skip_solver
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


# --- with a solver ---------------------------------------------------------


@pytest.fixture(scope="module")
def solved():
    """The bench on vck190, with every pin of the design."""
    skip_solver("CPLEX")
    return boards.solve_preset(synthetic.bench_versal(), pin="reference")


def _verdicts(report, verdict):
    return {row.path for row in report.rows if row.verdict == verdict}


OPEN = {
    f"{link}.fpga.{name}"
    for link in ("rx", "tx")
    for name in ("m", "n", "d", "clkout_rate")
}


def test_the_pll_and_the_derived_values_are_compared(solved):
    report = solved.report
    assert report.ok
    # 250 MHz * 40 / 1 on the VCO, the lanes at 2 * 10 GHz / 2
    for path, value in (
        ("xcvr_pll", PLL),
        ("out_clk", "XCVR_PROGDIV_CLK"),
        ("fpga.vco", 10e9),
        ("fpga.sdm_data", 0),
    ):
        for link in ("rx", "tx"):
            row = report.row(f"{link}.{path}")
            assert (row.expected, row.actual) == (value, value)
            assert row.verdict == "match"


def test_the_split_into_dividers_is_shown_and_not_compared(solved):
    assert _verdicts(solved.report, "not_stated") == OPEN
    for link, prefix in (("rx", "adc"), ("tx", "dac")):
        found = solved.config[f"fpga_{prefix}"]
        for name in ("m", "n", "d", "clkout_rate"):
            row = solved.report.row(f"{link}.fpga.{name}")
            assert row.expected == "not stated by the release"
            assert row.actual == found[name]
    assert "not stated by the release" in str(solved.report)


def test_a_wrong_vco_is_a_mismatch():
    # 10 Gbps * 1 / 2 is a VCO the LCPLL does not have, and the model
    # refuses to make it: the reference is wrong, not the solve
    skip_solver("CPLEX")
    preset = synthetic.bench_versal(fpga=_derived(vco=5e9))
    with pytest.raises(boards.ReferenceMismatch) as error:
        boards.solve_preset(preset, pin="reference")
    assert _verdicts(error.value.report, "mismatch") == {
        "rx.fpga.vco",
        "tx.fpga.vco",
    }


def test_a_fractional_divider_is_a_mismatch(solved):
    config = copy.deepcopy(solved.config)
    config["fpga_adc"].update(
        n=39, frac=0.5, n_dot_frac=39.5, sdm_data=2**15, sdm_width=16
    )
    report = check(solved.system, config)
    assert _verdicts(report, "mismatch") == {"rx.fpga.sdm_data"}
    row = report.row("rx.fpga.sdm_data")
    assert (row.expected, row.actual) == (0, 2**15)


def test_another_pll_is_a_mismatch(solved):
    config = copy.deepcopy(solved.config)
    config["fpga_dac"]["sys_clk_select"] = "XCVR_RPLL"
    report = check(solved.system, config)
    assert _verdicts(report, "mismatch") == {"tx.xcvr_pll"}


def test_without_pins_the_dividers_are_still_not_compared():
    # What the solver chose otherwise differs; the split has nothing to
    # differ from
    skip_solver("CPLEX")
    solution = boards.solve_preset(synthetic.bench_versal(), pin="topology")
    # Only the LCPLL has an output rate: the VCO of the RPLL is lane rate * D
    # / 2, DS957
    without = {
        f"{name}.fpga.clkout_rate"
        for name, prefix in (("rx", "adc"), ("tx", "dac"))
        if solution.config[f"fpga_{prefix}"]["sys_clk_select"] == "XCVR_RPLL"
    }
    assert _verdicts(solution.report, "not_stated") == OPEN - without
    for name, prefix in (("rx", "adc"), ("tx", "dac")):
        row = solution.report.row(f"{name}.xcvr_pll")
        chosen = solution.config[f"fpga_{prefix}"]["sys_clk_select"]
        assert (row.expected, row.actual) == (PLL, chosen)
        assert row.verdict == ("match" if chosen == PLL else "differs")


def _with_two_settings(preset, grouped):
    """Build a preset with another set of dividers for each link."""
    groups = preset.design.shared_quads if grouped else ()
    design = dataclasses.replace(preset.design, shared_quads=groups)
    preset = dataclasses.replace(preset, design=design)
    # 375 MHz * 33 and 375 MHz / 2 * 66 are both 12.375 GHz
    dividers = {
        "rx.xcvr_pll_dividers": {"m": 1, "n": 33},
        "tx.xcvr_pll_dividers": {"m": 2, "n": 66},
    }
    return boards.solve_preset(preset, pin="reference", overrides=dividers)


def test_one_lcpll_cannot_have_two_settings():
    skip_solver("CPLEX")
    preset = boards.from_kuiper("versal-vck190-reva-ad9081")
    # Nothing else in the design keeps the two apart
    config = _with_two_settings(preset, grouped=False).config
    found = [config[f"fpga_{link}"] for link in ("adc", "dac")]
    assert [(link["m"], link["n"]) for link in found] == [(1, 33), (2, 66)]
    assert {link["vco"] for link in found} == {12.375e9}

    with pytest.raises(ValueError, match="share a quad.*both on the LCPLL"):
        _with_two_settings(preset, grouped=True)
