"""Every entered reference is consistent with itself and with its design.

Arithmetic only: no system is built and no solver is used. The tests run
for each Kuiper entry that has a reference, so a family that is entered is
covered without a change here.
"""

from fractions import Fraction

import pytest

from adijif import boards
from adijif.boards import jesd_modes, sysref_policy
from adijif.boards.reference import TOLERANCE_HZ, iter_values
from adijif.boards.roles import ROLE_KINDS
from adijif.boards.types import SOURCES
from adijif.registry import COMPONENT_REGISTRY

from . import manifest

WITH_REFERENCE = [
    entry.boot_dir
    for entry in boards.kuiper_entries()
    if entry.reference is not None
]

ENCODING = {"jesd204b": Fraction(10, 8), "jesd204c": Fraction(66, 64)}

pytestmark = pytest.mark.parametrize("boot_dir", WITH_REFERENCE)


def _reference(boot_dir):
    return boards.from_kuiper(boot_dir).reference


def test_every_buildable_entry_has_a_reference(boot_dir):
    assert set(manifest.BUILDABLE) <= set(WITH_REFERENCE)
    assert boards.from_kuiper(boot_dir).design is not None


def test_sources_and_citations(boot_dir):
    reference = _reference(boot_dir)
    assert reference.evidence
    for path, value in iter_values(reference):
        assert value.source in SOURCES, path
        if value.asserted:
            assert value.cite, f"{path} is asserted and cites no file"
        for source in value.alt:
            assert source in SOURCES and source != value.source, path


def test_framing_identity(boot_dir):
    # M * S * Np == 8 * L * F
    for link in _reference(boot_dir).links:
        jesd = {key: value.value for key, value in link.jesd.items()}
        assert jesd["M"] * jesd["S"] * jesd["Np"] == (
            8 * jesd["L"] * jesd["F"]
        ), link.name
        assert jesd["N"] <= jesd["Np"], link.name
        assert jesd["jesd_class"] in ENCODING, link.name
        assert jesd["subclass"] in (0, 1), link.name


def test_lane_rate_arithmetic(boot_dir):
    for link in _reference(boot_dir).links:
        jesd = {key: value.value for key, value in link.jesd.items()}
        rate = (
            Fraction(link.sample_rate_hz.value)
            * jesd["M"]
            * jesd["Np"]
            * ENCODING[jesd["jesd_class"]]
            / jesd["L"]
        )
        stated = Fraction(link.lane_rate_hz.value)
        assert abs(rate - stated) <= TOLERANCE_HZ, link.name


def test_output_rate_times_divider_is_the_parent_rate(boot_dir):
    reference = _reference(boot_dir)
    labels = [output.label for output in reference.outputs]
    assert len(set(labels)) == len(labels)
    channels = [o.channel for o in reference.outputs if o.channel is not None]
    assert len(set(channels)) == len(channels)
    for output in reference.outputs:
        if output.divider is None:
            continue
        assert output.parent in reference.clock, output.label
        parent = Fraction(reference.clock[output.parent].value)
        rate = Fraction(output.rate_hz.value)
        assert rate * output.divider.value == parent, output.label


def test_design_states_what_the_reference_states(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    reference = preset.reference
    by_name = {link.name: link for link in preset.design.links}
    assert set(by_name) == {link.name for link in reference.links}
    for ref in reference.links:
        link = by_name[ref.name]
        jesd = {key: value.value for key, value in ref.jesd.items()}
        for key, value in link.jesd.items():
            assert jesd[key] == value, f"{ref.name}.{key}"
        assert link.jesd_class == jesd["jesd_class"]
        assert link.subclass == jesd["subclass"]
        assert Fraction(link.sample_rate_hz) == Fraction(
            ref.sample_rate_hz.value
        )
        assert abs(link.lane_rate_hz - Fraction(ref.lane_rate_hz.value)) <= (
            TOLERANCE_HZ
        )
        if ref.xcvr_pll is not None:
            assert link.xcvr_pll == ref.xcvr_pll.value
        if ref.out_clk is not None:
            assert link.out_clk == ref.out_clk.value
    vcxo = preset.design.vcxo_hz or preset.board.clock.vcxo_hz
    assert vcxo is not None
    assert Fraction(vcxo) == Fraction(reference.clock["vcxo"].value)
    for key, value in preset.design.clock_attrs.items():
        if key in reference.clock:
            assert reference.clock[key].value == value, key


def test_each_link_resolves_to_exactly_one_mode(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    parts = {slot.slot: slot.part for slot in preset.converters}
    for link in preset.design.links:
        part = COMPONENT_REGISTRY["converter"][parts[link.slot]]
        part = getattr(part, link.path) if link.path else part
        modes = jesd_modes.matching_modes(
            part, link.jesd_class, link.jesd, link.mode_hint
        )
        assert len(modes) == 1, f"{link.name}: {modes}"


def test_sysref_policy_reproduces_the_stored_sysref(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    assert preset.design.sysref is not None
    rate = sysref_policy.evaluate(preset.design.sysref, preset.design.links)
    sysrefs = [
        output
        for output in preset.reference.outputs
        if any(role.endswith("sysref") for role in output.roles)
    ]
    assert sysrefs
    for output in sysrefs:
        assert Fraction(output.rate_hz.value) == rate, output.label
    for link in preset.design.links:
        if link.subclass == 1:
            lmfc = sysref_policy.link_lmfc_lemc_hz(link)
            assert (lmfc / rate).denominator == 1, link.name


def test_roles_are_well_formed(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    reference = preset.reference
    names = {slot.slot for slot in preset.converters}
    names |= {link.name for link in preset.design.links}
    names |= {node.name for node in preset.board.plls}
    used = []
    for output in reference.outputs:
        for role in output.roles:
            name, _, kind = role.rpartition(".")
            assert kind in ROLE_KINDS, role
            assert name in names, role
            used.append(role)
    assert len(set(used)) == len(used)
    for role in reference.model_only:
        assert role.rpartition(".")[2] in ROLE_KINDS, role
        assert role not in used, role
    labels = {output.label for output in reference.outputs}
    assert set(reference.board_only) <= labels


def test_conflicts_cite_two_sources(boot_dir):
    reference = _reference(boot_dir)
    for conflict in reference.conflicts:
        assert len(conflict.values) >= 2, conflict.path
        assert set(conflict.cites) == set(conflict.values), conflict.path
        assert all(conflict.cites.values()), conflict.path
        assert set(conflict.values) <= set(SOURCES), conflict.path
        assert conflict.chosen in conflict.values, conflict.path
        assert conflict.note, conflict.path
    # A value that keeps a losing alternative has its conflict written up
    paths = {conflict.path for conflict in reference.conflicts}
    for path, value in iter_values(reference):
        if value.alt:
            assert path in paths, path
            conflict = next(c for c in reference.conflicts if c.path == path)
            assert conflict.chosen == value.source
            for source, alt in value.alt.items():
                assert conflict.values[source] == alt


def test_waivers_have_a_reason(boot_dir):
    reference = _reference(boot_dir)
    paths = {path for path, _ in iter_values(reference)}
    for path, reason in reference.waived.items():
        assert len(reason) > 20, path
        assert path.startswith(("outputs.", "model_only")) or path in paths
