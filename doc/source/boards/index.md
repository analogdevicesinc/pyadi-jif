(board-presets)=
# Board presets

`adijif.boards` holds named evaluation boards. A **preset** is a board on a carrier in one variant, such as `daq2` on `zcu102`. It knows the converters, the clock chip, how they are wired, the JESD204 framing of each link, and the values that a release ships for it. You build a preset into a normal `adijif.system`, or solve it and compare the result with the release.

The first release covered is Kuiper Linux 2026_R1. Every boot directory of that release with a JESD204 link has an entry, whether or not **pyadi-jif** can reproduce it yet. See [the list of entries](kuiper_2026_r1.md).

```{admonition} Not checked on hardware
:class: warning
Nothing on these pages was measured on a board. The reference values were read from the device trees the release ships, from the build parameters of the HDL projects, and from the source of the Linux drivers. A solution that matches them agrees with those files. It isn't a test of a board.
```

## Find a preset

`list_boards` returns the board names. It can filter by carrier, converter, or status. `list_presets` returns the presets themselves.

```{exec_code}
:caption_output: "Boards with an AD9680, and the presets of one of them"
from adijif import boards

print(boards.list_boards(converter="ad9680"))
for preset in boards.list_presets("daq2"):
    print(f"{preset.name:<24} {preset.status}")
```

Case and punctuation don't matter in a name, and the product name works too: `"daq2"`, `"FMCDAQ2"` and `"AD-FMCDAQ2-EBZ"` are the same board. You can leave out the carrier when the board has only one. Without a variant you get the default variant of the carrier, which is the first one in the list.

If you know the boot directory of a Kuiper Linux image, use it directly:

```{exec_code}
from adijif import boards

preset = boards.from_kuiper("zynq-zc706-adv7511-fmcdaq2")
print(preset.name)
```

(board-preset-status)=
## Status

The status of a preset is worked out from the board data, without running a solver.

- `ready`: The preset builds, and its reference declares no gap.
- `partial`: The preset builds. Its reference has gaps, such as values that are known to differ or that the models have no value for.
- `blocked`: The preset can't be built. `preset.blockers` says why: a part or carrier without a model, a feature the models lack, or board data that isn't entered yet.

Building a blocked preset raises `BoardNotBuildable`, which carries the same list:

```{exec_code}
:caption_output: "A blocked preset"
from adijif import boards

blocked = [p for p in boards.list_presets() if p.status == "blocked"]
for preset in blocked[:1]:
    try:
        boards.solve_preset(preset)
    except boards.BoardNotBuildable as error:
        print(error)
#HIDE:START
if not blocked:
    print("No preset is blocked in this version.")
#HIDE:STOP
```

A preset can also be **provisional**. It then builds with a warning, because a limit of its carrier still needs to be confirmed.

## Build and solve

`build` returns a wired and initialized `adijif.system`. The preset is attached to it as `system.board`. `solve` does the same, runs the solver, and compares the result with the reference:

```{exec_code}
:caption_output: "Clock outputs of daq2 on ZCU102"
from adijif import boards

solution = boards.solve("daq2", "zcu102")

for name, output in solution.config["clock"]["output_clocks"].items():
    print(f"{name:<28} {output['rate'] / 1e6:>10} MHz  / {output['divider']}")
```

The solution has four parts:

- `solution.system`: the solved system
- `solution.config`: the configuration, the same dictionary that `system.solve()` returns
- `solution.upstream`: the configuration of other clock chips on the board that are solved on their own
- `solution.report`: the comparison with the reference, one row per value

```{exec_code}
:caption_output: "Part of the report"
from adijif import boards

report = boards.solve("daq2", "zcu102").report
print("ok:", report.ok, " rows:", len(report.rows))
for row in report.rows:
    if row.path.startswith(("clock.", "rx.xcvr", "outputs.ADC_SYSREF")):
        print(f"{row.verdict:<9} {row.path}: {row.expected} ({row.source})")
```

`solve` raises `ReferenceMismatch` when a compared value differs. The exception has the report as `error.report`. If you solve the system yourself, call `check`:

```{exec_code}
from adijif import boards

system = boards.build("daq2", "zc706")
config = system.solve()
print(boards.check(system, config).ok)
```

A row that matches can still need a word. `print(report)` adds a line for each value that the files of the release state differently (`report.conflicts`), and one for each rule of a model that the board doesn't follow (`report.deviations`), such as a lane rate below the data sheet of the converter. Each has its reason. A rule that an override brings back isn't listed. `report.ok` covers neither: the preset does what the release says, and the release can still contradict itself.

```{exec_code}
:caption_output: "What the board does outside the rules of the models"
from adijif import boards

report = boards.solve("ad9081", "zcu102", "204c_txmode0_rxmode1").report
for item in report.deviations:
    print(item.key, "=", item.value)
```

What each verdict means, and where the expected values come from, is in [Reference values](reference_values.md).

Board presets need the CPLEX solver. Other solvers are refused.

(board-pin-levels)=
## Pin levels

`build` and `solve` take a `pin` argument:

