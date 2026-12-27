"""Tests for the JSON local-agent CLI."""

import json
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

import adijif.agent_api as agent_api
from adijif import boards
from adijif.cli import main

from . import common


def _json(result):
    assert result.output
    return json.loads(result.output)


def test_tools_describes_mcp_equivalent_operations():
    result = CliRunner().invoke(main, ["--compact", "tools"])

    assert result.exit_code == 0
    tools = _json(result)["tools"]
    assert [tool["name"] for tool in tools] == [
        "list_components",
        "query_jesd_modes",
        "get_component_info",
        "solve_system",
        "export_xgt_wizard",
        "list_boards",
        "get_board",
        "solve_board",
    ]
    assert tools[0]["input_schema"] == {
        "additionalProperties": False,
        "properties": {"component_type": {"type": "string"}},
        "required": ["component_type"],
        "type": "object",
    }


def test_components_outputs_json_only():
    result = CliRunner().invoke(main, ["--compact", "components", "converter"])

    assert result.exit_code == 0
    assert "AD9680" in _json(result)["components"]


def test_info_outputs_component_contract():
    result = CliRunner().invoke(main, ["--compact", "info", "clock", "HMC7044"])

    assert result.exit_code == 0
    payload = _json(result)
    assert payload["name"] == "hmc7044"
    assert "d" in payload["properties"]


def test_jesd_modes_accepts_stdin_json():
    result = CliRunner().invoke(
        main,
        ["--compact", "jesd-modes", "AD9081_RX", "--params-file", "-"],
        input='{"M": 4, "L": 8, "K": 32}',
    )

    assert result.exit_code == 0
    payload = _json(result)
    assert payload["query_params"] == {"M": 4, "L": 8, "K": 32}
    assert payload["jesd_modes"]


def test_generic_call_accepts_mcp_tool_name_and_arguments():
    result = CliRunner().invoke(
        main,
        [
            "--compact",
            "call",
            "list_components",
            "--arguments",
            '{"component_type": "pll"}',
        ],
    )

    assert result.exit_code == 0
    assert "ADF4030" in _json(result)["components"]


def test_operation_error_is_json_and_nonzero():
    result = CliRunner().invoke(
        main, ["--compact", "components", "not-a-component-type"]
    )

    assert result.exit_code == 1
    assert "Invalid component_type" in _json(result)["error"]


def test_solve_reads_stdin_and_returns_json_error():
    result = CliRunner().invoke(
        main,
        ["--compact", "solve", "-"],
        input='{"conv": "AD9680"}',
    )

    assert result.exit_code == 1
    assert "must specify 'conv', 'clk', and 'fpga'" in _json(result)["error"]


def test_call_rejects_non_object_arguments():
    result = CliRunner().invoke(
        main,
        ["--compact", "call", "list_components", "--arguments", "[]"],
    )

    assert result.exit_code == 1
    assert "arguments must be a JSON object" in _json(result)["error"]


def test_call_rejects_wrong_argument_types_as_json():
    result = CliRunner().invoke(
        main,
        [
            "--compact",
            "call",
            "list_components",
            "--arguments",
            '{"component_type": 1}',
        ],
    )

    assert result.exit_code == 1
    assert _json(result)["error"] == "component_type must be a string"


def test_call_input_errors_are_json(tmp_path):
    missing = tmp_path / "missing.json"
    result = CliRunner().invoke(
        main,
        [
            "--compact",
            "call",
            "list_components",
            "--arguments-file",
            str(missing),
        ],
    )

    assert result.exit_code == 1
    assert "Invalid arguments JSON" in _json(result)["error"]


