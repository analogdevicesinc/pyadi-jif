"""The registry of boards and of Kuiper entries. No solver is used."""

import collections
import dataclasses
import importlib
import json
import pkgutil
import re
import subprocess
import sys

import pytest

import adijif
from adijif import boards
from adijif.boards import registry, types
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot, PllNode

from . import manifest, synthetic

FAMILIES = (
    "adc_misc",
    "apollo",
    "dac_fmc",
    "daq",
    "madura",
    "mxfe",
    "mykonos",
    "talise",
)

BOARDS = {
    "ad6676evb",
    "ad9081_fmca_ebz",
    "ad9082_fmca_ebz",
    "ad9083_evb",
    "ad9084_ebz",
    "ad9144_fmc_ebz",
    "ad9154_fmc_ebz",
    "ad9172_fmc_ebz",
    "ad9209_fmca_ebz",
    "ad9695_fmc",
    "adrv9008_1",
    "adrv9008_2",
    "adrv9009",
    "adrv9009zu11eg",
    "adrv9009zu11eg_fmcomms8",
    "adrv9025",
    "adrv9371x",
    "daq2",
    "daq3",
    "fmcomms11",
    "fmcomms8",
    "stingray",
}


def test_public_names():
    for name in (
        "list_boards",
        "get_board",
        "list_presets",
        "get_preset",
        "from_kuiper",
        "kuiper_entries",
        "reference",
        "build",
        "solve",
        "check",
        "catalog",
        "register",
        "BoardNotBuildable",
        "ReferenceMismatch",
        # for a board of the user, which has no name in the registry
        "build_preset",
        "solve_preset",
        "solve_upstream",
        "PinnedSolveFailed",
        "OVERRIDE_KEYS",
        "TOLERANCE_HZ",
        "DEFAULT_RELEASE",
    ):
        assert name in boards.__all__
        assert hasattr(boards, name)
    assert adijif.boards is boards


def test_every_data_type_is_public():
    # What a design or a release module is written with, and what a
    # solve returns, can be imported from the package
    declared = {
        name
        for name, item in vars(types).items()
        if isinstance(item, type)
        and item.__module__ == types.__name__
        and not name.startswith("_")
    }
    assert declared <= set(boards.__all__), declared - set(boards.__all__)
    assert sorted(boards.__all__) == sorted(set(boards.__all__))
    namespace = {}
    exec("from adijif.boards import *", namespace)  # noqa: S102
    assert set(boards.__all__) <= set(namespace)


