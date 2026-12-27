"""Every entered reference is consistent with itself and with its design.

Arithmetic only: no system is built and no solver is used. The tests run
for each Kuiper entry that has a reference, so a family that is entered is
covered without a change here, and for the invented boards of
``synthetic.py``, which hold the shapes the entered families do not have
yet.

Each test takes the preset as its one argument, so it can be called on a
preset that is not registered.
"""

import itertools
import re
from fractions import Fraction

import pytest

from adijif import boards
from adijif.boards import jesd_modes, roles, sysref_policy
from adijif.boards.reference import (
    CHIP_KINDS,
    TOLERANCE_HZ,
    chip_kind,
    chip_values,
    gaps,
    is_not_modelled,
    iter_values,
    known_paths,
    parent_rate,
)
from adijif.boards.roles import ROLE_KINDS
from adijif.boards.types import SOURCES
from adijif.registry import COMPONENT_REGISTRY

from . import linux_ad917x, linux_ad9081, linux_xcvr, manifest, synthetic

WITH_REFERENCE = [
    item.boot_dir for item in boards.kuiper_entries() if item.reference
]

PRESETS = {name: boards.from_kuiper(name) for name in WITH_REFERENCE}
PRESETS.update(synthetic.PRESETS)

ENCODING = {"jesd204b": Fraction(10, 8), "jesd204c": Fraction(66, 64)}


@pytest.fixture(params=list(PRESETS))
def preset(request):
    return PRESETS[request.param]


def test_every_buildable_entry_has_a_reference():
    assert set(manifest.BUILDABLE) <= set(WITH_REFERENCE)
    assert len(PRESETS) == len(WITH_REFERENCE) + len(synthetic.PRESETS)


def test_a_reference_comes_with_a_design(preset):
    assert preset.reference is not None
    assert preset.design is not None


# A file and a line, or, for a value an HDL parameter list or a profile
# states by name, the file and the parameter
FILE = r"[\w.+/-]+\.\w+"
FILE_AND_LINE = re.compile(rf"{FILE}:[1-9]\d*")
FILE_AND_KEY = re.compile(rf"{FILE}\b.*[\w.-]+=\S")
BY_KEY = ("hdl", "profile")


def test_sources_and_citations(preset):
    reference = preset.reference
    assert reference.evidence
    for path, value in iter_values(reference):
        assert value.source in SOURCES, path
        if value.asserted:
            assert value.cite, f"{path} is asserted and cites no file"
            assert FILE_AND_LINE.search(value.cite) or (
                value.source in BY_KEY and FILE_AND_KEY.search(value.cite)
            ), f"{path}: {value.cite!r} is no file and line"
        for source in value.alt:
            assert source in SOURCES and source != value.source, path


# Values of the source "part", by boot directory. No file of the release has
# the number, so each one needs a reason to be here
OF_THE_PART = {
    # The DAC has one K, and the driver reads it back
    "zynqmp-zcu102-rev10-ad9172-fmc-ebz-mode4": {"tx.jesd.K"},
    "zynq-zc706-adv7511-ad9172-fmc-ebz": {"tx.jesd.K"},
}


def test_a_value_of_the_part_is_read_back_and_in_the_data_sheet(preset):
    found = {
        path: value
        for path, value in iter_values(preset.reference)
        if value.source == "part"
    }
    assert set(found) == OF_THE_PART.get(preset.entry.boot_dir, set())
    for path, value in found.items():
        assert re.search(r"drivers/[\w/]+\.c:\d+", value.cite), path
        assert re.search(r"data sheet, Rev\. \w, tables? \d+", value.cite), path


JESD_REQUIRED = ("M", "L", "F", "S", "K", "Np", "N", "jesd_class", "subclass")
JESD_OPTIONAL = ("CS", "HD", "E")
# What the mode table of a part does not fix: the builder sets these from
# the design, and leaves the default of the model where the design is
# silent
JESD_SET_BY_THE_DESIGN = ("N", "CS", "HD")


