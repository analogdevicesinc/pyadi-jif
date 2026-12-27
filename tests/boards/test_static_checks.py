"""The static tests of the references refuse what they are there to refuse.

Each case takes an invented preset that passes, breaks one thing, and
calls the static test that has to notice.
"""

import dataclasses

import pytest

from adijif.boards.types import Conflict, SysrefPolicy, Val

from . import synthetic
from . import test_reference_static as static


def _with(reference=None, **design):
    """The AD9081 bench with fields of its reference or variant replaced."""
    spec = synthetic.BENCH_MXFE
    if design:
        variant = dataclasses.replace(spec.carriers["zcu102"][0], **design)
        spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    base = synthetic.BENCH_MXFE_REFERENCE
    if reference:
        base = dataclasses.replace(base, **reference)
    return synthetic.preset(spec, "zcu102", reference=base)


def _fixed(vcxo_hz):
    """The board without a clock chip, with an oscillator."""
    spec = synthetic.BENCH_FIXED
    clock = dataclasses.replace(spec.clock, vcxo_hz=vcxo_hz)
    return synthetic.preset(
        dataclasses.replace(spec, clock=clock),
        "zcu102",
        reference=dataclasses.replace(
            synthetic.BENCH_FIXED_REFERENCE,
            clock={"vcxo": Val(vcxo_hz, "dt", cite="synthetic.dts:1")},
        ),
    )


def _trx(outputs=None, policy=None, **reference):
    """The AD9528 bench with outputs, policy inputs or fields replaced."""
    spec = synthetic.BENCH_TRX
    (variant,) = spec.carriers["zc706"]
    if policy:
        params = {**variant.sysref.params, **policy}
        sysref = dataclasses.replace(variant.sysref, params=params)
        variant = dataclasses.replace(variant, sysref=sysref)
        spec = dataclasses.replace(spec, carriers={"zc706": (variant,)})
    base = synthetic.BENCH_TRX_REFERENCE
    changed = tuple(
        dataclasses.replace(output, **(outputs or {}).get(output.label, {}))
        for output in base.outputs
    )
    base = dataclasses.replace(base, outputs=changed, **reference)
    return synthetic.preset(spec, "zc706", reference=base)


def _outputs(**changes):
    """Outputs of the bench with one of them changed, by label."""
    found = []
    for output in synthetic.BENCH_MXFE_REFERENCE.outputs:
        change = changes.get(output.label)
        found.append(
            dataclasses.replace(output, **change) if change else output
        )
    return tuple(found)


def _links(reference=None, design=None):
    """Links of the bench with the first one changed."""
    variant = synthetic.BENCH_MXFE.carriers["zcu102"][0]
    links = synthetic.BENCH_MXFE_REFERENCE.links
    found = {}
    if reference:
        found["reference"] = {
            "links": (dataclasses.replace(links[0], **reference), links[1])
        }
    if design:
        first = dataclasses.replace(variant.links[0], **design)
        found["links"] = (first, variant.links[1])
    return found


def _bench_pll_with_e(value):
    """The two-PLL bench with another E in the inputs of the rule."""
    (variant,) = synthetic.BENCH_PLL.carriers["zcu102"]
    params = {**variant.sysref.params, "multiblocks_in_emb": {"rx": value}}
    sysref = dataclasses.replace(variant.sysref, params=params)
    return synthetic.bench_pll(sysref=sysref)


def _bench_pll_at_half_the_sysref():
    """The two-PLL bench with E = 2 in the rule alone.

    The reference leaves E out and states the SYSREF that follows from the
    wrong one, which still divides the LEMC rate.
    """
    base = synthetic.BENCH_PLL_REFERENCE
    (link,) = base.links
    jesd = {key: value for key, value in link.jesd.items() if key != "E"}
    outputs = tuple(
        dataclasses.replace(
            output,
            rate_hz=synthetic.val(1953125.0),
            divider=synthetic.val(1280),
        )
        if output.label == "ADC_SYSREF"
        else output
        for output in base.outputs
    )
    reference = dataclasses.replace(
        base, links=(dataclasses.replace(link, jesd=jesd),), outputs=outputs
    )
    preset = _bench_pll_with_e(2)
    preset = synthetic.preset(preset.board, "zcu102", reference=reference)
    for check in (
        static.test_sysref_policy_reproduces_the_stored_sysref,
        static.test_output_rate_times_divider_is_the_parent_rate,
        static.test_what_is_not_compared_is_declared,
    ):
        check(preset)
    return preset


def _bench_pll_jesd(**changes):
    """The two-PLL bench with JESD values of its reference replaced."""
    (link,) = synthetic.BENCH_PLL_REFERENCE.links
    link = dataclasses.replace(link, jesd={**link.jesd, **changes})
    reference = dataclasses.replace(
        synthetic.BENCH_PLL_REFERENCE, links=(link,)
    )
    return synthetic.preset(synthetic.BENCH_PLL, "zcu102", reference=reference)


