# flake8: noqa
import inspect
import json
import re
from pathlib import Path

import pytest

pytest.importorskip("fastmcp")
pytest.importorskip("pytest_asyncio")
pytest.importorskip("inline_snapshot")

import pytest_asyncio
from fastmcp import Client
from inline_snapshot import snapshot

from adijif import agent_api, mcp_server
from adijif.mcp_server import create_mcp_server

from . import common

DOC_PAGE = Path(__file__).parents[1] / "doc" / "source" / "mcp_server.md"


def _doc_block(heading, language):
    """First code block of a language after a heading of the tool page."""
    page = DOC_PAGE.read_text(encoding="utf-8")
    section = page.split(f"\n## {heading}\n")[1]
    return re.search(rf"```{language}\n(.*?)```", section, re.DOTALL)[1]


@pytest_asyncio.fixture
async def mcp_client():
    """
    Pytest fixture that provides an in-memory FastMCP client connected to a test server.
    """
    server = create_mcp_server()
    async with Client(server) as client:
        yield client


@pytest.mark.asyncio
async def test_list_tools(mcp_client: Client):
    """
    Tests listing available tools from the FastMCP server.
    """
    tools = await mcp_client.list_tools()
    tool_names = sorted([tool.name for tool in tools])  # Fixed: use tool.name
    assert tool_names == snapshot(
        [
            "export_xgt_wizard",
            "get_board",
            "get_component_info",
            "list_boards",
            "list_components",
            "query_jesd_modes",
            "solve_board",
            "solve_system",
        ]
    )


@pytest.mark.asyncio
async def test_query_jesd_modes_valid(mcp_client: Client):
    """
    Tests the 'query_jesd_modes' tool with valid parameters.
    """
    component_name = "AD9081_RX"
    jesd_params = {"M": 4, "L": 8, "K": 32}
    jesd_params_json = json.dumps(jesd_params)

    result = await mcp_client.call_tool(
        "query_jesd_modes",
        {
            "component_name": component_name,
            "jesd_params_json": jesd_params_json,
        },
    )
    assert "error" not in result.data
    assert result.data["component"] == component_name
    assert isinstance(result.data["jesd_modes"], list)
    assert len(result.data["jesd_modes"]) > 0
    assert result.data["query_params"] == jesd_params


@pytest.mark.asyncio
async def test_query_jesd_modes_invalid_component(mcp_client: Client):
    """
    Tests the 'query_jesd_modes' tool with an invalid component name.
    """
    component_name = "NON_EXISTENT_COMPONENT"
    jesd_params_json = json.dumps({"M": 4, "L": 8})

    result = await mcp_client.call_tool(
        "query_jesd_modes",
        {
            "component_name": component_name,
            "jesd_params_json": jesd_params_json,
        },
    )
    assert "error" in result.data
    assert "not found in registry" in result.data["error"]


@pytest.mark.asyncio
async def test_query_jesd_modes_invalid_json(mcp_client: Client):
    """
    Tests the 'query_jesd_modes' tool with malformed JSON for jesd_params_json.
    """
    component_name = "AD9081_RX"
    jesd_params_json = "{'M': 4, 'L': 8"  # Malformed JSON

    result = await mcp_client.call_tool(
        "query_jesd_modes",
        {
            "component_name": component_name,
            "jesd_params_json": jesd_params_json,
        },
    )
    assert "error" in result.data
    assert "Invalid JSON string" in result.data["error"]


@pytest.mark.asyncio
async def test_get_component_info_valid_converter(mcp_client: Client):
    """
    Tests the 'get_component_info' tool for a valid converter.
    """
    component_type = "converter"
    component_name = "AD9081_RX"

    result = await mcp_client.call_tool(
        "get_component_info",
        {"component_type": component_type, "component_name": component_name},
    )
    assert "error" not in result.data
    assert (
        result.data["name"] == "ad9081_rx"
    )  # Expected lowercase name from ComponentClass.__name__
    assert "docstring" in result.data
    assert "constructor_signature" in result.data
    assert "properties" in result.data
    assert "decimation" in result.data["properties"]  # Example property