def test_the_reference_states_the_framing_and_the_design_sets_it(preset):
    by_name = {link.name: link for link in preset.design.links}
    deviating = {item.key for item in preset.design.deviations}
    for ref in preset.reference.links:
        missing = [key for key in JESD_REQUIRED if key not in ref.jesd]
        assert not missing, f"{ref.name}.jesd lacks {', '.join(missing)}"
        unknown = set(ref.jesd) - set(JESD_REQUIRED) - set(JESD_OPTIONAL)
        assert not unknown, f"{ref.name}.jesd: unknown {sorted(unknown)}"
        link = by_name.get(ref.name)
        assert link is not None, f"no link {ref.name!r} in the design"
        for key in JESD_SET_BY_THE_DESIGN:
            if key in ref.jesd and ref.jesd[key].asserted:
                if f"{ref.name}.jesd.{key}" in deviating:
                    continue
                assert getattr(link, key) is not None, (
                    f"the reference asserts {ref.name}.jesd.{key} and the"
                    f" LinkSetup leaves {key} to the default of the model"
                )


def test_what_is_not_compared_is_declared(preset):
    # A value every reference asserts that this one lacks, a value neither
    # the model nor a rule has an answer for, a clock every board has that
    # no output states: each is declared in not_modelled with its reason,
    # where a reader of the entry finds it.
    if preset.status == "blocked":
        pytest.skip("blocked, and nothing is compared")
    silent = {
        path: why
        for path, why in gaps(preset).items()
        if not is_not_modelled(preset.reference, path)
    }
    assert not silent, "not compared and not declared: " + "; ".join(
        f"{path} ({why})" for path, why in silent.items()
    )


def test_counts_are_integers_and_rates_are_not_small(preset):
    # A float is a rate, compared within a hertz; an integer is a count,
    # compared exactly. A small float is a count that was typed as a rate.
    for path, value in iter_values(preset.reference):
        if isinstance(value.value, float):
            assert abs(value.value) >= 1000, (
                f"{path} = {value.value!r}: write a divider or count as an"
                " integer"
            )
        for output in preset.reference.outputs:
            assert not isinstance(output.rate_hz.value, bool)


def test_framing_identity(preset):
    # M * S * Np == 8 * L * F
    for link in preset.reference.links:
        jesd = {key: value.value for key, value in link.jesd.items()}
        assert jesd["M"] * jesd["S"] * jesd["Np"] == (
            8 * jesd["L"] * jesd["F"]
        ), link.name
        # Control bits take the place of tail bits
        bits = jesd["N"] + jesd.get("CS", 0)
        assert bits <= jesd["Np"], f"{link.name}: N + CS"
        assert jesd["jesd_class"] in ENCODING, link.name
        assert jesd["subclass"] in (0, 1), link.name
        if jesd["jesd_class"] == "jesd204c":
            # A multiframe is a whole number of multiblocks of 256 octets
            multiblocks = Fraction(jesd["F"] * jesd["K"], 256)
            assert multiblocks.denominator == 1, f"{link.name}: F * K"
            assert jesd.get("E", multiblocks) == multiblocks, (
                f"{link.name}: F * K is not 256 * E"
            )


def test_the_fpga_link_is_the_link_times_the_chips(preset):
    # Chips that share a slot share one FPGA link, which has the
    # converters and lanes of all of them and the framing of one
    instances = {slot.slot: slot.instances for slot in preset.converters}
    slots = {link.name: link.slot for link in preset.design.links}
    for link in preset.reference.links:
        count = instances[slots[link.name]]
        for key, value in link.fpga_jesd.items():
            assert key in link.jesd, f"{link.name}.fpga_jesd.{key}"
            scale = count if key in ("M", "L") else 1
            assert value.value == link.jesd[key].value * scale, (
                f"{link.name}.fpga_jesd.{key}"
            )
    assert set(preset.reference.converters) <= set(instances)


def test_lane_rate_arithmetic(preset):
    for link in preset.reference.links:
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


