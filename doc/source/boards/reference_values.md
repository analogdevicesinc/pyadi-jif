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
| `derived` | Worked out from the other values. It's shown and never compared |

When sources disagree, the reference uses the one that decides what the chip is programmed with:

1. The driver, for a value that it computes itself or changes when the links start. Dividers the driver solves for and most SYSREF rates are of this kind.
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
| `reported` | Shown and not compared: a derived value, or one the models have nothing to compare with |
| `differs` | Under `pin="topology"`, the solver chose another clock tree or transceiver setting |
| `overridden` | An override replaced the setting behind the value |
| `waived` | The value is known to differ. The reference gives the reason |
| `not_modelled` | The models have no such value. The reference lists it |

Framing, sample rates, and lane rates have to match at both pin levels, unless you override them.

Two kinds of rows compare the clock tree of the model with the one of the board, and not a number:

- `model_only` lists clocks that the model asks the clock chip for and that the board doesn't have. An example is a link clock that the board takes from the transceiver.
- An output that the board has and the model doesn't ask for is listed in `board_only`. Its row matches when the model indeed has no clock for it.

(board-sysref-rules)=
## SYSREF

The device tree gives a divider for each SYSREF output, but that isn't always the rate the board runs at. Some clock drivers take part in the JESD204 state machine of the kernel and set SYSREF again when the links start. The reference states the rate the driver ends up with. `adijif.boards.sysref_policy` repeats the arithmetic of each driver:

| Rule | Clock chip | SYSREF rate |
| --- | --- | --- |
| `dt_divider` | AD9523-1 | The driver has no JESD204 code, so the divider of the device tree stays |
| `hmc7044` | HMC7044 | The greatest common divisor of the LMFC or LEMC rates of all links. The desired rate in the device tree replaces it if it divides evenly. Otherwise it's halved until it's within the limit in the device tree. If no divider gives the rate, the divider of the device tree stays |
| `ad9528` | AD9528 | The same steps. The SYSREF generator then divides half the VCXO rate |
| `adf4030` | ADF4030 | The LMFC or LEMC rate of the link |

These rules were read from the drivers in Linux commit `4b2e305bc496`. A test works the rule out for every entry and compares it with the stored rate.