def test_solve_wires_supported_pll_topologies(monkeypatch):
    created = []

    class FakeSystem:
        def __init__(self):
            self.converter = SimpleNamespace(name="AD9680")
            self.clock = SimpleNamespace(name="AD9523_1")
            self.fpga = SimpleNamespace(name="XILINX")
            self.plls = []
            self._plls_sysref = []
            self.calls = []

        def add_pll_inline(self, name, clock, converter):
            self.calls.append(("inline", name, clock, converter))
            self.plls.append(SimpleNamespace(r_divider=0))

        def add_pll_sysref(self, name, clock, converter, fpga):
            self.calls.append(("sysref", name, clock, converter, fpga))
            self._plls_sysref.append(SimpleNamespace(r_divider=0))

        def solve(self, out_clock_constraints):
            return {"constraints": out_clock_constraints}

    def factory(**kwargs):
        instance = FakeSystem()
        created.append(instance)
        return instance

    monkeypatch.setattr(agent_api, "_system", factory)
    config = {
        "conv": "AD9680",
        "clk": "AD9523_1",
        "fpga": "XILINX",
        "pll_configurations": [
            {
                "type": "inline",
                "name": "ADF4382",
                "target_component": "converter",
                "pll_properties": {"r_divider": 2},
            },
            {
                "type": "sysref",
                "name": "ADF4030",
                "pll_properties": {"r_divider": 3},
            },
        ],
    }

    result = agent_api.solve_system(json.dumps(config))

    assert result["status"] == "solved"
    system = created[0]
    assert system.calls[0] == (
        "inline",
        "ADF4382",
        system.clock,
        system.converter,
    )
    assert system.calls[1] == (
        "sysref",
        "ADF4030",
        system.clock,
        system.converter,
        system.fpga,
    )
    assert system.plls[0].r_divider == 2
    assert system._plls_sysref[0].r_divider == 3


def test_solve_rejects_obsolete_per_pll_vcxo():
    config = {
        "conv": "AD9680",
        "clk": "AD9523_1",
        "fpga": "XILINX",
        "pll_configurations": [
            {
                "type": "inline",
                "name": "ADF4382",
                "vcxo": {"type": "fixed", "value": 125_000_000},
            }
        ],
    }

    result = agent_api.solve_system(json.dumps(config))

    assert "Per-PLL 'vcxo' is not supported" in result["error"]


def test_tools_describe_the_optional_board_arguments():
    result = CliRunner().invoke(main, ["--compact", "tools"])

    tools = {tool["name"]: tool for tool in _json(result)["tools"]}
    schema = tools["solve_board"]["input_schema"]
    assert schema["required"] == ["board"]
    assert schema["properties"]["pin"] == {
        "type": "string",
        "default": "reference",
    }
    assert "adi.jif-dt" in tools["solve_board"]["description"]


def test_boards_lists_and_filters():
    result = CliRunner().invoke(
        main,
        ["--compact", "boards", "--carrier", "zcu102", "--status", "ready"],
    )

    assert result.exit_code == 0
    listed = [p for b in _json(result)["boards"] for p in b["presets"]]
    assert [p["name"] for p in listed] == [
        p.name
        for p in boards.list_presets(carrier="zcu102")
        if p.status == "ready"
    ]


def test_board_takes_names_and_a_boot_directory():
    by_name = CliRunner().invoke(main, ["board", "daq2", "zcu102", "default"])
    by_boot_dir = CliRunner().invoke(
        main, ["board", "zynqmp-zcu102-rev10-fmcdaq2"]
    )

    assert by_name.exit_code == by_boot_dir.exit_code == 0
    assert _json(by_name)["preset"]["name"] == "daq2/zcu102/default"
    assert _json(by_name) == _json(by_boot_dir)


def test_board_without_a_carrier_lists_the_choices():
    result = CliRunner().invoke(main, ["--compact", "board", "daq2"])

    assert result.exit_code == 1
    assert "Choices: zcu102, zc706" in _json(result)["error"]


def test_board_solve_prints_the_solution_and_the_report():
    common.skip_solver("CPLEX")
    result = CliRunner().invoke(
        main, ["--compact", "board-solve", "daq2", "zcu102"]
    )

    assert result.exit_code == 0
    payload = _json(result)
    assert payload["status"] == "solved"
    assert payload["report"]["ok"] is True


def _record(monkeypatch, operation):
    """Replace an operation and return the list its arguments go to."""
    calls = []

    def run(**arguments):
        calls.append(arguments)
        return {}

    monkeypatch.setitem(agent_api.AGENT_OPERATIONS, operation, run)
    return calls