def test_output_rate_times_divider_is_the_parent_rate(preset):
    reference = preset.reference
    labels = [output.label for output in reference.outputs]
    assert len(set(labels)) == len(labels)
    # A channel number belongs to one chip: channel 2 of a second clock
    # chip is not channel 2 of the first
    channels = [
        (output.chip, output.channel)
        for output in reference.outputs
        if output.channel is not None
    ]
    assert len(set(channels)) == len(channels)
    for output in reference.outputs:
        if output.divider is None:
            continue
        parent = parent_rate(reference, preset, output)
        assert parent is not None, (
            f"{output.label}: parent {output.parent!r} is no expected value"
            f" of chip {output.chip!r}"
        )
        rate = Fraction(output.rate_hz.value)
        assert rate * output.divider.value == parent, output.label


# Output channels per part, numbered from 0, at Linux 4b2e305bc496 in
# drivers/iio/frequency
CHANNELS = {
    "ad9516": 10,  # ad9517.c:952
    "ad9523_1": 14,  # ad9523.c:245
    "ad9528": 14,  # ad9528.c:228
    "adf4030": 10,  # adf4030.c:162
    "hmc7044": 14,  # hmc7044.c:218
}


def test_channels_are_those_of_the_chip(preset):
    # Only the solution of an AD9516 has channel numbers, and the report
    # compares those. This is all that holds the others: two channels of the
    # right chip that are swapped are not found.
    parts = {node.name: node.part.lower() for node in preset.plls}
    parts.update((n.name, n.part.lower()) for n in preset.board.upstream)
    if preset.board.clock is not None:
        parts[""] = preset.board.clock.part.lower()
    for output in preset.reference.outputs:
        count = CHANNELS.get(parts.get(output.chip))
        if count is None:
            continue
        if output.channel is None:
            assert preset.status == "blocked", f"{output.label}: no channel"
            continue
        assert output.channel in range(count), (
            f"{output.label}: channel {output.channel} of"
            f" {parts[output.chip]}, which has 0 to {count - 1}"
        )


def test_outputs_name_a_chip_of_the_preset(preset):
    reference = preset.reference
    board = preset.board
    # One name, one chip
    names = [node.name for node in preset.plls]
    names += [node.name for node in board.upstream]
    names += [slot.slot for slot in preset.converters]
    assert len(set(names)) == len(names)
    assert not {"", "fpga", "clock"} & set(names)
    for output in reference.outputs:
        assert chip_kind(preset, output.chip) in CHIP_KINDS, output.label
    for name in reference.plls:
        assert chip_kind(preset, name) == "pll", name
    for name in reference.upstream:
        assert chip_kind(preset, name) in ("mirror", "solved", "named"), name
    upstream = {node.name: node for node in board.upstream}
    for name, values in reference.upstream.items():
        node = upstream[name]
        if "vcxo" in values and node.vcxo_hz is not None:
            assert Fraction(values["vcxo"].value) == Fraction(node.vcxo_hz)
        if node.mirrors_clock:
            # Set up like the clock chip: the same values where both state
            # one
            for key, value in values.items():
                if key in reference.clock:
                    assert value.value == reference.clock[key].value, key
    # A chip that is solved on its own is solved for the outputs the
    # reference lists for it, at the rates the reference states
    for node in board.upstream:
        listed = {
            output.label: output
            for output in reference.outputs
            if output.chip == node.name
        }
        if chip_kind(preset, node.name) != "solved":
            continue
        assert set(listed) == set(node.outputs), node.name
        for label, output in listed.items():
            assert not output.roles, label
            assert Fraction(output.rate_hz.value) == Fraction(
                node.outputs[label]
            ), label


def test_design_states_what_the_reference_states(preset):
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
        for name, value in (link.xcvr_pll_dividers or {}).items():
            assert value == ref.fpga[name].value, f"{ref.name}.fpga.{name}"
    # The rate into the clock chip, where the release states one. A board
    # that takes fixed rates from outside states none.
    clock = preset.board.clock
    vcxo = preset.design.vcxo_hz
    if vcxo is None and clock is not None:
        vcxo = clock.vcxo_hz
    if "vcxo" in reference.clock:
        assert vcxo is not None, "the reference states a rate the design lacks"
        assert Fraction(vcxo) == Fraction(reference.clock["vcxo"].value)
    for key, value in preset.design.clock_attrs.items():
        if key in reference.clock:
            assert reference.clock[key].value == value, key


