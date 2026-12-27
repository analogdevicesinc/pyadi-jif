# Reference values

The reference of a preset lists what a release ships for it: the framing and rates of each link, the transceiver settings, the settings of the clock chips and PLLs, and every clock output with its rate and divider. Each value says where it comes from.

```{exec_code}
:caption_output: "A value of a reference"
from adijif import boards

reference = boards.reference("daq2", "zcu102")
rx = reference.links[0]
print(rx.xcvr_pll.value)
print("source:", rx.xcvr_pll.source)
print("read from:", rx.xcvr_pll.cite)
print("other sources:", dict(rx.xcvr_pll.alt))
```

```{admonition} Not checked on hardware
:class: warning
All values were read from source files. None was measured on a board.
```

## Sources

| Source | What it is |
| --- | --- |
| `dt` | The device tree that the release ships |
| `runtime` | A value that a Linux driver works out when it starts or when the links start, read from the driver source |
| `hdl` | A parameter of the HDL project or its build |
| `profile` | A device profile file |
| `part` | A value that the part itself fixes. A driver of the release reads it back from the part, and the number is in the data sheet: no file of the release states it. An example is `K` of the AD9172. It's compared and counts as asserted, but a value that agrees says `design` and not `match`, because the model has it from the same data sheet |
| `derived` | Worked out from the other values. It's shown and not compared, except for the VCO and the feedback divider of a [Versal transceiver](#board-versal-transceivers) |

When sources disagree, the reference uses the one that decides what the chip is programmed with:

1. The driver, for a value that it computes itself or changes when the links start. Dividers the driver solves for, those of the transceiver PLLs among them, and most SYSREF rates are of this kind.
2. The device tree, for what the driver takes from it unchanged.
3. The HDL project, for what is fixed when the FPGA image is built and that no driver changes, such as the JESD204 class.

## Conflicts

A value that lost is kept next to the one that won, in `Val.alt`. The reference also has a list of conflicts, each with both values, both places they were read from, and the reason for the choice:

```{exec_code}
from adijif import boards

for conflict in boards.reference("daq2", "zcu102").conflicts:
    print(conflict.path, dict(conflict.values), "-> uses", conflict.chosen)
```

## Comparison and tolerance

- A rate matches within 1 Hz (`boards.TOLERANCE_HZ`). Rates that aren't a whole number of hertz are stored as exact fractions. Under `pin="reference"` a clock rate is also fixed within 1 Hz.
- Dividers, counts, JESD204 parameters, and names must be equal.
- `XCVR_QPLL` in a device tree is the same PLL as `XCVR_QPLL0` in the FPGA model.

The report has one row per value. A clock output has one set of rows for each clock of the model that it serves.

