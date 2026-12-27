# Adding a board

A board takes four files. The registry finds the modules by itself, and the manifest states the status that each entry has to have. The files of `daq2` are a complete example.

| File | Content |
| --- | --- |
| `adijif/boards/designs/<family>.py` | The design: parts, wiring, and settings that go into the solver |
| `adijif/boards/releases/<release>/<family>.py` | The entries of a release and their expected values |
| `tests/boards/kuiper_2026_r1_manifest.txt` | The status each entry of Kuiper Linux 2026_R1 has to have |
| `tests/boards/families/<family>.py` | Values to check, typed in from the release a second time |

A family is a group of boards that share parts. The module has the same name in all three places.

Before you start, check that **pyadi-jif** has a model for every converter, clock chip, and PLL of the board, and that `adijif/fpgas/carriers.py` has the carrier. You can enter the board without them. The preset is then blocked and says what is missing.

## 1. The design

Register a `BoardSpec` with the converters, the clock chip, and one tuple of variants for each carrier. The first variant is the default. These are the arguments for `daq2` in the `daq` module, where `_daq2` returns its variant:

```{literalinclude} ../../../adijif/boards/designs/daq.py
:language: python
:start-at: name="daq2"
:end-at: '"zc706": (_daq2('
:dedent: 8
:append: "},"
```

A `Variant` holds one `LinkSetup` per link, and the settings that the release uses:

