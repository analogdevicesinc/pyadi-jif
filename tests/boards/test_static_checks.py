"""The static tests of the references refuse what they are there to refuse.

Each case takes an invented preset that passes, breaks one thing, and
calls the static test that has to notice.
"""

import dataclasses

import pytest

from adijif.boards.types import Conflict, Val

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


def _jesd(**changes):
    jesd = dict(synthetic.BENCH_MXFE_REFERENCE.links[0].jesd)
    for key, value in changes.items():
        if value is None:
            del jesd[key]
        else:
            jesd[key] = value
    return jesd


def test_the_unbroken_bench_passes():
    preset = _with()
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
    "another rate into the clock chip": (
        static.test_design_states_what_the_reference_states,
        lambda: _with(vcxo_hz=122.88e6),
        "Fraction",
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