@pytest.mark.asyncio
async def test_get_component_info_valid_clock(mcp_client: Client):
    """
    Tests the 'get_component_info' tool for a valid clock.
    """
    component_type = "clock"
    component_name = "HMC7044"

    result = await mcp_client.call_tool(
        "get_component_info",
        {"component_type": component_type, "component_name": component_name},
    )
    assert "error" not in result.data
    assert result.data["name"] == "hmc7044"  # Expected lowercase name
    assert "docstring" in result.data
    assert "constructor_signature" in result.data
    assert "properties" in result.data
    assert (
        "d" in result.data["properties"]
    )  # Example property 'd' confirmed from hmc7044.py


@pytest.mark.asyncio
async def test_get_component_info_invalid_type(mcp_client: Client):
    """
    Tests the 'get_component_info' tool with an invalid component type.
    """
    component_type = "invalid_type"
    component_name = "AD9081_RX"

    result = await mcp_client.call_tool(
        "get_component_info",
        {"component_type": component_type, "component_name": component_name},
    )
    assert "error" in result.data
    assert "Invalid component_type" in result.data["error"]


@pytest.mark.asyncio
async def test_get_component_info_invalid_name(mcp_client: Client):
    """
    Tests the 'get_component_info' tool with an invalid component name.
    """
    component_type = "converter"
    component_name = "NON_EXISTENT_CONVERTER"

    result = await mcp_client.call_tool(
        "get_component_info",
        {"component_type": component_type, "component_name": component_name},
    )
    assert "error" in result.data
    assert "not found" in result.data["error"]  # Simpler assertion


@pytest.mark.asyncio
async def test_list_components_valid(mcp_client: Client):
    """
    Tests the 'list_components' tool with valid component types.
    """
    for component_type in ["converter", "clock", "fpga"]:
        result = await mcp_client.call_tool(
            "list_components", {"component_type": component_type}
        )
        assert "error" not in result.data
        assert "components" in result.data
        assert isinstance(result.data["components"], list)
        assert len(result.data["components"]) > 0


@pytest.mark.asyncio
async def test_list_components_invalid_type(mcp_client: Client):
    """
    Tests the 'list_components' tool with an invalid component type.
    """
    result = await mcp_client.call_tool(
        "list_components", {"component_type": "invalid_type"}
    )
    assert "error" in result.data
    assert "Invalid component_type" in result.data["error"]


@pytest.mark.asyncio
async def test_list_fpgas(mcp_client: Client):
    """
    Tests listing all available FPGAs using the list_components tool.
    """
    result = await mcp_client.call_tool(
        "list_components", {"component_type": "fpga"}
    )
    assert "error" not in result.data
    assert "components" in result.data
    available_fpgas = result.data["components"]
    print(f"\nAvailable FPGAs: {available_fpgas}")
    assert "XILINX_BF" in available_fpgas


# Minimal solve_system test (will likely be challenging due to CPLEX/solver requirements)