def _jesd(**changes):
    jesd = dict(synthetic.BENCH_MXFE_REFERENCE.links[0].jesd)
    for key, value in changes.items():
        if value is None:
            del jesd[key]
        else:
            jesd[key] = value
    return jesd


@pytest.mark.parametrize("make", [_with, _trx])
def test_the_unbroken_bench_passes(make):
    preset = make()
    for name in dir(static):
        check = getattr(static, name)
        if name.startswith("test_") and check.__code__.co_varnames[:1] == (
            "preset",
        ):
            check(preset)


CASES = {
    "the reference lacks N": (
        static.test_the_reference_states_the_framing_and_the_design_sets_it,
        lambda: _with(**_links(reference={"jesd": _jesd(N=None)})),
        "rx.jesd lacks N",
    ),
    "the design leaves N to the model": (
        static.test_the_reference_states_the_framing_and_the_design_sets_it,
        lambda: _with(**_links(design={"N": None})),
        "the LinkSetup leaves N",
    ),
    "control bits that do not fit in the sample": (
        static.test_framing_identity,
        lambda: _with(**_links(reference={"jesd": _jesd(CS=Val(2, "dt"))})),
        "N [+] CS",
    ),
    "a 204C multiframe that is no whole number of multiblocks": (
        static.test_framing_identity,
        lambda: _bench_pll_jesd(K=Val(4, "dt"), E=Val(4, "dt")),
        "rx: F [*] K",
    ),
    "an E that is not the multiframe over 256 octets": (
        static.test_framing_identity,
        lambda: _bench_pll_jesd(E=Val(2, "dt")),
        "rx: F [*] K is not 256 [*] E",
    ),
    "a resolution the part does not have": (
        static.test_each_link_resolves_to_exactly_one_mode,
        lambda: _with(**_links(design={"N": 11})),
        "rx: N = 11",
    ),
    "a key that is no JESD parameter": (
        static.test_the_reference_states_the_framing_and_the_design_sets_it,
        lambda: _with(**_links(reference={"jesd": _jesd(Q=Val(1, "dt"))})),
        "unknown",
    ),
    "a channel twice on one chip": (
        static.test_output_rate_times_divider_is_the_parent_rate,
        lambda: _with({"outputs": _outputs(SYSREF={"channel": 2})}),
        "assert 4 == 5",
    ),
    "a divider that does not give the parent rate": (
        static.test_output_rate_times_divider_is_the_parent_rate,
        lambda: _with({"outputs": _outputs(aux={"divider": Val(95, "dt")})}),
        "aux",
    ),
    "a parent that is no value of the chip": (
        static.test_output_rate_times_divider_is_the_parent_rate,
        lambda: _with({"outputs": _outputs(aux={"parent": "m1_out"})}),
        "parent 'm1_out' is no expected value of chip 'ext'",
    ),
    "a channel the chip does not have": (
        static.test_channels_are_those_of_the_chip,
        lambda: _with({"outputs": _outputs(SYSREF={"channel": 14})}),
        "SYSREF: channel 14 of hmc7044, which has 0 to 13",
    ),
    "a channel an upstream chip does not have": (
        static.test_channels_are_those_of_the_chip,
        lambda: _with({"outputs": _outputs(aux={"channel": 99})}),
        "aux: channel 99",
    ),
    "an output of a clock chip without a channel": (
        static.test_channels_are_those_of_the_chip,
        lambda: _with({"outputs": _outputs(SYSREF={"channel": None})}),
        "SYSREF: no channel",
    ),
    "a chip the preset does not have": (
        static.test_outputs_name_a_chip_of_the_preset,
        lambda: _with({"outputs": _outputs(aux={"chip": "hmc"})}),
        "no chip 'hmc'",
    ),
    "an upstream output the chip is not solved for": (
        static.test_outputs_name_a_chip_of_the_preset,
        lambda: _with({"outputs": _outputs(aux={"label": "aux2"})}),
        "ext",
    ),
    "one role on two outputs of one chip": (
        static.test_roles_are_well_formed,
        lambda: _with(
            {"outputs": _outputs(FPGA_REFCLK={"roles": ("mxfe.device-clock",)})}
        ),
        "mxfe.device-clock is on 2 outputs",
    ),
    "a disabled output that is not listed": (
        static.test_roles_are_well_formed,
        lambda: _with(
            {"outputs": _outputs(aux={"enabled": False, "chip": "fpga"})}
        ),
        "aux",
    ),
    "a SYSREF of the clock chip without a rule": (
        static.test_sysref_policy_reproduces_the_stored_sysref,
        lambda: _with(sysref=None),
        "SYSREF is a SYSREF of a clock chip",
    ),
    "a SYSREF the rule does not give": (
        static.test_sysref_policy_reproduces_the_stored_sysref,
        lambda: _with(
            {
                "outputs": _outputs(
                    SYSREF={
                        "rate_hz": Val(3906250.0, "dt", cite="x"),
                        "divider": Val(768, "dt", cite="x"),
                    }
                )
            }
        ),
        "SYSREF",
    ),
    "a rule evaluated for another PLL setup": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _trx(policy={"m1": 3, "n2": 10}),
        "m1",
    ),
    "a rule evaluated for another VCXO": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _trx(policy={"vcxo_hz": 61_440_000}),
        "vcxo",
    ),
    "a rule evaluated with the doubler": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _trx(policy={"doubler": True}),
        "DEV_SYSREF: the rule divides 122880000",
    ),
    "K and its parent twice what they are": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _trx(
            {
                "DEV_SYSREF": {
                    "divider": Val(16, "runtime", cite="x"),
                    "parent": Val(122_880_000, "derived"),
                }
            }
        ),
        "DEV_SYSREF: the rule divides 61440000 Hz",
    ),
    "a rule evaluated for another PLL2 rate": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _with(
            sysref=SysrefPolicy(
                "hmc7044",
                {"pll2_hz": 2_500_000_000, "max_sysref_hz": 2_000_000},
            )
        ),
        "vco",
    ),
    "a rule with another E than the link": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _bench_pll_with_e(2),
        "rx.jesd.E",
    ),
    "a rule with another E than a link that does not state one": (
        static.test_sysref_policy_repeats_the_settings_of_the_chip,
        lambda: _bench_pll_at_half_the_sysref(),
        "rx.jesd.E",
    ),
    "another rate into the clock chip": (
        static.test_design_states_what_the_reference_states,
        lambda: _with(vcxo_hz=122.88e6),
        "Fraction",
    ),
    "an oscillator that clocks nothing": (
        static.test_the_oscillator_of_a_board_without_a_clock_chip_clocks_it,
        lambda: _fixed(125e6),
        "the oscillator of 125000000.0 Hz clocks none of",
    ),
    "a count typed as a rate": (
        static.test_counts_are_integers_and_rates_are_not_small,
        lambda: _with(
            {"clock": {"vco": Val(3e9, "dt"), "n2": Val(30.0, "dt")}}
        ),
        "clock.n2 = 30.0: write a divider or count as an integer",
    ),
    "a waiver of something the reference does not have": (
        static.test_waivers_have_a_reason,
        lambda: _with({"waived": {"clock.m9": "the model cannot reach it"}}),
        "waived 'clock.m9' names no value or row",
    ),
    "a conflict about a role id": (
        static.test_conflicts_name_a_value_or_an_output,
        lambda: _with(
            {
                "conflicts": (
                    Conflict("rx.fpga-ref", "dt", {"dt": 1, "hdl": 2}, {}),
                )
            }
        ),
        "conflict path 'rx.fpga-ref' names no value",
    ),
    "an FPGA link that is not the link times the chips": (
        static.test_the_fpga_link_is_the_link_times_the_chips,
        lambda: _with(**_links(reference={"fpga_jesd": {"L": Val(8, "hdl")}})),
        "rx.fpga_jesd.L",
    ),
}


