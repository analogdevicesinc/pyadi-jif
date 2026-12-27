# pyadi-jif MCP Server

The pyadi-jif **Model Context Protocol** (MCP) server provides a programmatic interface for
interacting with pyadi-jif functionalities, including querying JESD modes, performing
system-level solving, and solving named board presets. This server leverages the `fastmcp` library to expose its capabilities
as discoverable tools, making it accessible to AI assistants and other automated systems.

Local agents that do not need an MCP transport can call the same operations through the
JSON-only [`jifagent` command-line interface](local_agent_cli.md).

## Installation

Install pyadi-jif with the `mcp` extra and at least one solver extra:

```bash
pip install "pyadi-jif[mcp,cplex]"
```

Use `pyadi-jif[mcp,gekko]` instead to run with GEKKO.

## Starting the Server

### stdio (default—for Claude Desktop and local tools)

```bash
jifmcp
```

### HTTP transport

```bash
jifmcp --transport http --port 8000
```

## Claude Desktop Integration

Add the following snippet to your `claude_desktop_config.json` to connect pyadi-jif to
Claude Desktop:

```json
{
  "mcpServers": {
    "pyadi-jif": {
      "command": "jifmcp",
      "args": []
    }
  }
}
```

The config file is located at:

- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`
- **Linux**: `~/.config/Claude/claude_desktop_config.json`

Restart Claude Desktop after saving the file. The pyadi-jif tools will appear in the tools
panel.

## Available Tools

### `list_components`

Lists all available components of a given type.

```
list_components(component_type: str) -> dict
```

| Parameter        | Type | Description                                      |
|------------------|------|--------------------------------------------------|
| `component_type` | str  | One of `"converter"`, `"clock"`, `"fpga"`, or `"pll"`. |

**Returns** a dict with a `"components"` key containing a list of component name strings.
The names in `"sources"`, where there are any, are no parts: they stand for a clock from
outside the board, whose rate is given.

---

### `get_component_info`

Retrieves the docstring, constructor signature, and public properties of a specific component.

```
get_component_info(component_type: str, component_name: str) -> dict
```

| Parameter        | Type | Description                                                         |
|------------------|------|---------------------------------------------------------------------|
| `component_type` | str  | One of `"converter"`, `"clock"`, `"fpga"`, or `"pll"`.           |
| `component_name` | str  | Component name as returned by `list_components` (for example `"AD9081_RX"`). |

**Returns** a dict with keys `name`, `docstring`, `constructor_signature`, and `properties`.

---

### `query_jesd_modes`

Queries the available JESD modes for a converter component, optionally filtered by JESD
parameters.

```
query_jesd_modes(component_name: str, jesd_params_json: str = "{}") -> dict
```

| Parameter          | Type | Description                                                                          |
|--------------------|------|--------------------------------------------------------------------------------------|
| `component_name`   | str  | Converter name (for example `"AD9081_RX"`, `"ADRV9009_TX"`).                               |
| `jesd_params_json` | str  | JSON string of JESD filter parameters (for example `'{"M": 4, "L": 8, "K": 32}'`). Default: `"{}"` (all modes). |

**Returns** a dict with keys `component`, `jesd_modes` (list), and `query_params`.

---

### `solve_system`

Performs system-level clock and JESD solving based on a JSON configuration.

```
solve_system(system_config_json: str) -> dict
```

| Parameter           | Type | Description                                                  |
|---------------------|------|--------------------------------------------------------------|
| `system_config_json`| str  | JSON string describing the system. See schema below.         |

**Returns** a dict with keys `status` (`"solved"`), `solution`, and `config` on success, or
`error` on failure.

---

### `list_boards`

Lists the named board presets of `adijif.boards`. A preset is an evaluation board on a
carrier in one variant.

```
list_boards(carrier: str = "", converter: str = "", status: str = "") -> dict
```

| Parameter   | Type | Description                                                     |
|-------------|------|-----------------------------------------------------------------|
| `carrier`   | str  | Only presets on this carrier (for example `"zcu102"`).          |
| `converter` | str  | Only presets with this converter part (for example `"ad9680"`). |
| `status`    | str  | Only presets of this status, see below.                         |

| Status      | Meaning                                                                                       |
|-------------|-----------------------------------------------------------------------------------------------|
| `"ready"`   | Can be solved and compared with the configuration the Kuiper release ships.                   |
| `"partial"` | As `"ready"`, except for values that are waived, not modelled, or missing from the reference. |
| `"blocked"` | Cannot be solved yet. `get_board` returns the reasons in `blockers`.                          |

**Returns** a dict with a `"boards"` list. Each board has `name`, `title`, `aliases`,
`hdl_project`, `converters`, `clock`, and the `presets` that match the filters. Each preset has
its `name` (`board/carrier/variant`), `status`, and `kuiper`, the release entry with its boot
directory. A preset that is not a release entry has `null` there.

---

### `get_board`

Describes one preset and the values its release ships.

```
get_board(board: str, carrier: str = "", variant: str = "") -> dict
```

| Parameter | Type | Description                                                                     |
|-----------|------|---------------------------------------------------------------------------------|
| `board`   | str  | Board name or alias, or the name of a Kuiper boot directory (for example `"zynqmp-zcu102-rev10-fmcdaq2"`). |
| `carrier` | str  | Carrier name. Can be left out when the board has one carrier, and with a boot directory. |
| `variant` | str  | Variant name. The default variant of the carrier when left out.                 |

For a boot directory that is below another one, give the path or the name of the inner directory.
A name that fits several boot directories is an error that lists them.
A boot directory already names the carrier and the variant. If you pass them too, they have to
agree with it.

**Returns** a dict with these keys:

| Key         | Content                                                                              |
|-------------|--------------------------------------------------------------------------------------|
| `preset`    | Names, parts, and the solver inputs (`design`), with the link and PLL names that override keys use. |
| `status`    | `"ready"`, `"partial"`, or `"blocked"`.                                              |
| `blockers`  | Why a blocked preset cannot be solved. Empty otherwise.                              |
| `reference` | What the release ships. Each value has a `source` (`dt`, `hdl`, `runtime`, `profile`, `part`, or `derived`) and a `cite` with file and line. `null` until a reference is entered. |

---

### `solve_board`

Solves a preset and compares the result with the reference.

```
solve_board(
    board: str,
    carrier: str = "",
    variant: str = "",
    pin: str = "reference",
    overrides_json: str = "{}",
    export_format: str = "",
) -> dict
```

| Parameter        | Type | Description                                                              |
|------------------|------|--------------------------------------------------------------------------|
| `board`, `carrier`, `variant` | str | As for `get_board`.                                          |
| `pin`            | str  | `"reference"` fixes the transceiver PLLs, the clock chip settings, and the clock rates of the release. `"topology"` keeps the wiring of the board and lets the solver choose the rest. |
| `overrides_json` | str  | JSON object of values that replace settings of the preset, by key.        |
| `export_format`  | str  | Set to `"adi.jif-dt"` to include a versioned `contract`.                  |

The override keys are `vcxo`, `<link>.sample_rate`, `<link>.jesd`, `<link>.datapath.<attr>`,
`<link>.xcvr_pll`, `<link>.xcvr_pll_dividers`, `<link>.out_clk`, `clock.<attr>`,
`pll.<name>.<attr>`, and `fpga.<attr>`. An
override that contradicts a value of the release needs `pin="topology"`. A value has to be of the
kind the setting holds: `true` or `false` for a switch, a finite number for a rate, a limit, or a
divider, and text for a name. A setting that has a list of choices, such as `clock.m1`, also takes a
list, and the solver picks from it. A value of another kind is an error that names the key. For
example, to run
both links of `daq2` at half the rate:

```json
{
  "board": "daq2",
  "carrier": "zcu102",
  "pin": "topology",
  "overrides_json": "{\"rx.sample_rate\": 500e6, \"tx.sample_rate\": 500e6}"
}
```

**Returns** a dict with these keys on success:

| Key         | Content                                                                          |
|-------------|----------------------------------------------------------------------------------|
| `status`    | `"solved"`. The status of the preset is `preset.status`.                         |
| `preset`    | Names, status, and release entry of the preset.                                  |
| `notes`     | What to know about the board, such as an assumption about its supplies. Often empty. |
| `pin`, `pins` | The pin level, and one line per setting or rate it fixed.                      |
| `overrides` | The overrides that were applied.                                                 |
| `solution`  | The solved configuration, as `solve_system` returns it.                          |
| `upstream`  | The configuration of each clock chip that is solved on its own.                  |
| `report`    | `ok`, the number of rows per verdict in `verdicts`, the compared `rows`, the `conflicts` between the sources of the release, and the `deviations` of the board from the rules of the models. `null` for a preset without a reference. |
| `contract`  | The exported contract, when asked for.                                           |

On failure the dict has an `error` text. These cases carry more:

| Failure                                         | Extra key                                    |
|-------------------------------------------------|----------------------------------------------|
| The preset is blocked.                          | `blockers`                                   |
| The pinned preset has no solution.              | `pins`, the values that cannot all be met    |
| The result differs from the reference.          | `report`, with a `mismatch` row per value    |

#### Contract of a board preset

The `metadata` of an `adi.jif-dt` contract that comes from a preset has the keys `board`,
`carrier`, `variant`, `release`, `boot_dir`, `hdl_project`, and `pin` next to `solver`. `release`
and `boot_dir` are `null` for a preset that is not a release entry. The contract version stays
1.0, and the contract of a system without a board preset is unchanged.

The contract holds one converter with one link, and the outputs of the clock chip. A preset with
several converters, a converter that holds several links (a transceiver or an MxFE), or a PLL
that makes a clock of the converter is not exported. The `error` then says which of these applies.
`daq2`, which has an ADC and a DAC, is one such preset.

## `system_config_json` Schema

```json
{
  "conv": "AD9081_RX",
  "clk": "HMC7044",
  "fpga": "XILINX",
  "vcxo": {
    "type": "fixed",
    "value": 100000000
  },
  "solver": "CPLEX",
  "converter_properties": {
    "sample_clock": 250000000,
    "jesd_class": "jesd204b",
    "M": 8,
    "L": 4,
    "F": 4,
    "S": 1,
    "Np": 16,
    "K": 32
  },
  "clock_properties": {},
  "fpga_properties": {
    "ref_clock_min": 60000000,
    "ref_clock_max": 670000000,
    "out_clk_select": "XCVR_REFCLK"
  },
  "pll_configurations": [
    {
      "type": "inline",
      "name": "ADF4371",
      "target_component": "converter",
      "pll_properties": {
        "rf_div": 32
      }
    }
  ],
  "constraints": {}
}
```

**Field reference:**

| Field                  | Required | Description                                                                    |
|------------------------|----------|--------------------------------------------------------------------------------|
| `conv`                 | yes      | Converter name (for example `"AD9081_RX"`).                                          |
| `clk`                  | yes      | Clock chip name (for example `"HMC7044"`).                                           |
| `fpga`                 | yes      | FPGA name (for example `"XILINX_BF"`).                                               |
| `vcxo`                 | no       | VCXO config. Default: `{"type": "fixed", "value": 100000000}`, and none for the clock chip `"FIXED_CLOCK"`. |
| `vcxo.type`            | —        | `"fixed"` (requires `value`), `"range"` (requires `start`, `stop`, `step`), or `"arb_source"` (requires `frequency`, `count`). |
| `solver`               | no       | Solver to use. Default: `"CPLEX"`. Also supports `"GEKKO"`.                   |
| `converter_properties` | no       | Attributes to set on the converter instance.                                   |
| `clock_properties`     | no       | Attributes to set on the clock instance. `"FIXED_CLOCK"`, a board without a clock chip, needs `{"rates": {...}}` with the rate in hertz of every output, by name. |
| `fpga_properties`      | no       | Attributes to set on the FPGA instance.                                        |
| `pll_configurations`   | no       | List of inline or sysref PLL configs. Inline PLLs use `target_component: "converter"`; references come from the system clock. A clock from outside is an inline entry with the name `"EXTERNAL_CLOCK"` and its `rate` in hertz. |
| `constraints`          | no       | Output clock constraints dict passed to `sys.solve()`.                        |
| `export_format`        | no       | Set to `"adi.jif-dt"` to include a versioned `contract` in the response.      |

## Python Client Example

```python
import asyncio
import json
from fastmcp import Client
from adijif.mcp_server import create_mcp_server