| Verdict | Meaning |
| --- | --- |
| `match` | The solved value is the expected one |
| `mismatch` | The solved value differs. `solve` raises `ReferenceMismatch` |
| `rule` | The models have no such value, and the expected one is what a driver rule or the solved clock tree gives. An example is an output listed in `board_only` |
| `design` | The model only repeats this value from the design of the preset, such as the subclass, the period of a SYSREF made in the FPGA, a high density bit that differs from the mode table, the output clock select of a transceiver whose output clock is unused, the dividers of a transceiver PLL, of the clock of a converter or of an AD9516 that the design gives, the output of an AD9516 that makes a clock, the rate of an oscillator or of a clock from outside the board, or a value with the source `part`. It agrees with the reference, but the solver didn't work it out |
| `reported` | Shown and not compared: a derived value |
| `not_stated` | Shown and not compared: a value of the solver that no source of the release has. This is how the VCO of a [Versal transceiver](#board-versal-transceivers) is split into dividers. If the FPGA image is known to have another ratio of `n` to `m`, the row says so |
| `not_compared` | Nothing to compare the value with, and the reference doesn't declare it as `not_modelled`. The preset is `partial` |
| `differs` | Under `pin="topology"`, the solver or an override chose another clock tree or transceiver setting |
| `overridden` | An override of `vcxo`, `<link>.sample_rate`, or `<link>.jesd` replaced the setting behind the value |
| `waived` | The value is known to differ. The reference gives the reason |
| `not_modelled` | The models have no such value. The reference gives the reason |

Framing, sample rates, and lane rates have to match at both pin levels, unless you override them.

(board-given-values)=
### Values that are given

Under `pin="reference"` the design gives the solver some values: the PLL of each transceiver and its dividers, the settings of the clock chip, such as `r1` and `n2`, and the clock rates. `system.board.pins` lists them. The dividers of the on-chip PLL of a converter are given too: every board with an AD9081, AD9082, or AD9209 on its PLL gives the reference divider `r`, the AD9172 boards give `m_div`, and `ad9081_fmca_ebz/zc706/np12` the output divider `d` too. The ADC clock divider `l` of `ad9209_fmca_ebz` is given at both pin levels. The AD9144 and AD9154 boards give every divider of their AD9516, which come from a register file. The solver hasn't found such a value. It can't know which set of dividers a transceiver, a converter or an AD9516 has, because several sets give the same rates, and a row for one that is given says `design`. The rows for the other given values say `match`, which means that the parts can run with the value: the equations of the PLL give the rates of the release with it, within the limits of the VCO. It doesn't mean that no other value would do. That the board has a given value is known from the source of the expected value only.

```{exec_code}
:caption_output: "What a pinned solve is given"
from adijif import boards

system = boards.build("daq2", "zcu102")
for pin in system.board.pins:
    print(pin)
```

Two kinds of rows compare the clock tree of the model with the one of the board, and not a number:

- `model_only` lists clocks that the model asks the clock chip for and that the board doesn't have. An example is a device clock that the board takes from the transceiver, on a link whose `device_clock` is left at `"external"`.
- An output that the board has and the model doesn't ask for is listed in `board_only`. Its row matches when the model indeed has no clock for it.

(board-versal-transceivers)=
## Transceivers of a Versal carrier

On a Versal carrier the HDL project gives a transceiver wizard the lane rate, the reference, the PLL and the output clock (`library/xilinx/scripts/versal_xcvr_subsystem.tcl`). The wizard works out the dividers. The HDL project, the Linux kernel and the shipped files don't have them: Linux has no driver for these transceivers. This is true for every Versal carrier, so no reference declares it as `not_modelled`:

| Value | In the reference | In the report |
| --- | --- | --- |
| PLL, output clock, lane rate, reference clock | Stated by the release | Compared |
| `<link>.fpga.vco` | `derived`: lane rate × D × `clkout_rate` / 2, in the range of the PLL (8 to 16.375 GHz for an LCPLL) | Compared |
| `<link>.fpga.sdm_data` | `derived`: 0, because the VCO is a whole multiple of the reference | Compared |
| `m`, `n`, `d`, `clkout_rate` | Not in it | `not_stated`, with the values of the solver. If the HDL project is built for another reference than the device tree makes, the row of `n` has the ratio `n` / `m` of the FPGA image |

The VCO can be derived only if one product of D and `clkout_rate` takes it into the range. If several do, the VCO is a gap and the preset is `partial`. A reference that lacks the PLL, the output clock, the VCO, or `sdm_data` is `partial` as well.

Don't copy the dividers of a solve into a reference. If you know the set of your own board, state it in the design and the reference, and it's compared as on any other carrier.

(board-several-chips)=
## Boards with several identical chips

The AD-FMCOMMS8-EBZ has two ADRV9009 on one FPGA link per direction, and each chip has clock outputs of its own. Its converter slot says `instances=2`. The preset sets that number on the converter, see [Several identical chips on one FPGA link](#converters-instances), and the reference states:

- `jesd`: the link of one chip, compared with the converter part of the solution
- `fpga_jesd`: `M` and `L` of the FPGA link, over all chips, compared with the FPGA part. A slot with several instances has to state both, or the preset is `partial`
- one output per chip for a role such as `trx.device-clock`. The model has one clock for the role, and each output is compared with it

(board-sysref-rules)=
## SYSREF

The device tree gives a divider for each SYSREF output, but that isn't always the rate the board runs at. Some clock drivers take part in the JESD204 state machine of the kernel and set SYSREF again when the links start. The reference states the rate the driver ends up with. `adijif.boards.sysref_policy` repeats the arithmetic of each driver:

| Rule | Clock chip | SYSREF rate |
| --- | --- | --- |
| `dt_divider` | AD9523-1 | The driver has no JESD204 code, so the divider of the device tree stays |
| `hmc7044` | HMC7044 | The common rate of the links and the PLL2 output. If no output divider gives that rate, the divider of the device tree stays |
| `ad9528` | AD9528 | The common rate of the links and the input of the SYSREF generator. That input is the VCXO rate, doubled if the doubler is on, divided by twice R1. The divider K is the input over the common rate, rounded. The K of the device tree isn't kept |
| `adf4030` | ADF4030 | The LMFC or LEMC rate of the link |

The HMC7044 and AD9528 drivers find the common rate in the same steps:

1. Take the greatest common divisor of the clock that SYSREF is divided from (the PLL2 output or the generator input) and the LMFC or LEMC rates of the links.
2. If the device tree has a desired SYSREF rate and it divides the result evenly, use that.
3. Otherwise halve the result until it's within the limit in the device tree.

Use exact rates when you follow these steps by hand. The drivers calculate with rounded rates and allow for the rounding. On `daq3`, for example, the generator input is 100 MHz / (2 × 3) = 16.67 MHz and the LMFC of both links is 38.54 MHz. Their greatest common divisor is 1.0417 MHz, so K is 16.

The rule isn't what the solver is compared with. The model of the AD9528 has the SYSREF generator, so the solver finds K, and the report holds that K against the one the board runs with.

The AD9528 driver leaves a subclass 0 link out if it can't find a common rate with it.

### Subclass 0 links

A subclass 0 link doesn't ask for SYSREF, and the model has no SYSREF clock for it. What the board does decides what the reference states:

- **The release switches the SYSREF outputs off.** They keep their rate and divider, have no role, and are listed in `board_only`. There is no SYSREF rule.
- **The clock chip makes SYSREF all the same.** `ad9083_evb` is an example. Each output states what it's wired to, `<link>.sysref` or `<link>.fpga-sysref`, and is listed in `board_only`. The design names the SYSREF rule. If no link of the board asks for SYSREF, the solution of an AD9528 has no K. The report then works the rule out for the settings of the clock chip in the solution, and compares the rate with it, and K with the solved input of the generator divided by that rate. These rows have the verdict `rule`.

These rules were read from the drivers in Linux commit `4b2e305bc496`. A test works the rule out for every entry that has a reference and compares it with the stored rate.