def test_the_oscillator_of_a_board_without_a_clock_chip_clocks_it(preset):
    # A solve repeats the rate and uses it for nothing, unless a PLL runs on
    # it. Then it is the rate of an output, or it is mistyped
    node = preset.board.clock
    if not roles.is_a_fixed_source(node):
        return
    vcxo = preset.design.vcxo_hz or node.vcxo_hz
    if vcxo is None or any(
        "vcxo" in (pll.ref, pll.bsync_ref) for pll in preset.plls
    ):
        return
    assert vcxo in node.outputs.values(), (
        f"the oscillator of {vcxo} Hz clocks none of {dict(node.outputs)}"
    )


DIVIDERS = ("m", "n", "n1", "n2")
CARRIER_XCVR = {
    "zcu102": "GTHE4",
    "adrv2crr_fmc": "GTHE4",
    "zc706": "GTXE2",
}
# adi,vco1-max-khz of a device tree, zynq-zc706-adv7511-fmcdaq3.dts:129,152
VCO1_MAX_KHZ = {"zynq-zc706-adv7511-fmcdaq3-revC": 12_333_340}


def test_transceiver_dividers_are_those_the_driver_finds(preset):
    # A solve cannot tell sets with one VCO apart, and a pinned one repeats
    # what it is given. This is what holds the numbers.
    reference = preset.reference
    rates = {
        role: Fraction(output.rate_hz.value)
        for output in reference.outputs
        for role in output.roles
    }
    for ref in reference.links:
        stated = {
            name: value.value
            for name, value in ref.fpga.items()
            if name in (*DIVIDERS, "d")
        }
        if not set(stated) & set(DIVIDERS):
            continue
        kind = CARRIER_XCVR[preset.carrier]
        ref_khz = round(rates[f"{ref.name}.fpga-ref"] / 1000)
        lane = Fraction(ref.lane_rate_hz.value) / 1000
        # Cut to whole kilohertz or rounded, the driver finds the same
        for lane_khz in {int(lane), round(lane)}:
            if ref.xcvr_pll.value == "XCVR_CPLL":
                found = linux_xcvr.cpll(kind, ref_khz, lane_khz)
            else:
                found = linux_xcvr.qpll(
                    kind,
                    ref_khz,
                    lane_khz,
                    VCO1_MAX_KHZ.get(preset.entry.boot_dir),
                    second=ref.xcvr_pll.value == "XCVR_QPLL1",
                )
            assert stated == found, ref.name


# Lane rate in bits per second and reference in hertz of each Versal tree, with
# the VCO of the LCPLL in hertz and the whole feedback divider over M = 1.
VERSAL_VCO = {
    (24.75e9, 375e6): (12.375e9, 33),
    (11.88e9, 360e6): (11.88e9, 33),
    (11.88e9, 180e6): (11.88e9, 66),
    (20.625e9, 312.5e6): (10.3125e9, 33),
}


def test_a_versal_reference_derives_the_vco_and_states_no_dividers(preset):
    # The wizard of Vivado works the dividers out, and no source has them: a
    # number for one could only be copied from the solver
    if preset.entry.arch != "versal":
        pytest.skip("a carrier with a driver for the transceivers")
    rates = {
        role: output.rate_hz.value
        for output in preset.reference.outputs
        for role in output.roles
    }
    for ref in preset.reference.links:
        assert ref.xcvr_pll.value == "XCVR_LCPLL"
        assert ref.out_clk.value == "XCVR_PROGDIV_CLK"
        assert {ref.xcvr_pll.source, ref.out_clk.source} == {"hdl"}
        assert set(ref.fpga) == {"vco", "sdm_data"}, ref.name
        lane = ref.lane_rate_hz.value
        vco, n = VERSAL_VCO[lane, rates[f"{ref.name}.fpga-ref"]]
        assert ref.fpga["vco"].value == vco
        assert ref.fpga["sdm_data"].value == 0
        assert {value.source for value in ref.fpga.values()} == {"derived"}
        assert rates[f"{ref.name}.fpga-ref"] * n == vco
        # DS957 and DS959: the VCO of the LCPLL runs at 8 to 16.375 GHz
        products = {d * rate for d in (1, 2, 4, 8, 16) for rate in (1, 2)}
        in_range = {
            lane * product / 2
            for product in products
            if 8e9 <= lane * product / 2 <= 16.375e9
        }
        assert in_range == {vco}