@pytest.mark.asyncio
async def test_solve_system_minimal_valid(mcp_client: Client):
    """
    Tests the 'solve_system' tool with a minimal valid configuration.
    This test is highly dependent on CPLEX being correctly set up and
    a minimal configuration actually yielding a solution.
    """
    common.skip_solver("CPLEX")
    # This configuration is very basic and might need adjustment based on
    # actual valid minimal setups for adijif.system
    system_config = {
        "conv": "AD9081_RX",
        "clk": "HMC7044",
        "fpga": "XILINX",
        "vcxo": {"type": "fixed", "value": 100000000},
        "solver": "CPLEX",
        "converter_properties": {
            "sample_clock": 250000000,
            "M": 8,
            "L": 4,
            "Np": 16,
            "K": 32,
            "F": 4,
            "S": 1,
        },
        "clock_properties": {},
        "fpga_properties": {
            "ref_clock_min": 60000000,
            "ref_clock_max": 670000000,
            "out_clk_select": "XCVR_REFCLK",
        },
        "constraints": {},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    # This test might fail if CPLEX is not correctly set up or if the
    # minimal config does not yield a valid solution.
    assert "error" not in result.data, (
        f"Error in solve_system: {result.data.get('error')}"
    )
    assert result.data["status"] == "solved"
    assert "solution" in result.data
    assert isinstance(result.data["solution"], dict)


@pytest.mark.asyncio
async def test_solve_system_invalid_config(mcp_client: Client):
    """
    Tests the 'solve_system' tool with an invalid configuration (missing components).
    """
    system_config = {
        "clk": "HMC7044",
        "fpga": "XILINX_BF",  # Fixed: Corrected FPGA name
        "vcxo": {"type": "fixed", "value": 100000000},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" in result.data
    assert (
        "System configuration must specify 'conv', 'clk', and 'fpga'."
        in result.data["error"]
    )


@pytest.mark.asyncio
async def test_solve_system_invalid_json(mcp_client: Client):
    """
    Tests the 'solve_system' tool with malformed JSON.
    """
    system_config_json = "{'conv': 'AD9081_RX'"  # Malformed JSON

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" in result.data
    assert "Invalid JSON string" in result.data["error"]


@pytest.mark.asyncio
async def test_solve_system_invalid_converter(mcp_client: Client):
    """
    Tests the 'solve_system' tool with an invalid converter name.
    """
    system_config = {
        "conv": "INVALID_CONVERTER",
        "clk": "HMC7044",
        "fpga": "XILINX_BF",
        "vcxo": {"type": "fixed", "value": 100000000},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" in result.data
    assert (
        "Converter 'INVALID_CONVERTER' not found in registry"
        in result.data["error"]
    )


@pytest.mark.asyncio
async def test_solve_system_invalid_clock(mcp_client: Client):
    """
    Tests the 'solve_system' tool with an invalid clock name.
    """
    system_config = {
        "conv": "AD9081_RX",
        "clk": "INVALID_CLOCK",
        "fpga": "XILINX_BF",
        "vcxo": {"type": "fixed", "value": 100000000},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" in result.data
    assert "Clock 'INVALID_CLOCK' not found in registry" in result.data["error"]


@pytest.mark.asyncio
async def test_solve_system_invalid_fpga(mcp_client: Client):
    """
    Tests the 'solve_system' tool with an invalid FPGA name.
    """
    system_config = {
        "conv": "AD9081_RX",
        "clk": "HMC7044",
        "fpga": "INVALID_FPGA",
        "vcxo": {"type": "fixed", "value": 100000000},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" in result.data
    assert "FPGA 'INVALID_FPGA' not found in registry" in result.data["error"]


@pytest.mark.asyncio
@pytest.mark.skip(
    reason="GEKKO solver is not fully supported and may not be installed."
)
async def test_solve_system_with_gekko_solver(mcp_client: Client):
    """
    Tests the 'solve_system' tool with the GEKKO solver.
    """
    system_config = {
        "conv": "AD9081_RX",
        "clk": "HMC7044",
        "fpga": "XILINX_BF",
        "vcxo": {"type": "fixed", "value": 100000000},
        "solver": "GEKKO",
        "converter_properties": {
            "sample_clock": 1000000000,
            "jesd_class": "jesd204c",
            "M": 4,
            "L": 8,
            "F": 1,
        },
        "clock_properties": {"jesd_class": "jesd204c"},
        "fpga_properties": {},
        "constraints": {},
    }
    system_config_json = json.dumps(system_config)

    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": system_config_json}
    )
    assert "error" not in result.data
    assert result.data["status"] == "solved"


@pytest.mark.asyncio
async def test_export_xgt_wizard_invalid_json(mcp_client: Client):
    """
    Tests the 'export_xgt_wizard' tool with malformed JSON.
    """
    result = await mcp_client.call_tool(
        "export_xgt_wizard", {"system_config_json": "{'conv':"}
    )
    assert "error" in result.data
    assert "Invalid JSON string" in result.data["error"]


@pytest.mark.asyncio
async def test_list_boards(mcp_client: Client):
    """
    Tests the 'list_boards' tool with and without a valid filter.
    """
    result = await mcp_client.call_tool("list_boards", {"converter": "ad9680"})
    assert "daq2" in [board["name"] for board in result.data["boards"]]

    result = await mcp_client.call_tool("list_boards", {"status": "nope"})
    assert "Choices: ready, partial, blocked" in result.data["error"]


@pytest.mark.asyncio
async def test_get_board(mcp_client: Client):
    """
    Tests the 'get_board' tool with a Kuiper boot directory as the name.
    """
    result = await mcp_client.call_tool(
        "get_board", {"board": "zynqmp-zcu102-rev10-fmcdaq2"}
    )
    assert "error" not in result.data
    assert result.data["preset"]["name"] == "daq2/zcu102/default"
    assert result.data["reference"]["clock"]["m1_out"]["source"] == "dt"


@pytest.mark.asyncio
async def test_solve_board(mcp_client: Client):
    """
    Tests the 'solve_board' tool against the reference of daq2.
    """
    common.skip_solver("CPLEX")
    result = await mcp_client.call_tool(
        "solve_board", {"board": "daq2", "carrier": "zcu102"}
    )
    assert "error" not in result.data, result.data.get("error")
    assert result.data["status"] == "solved"
    assert result.data["report"]["ok"] is True


@pytest.mark.asyncio
async def test_solve_board_passes_every_argument_on(mcp_client: Client):
    """
    Tests that the 'solve_board' tool applies pin, overrides and export.
    """
    common.skip_solver("CPLEX")
    arguments = {"board": "daq2", "carrier": "zcu102", "variant": "default"}
    solved = await mcp_client.call_tool(
        "solve_board",
        {
            **arguments,
            "pin": "topology",
            "overrides_json": '{"rx.sample_rate": 5e8, "tx.sample_rate": 5e8}',
        },
    )
    assert solved.data["pin"] == "topology"
    assert solved.data["solution"]["jesd_AD9680"]["bit_clock"] == 5e9

    refused = await mcp_client.call_tool(
        "solve_board", {**arguments, "export_format": "adi.jif-dt"}
    )
    assert "cannot be exported" in refused.data["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool, names",
    [
        ("list_boards", ["carrier", "converter", "status"]),
        ("get_board", ["board", "carrier", "variant"]),
        (
            "solve_board",
            [
                "board",
                "carrier",
                "variant",
                "pin",
                "overrides_json",
                "export_format",
            ],
        ),
    ],
)
async def test_board_tools_forward_each_argument(
    mcp_client: Client, monkeypatch, tool, names
):
    """
    Tests that no argument of a board tool is dropped or swapped.
    """
    operation = getattr(agent_api, tool)
    calls = []

    def record(*args, **kwargs):
        bound = inspect.signature(operation).bind(*args, **kwargs)
        calls.append(dict(bound.arguments))
        return {}

    monkeypatch.setattr(mcp_server, f"_{tool}", record)
    arguments = {name: f"value of {name}" for name in names}
    await mcp_client.call_tool(tool, arguments)

    assert calls == [arguments]


@pytest.mark.asyncio
async def test_board_tools_tell_variants_and_carriers_apart(
    mcp_client: Client,
):
    """
    Tests 'get_board' with a variant and 'list_boards' with a carrier.
    """
    result = await mcp_client.call_tool(
        "get_board",
        {"board": "daq2", "carrier": "zcu102", "variant": "m4_l4"},
    )
    assert result.data["preset"]["name"] == "daq2/zcu102/m4_l4"

    result = await mcp_client.call_tool("list_boards", {"carrier": "zc706"})
    listed = [p for b in result.data["boards"] for p in b["presets"]]
    assert {preset["carrier"] for preset in listed} == {"zc706"}


@pytest.mark.asyncio
async def test_documented_system_config_solves(mcp_client: Client):
    """
    Tests that the example of the schema section is a system that solves.
    """
    common.skip_solver("CPLEX")
    config = _doc_block("`system_config_json` Schema", "json")
    result = await mcp_client.call_tool(
        "solve_system", {"system_config_json": config}
    )
    assert "error" not in result.data, result.data.get("error")
    assert result.data["status"] == "solved"


def test_documented_client_example_runs(capsys):
    """
    Tests that no part of the Python client example prints an error.
    """
    common.skip_solver("CPLEX")
    code = _doc_block("Python Client Example", "python")
    exec(compile(code, str(DOC_PAGE), "exec"), {})
    printed = capsys.readouterr().out
    assert "Error:" not in printed
    assert "\nSolution: " in printed
    assert "\nVerdicts: " in printed