def test_import_does_not_load_or_solve():
    # A fresh interpreter: importing adijif must not read the board modules,
    # and so cannot build or solve anything.
    code = (
        "import sys, adijif\n"
        "from adijif.boards import registry\n"
        "assert not registry._state['loaded']\n"
        "loaded = [m for m in sys.modules if m.startswith("
        "'adijif.boards.designs.') or m.startswith('adijif.boards.releases.')]\n"
        "assert not loaded, loaded\n"
        "assert len(adijif.boards.kuiper_entries()) == 62\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)  # noqa: S603


def test_62_entries():
    entries = boards.kuiper_entries()
    assert len(entries) == 62
    assert len(manifest.LINES) == 62
    assert all(entry.release == "kuiper_2026_r1" for entry in entries)


def test_22_boards():
    assert set(boards.list_boards()) == BOARDS
    assert len(boards.list_boards()) == 22
    assert {entry.board for entry in boards.kuiper_entries()} == BOARDS


def test_entries_by_architecture():
    count = collections.Counter(e.arch for e in boards.kuiper_entries())
    assert count == {"zynqmp": 36, "versal": 12, "zynq": 13, "arria10": 1}


def test_boot_dirs_are_unique():
    dirs = [entry.boot_dir for entry in boards.kuiper_entries()]
    assert len(set(dirs)) == len(dirs)
    keys = [registry.normalize(name) for name in dirs]
    assert len(set(keys)) == len(keys)


def test_kuiper_identity_is_unique():
    ids = [
        (e.arch, e.kuiper_carrier, e.kuiper_name)
        for e in boards.kuiper_entries()
    ]
    assert len(set(ids)) == len(ids)
    presets = [(e.board, e.carrier, e.variant) for e in boards.kuiper_entries()]
    assert len(set(presets)) == len(presets)


def test_names_and_aliases_are_unique():
    seen = {}
    for name in boards.list_boards():
        spec = boards.get_board(name)
        for label in (spec.name, *spec.aliases):
            key = registry.normalize(label)
            assert seen.setdefault(key, spec.name) == spec.name, label


def test_manifest_matches_entries_both_ways():
    listed = {
        (line.arch, line.carrier, line.name, line.boot_dir)
        for line in manifest.LINES
    }
    declared = {
        (e.arch, e.kuiper_carrier, e.kuiper_name, e.boot_dir)
        for e in boards.kuiper_entries()
    }
    assert listed == declared


def test_manifest_groups_are_the_family_modules():
    assert {line.family for line in manifest.LINES} == set(FAMILIES)
    for entry in boards.kuiper_entries():
        line = manifest.BY_BOOT_DIR[entry.boot_dir]
        assert registry.family_of(entry) == line.family
        assert registry.family_of(boards.get_board(entry.board)) == line.family


def test_family_modules():
    for package in (
        "adijif.boards.designs",
        "adijif.boards.releases.kuiper_2026_r1",
    ):
        module = importlib.import_module(package)
        names = {info.name for info in pkgutil.iter_modules(module.__path__)}
        assert names == set(FAMILIES)


@pytest.mark.parametrize("boot_dir", manifest.BOOT_DIRS)
def test_status_is_the_manifest_status(boot_dir):
    # The ratchet. A family that is entered turns its lines to ready; a
    # change that blocks a ready entry again fails here.
    preset = boards.from_kuiper(boot_dir)
    expected = manifest.BY_BOOT_DIR[boot_dir].status
    assert preset.status == expected, "\n".join(preset.blockers)
    assert bool(preset.blockers) == (preset.status == "blocked")


@pytest.mark.parametrize("boot_dir", manifest.BLOCKED)
def test_blocked_entry_says_why(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    assert preset.blockers
    assert all(len(text) > 20 for text in preset.blockers)
    with pytest.raises(boards.BoardNotBuildable) as info:
        boards.build(preset.board.name, preset.carrier, preset.variant)
    assert info.value.blockers == preset.blockers
    assert preset.blockers[0] in str(info.value)


@pytest.mark.parametrize("boot_dir", manifest.BLOCKED)
def test_blockers_are_written_for_users(boot_dir):
    # The documentation, the explorer and BoardNotBuildable show them as
    # they are: no "[issue-id]" and no note about how the entry was made
    for text in boards.from_kuiper(boot_dir).blockers:
        assert not re.search(r"\[[a-z0-9]+(-[a-z0-9]+)+\]", text), text
        assert not re.search(r"\breview", text), text


def test_ready_entries_cannot_be_demoted_quietly():
    # Second half of the ratchet: an entry with spot checks is not blocked.
    # Setting a ready line back to blocked needs its test data removed too.
    checks = manifest.spot_checks()
    assert set(checks) == set(manifest.BUILDABLE)
    assert len(manifest.BUILDABLE) >= 2


def test_every_family_has_test_data():
    assert set(manifest.family_modules()) == set(FAMILIES)


@pytest.mark.parametrize(
    "check", [pytest.param(c, id=i) for i, c in manifest.family_checks()]
)
def test_family_check(check):
    # What is particular to a family is asserted in the module of the
    # family, tests/boards/families/<family>.py
    check()


def test_missing_parts_are_found_without_a_list():
    # Invented parts: no list of what adijif lacks is kept anywhere
    spec = BoardSpec(
        name="bench",
        title="bench",
        converters=(
            ConverterSlot("adc", "ad0001"),
            ConverterSlot("dac", "ad9144"),
        ),
        clock=ClockNode("clk", "ad0002"),
        plls=(PllNode("lo", "ad0003", "inline", "vcxo", drives=("adc",)),),
    )
    preset = registry.make_preset(spec, "zcu102", "default")
    assert preset.status == "blocked"
    for text in (
        "adijif has no converter model 'ad0001'",
        "adijif has no clock model 'ad0002'",
        "adijif has no PLL model 'ad0003'",
    ):
        assert text in preset.blockers
    assert not any("ad9144" in text for text in preset.blockers)


@pytest.mark.parametrize(
    "name",
    ["daq2", "DAQ2", "fmcdaq2", "FMC-DAQ2", "AD-FMCDAQ2-EBZ", "ad_fmcdaq2 ebz"],
)
def test_board_names_ignore_case_and_punctuation(name):
    assert boards.get_board(name).name == "daq2"


def test_product_names_are_names():
    # A title is a product name, several of them, or a description. The
    # product names, all of them capitals and digits, find the board.
    found = {}
    for name in boards.list_boards():
        for product in boards.get_board(name).title.split(", "):
            if re.fullmatch(r"[A-Z0-9/-]+", product):
                found[product] = boards.get_board(product).name
                assert found[product] == name, product
    assert found["ADRV9371-W/PCBZ"] == found["ADRV9375-W/PCBZ"] == "adrv9371x"


def test_preset_names_ignore_case_and_punctuation():
    preset = boards.get_preset("FMCDAQ2", "ZCU-102", "M4-L4")
    assert preset.name == "daq2/zcu102/m4_l4"
    assert boards.get_preset("daq2", "zc706").name == "daq2/zc706/default"
    assert boards.get_preset("fmcomms8", "socdk").carrier == "a10soc"
    som = boards.get_preset("adrv9009zu11eg", "adrv9009zu11eg_adrv2crr")
    assert som.carrier == "adrv2crr_fmc"


def test_unknown_names_list_the_choices():
    with pytest.raises(ValueError, match="daq2") as info:
        boards.get_board("daq9")
    assert "Choices" in str(info.value)
    with pytest.raises(ValueError, match="Choices: zcu102, zc706"):
        boards.get_preset("daq2", "vck190")
    with pytest.raises(ValueError, match="Choices: default, m4_l4"):
        boards.get_preset("daq2", "zcu102", "m8")
    with pytest.raises(ValueError, match="needs a carrier"):
        boards.get_preset("daq2")
    with pytest.raises(ValueError, match="zynqmp-zcu102-rev10-fmcdaq2"):
        boards.from_kuiper("zynqmp-zcu102-rev10-fmcdaq")
    with pytest.raises(ValueError, match="kuiper_2026_r1"):
        boards.kuiper_entries("kuiper_1999_r1")


def test_carrier_is_optional_for_a_board_with_one():
    assert boards.get_preset("ad9083_evb").carrier == "zcu102"


@pytest.mark.parametrize("boot_dir", manifest.BOOT_DIRS)
def test_from_kuiper(boot_dir):
    line = manifest.BY_BOOT_DIR[boot_dir]
    for spelling in (boot_dir, f"/boot/{boot_dir}/", boot_dir.upper()):
        preset = boards.from_kuiper(spelling)
        assert preset.entry.boot_dir == boot_dir
        assert preset.entry.arch == line.arch
        assert preset.entry.kuiper_carrier == line.carrier
        assert preset.entry.kuiper_name == line.name
    same = boards.get_preset(preset.board.name, preset.carrier, preset.variant)
    assert same.entry is preset.entry


def _parts(spec):
    parts = {slot.part.lower() for slot in spec.converters}
    for variants in spec.carriers.values():
        for variant in variants:
            parts |= {slot.part.lower() for slot in variant.converters or ()}
    return parts


def test_list_boards_filters():
    # What is expected is read from the manifest and from the boards, so
    # that a family that is entered changes no line here
    names = boards.list_boards()
    assert boards.list_boards(status="ready") == manifest.ready_boards()
    assert "daq2" in manifest.ready_boards()
    for carrier in sorted({line.carrier for line in manifest.LINES}):
        assert boards.list_boards(carrier=carrier) == manifest.boards_on(
            carrier
        ), carrier
    assert boards.list_boards(carrier="socdk") == boards.list_boards(
        carrier="a10soc"
    )
    for part in registry.converter_parts():
        expected = [
            name
            for name in names
            if part.lower() in _parts(boards.get_board(name))
        ]
        assert boards.list_boards(converter=part.upper()) == expected, part
    assert set(boards.list_boards(converter="AD9680")) == {"daq2", "daq3"}
    for status in ("ready", "partial", "blocked"):
        for name in boards.list_boards(status=status):
            found = boards.list_presets(name)
            assert any(preset.status == status for preset in found)


def test_an_unknown_filter_is_an_error_not_an_empty_list():
    with pytest.raises(ValueError, match="Unknown carrier 'bogus'") as info:
        boards.list_boards(carrier="bogus")
    assert "zcu102" in str(info.value) and "socdk" in str(info.value)
    with pytest.raises(ValueError, match="Unknown carrier 'bogus'"):
        boards.list_presets(carrier="bogus")
    with pytest.raises(ValueError, match="Unknown carrier 'bogus'"):
        boards.list_presets("daq2", carrier="bogus")
    with pytest.raises(ValueError, match="Unknown converter 'bogus'") as info:
        boards.list_boards(converter="bogus")
    assert "ad9680" in str(info.value)
    with pytest.raises(ValueError, match="Unknown status 'bogus'"):
        boards.list_boards(status="bogus")
    # A carrier that exists and that the board is not on is no error
    assert boards.list_presets("daq2", carrier="vck190") == []
    assert boards.list_boards(carrier="ZCU-102", converter="AD9680") == [
        "daq2",
        "daq3",
    ]


def test_list_presets():
    presets = boards.list_presets("daq2")
    assert [p.name for p in presets] == [
        "daq2/zcu102/default",
        "daq2/zcu102/m4_l4",
        "daq2/zc706/default",
    ]
    assert len(boards.list_presets(release="kuiper_2026_r1")) == 62
    assert [p.name for p in boards.list_presets(carrier="a10soc")] == [
        "fmcomms8/a10soc/default"
    ]


@pytest.mark.parametrize("boot_dir", manifest.BOOT_DIRS)
def test_reference_of_an_entry(boot_dir):
    preset = boards.from_kuiper(boot_dir)
    name = (preset.board.name, preset.carrier, preset.variant)
    if preset.reference is not None:
        assert boards.reference(*name) is preset.reference
        return
    # An entry without a reference is blocked, and says so
    assert preset.status == "blocked"
    with pytest.raises(boards.BoardNotBuildable, match="no reference"):
        boards.reference(*name)


def test_catalog_is_json_safe():
    data = boards.catalog()
    text = json.dumps(data, allow_nan=False)
    assert json.loads(text) == data
    assert data["releases"] == {"kuiper_2026_r1": {"entries": 62}}
    assert len(data["boards"]) == 22
    daq2 = next(b for b in data["boards"] if b["name"] == "daq2")
    presets = {p["name"]: p for p in daq2["presets"]}
    assert presets["daq2/zcu102/default"]["status"] == "ready"
    kuiper = presets["daq2/zc706/default"]["kuiper"]
    assert kuiper["boot_dir"] == "zynq-zc706-adv7511-fmcdaq2"
    count = sum(len(b["presets"]) for b in data["boards"])
    assert count == 62
    # Every preset has the status of its line in the manifest
    for board in data["boards"]:
        for preset in board["presets"]:
            line = manifest.BY_BOOT_DIR[preset["kuiper"]["boot_dir"]]
            assert preset["status"] == line.status, preset["name"]
            assert bool(preset["blockers"]) == (line.status == "blocked")


def test_register_rejects_a_taken_name():
    taken = BoardSpec(
        name="fmcdaq2",
        title="other",
        converters=(ConverterSlot("adc", "ad9680"),),
        clock=ClockNode("clk", "ad9523_1"),
    )
    with pytest.raises(ValueError, match="daq2"):
        boards.register(taken)
    assert boards.get_board("fmcdaq2").title == "AD-FMCDAQ2-EBZ"


def _bench(reference=None, **spec_changes):
    """The AD9081 bench of synthetic.py as a preset, with changes."""
    spec = dataclasses.replace(synthetic.BENCH_MXFE, **spec_changes)
    carrier = next(iter(spec.carriers))
    return synthetic.preset(spec, carrier, reference=reference)


def test_status_is_partial_when_the_reference_leaves_something_out():
    whole = synthetic.BENCH_MXFE_REFERENCE
    assert _bench(whole).status == "ready"
    waived = dataclasses.replace(
        whole, waived={"clock.vco": "the bench runs another VCO rate"}
    )
    preset = _bench(waived)
    assert (preset.status, preset.blockers) == ("partial", ())
    missing = dataclasses.replace(
        whole, not_modelled={"rx.jesd.E": "no converter model has E"}
    )
    preset = _bench(missing)
    assert (preset.status, preset.blockers) == ("partial", ())
    # A blocker wins over both
    blocked = dataclasses.replace(
        _bench(waived).entry, blockers=("the bench is not wired yet",)
    )
    preset = registry.make_preset(
        synthetic.BENCH_MXFE, "zcu102", "default", blocked
    )
    assert preset.status == "blocked"


def test_a_carrier_adijif_does_not_have_blocks_with_its_name():
    variants = synthetic.BENCH_MXFE.carriers["zcu102"]
    preset = _bench(carriers={"no_such_carrier": variants})
    assert preset.status == "blocked"
    assert preset.blockers == (
        "adijif has no carrier 'no_such_carrier' (adijif.fpgas.carriers)",
        "the design pins the transceiver PLL (XCVR_QPLL, XCVR_QPLL1), which"
        " cannot be checked before adijif has the carrier",
    )
    assert not preset.provisional
    (variant,) = variants
    links = [dataclasses.replace(k, xcvr_pll=None) for k in variant.links]
    variant = dataclasses.replace(variant, links=tuple(links))
    preset = _bench(carriers={"no_such_carrier": (variant,)})
    assert len(preset.blockers) == 1


def test_identical_chips_in_one_slot_block_until_a_model_has_instances():
    slot = synthetic.BENCH_MXFE.converters[0]
    preset = _bench(converters=(dataclasses.replace(slot, instances=2),))
    assert preset.status == "blocked"
    (blocker,) = preset.blockers
    assert "2 chips share slot 'mxfe'" in blocker
    assert "'instances'" in blocker
    assert _bench().blockers == ()


def test_a_subclass_0_link_blocks_until_a_model_can_drop_sysref():
    (variant,) = synthetic.BENCH_MXFE.carriers["zcu102"]
    rx, tx = variant.links
    links = (dataclasses.replace(rx, subclass=0), tx)
    preset = _bench(
        carriers={"zcu102": (dataclasses.replace(variant, links=links),)}
    )
    assert preset.status == "blocked"
    (blocker,) = preset.blockers
    assert "a link of slot 'mxfe' is subclass 0" in blocker
    assert "'sysref_source'" in blocker


def test_a_link_on_a_part_the_model_does_not_have_blocks():
    # An ADRV9009 has an observation receiver; its model holds adc and dac
    preset = synthetic.PRESETS["bench_quad"]
    assert preset.status == "blocked"
    assert (
        "link 'orx' is on part 'obs' of slot 'trx', which the adijif model"
        " adrv9009 does not have (parts: adc, dac)"
    ) in preset.blockers
    assert not any("'rx'" in text for text in preset.blockers)
    # A link without a path on a part that holds its links in parts is a
    # mistake of the design, not something adijif lacks: no blocker
    (variant,) = synthetic.BENCH_MXFE.carriers["zcu102"]
    rx, tx = variant.links
    links = (dataclasses.replace(rx, path=""), tx)
    preset = _bench(
        carriers={"zcu102": (dataclasses.replace(variant, links=links),)}
    )
    assert preset.blockers == ()
    with pytest.raises(ValueError, match="holds its links in parts"):
        boards.build_preset(preset, pin="topology")


def test_a_pll_that_clocks_two_slots_blocks():
    # One synthesizer for the ADC and the DAC is a board that exists. The
    # core wires an inline PLL to one converter, so the preset is blocked
    # and says so; it is not a mistake of the design.
    spec = dataclasses.replace(
        synthetic.BENCH_MXFE,
        converters=(
            ConverterSlot("adc", "ad9680"),
            ConverterSlot("dac", "ad9144"),
        ),
        plls=(
            PllNode("lo", "adf4382", "inline", "vcxo", drives=("adc", "dac")),
        ),
        carriers={},
    )
    preset = registry.make_preset(spec, "zcu102", "default")
    assert (
        "PLL 'lo' is inline and clocks 2 slots (adc, dac); adijif wires an"
        " inline PLL to one converter"
    ) in preset.blockers
    one = dataclasses.replace(
        spec, plls=(dataclasses.replace(spec.plls[0], drives=("adc",)),)
    )
    preset = registry.make_preset(one, "zcu102", "default")
    assert not any("inline" in text for text in preset.blockers)


def _fresh(code):
    """Run code in a new interpreter and return what it prints."""
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.splitlines()


_USER_BOARD = (
    "from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot\n"
    "def board(name, alias):\n"
    "    return BoardSpec(name=name, title=name, aliases=(alias,),\n"
    "        converters=(ConverterSlot('adc', 'ad9680'),),\n"
    "        clock=ClockNode('clk', 'ad9523_1'))\n"
)


def test_the_registry_does_not_depend_on_what_was_imported_first():
    # A design module imported before the first lookup is the same module
    # the registry would have loaded: same family, same order of boards.
    report = (
        "from adijif import boards\n"
        "from adijif.boards import registry\n"
        "print(boards.get_preset('daq2', 'zcu102').family)\n"
        "print(registry.family_of(boards.get_board('daq3')))\n"
        "print(','.join(boards.list_boards()))\n"
        "print(','.join(b['family'] for b in boards.catalog()['boards']))\n"
        "import json\n"
        "print(json.dumps(boards.catalog(), sort_keys=True))\n"
    )
    plain = _fresh(report)
    assert plain[:2] == ["daq", "daq"]
    assert "" not in plain[3].split(",")
    for module in (
        "designs.daq",
        "designs.mxfe",
        "releases.kuiper_2026_r1.daq",
    ):
        assert _fresh(f"import adijif.boards.{module}\n" + report) == plain


def test_a_board_registered_before_the_first_lookup_is_checked():
    # The built-in boards are loaded first, so the board that comes second
    # is the one refused, at once, and nothing is lost afterwards.
    code = _USER_BOARD + (
        "from adijif import boards\n"
        "try:\n"
        "    boards.register(board('mine', 'fmcdaq2'))\n"
        "except ValueError as error:\n"
        "    print(error)\n"
        "print(len(boards.list_boards()), 'mine' in boards.list_boards())\n"
        "print(boards.get_board('fmcdaq2').name)\n"
        "boards.register(board('mine', 'my-bench'))\n"
        "print(boards.list_boards()[-1], len(boards.list_boards()))\n"
        "from adijif.boards import registry\n"
        "print(repr(registry.family_of(boards.get_board('my_bench'))))\n"
        "print(len(boards.kuiper_entries()))\n"
    )
    assert _fresh(code) == [
        "Board name 'fmcdaq2' of 'mine' is already used by board 'daq2'",
        "22 False",
        "daq2",
        "mine 23",
        "''",
        "62",
    ]


def test_make_preset_for_a_board_that_is_not_registered():
    spec = BoardSpec(
        name="bench",
        title="bench",
        converters=(ConverterSlot("adc", "ad9680"),),
        clock=ClockNode("clk", "no_such_clock"),
    )
    preset = registry.make_preset(spec, "zcu102", "default")
    assert preset.status == "blocked"
    assert any("no_such_clock" in text for text in preset.blockers)
    assert "bench" not in boards.list_boards()