def test_asserted_transceiver_dividers_are_pinned(preset):
    # Without the pin the solver may return another set of the same VCO,
    # and a match is luck
    if preset.status == "blocked":
        pytest.skip("blocked, and not solved")
    by_name = {link.name: link for link in preset.design.links}
    for ref in preset.reference.links:
        asserted = {
            name
            for name in DIVIDERS
            if name in ref.fpga and ref.fpga[name].asserted
        }
        pinned = set(by_name[ref.name].xcvr_pll_dividers or ())
        assert asserted <= pinned, ref.name


ON_CHIP_PLL = ("r", "d", "m_vco", "n_vco")


def _mxfe_makes(part, device, dac, r, d, m_vco, n_vco):
    """Whether a set makes the DAC clock within the limits of the PLL."""
    return (
        part.pfd_min <= Fraction(device, r) <= part.pfd_max
        and part.vco_min <= dac * d <= part.vco_max
        and device * m_vco * n_vco == dac * d * r
    )


def _ad917x_makes(part, device, dac, m_div, n_div, vco_div):
    """The same for the PLL of an AD9172, with the limits of its data sheet."""
    vco = dac * vco_div
    highest = 225e6 if 9.96e9 <= vco <= 10.87e9 else 770e6
    return (
        25e6 <= Fraction(device, m_div) <= highest
        # Three times the lowest DAC clock behind the divider by 3
        and 8.73e9 <= vco <= 12.42e9
        and device * 8 * n_div == vco * m_div
    )


_MXFE = (ON_CHIP_PLL, linux_ad9081.dividers, _mxfe_makes)
# By part with an on-chip PLL: names of the dividers, the search of its
# driver, and the equation. A part with dividers and no line here fails
ON_CHIP_PLLS = {
    "ad9081": _MXFE,
    "ad9082": _MXFE,
    "ad9209": _MXFE,
    "ad9172": (
        ("m_div", "n_div", "vco_div"),
        linux_ad917x.dividers,
        _ad917x_makes,
    ),
}


def _on_its_pll(preset):
    """Slots with a part on its on-chip PLL, with the stated values."""
    for slot in preset.converters:
        stated = preset.reference.converters.get(slot.slot, {})
        model = COMPONENT_REGISTRY["converter"].get(slot.part)
        if not getattr(model, "_on_chip_pll_dividers", ()):
            continue
        # Set in every design, or the part takes its own default
        if slot.attrs["clocking_option"] == "integrated_pll":
            yield slot, stated


@pytest.mark.parametrize("part", ON_CHIP_PLLS)
def test_the_on_chip_plls_are_named_as_in_the_model(part):
    model = COMPONENT_REGISTRY["converter"][part]
    assert set(ON_CHIP_PLLS[part][0]) <= set(model._on_chip_pll_dividers)


def _converter_clocks(preset, slot):
    """Device clock and DAC clock of a slot, in whole hertz."""
    (device,) = (
        output.rate_hz.value
        for output in preset.reference.outputs
        if f"{slot.slot}.device-clock" in output.roles
    )
    links = {link.name: link.converter for link in preset.reference.links}
    if "tx" in links:
        dac = links["tx"]["converter_clock"].value
    else:
        # A part without a DAC divides the clock of the PLL for its ADCs
        dac = links["rx"]["converter_clock"].value
        dac *= preset.reference.converters[slot.slot]["l"].value
    assert device == int(device) and dac == int(dac)
    return int(device), int(dac)


