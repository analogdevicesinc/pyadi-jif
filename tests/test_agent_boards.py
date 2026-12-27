"""Tests for the board operations of the agent API.

What is listed, ready or blocked is read from ``boards.catalog()``: entries
become ready over time and no count or list is repeated here. daq2 is the
preset that is solved.
"""

import dataclasses
import json

import numpy as np
import pytest

import adijif
import adijif.agent_api as agent_api
from adijif import boards
from adijif.boards import registry

from . import common
from .boards import synthetic

DAQ2_BOOT_DIR = "zynqmp-zcu102-rev10-fmcdaq2"


def _catalog():
    """(board, preset) pairs of the catalog."""
    return [
        (board, preset)
        for board in boards.catalog()["boards"]
        for preset in board["presets"]
    ]


def _listed(result):
    """Names of the presets in a list_boards result."""
    assert "error" not in result, result
    return [p["name"] for b in result["boards"] for p in b["presets"]]


def _single_link_preset(entry=True, **board_fields):
    """daq2 on zcu102 cut down to its AD9680, outside the registry."""
    spec = boards.get_board("daq2")
    design = spec.carriers["zcu102"][0]
    design = dataclasses.replace(design, links=design.links[:1])
    fields = {
        "name": "bench_adc",
        "aliases": (),
        "converters": spec.converters[:1],
        "carriers": {"zcu102": (design,)},
        **board_fields,
    }
    spec = dataclasses.replace(spec, **fields)
    found = None
    if entry:
        full = boards.reference("daq2", "zcu102")
        outputs = tuple(
            output
            for output in full.outputs
            if output.roles and output.roles[0].startswith(("rx.", "adc."))
        )
        labels = [output.label for output in outputs]
        reference = dataclasses.replace(
            full,
            links=full.links[:1],
            outputs=outputs,
            model_only=("rx.fpga-link",),
            board_only=tuple(n for n in full.board_only if n in labels),
        )
        found = synthetic.entry(spec, "zcu102", "default", reference)
    return registry.make_preset(spec, "zcu102", "default", found)


def _daq2_reference_gap():
    """Daq2 on zcu102 with one value declared as not modelled."""
    preset = boards.get_preset("daq2", "zcu102")
    reference = dataclasses.replace(
        preset.reference,
        not_modelled={"clock.vcxo": "a made up reason for a test"},
    )
    entry = dataclasses.replace(preset.entry, reference=reference)
    return registry.make_preset(
        preset.board, preset.carrier, preset.variant, entry
    )


@pytest.fixture
def use_preset(monkeypatch):
    """Make the operations resolve every name to one given preset."""

    def use(preset):
        monkeypatch.setattr(
            agent_api, "_find_preset", lambda board, carrier, variant: preset
        )

    return use


# --- list_boards


def test_list_boards_lists_the_catalog():
    result = agent_api.list_boards()

    assert _listed(result) == [preset["name"] for _, preset in _catalog()]
    json.dumps(result)


@pytest.mark.parametrize("status", ["ready", "partial", "blocked"])
def test_list_boards_status_filters_the_presets(status):
    expected = [p["name"] for _, p in _catalog() if p["status"] == status]

    assert _listed(agent_api.list_boards(status=status)) == expected


def test_list_boards_filters_combine():
    result = agent_api.list_boards(
        carrier="ZCU102", converter="AD9680", status="ready"
    )

    names = _listed(result)
    assert "daq2/zcu102/default" in names
    assert all("/zcu102/" in name for name in names)
    daq2 = next(b for b in result["boards"] if b["name"] == "daq2")
    assert daq2["converters"] == ["ad9680", "ad9144"]
    assert daq2["clock"] == "ad9523_1"
    assert daq2["presets"][0]["kuiper"]["boot_dir"] == DAQ2_BOOT_DIR


@pytest.mark.parametrize(
    "filters, choice",
    [
        ({"carrier": "nope"}, "zcu102"),
        ({"converter": "nope"}, "ad9680"),
        ({"status": "nope"}, "ready, partial, blocked"),
    ],
)
def test_list_boards_unknown_filter_lists_the_choices(filters, choice):
    error = agent_api.list_boards(**filters)["error"]

    assert "'nope'" in error
    assert choice in error