- `pin="reference"` (default): The transceiver PLL, its dividers, and the output clock of each link, the dividers of the on-chip PLL of a converter, the settings of the clock chip, PLLs and FPGA, and the clock rates are fixed to what the release ships. The result is the configuration of the release. If the pins can't be met together, `solve` raises `PinnedSolveFailed` and lists them.
- `pin="topology"`: The board is wired, and the solver chooses the clock tree and the transceiver settings. Parts, carrier, framing, sample rates, and clock outputs that several inputs share stay as they are on the board.

```{exec_code}
:caption_output: "What the solver chooses differently when it's free to"
from adijif import boards

report = boards.solve("daq2", "zcu102", pin="topology").report
for row in report.rows:
    if row.verdict == "differs":
        print(f"{row.path}: {row.expected} -> {row.actual}")
```

Some boards do something that a model rules out by default. On `daq2` the link clock comes from the transceiver, so the transceiver reference doesn't have to equal it. Such a setting is part of the wiring, is stated in the design as a `Deviation` with its reason, and applies at both levels.

## Overrides

`overrides` replaces settings of a preset. Use it with `pin="topology"` to ask for something that the release doesn't ship:

```{exec_code}
:caption_output: "daq2 at 500 MSPS"
from adijif import boards

solution = boards.solve(
    "daq2",
    "zcu102",
    pin="topology",
    overrides={"rx.sample_rate": 500e6, "tx.sample_rate": 500e6},
)
for row in solution.report.rows:
    if row.verdict == "overridden":
        print(f"{row.path}: {row.expected} -> {row.actual}")
```

An `overridden` row isn't a failure. The reference describes the release, and you asked for something else.

These are the keys. `<link>` is the name of a link of the preset, such as `rx`:

| Key | Value |
| --- | --- |
| `vcxo` | Rate into the clock chip in hertz |
| `<link>.sample_rate` | Sample rate of the link in hertz |
| `<link>.jesd` | Dictionary of JESD204 parameters, such as `{"N": 12}` |
| `<link>.datapath.<attr>` | Decimation, interpolation, and other datapath settings |
| `<link>.xcvr_pll` | Transceiver PLL, such as `"XCVR_CPLL"` |
| `<link>.xcvr_pll_dividers` | [Dividers of the transceiver PLL](#xcvr-pll-dividers), such as `{"m": 1, "n": 40}`. `None` leaves them to the solver |
| `<link>.out_clk` | Output clock select of the transceiver. Give it for every link or for none |
| `clock.<attr>` | Attribute of the clock chip |
| `pll.<name>.<attr>` | Attribute of a PLL of the board |
| `fpga.<attr>` | Attribute of the FPGA |

An unknown key is an error. Under `pin="reference"`, so is a value that contradicts a pin. The message names the pin.

An override of `<link>.jesd` keeps the parameters that it doesn't name, except `HD`, which follows the new framing. Name `N` as well if you change `Np`, and `K` if the new mode has another one. `None` leaves `CS` or `HD` to the mode table.

`build` returns a plain system, so you can also change its attributes yourself before you solve it.

(board-versal)=
## Boards on a Versal carrier

The VCK190 and the VPK180 have transceivers with other PLLs than the carriers before them, and the release says less about them:

- **PLL**: the links of the release run on the LCPLL. Its name for `<link>.xcvr_pll` is `"XCVR_LCPLL"`, and that of the other PLL is `"XCVR_RPLL"`, for lane rates up to 12.5 Gbps. Names such as `"XCVR_QPLL0"` are refused.
- **Dividers**: the HDL project gives the rates to a transceiver wizard, which works out the dividers. No file of the release has them. The VCO rate follows from the lane rate and is compared. How the VCO is split into `m`, `n`, `d` and `clkout_rate` is the choice of the solver, and the report says `not_stated`. It makes the right rates, but the FPGA image can have another set. If you know the one of your build, give it as `<link>.xcvr_pll_dividers`.
- **Whole feedback divider**: `n` is a whole number, as in the release. An LCPLL can add a fraction where a rate needs one. Allow it with the override `fpga.xcvr_pll_fractional_n`.
- **One setting for both links**: the receive and the transmit lanes are in the same quads. Two different sets of dividers for the two links are refused.

```{exec_code}
:caption_output: "Transceiver of a receive link on the VPK180"
from adijif import boards

report = boards.solve("ad9081_fmca_ebz", "vpk180").report
for row in report.rows:
    if row.path.startswith(("rx.xcvr", "rx.out_clk", "rx.fpga")):
        print(f"{row.verdict:<10} {row.path}: {row.actual}")
```

See [Versal FPGAs](#fpgas-versal) for the limits of the transceivers and [Transceivers of a Versal carrier](#board-versal-transceivers) for what a reference states.

## Explorer page and catalog

The **Board Presets** page of the [JIF Tools Explorer](#board-presets-page) shows the status, the blockers, and the comparison in a browser.

For scripts, `boards.catalog()` returns every board and preset as JSON-safe data.

## In this section

```{toctree}
:maxdepth: 1

kuiper_2026_r1.md
reference_values.md
adding_a_board.md
```