def test_boards_passes_every_filter_on(monkeypatch):
    calls = _record(monkeypatch, "list_boards")

    options = ["--carrier", "a", "--converter", "b", "--status", "c"]
    CliRunner().invoke(main, ["boards", *options])

    assert calls == [{"carrier": "a", "converter": "b", "status": "c"}]


@pytest.mark.parametrize(
    "command, operation",
    [("board", "get_board"), ("board-solve", "solve_board")],
)
def test_board_commands_pass_every_name_on(monkeypatch, command, operation):
    calls = _record(monkeypatch, operation)

    CliRunner().invoke(main, [command, "a", "b", "c"])

    (call,) = calls
    assert (call["board"], call["carrier"], call["variant"]) == ("a", "b", "c")


def test_boards_filters_by_converter():
    result = CliRunner().invoke(main, ["boards", "--converter", "ad9680"])

    names = [board["name"] for board in _json(result)["boards"]]
    assert names == boards.list_boards(converter="ad9680")
    assert names != boards.list_boards()


def test_board_describes_a_variant_that_is_not_the_default():
    result = CliRunner().invoke(main, ["board", "daq2", "zcu102", "m4_l4"])

    assert _json(result)["preset"]["name"] == "daq2/zcu102/m4_l4"


def test_board_solve_passes_its_options_on(monkeypatch):
    calls = []

    def solve(**arguments):
        calls.append(arguments)
        return {"status": "solved"}

    monkeypatch.setitem(agent_api.AGENT_OPERATIONS, "solve_board", solve)
    result = CliRunner().invoke(
        main,
        [
            "board-solve",
            "daq2",
            "zcu102",
            "--pin",
            "topology",
            "--set",
            "rx.sample_rate=500e6",
            "--set",
            "rx.xcvr_pll=XCVR_CPLL",
            "--set",
            'rx.jesd={"K": 32}',
            "--set",
            "clock.use_vcxo_double=false",
            "--export",
            "adi.jif-dt",
        ],
    )

    assert result.exit_code == 0
    overrides = json.loads(calls[0].pop("overrides_json"))
    assert overrides == {
        "rx.sample_rate": 500e6,
        "rx.xcvr_pll": "XCVR_CPLL",
        "rx.jesd": {"K": 32},
        "clock.use_vcxo_double": False,
    }
    assert calls == [
        {
            "board": "daq2",
            "carrier": "zcu102",
            "variant": "",
            "pin": "topology",
            "export_format": "adi.jif-dt",
        }
    ]


@pytest.mark.parametrize(
    "options, text",
    [
        (["--set", "vcxo"], "takes key=value"),
        (["--set", "=1"], "takes key=value"),
        (["--set", "vcxo=1", "--set", "vcxo=2"], "more than once"),
        (["--set", "clock.use_vcxo_double=False"], "true, false or null"),
        (["--set", "fpga.ref_clock_max=Infinity"], "is not finite"),
        (["--set", "fpga.ref_clock_max=1e999"], "is not finite"),
        (["--set", "vcxo=NaN"], "is not finite"),
        (["--set", 'rx.jesd={"K":32'], "value of rx.jesd is not valid JSON"),
        (["--set", "clock.m1= [3,"], "value of clock.m1 is not valid JSON"),
        (["--set", "nope=1"], "Unknown override key 'nope'"),
        (["--pin", "nope"], "Choices: reference, topology"),
        (["--export", "nope"], "unsupported export format: nope"),
    ],
)
def test_board_solve_bad_options_are_json_errors(options, text):
    result = CliRunner().invoke(
        main,
        [
            *["--compact", "board-solve", "daq2", "zcu102"],
            *["--pin", "topology", *options],
        ],
    )

    assert result.exit_code == 1
    assert text in _json(result)["error"]


@pytest.mark.parametrize("value", ["FALSE", "no", "off"])
def test_board_solve_refuses_other_spellings_of_a_switch(value):
    common.skip_solver("CPLEX")
    result = CliRunner().invoke(
        main,
        [
            *["board-solve", "daq2", "zcu102", "--pin", "topology"],
            *["--set", f"fpga.disable_qpll1={value}"],
        ],
    )

    assert result.exit_code == 1
    assert "fpga.disable_qpll1 takes true or false" in _json(result)["error"]