- **Framing**: state `jesd_class`, `M`, `L`, `F`, `S`, `Np`, `K` and `N` on each link, and `CS` and `HD` where the reference asserts them. The builder looks the mode up in the table of the part. If more than one mode fits, add a `mode_hint` with a column that tells them apart.
- **Transceiver**: `xcvr_pll` and `out_clk` of each link, in device tree spelling.
- **Transceiver dividers**: `xcvr_pll_dividers` of each link, with the names of a solution: `{"m": 1, "n1": 5, "n2": 2}` for a CPLL and `{"m": 1, "n": 20}` for any other PLL. Several sets make the same VCO, and the solver returns any of them. The board has the first one that the Linux driver finds in its [search order](#xcvr-pll-dividers). Work it out from the transceiver reference and the lane rate, assert it in the reference, and pin it here. A test repeats the search of the driver for every reference that states dividers. The report gives a pinned divider the verdict `design`. The preset is `partial` if the reference doesn't state the PLL of a link and its dividers. That holds for a design that names no PLL too, because the solver then chooses one. An Intel carrier has no PLL to choose.
- **On-chip PLL of a converter**: several sets of dividers make the same clocks here too, and the solver takes any of them. The driver of the AD9081 family takes the first set that it finds: `r` from 1 up, then `d` from 1 up, then an `m_vco` of 5, 7, 8 or 11 with the whole `n_vco` that goes with it. It uses the device clock and the DAC rate of the device tree, a phase detector of at most 750 MHz, and a VCO of 5.8 to 12 GHz. `m_vco` × `n_vco` has to stay below 256: the driver holds the quotient of the VCO and the phase detector rate in 8 bits and finds no larger one. The driver of the AD9172 has one try. It takes the smallest `m_div` that gives a phase detector of 500 MHz or less, or 220 MHz with the VCO at 9.96 to 10.87 GHz, and rounds `n_div`. Give the converter slot enough of the dividers in `attrs` that one set is left, `r` or `m_div` as a rule. They're fixed under `pin="reference"`, and other attributes of the slot at both levels. The reference states `clocking_option` and all dividers under `converters`, as `pll_config.r` and so on, with the source `runtime`. The preset is `partial` without them. Tests repeat the search of the driver, and check that the design leaves one set.
- **Device clock**: `device_clock` of each link. The default, `"external"`, is an output of the clock chip. If the FPGA design makes the device clock itself, give the source as [`device_clock_source`](#device-clock-source) names it: `"link_clock"`, `"ref_clock"`, or `"fabric"` for a clock generator. The clock chip is then not asked for it. The reference states the clock that is made, a transceiver output or that of a clock generator, as a `RefOut` with `chip="fpga"` and the role `<link>.fpga-link`. Without it the preset is `partial`, because the model makes a device clock of whatever rate the link needs.
- **Link clock**: `link_clock` of each link, named as in [`link_clock_source`](#link-clock-source). Find the link clock in the `ad_xcvrcon` call of the HDL project and trace the net to what drives it. Set `"device_clock"` if that is an output of the clock chip. Set `"out_clk"` if a clock generator makes the device clock and the call has no link clock. An `rx_out_clk` or `tx_out_clk` of the transceivers is `"out_clk"` too, whatever the name of the net.
- **Pins**: `clock_attrs`, `pll_attrs` and `fpga_attrs`. They are fixed under `pin="reference"`. The values of a reference are compared and not fixed, except for clock rates. A clock tree that has to come out as shipped needs its dividers here. For an AD9516, `ad9516.read_register_file` reads them from the register file of the board. Which output drives which clock is wiring: it goes in the `attrs` of the `ClockNode`, as the `outputs` of the chip, and holds at both pin levels. An override can't change it under `pin="reference"`, and the report compares each output with the `channel` of the `RefOut`.
- **Shared outputs**: `shared` groups the clocks that one physical output drives.
- **Shared quads**: `shared_quads` groups the links whose lanes are in one transceiver quad, such as `(("rx", "tx"),)`. The links on one kind of quad PLL then have one setting for it, see [Links in One Quad](#shared-quads). State it on a Versal carrier, where nothing else keeps the solver from two settings for one LCPLL.
- **SYSREF**: `sysref` names the rule of the clock driver and its inputs. State it if a clock chip or a PLL of the board makes SYSREF, also when every link is subclass 0. See [Reference values](#board-sysref-rules).
- **SYSREF made in the FPGA**: `sysref_period` of a link, in cycles of its device clock. Look for an `ad_sysref_gen` in the HDL project. Its period is 128 unless the project sets `SYSREF_PERIOD`. The clock chip is then not asked for a SYSREF. The reference states it as a `RefOut` with `chip="fpga"`, the period as its divider, and the device clock as its parent. See [SYSREF made in the FPGA](#sysref-period).
- **Subclass**: `subclass=0` on a link turns its SYSREF request off. The model then has no clock for `<link>.sysref`.
- **Deviations**: a `Deviation` changes a rule of a model that the board doesn't follow, with the reason and the source. If the transceiver reference isn't the link clock, set `fpga.ref_clock_constraint` to `"Unconstrained"` this way. Without it the pinned solve fails, either with an error that names `ref_clock_constraint` or with `PinnedSolveFailed`, which lists the pins and not this rule. A solve with `pin="topology"` can still succeed, with another reference rate.
- **High density bit**: some releases set `HD` to another value than the mode table of the part has for the framing. Leave `HD` out of the `LinkSetup` and add a `Deviation` with the key `<link>.jesd.HD`. No rate follows from this bit, so it's the one JESD204 parameter that can deviate. The report gives it the verdict `design`.
- **Lane rate below the data sheet**: the model refuses a lane rate below the documented minimum of the converter. If a release runs a link there, add a `Deviation` with the key `<link>.bit_clock_min` and the lane rate of the link as its value. State what the data sheet has, and why the driver takes the rate. It lowers the limit of this one link, and no other board or converter sees it.

If several identical chips share the FPGA links, enter them as one `ConverterSlot` with `instances`, and state the links of one chip. See [Boards with several identical chips](#board-several-chips) for what the reference then holds.

Clocks are named by what they serve and not by their name in the model:

| Role | Clock |
| --- | --- |
| `<slot>.device-clock` | Clock of a converter |
| `<link>.sysref` | SYSREF of a link, into the converter |
| `<link>.fpga-ref` | Reference of the transceiver |
| `<link>.fpga-link` | Device clock of a link, into or in the FPGA |
| `<link>.fpga-sysref` | SYSREF of a link, into the FPGA |
| `<pll>.ref`, `<pll>.bsync` | Inputs of a PLL |

A PLL that the clock chip feeds is a `PllNode` with `"clock"` as its reference.

A board without a clock chip has a `ClockNode` with the part [`"fixed_clock"`](#fixed-clock) as its `clock`. Its `outputs` are the rates of the oscillators or of the source outside the board, by role:

```python
clock=boards.ClockNode(
    "osc",
    "fixed_clock",
    vcxo_hz=200e6,
    outputs={"adc.device-clock": 200e6, "rx.fpga-ref": 200e6},
),
```

State one for every clock that the model asks the clock chip for. A preset with too few or too many is blocked, and the blocker names them. The clocks that the FPGA makes aren't among them: state `device_clock` and `sysref_period` on the link instead. `vcxo_hz` is the rate of the oscillator, for a board that has one. Unless a PLL runs on it, it has to be the rate of one of the outputs. The report gives all these rates the verdict `design`, because the solve doesn't work them out.

A converter clock from outside, on a board that has a clock chip for the rest, is a `PllNode` with the part [`"external_clock"`](#external-converter-clock), the kind `"inline"` and the rate of the clock as `ref`. Its output in the reference has no divider. The report gives its rate the verdict `design`, because the solve doesn't work it out.

## 2. The reference

Add a `KuiperEntry` to the `ENTRIES` of the release module, and give it a `Reference`. The clock part of `daq2` looks like this:

```{literalinclude} ../../../adijif/boards/releases/kuiper_2026_r1/daq.py
:language: python
:pyobject: _daq2_clock
:start-at: "return {"
:dedent: 4
```

These are the outputs. `out` is a helper that makes a `RefOut`:

```{literalinclude} ../../../adijif/boards/releases/kuiper_2026_r1/daq.py
:language: python
:pyobject: _daq2_outputs
:start-at: "return ("
:dedent: 4
```

Rules for the values:

- Every compared value is a `Val` with a source and a citation: the file and line where you read it, at the commits the release is built from. A value you worked out has the source `derived`, and isn't compared, except on a Versal carrier.
- For a number that no file of the release states, because the part fixes it and the driver reads it back, use the source `part`. Cite the line of the driver and the table of the data sheet, and add the value to `OF_THE_PART` in `tests/boards/test_reference_static.py`.
- Rates are exact. Write `Fraction(3_700_000_000, 3)` and not `1233333333`. The rounded number of a device tree goes in `alt`.
- State `CS` and `HD` of a link if the mode table of the part has them. If the release doesn't, use the source `derived`.
- On a Versal carrier, state the PLL and the output clock of every link from the HDL project, and derive `vco` and `sdm_data` of its transceiver. No source has the dividers, see [Transceivers of a Versal carrier](#board-versal-transceivers).
- State the settings of the PLL in the clock chip, such as `vcxo_doubler`, `r1`, `r2` and `n2`. Other settings can make the same VCO rate, so the rate alone doesn't show a difference. For an AD9516, state `vco_divider` and both stages of each output of OUT6 to OUT9, such as `d3_1` and `d3_2`.
- Dividers and counts are integers. A float is treated as a rate.
- Rate and divider of a `RefOut` come from the same source, and `parent` says what the divider divides. It's a key of the values of the chip, or a `Val` with the rate.
- SYSREF on a board with an HMC7044, AD9528, or ADF4030 has the source `runtime`. The value of the device tree goes in `alt`.
- When two sources disagree, put the other value in `alt` and add a `Conflict` for the same path.
- An output that the model has no clock for goes in `board_only`. This includes the SYSREF of a subclass 0 link. If the output is switched on, state its role as well. If the release switches it off, set `enabled=False` and give it no role. A clock that the model wants and the board doesn't have goes in `model_only`.

If **pyadi-jif** can't reproduce something, say so in the data:

- `waived` maps the path of a value that is known to differ to the reason.
- `not_modelled` maps the path of a value that the models don't have to the reason.
- `blockers` of the entry holds sentences about what stops the whole entry, for a cause that the registry can't work out from the parts. Users read these sentences, so say what is missing, without issue numbers or notes to other developers.

The first two make the preset `partial`, and the last one `blocked`. A preset is also `partial` when its reference leaves something out that every board has: the framing and rates of a link, the dividers of the transceiver PLL, the VCO, or the rate and divider of a converter clock, a SYSREF, or a transceiver reference. `gaps(preset)` lists what is missing (`from adijif.boards.reference import gaps`). A test fails when a gap isn't declared, and when a gap is declared that no longer exists.

## 3. The tests

Set the status of the entry in the manifest to `ready` or `partial`. The status is compared with the one that the registry works out, so an entry can't become blocked again unnoticed.

In `tests/boards/families/<family>.py`, add solved values to `SPOT_CHECKS` under the boot directory: at least the converter clocks, SYSREFs, transceiver references, lane rates, and the VCO. The test names the ones you left out. Read them from the release again. Values copied from the reference would repeat its mistakes. Functions whose names start with `check_` run as tests, for whatever is particular to your board.

The shared tests cover the rest for every entry that has a reference: framing and lane rate arithmetic, dividers, SYSREF, citations, and one pinned and one free solve.

```bash
pytest tests/boards
nox -s lint ty
```

A failed pinned solve names the pins. Solve the preset with `pin="topology"` to see what the solver does without them.

## Boards outside a release

You don't need a release entry for a board of your own. Make a preset from a `BoardSpec` and solve it:

```{exec_code}
:caption_output: "A board with one converter"
from adijif import boards
from adijif.boards import registry

link = boards.LinkSetup(
    "rx", "adc", "", "jesd204b",
    M=2, L=4, F=1, S=1, Np=16, K=32, N=14, sample_rate_hz=1e9,
)
spec = boards.BoardSpec(
    name="my_board",
    title="My board",
    converters=(boards.ConverterSlot("adc", "ad9680"),),
    clock=boards.ClockNode("clk", "hmc7044", vcxo_hz=125e6),
    carriers={"zcu102": (boards.Variant("default", (link,)),)},
)
preset = registry.make_preset(spec, "zcu102", "default")
solution = boards.solve_preset(preset)
print(preset.status, solution.config["jesd_AD9680"]["bit_clock"])
```

It has no reference, so the report is empty. Call `boards.register(spec)` to make the board available by name.