def test_on_chip_dividers_are_those_the_driver_finds(preset):
    for slot, stated in _on_its_pll(preset):
        names, dividers, _ = ON_CHIP_PLLS[slot.part]
        found = dividers(*_converter_clocks(preset, slot))
        assert found == {
            name: stated[f"pll_config.{name}"].value for name in names
        }
        assert all(stated[f"pll_config.{name}"].asserted for name in names)


@pytest.mark.parametrize(
    "device, found",
    [
        # 12 GHz / 46.875 MHz is 256, 0 in the 8 bits the driver has for it
        (46_875_000, None),
        # So is 11.79648 GHz / 46.08 MHz. For 30.72 MHz it is 384, which is
        # left as 128
        (46_080_000, None),
        (30_720_000, None),
        # 12 GHz / 50 MHz is 240: 5 * 48, the first of the feedback factors
        (50_000_000, (1, 1, 5, 48)),
    ],
)
def test_the_driver_has_8_bits_for_the_feedback(device, found):
    dac = 11_796_480_000 if device % 1_280_000 == 0 else 12_000_000_000
    sets = linux_ad9081.dividers(device, dac)
    assert sets == (found and dict(zip(ON_CHIP_PLL, found, strict=True)))


@pytest.mark.parametrize(
    "device, dac, found",
    [
        # The evaluation board: 11796 MHz / 368.64 MHz / 8, rounded twice
        (368_640_000, 11_796_480_000, (1, 4, 1)),
        # 737.28 MHz is over 500 MHz: divided by 2
        (737_280_000, 11_796_480_000, (2, 4, 1)),
        # 220 MHz for a VCO of 10 GHz: 250 / 2
        (250_000_000, 10_000_000_000, (2, 10, 1)),
        # 6 GHz * 2 and 3 GHz * 3
        (500_000_000, 6_000_000_000, (1, 3, 2)),
        (375_000_000, 3_000_000_000, (1, 3, 3)),
        # Between the ranges, and above what the driver takes
        (100_000_000, 7_000_000_000, None),
        (100_000_000, 12_100_000_000, None),
    ],
)
def test_the_driver_of_the_ad9172_finds_one_set(device, dac, found):
    names = ON_CHIP_PLLS["ad9172"][0]
    assert linux_ad917x.dividers(device, dac) == (
        found and dict(zip(names, found, strict=True))
    )


def test_the_driver_of_the_ad9172_rounds_without_a_check():
    # 245.76 MHz * 48 is the DAC clock, and 48 / 8 is whole. 409.6 MHz goes
    # 28.8 times into it. The driver takes 29, and 4 for 29 / 8, which stands
    # for a VCO at 13.1 GHz
    names = ON_CHIP_PLLS["ad9172"][0]
    found = linux_ad917x.dividers(245_760_000, 11_796_480_000)
    assert tuple(found[name] for name in names) == (1, 6, 1)
    found = linux_ad917x.dividers(409_600_000, 11_796_480_000)
    assert tuple(found[name] for name in names) == (1, 4, 1)
    assert 409_600_000 * 8 * 4 > 12_600_000_000


def test_the_design_leaves_one_set_of_on_chip_dividers(preset):
    # Where it leaves several, the solver takes any of them and a match is
    # luck
    for slot, stated in _on_its_pll(preset):
        part = COMPONENT_REGISTRY["converter"][slot.part]()
        for name, value in slot.attrs.items():
            setattr(part, name, value)
        names, _, makes = ON_CHIP_PLLS[slot.part]
        left = part._clock_dividers()
        device, dac = _converter_clocks(preset, slot)
        sets = [
            values
            for values in itertools.product(*(left[name] for name in names))
            if makes(part, device, dac, *values)
        ]
        # The set the driver finds is the exact one, whatever it rounds
        assert sets == [
            tuple(stated[f"pll_config.{name}"].value for name in names)
        ]


def test_a_bypassed_pll_has_no_dividers(preset):
    for slot in preset.converters:
        if slot.attrs.get("clocking_option") == "direct":
            stated = preset.reference.converters.get(slot.slot, {})
            assert not any(name.startswith("pll_config") for name in stated)