# --- get_board and the names it takes


def test_get_board_returns_values_with_their_sources():
    result = agent_api.get_board("daq2", "zcu102")

    assert result["status"] == "ready"
    assert result["blockers"] == []
    assert result["preset"]["name"] == "daq2/zcu102/default"
    assert [s["part"] for s in result["preset"]["converters"]] == [
        "ad9680",
        "ad9144",
    ]
    links = [link["name"] for link in result["preset"]["design"]["links"]]
    assert links == ["rx", "tx"]
    m1_out = result["reference"]["clock"]["m1_out"]
    assert m1_out["value"] == 1e9
    assert m1_out["source"] == "dt"
    assert "adi-daq2.dtsi" in m1_out["cite"]
    json.dumps(result)


def test_get_board_describes_every_preset_of_the_catalog():
    for board, preset in _catalog():
        result = agent_api.get_board(
            board["name"], preset["carrier"], preset["variant"]
        )
        assert result["preset"]["name"] == preset["name"]
        assert result["status"] == preset["status"]
        assert result["blockers"] == preset["blockers"]
        assert result["reference"] == preset["reference"]
        json.dumps(result)


def test_get_board_describes_a_blocked_preset(use_preset):
    use_preset(synthetic.PRESETS["bench_new_part"])

    result = agent_api.get_board("bench_new_part")

    assert "error" not in result
    assert result["status"] == "blocked"
    assert any("AD0000" in blocker for blocker in result["blockers"])


def test_get_board_keeps_the_reasons_of_a_partial_preset(use_preset):
    preset = _daq2_reference_gap()
    use_preset(preset)

    result = json.loads(json.dumps(agent_api.get_board("bench")))

    assert result["status"] == "partial"
    assert result["reference"]["not_modelled"] == {
        "clock.vcxo": "a made up reason for a test"
    }


def test_every_boot_directory_is_a_board_name():
    for entry in boards.kuiper_entries():
        expected = boards.from_kuiper(entry.boot_dir)
        for name in (entry.boot_dir, f"/boot/{entry.boot_dir}/"):
            preset = agent_api.get_board(name)["preset"]
            assert preset["name"] == expected.name
            assert preset["kuiper"]["boot_dir"] == entry.boot_dir


def test_inner_name_of_a_nested_boot_directory():
    entries = boards.kuiper_entries()
    full = {entry.boot_dir for entry in entries}
    inner = {}
    for entry in entries:
        name = entry.boot_dir.split("/")[-1]
        if name not in full:
            inner.setdefault((name, entry.arch in name), []).append(entry)
    assert {names_platform for _, names_platform in inner} == {True, False}
    for (name, names_platform), found in inner.items():
        result = agent_api.get_board(name)
        if not names_platform:
            assert "Unknown board" in result["error"]
        elif len(found) == 1:
            kuiper = result["preset"]["kuiper"]
            assert kuiper["boot_dir"] == found[0].boot_dir
        else:
            assert "ambiguous" in result["error"]
            assert all(entry.boot_dir in result["error"] for entry in found)


def test_boot_directory_takes_its_own_carrier_and_variant():
    result = agent_api.get_board(DAQ2_BOOT_DIR, "zcu102", "default")

    assert result["preset"]["name"] == "daq2/zcu102/default"


def test_boot_directory_with_another_carrier_is_an_error():
    error = agent_api.get_board(DAQ2_BOOT_DIR, "zc706")["error"]

    assert "is daq2/zcu102/default, not daq2/zc706/default" in error


def test_directory_that_holds_several_boot_directories_is_ambiguous():
    entries = [entry.boot_dir for entry in boards.kuiper_entries()]
    parents = {name.split("/")[0] for name in entries if "/" in name}
    ambiguous = sorted(parents - set(entries))
    assert ambiguous
    for parent in ambiguous:
        error = agent_api.get_board(parent)["error"]
        assert "ambiguous" in error
        for name in entries:
            if name.startswith(f"{parent}/"):
                assert name in error