async def main():
    server = create_mcp_server()
    async with Client(server) as client:
        # List available converters
        result = await client.call_tool("list_components", {"component_type": "converter"})
        print("Converters:", result.data["components"])

        # Query JESD modes for AD9081_RX filtered by M=4, L=8
        result = await client.call_tool(
            "query_jesd_modes",
            {
                "component_name": "AD9081_RX",
                "jesd_params_json": json.dumps({"M": 4, "L": 8}),
            },
        )
        print("JESD modes:", result.data["jesd_modes"])

        # Solve a system
        system_config = {
            "conv": "AD9081_RX",
            "clk": "HMC7044",
            "fpga": "XILINX",
            "vcxo": {"type": "fixed", "value": 100000000},
            "solver": "CPLEX",
            "converter_properties": {
                "sample_clock": 250000000,
                "jesd_class": "jesd204b",
                "M": 8,
                "L": 4,
                "F": 4,
                "S": 1,
                "Np": 16,
                "K": 32,
            },
            "fpga_properties": {
                "ref_clock_min": 60000000,
                "ref_clock_max": 670000000,
                "out_clk_select": "XCVR_REFCLK",
            },
        }
        result = await client.call_tool(
            "solve_system", {"system_config_json": json.dumps(system_config)}
        )
        if "error" in result.data:
            print("Error:", result.data["error"])
        else:
            print("Solution:", result.data["solution"])

        # Solve a board preset and compare it with the shipped configuration
        result = await client.call_tool(
            "solve_board", {"board": "daq2", "carrier": "zcu102"}
        )
        if "error" in result.data:
            print("Error:", result.data["error"])
        else:
            print("Verdicts:", result.data["report"]["verdicts"])

asyncio.run(main())
```