def test_each_link_resolves_to_exactly_one_mode(preset):
    # The link object is found the way the builder finds it: a part with
    # several links holds each in an object of its own, which exists on an
    # instance only
    models = COMPONENT_REGISTRY["converter"]
    parts = {slot.slot: slot.part for slot in preset.converters}
    missing = sorted(p for p in parts.values() if p.lower() not in models)
    if missing:
        # The preset is blocked on the part, and says so
        assert preset.status == "blocked"
        for part in missing:
            assert any(repr(part) in text for text in preset.blockers)
        pytest.skip(f"adijif has no converter model {', '.join(missing)}")
    objects = {slot: models[part.lower()]() for slot, part in parts.items()}
    for link in preset.design.links:
        held = objects[link.slot].nested_links
        if link.path and link.path not in held:
            # The model of the part does not hold this link (the
            # observation receiver of an ADRV9009). The preset is blocked
            # on it, and says so; the other links are still resolved.
            assert preset.status == "blocked"
            text = f"link {link.name!r} is on part {link.path!r}"
            assert any(text in blocker for blocker in preset.blockers)
            continue
        obj = roles.link_object(objects[link.slot], link.path, link.name)
        # Most mode tables have no column for N. The model takes any value
        # of this list, so a legal N that is not the board's shows here
        # only when it leaves the list.
        assert link.N in obj.N_available, (
            f"{link.name}: N = {link.N}, the part has {obj.N_available}"
        )
        mode = jesd_modes.resolve_mode(
            obj, link.jesd_class, link.jesd, link.mode_hint
        )
        assert mode in jesd_modes.matching_modes(
            obj, link.jesd_class, link.jesd, link.mode_hint
        )
        for item in preset.design.deviations:
            if item.key == f"{link.name}.jesd.HD":
                # What the release sets and the mode table does not have
                row = obj.quick_configuration_modes[link.jesd_class][mode]
                assert row["HD"] != item.value, f"{item.key} is no deviation"
                stated = preset.reference.links
                (ref,) = [ref for ref in stated if ref.name == link.name]
                assert ref.jesd["HD"].value == item.value


def test_sysref_policy_reproduces_the_stored_sysref(preset):
    design, reference = preset.design, preset.reference
    sysrefs = [
        output
        for output in reference.outputs
        if any(role.endswith("sysref") for role in output.roles)
    ]
    # SYSREF a clock chip or a PLL makes, as opposed to the FPGA
    made = [o for o in sysrefs if chip_kind(preset, o.chip) != "fpga"]
    subclass1 = [link for link in design.links if link.subclass == 1]
    if not subclass1:
        # A clock chip can make SYSREF all the same. The output then says
        # what it is wired to, so that the rule below holds for it as well
        silent = [
            output.label
            for output in reference.outputs
            if output.enabled
            and not output.roles
            and "sysref" in output.label.lower()
        ]
        assert not silent, f"{silent} are switched on and have no role"
    if design.sysref is None:
        # No rule is right only when no clock chip makes SYSREF: the FPGA
        # does, or the board has none and the model's request is declared,
        # or the links are subclass 0 and the outputs are switched off
        assert not made, (
            f"{made[0].label} is a SYSREF of a clock chip and the design"
            " has no SysrefPolicy"
        )
        served = {role for output in sysrefs for role in output.roles}
        for link in subclass1:
            role = f"{link.name}.sysref"
            assert role in served or role in reference.model_only, role
        pytest.skip("no clock chip makes SYSREF")
    rate = sysref_policy.evaluate(design.sysref, design.links)
    assert made
    for output in sysrefs:
        assert Fraction(output.rate_hz.value) == rate, output.label
    for link in subclass1:
        lmfc = sysref_policy.link_lmfc_lemc_hz(link)
        assert (lmfc / rate).denominator == 1, link.name