@pytest.mark.parametrize(
    "names, text",
    [
        (("nope",), "Unknown board 'nope'. Choices: "),
        (("nope",), "Kuiper boot directory is accepted"),
        (("",), "Unknown board ''"),
        (("daq2",), "needs a carrier. Choices: zcu102, zc706"),
        (("daq2", "nope"), "no carrier 'nope'. Choices: zcu102, zc706"),
        (("daq2", "zcu102", "nope"), "no variant 'nope'. Choices: default"),
    ],
)
@pytest.mark.parametrize("operation", ["get_board", "solve_board"])
def test_wrong_names_are_errors_with_the_choices(operation, names, text):
    result = agent_api.AGENT_OPERATIONS[operation](*names)

    assert text in result["error"]
    assert result["board"] == names[0]


@pytest.mark.parametrize(
    "operation, argument",
    [
        ("list_boards", "carrier"),
        ("get_board", "board"),
        ("solve_board", "variant"),
        ("solve_board", "pin"),
        ("solve_board", "overrides_json"),
    ],
)
def test_arguments_are_strings(operation, argument):
    arguments = {} if operation == "list_boards" else {"board": "daq2"}
    arguments[argument] = 5

    result = agent_api.call_operation(operation, arguments)

    assert result["error"] == f"{argument} must be a string"


# --- solve_board


@pytest.mark.parametrize("carrier", ["zcu102", "zc706"])
def test_solve_board_reproduces_the_reference(carrier):
    common.skip_solver("CPLEX")

    result = agent_api.solve_board("daq2", carrier)

    assert "error" not in result, result
    assert result["status"] == "solved"
    assert result["preset"]["name"] == f"daq2/{carrier}/default"
    assert result["preset"]["status"] == "ready"
    assert result["pin"] == "reference"
    assert "clock.m1 = 3" in result["pins"]
    assert result["report"]["ok"] is True
    assert "mismatch" not in result["report"]["verdicts"]
    verdicts = result["report"]["verdicts"]
    assert sum(verdicts.values()) == len(result["report"]["rows"])
    rows = {row["path"]: row for row in result["report"]["rows"]}
    assert rows["clock.m1"]["expected"] == rows["clock.m1"]["actual"] == 3
    # What a matching row does not show
    (deviation,) = result["report"]["deviations"]
    assert deviation["key"] == "fpga.ref_clock_constraint"
    assert "link clock" in deviation["reason"]
    conflicts = boards.reference("daq2", carrier).conflicts
    assert [item["path"] for item in result["report"]["conflicts"]] == [
        item.path for item in conflicts
    ]
    sysref = result["solution"]["clock"]["output_clocks"]["AD9680_sysref"]
    assert sysref["rate"] == 7812500
    assert "contract" not in result
    json.dumps(result)


def test_an_assumption_about_a_board_comes_with_the_solution():
    # The AD9154 ends at 10.96 Gbps with 1.3 V, and at 9.65 Gbps with 1.2 V
    common.skip_solver("CPLEX")
    board = "zynqmp-zcu102-rev10-ad9154-fmc-ebz"
    result = agent_api.solve_board(board)
    assert result["solution"]["jesd_AD9154"]["bit_clock"] == 10e9
    described = agent_api.get_board(board)
    assert result["notes"] == described["preset"]["notes"]
    evidence = " ".join(described["reference"]["evidence"])
    for text in (result["notes"], evidence):
        for part in ("1.3 V", "10.96 Gbps", "1.2 V", "9.65 Gbps", "assume"):
            assert part in text
    # A board without a note has an empty one
    assert agent_api.solve_board("daq2", "zcu102")["notes"] == ""


def test_solve_board_topology_takes_overrides():
    common.skip_solver("CPLEX")
    overrides = {"rx.sample_rate": 500e6, "tx.sample_rate": 500e6}

    result = agent_api.solve_board(
        DAQ2_BOOT_DIR, pin="topology", overrides_json=json.dumps(overrides)
    )

    assert "error" not in result, result
    assert result["overrides"] == overrides
    assert result["pins"] == []
    assert result["solution"]["jesd_AD9680"]["bit_clock"] == 5e9
    assert result["report"]["verdicts"]["overridden"] > 0