@pytest.mark.parametrize("case", list(CASES))
def test_a_broken_entry_is_refused(case):
    check, make, text = CASES[case]
    with pytest.raises((AssertionError, ValueError), match=text):
        check(make())


@pytest.mark.parametrize(
    "source, cite, good",
    [
        ("dt", "arch/arm/boot/dts/adi-daq2.dtsi:107", True),
        ("dt", "adi-daq2.dtsi:42,59,151 (DAC_CLK)", True),
        ("runtime", "drivers/iio/frequency/ad9523.c:798-871 (rate)", True),
        ("hdl", "make_parameters.txt JESD_MODE=8B10B", True),
        ("hdl", "projects/daq2/zcu102/system_project.tcl:51", True),
        ("profile", "id00_uc06.json jesd_params.F=1", True),
        ("dt", "x", False),
        ("dt", "TODO", False),
        ("dt", "adi-daq2.dtsi", False),
        ("dt", "adi-daq2.dtsi:0", False),
        ("dt", "adi-daq2.dtsi:<line>", False),
        ("dt", "make_parameters.txt JESD_MODE=8B10B", False),
        ("hdl", "make_parameters.txt", False),
        ("runtime", "the driver computes it", False),
    ],
)
def test_a_citation_is_a_file_and_a_line(source, cite, good):
    clock = {
        **synthetic.BENCH_MXFE_REFERENCE.clock,
        "vco": Val(3e9, source, cite=cite),
    }
    preset = _with({"clock": clock})
    if good:
        static.test_sources_and_citations(preset)
        return
    with pytest.raises(AssertionError, match="clock.vco"):
        static.test_sources_and_citations(preset)