def test_sysref_policy_repeats_the_settings_of_the_chip(preset):
    # The inputs of the rule are typed a second time. They are those of the
    # chip that makes SYSREF: a rule evaluated for another PLL setup can
    # give the right rate by chance.
    design, reference = preset.design, preset.reference
    policy = design.sysref
    if policy is None:
        pytest.skip("no SYSREF rule")
    on_pll = policy.rule == "adf4030"
    kinds = ("pll",) if on_pll else ("clock", "mirror")
    outputs = [
        output
        for output in reference.outputs
        if any(role.endswith("sysref") for role in output.roles)
        and chip_kind(preset, output.chip) in kinds
    ]
    inputs = sysref_policy.chip_inputs(policy)
    for chip in {output.chip for output in outputs}:
        stated = {
            key: value.value
            for key, value in chip_values(reference, preset, chip).items()
        }
        for key, value in inputs.items():
            if key in stated:
                assert Fraction(value) == Fraction(stated[key]), key
    if not on_pll and preset.board.clock is not None:
        pinned = {**preset.board.clock.attrs, **design.clock_attrs}
        for key, value in inputs.items():
            if key in pinned and not isinstance(pinned[key], tuple):
                assert Fraction(value) == Fraction(pinned[key]), key
    source = sysref_policy.source_hz(policy)
    for output in outputs:
        parent = parent_rate(reference, preset, output)
        if source is not None and parent is not None:
            assert parent == source, (
                f"{output.label}: the rule divides {source} Hz and the"
                f" reference {parent} Hz"
            )
    for name, value in policy.params.get("multiblocks_in_emb", {}).items():
        jesd = {link.name: link.jesd for link in reference.links}[name]
        if jesd["jesd_class"].value != "jesd204c":
            continue
        # A reference need not state E, and F and K give it
        given = Fraction(jesd["F"].value * jesd["K"].value, 256)
        expected = jesd["E"].value if "E" in jesd else given
        assert value == expected, f"{name}.jesd.E"


def test_roles_are_well_formed(preset):
    reference = preset.reference
    instances = {slot.slot: slot.instances for slot in preset.converters}
    of_link = {link.name: link.slot for link in preset.design.links}
    names = set(instances) | set(of_link)
    names |= {node.name for node in preset.plls}
    used = {}
    for output in reference.outputs:
        for role in output.roles:
            name, _, kind = role.rpartition(".")
            assert kind in ROLE_KINDS, role
            assert name in names, role
            used.setdefault(role, []).append(output)
    for role, outputs in used.items():
        # One output per role. Where several chips share a slot each has
        # its own output for the role, and they all run at one rate
        name = role.rpartition(".")[0]
        limit = instances.get(of_link.get(name, name), 1)
        assert len(outputs) <= limit, f"{role} is on {len(outputs)} outputs"
        rates = {Fraction(output.rate_hz.value) for output in outputs}
        assert len(rates) == 1, role
    for role in reference.model_only:
        assert role.rpartition(".")[2] in ROLE_KINDS, role
        assert role not in used, role
    labels = {output.label for output in reference.outputs}
    assert set(reference.board_only) <= labels
    for output in reference.outputs:
        if not output.enabled:
            # Switched off: serves nothing, and is listed as such
            assert not output.roles, output.label
            assert output.label in reference.board_only, output.label


def test_conflicts_cite_two_sources(preset):
    reference = preset.reference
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


def test_waivers_have_a_reason(preset):
    reference = preset.reference
    paths = known_paths(reference)
    for path, reason in reference.waived.items():
        assert len(reason) > 20, path
        assert path in paths, f"waived {path!r} names no value or row"
    paths |= set(gaps(preset))
    for item, reason in reference.not_modelled.items():
        assert len(reason) > 20, item
        assert any(
            path == item or path.startswith(item + ".") for path in paths
        ), f"not_modelled {item!r} names no value or row"


def test_conflicts_name_a_value_or_an_output(preset):
    # A conflict is about a value (its iter_values path), or about an
    # output or one role of it (outputs.<label>, outputs.<label>.<role>)
    reference = preset.reference
    paths = known_paths(reference)
    for conflict in reference.conflicts:
        assert conflict.path in paths, (
            f"conflict path {conflict.path!r} names no value, output or role"
        )