@pytest.mark.parametrize(
    "overrides_json, text",
    [
        ("{'rx': 1", "Invalid JSON string for overrides_json"),
        ("[1]", "overrides_json must be a JSON object"),
        ('{"nope": 1}', "Unknown override key 'nope'"),
        ('{"rx.sample_rate": 5e8}', "contradicts the pin rx.sample_rate"),
    ],
)
def test_solve_board_refuses_bad_overrides(overrides_json, text):
    result = agent_api.solve_board(
        "daq2", "zcu102", overrides_json=overrides_json
    )

    assert text in result["error"]


@pytest.mark.parametrize(
    "overrides_json, text",
    [
        ('{"fpga.disable_qpll1": "False"}', "fpga.disable_qpll1 takes true"),
        ('{"fpga.force_qpll": "no"}', "fpga.force_qpll takes true or false"),
        ('{"fpga.ref_clock_max": "x"}', "fpga.ref_clock_max takes a number"),
        ('{"rx.jesd": {"K": "x"}}', "rx.jesd.K takes a number, not 'x'"),
        ('{"rx.jesd": {"K": 16}}', "rx.jesd={'K': 16}"),
        ('{"fpga.ref_clock_max": Infinity}', "fpga.ref_clock_max=inf"),
        ('{"fpga.ref_clock_max": 1e999}', "fpga.ref_clock_max=inf"),
        ('{"clock.m1": [3, -Infinity]}', "clock.m1=[3, -inf]"),
        ('{"vcxo": NaN}', "vcxo=nan: nan is not finite"),
    ],
)
def test_solve_board_names_the_override_it_refuses(
    monkeypatch, overrides_json, text
):
    common.skip_solver("CPLEX")

    # Nothing of this reaches the solver, which writes to the output of
    # the process itself
    def solve(self, *args, **kwargs):
        raise RuntimeError("solved")

    monkeypatch.setattr(adijif.system, "solve", solve)
    result = agent_api.solve_board(
        "daq2", "zcu102", pin="topology", overrides_json=overrides_json
    )

    assert result["error"].startswith("Configuration error: ")
    assert text in result["error"]
    json.dumps(result, allow_nan=False)


def test_solve_board_refuses_an_unknown_pin_and_format():
    pin = agent_api.solve_board("daq2", "zcu102", pin="nope")
    export = agent_api.solve_board("daq2", "zcu102", export_format="nope")

    assert "Choices: reference, topology" in pin["error"]
    assert "unsupported export format: nope" in export["error"]


def test_solve_board_reports_blockers(use_preset):
    preset = synthetic.PRESETS["bench_new_part"]
    use_preset(preset)

    result = agent_api.solve_board("bench_new_part")

    assert result["blockers"] == list(preset.blockers)
    assert "is blocked" in result["error"]
    for blocker in preset.blockers:
        assert blocker in result["error"]


def test_solve_board_reports_the_pins_that_have_no_solution():
    common.skip_solver("CPLEX")

    result = agent_api.solve_board(
        "daq2", "zcu102", overrides_json='{"fpga.ref_clock_max": 100e6}'
    )

    assert "has no solution under pin='reference'" in result["error"]
    assert "clock.m1 = 3" in result["error"]
    assert "clock.m1 = 3" in result["pins"]


def test_solve_board_reports_a_reference_mismatch(use_preset):
    common.skip_solver("CPLEX")
    preset = boards.get_preset("daq2", "zcu102")
    reference = dataclasses.replace(
        preset.reference, clock={**preset.reference.clock, "m1": boards.Val(5)}
    )
    entry = dataclasses.replace(preset.entry, reference=reference)
    use_preset(dataclasses.replace(preset, entry=entry))

    result = agent_api.solve_board("daq2", "zcu102")

    assert "clock.m1: expected 5 (dt), got 3" in result["error"]
    assert result["report"]["ok"] is False
    assert result["report"]["verdicts"]["mismatch"] == 1
    json.dumps(result)


def test_solve_board_returns_the_upstream_chips(use_preset):
    """bench_mxfe has a clock chip that is solved on its own."""
    common.skip_solver("CPLEX")
    preset = synthetic.bench_mxfe()
    use_preset(preset)

    result = agent_api.solve_board("bench_mxfe")

    assert "error" not in result, result
    solved = boards.solve_upstream(preset)
    assert list(result["upstream"]) == ["ext"]
    clocks = result["upstream"]["ext"]["output_clocks"]
    assert clocks["som_ref"]["rate"] == 122.88e6
    assert clocks["aux"]["rate"] == 30.72e6
    assert set(clocks) == set(solved["ext"]["output_clocks"])


def test_solve_board_without_a_reference_has_no_report(use_preset):
    common.skip_solver("CPLEX")
    use_preset(_single_link_preset(entry=False))

    result = agent_api.solve_board("bench_adc", export_format="adi.jif-dt")

    assert "error" not in result, result
    assert result["report"] is None
    assert result["preset"]["kuiper"] is None
    assert result["contract"]["metadata"]["release"] is None
    assert result["contract"]["metadata"]["boot_dir"] is None


def test_solve_board_other_failures_are_errors(monkeypatch):
    def fail(preset, **kwargs):
        raise RuntimeError("solver stopped")

    monkeypatch.setattr(boards, "solve_preset", fail)

    result = agent_api.solve_board("daq2", "zcu102")

    assert "unexpected error" in result["error"]
    assert "solver stopped" in result["error"]


# --- export


@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_export_names_the_preset(use_preset, pin):
    common.skip_solver("CPLEX")
    use_preset(_single_link_preset())

    result = agent_api.solve_board(
        "bench_adc", pin=pin, export_format="adi.jif-dt"
    )

    assert "error" not in result, result
    assert result["contract"]["version"] == "1.0"
    assert result["contract"]["metadata"] == {
        "solver": "CPLEX",
        "board": "bench_adc",
        "carrier": "zcu102",
        "variant": "default",
        "release": "synthetic",
        "boot_dir": "synthetic-bench_adc-default",
        "hdl_project": "daq2",
        "pin": pin,
    }
    json.dumps(result)


def test_export_of_two_converters_says_why_not():
    common.skip_solver("CPLEX")

    result = agent_api.solve_board("daq2", "zcu102", export_format="adi.jif-dt")

    assert "daq2/zcu102/default cannot be exported" in result["error"]
    assert "one non-nested converter" in result["error"]
    assert "2: adc (ad9680), dac (ad9144)" in result["error"]
    assert "contract" not in result


@pytest.mark.parametrize(
    "name, text",
    [
        ("bench_mxfe", "mxfe (ad9081) holds several links: adc, dac"),
        ("bench_pll", "devpll (adf4382)"),
    ],
)
def test_export_of_other_topologies_says_why_not(use_preset, name, text):
    common.skip_solver("CPLEX")
    use_preset(synthetic.PRESETS[name])

    result = agent_api.solve_board(name, export_format="adi.jif-dt")

    assert f"{name}/zcu102/default cannot be exported" in result["error"]
    assert text in result["error"]


def test_export_of_one_converter_behind_a_pll_is_refused(use_preset):
    """The contract would give the PLL reference as the converter clock."""
    common.skip_solver("CPLEX")
    pll = boards.PllNode("syn", "adf4382", "inline", "clock", drives=("adc",))
    use_preset(_single_link_preset(entry=False, plls=(pll,)))

    result = agent_api.solve_board(
        "bench_adc", pin="topology", export_format="adi.jif-dt"
    )

    assert "a PLL that makes a clock of the converter" in result["error"]
    assert "syn (adf4382)" in result["error"]


def test_export_of_a_fractional_rate_is_an_error(use_preset):
    common.skip_solver("CPLEX")
    use_preset(_single_link_preset(entry=False))

    result = agent_api.solve_board(
        "bench_adc",
        pin="topology",
        overrides_json='{"rx.sample_rate": 999999999.5, "vcxo": 124999999.9375}',
        export_format="adi.jif-dt",
    )

    assert "solved but not exported" in result["error"]
    assert "must be a positive integral Hz value" in result["error"]


def test_solver_values_become_plain_json_values():
    row = boards.ReportRow("clock.m1", np.int64(3), 3, "dt", "match")

    result = agent_api._json_safe({"d": (np.int64(4), np.bool_(True)), 1: row})

    assert json.loads(json.dumps(result)) == result
    assert result["d"] == [4, True]
    assert result["1"]["expected"] == 3
