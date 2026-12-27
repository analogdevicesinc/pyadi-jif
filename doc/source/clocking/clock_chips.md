# Clock Chip Settings

Clock chip models are the central components of the **pyadi-jif** library and
govern most system-level clock limitations. Since clock chips provide the clocks
for converters, FPGAs, and optional external PLLs, they must understand the
frequency requirements for each downstream component.

## Theory of Operation

In traditional systems clock chips work as frequency generation systems with
multiple PLLs. One PLL, typically called PLL1, is used for synchronization and
jitter cleanup. The second PLL, typically called PLL2, is used for frequency
generation from a VCXO or PLL1 and is divided down to provide different output
frequencies. The current clock chip models only model PLL2 with a VCXO source.

<p align="center">
  <img width="600" src="../_static/imgs/draw/clock.svg">
</p>

## Standalone Usage

Clock chip models can be used standalone if the required clocks are known. The
required clocks are supplied directly with `set_requested_clocks`. The example
below configures an AD9523-1 to generate converter, FPGA, and SYSREF clocks from
a 125 MHz VCXO while constraining `n2` to 24.

```python
import adijif
import pprint

clk = adijif.ad9523_1()
clk.n2 = 24

vcxo = 125000000
output_clocks = [1e9, 500e6, 7.8125e6]
clock_names = ["ADC", "FPGA", "SYSREF"]

clk.set_requested_clocks(vcxo, output_clocks, clock_names)
clk.solve()
o = clk.get_config()
pprint.pprint(o)
```

When using clock chip models standalone, `set_requested_clocks` must be called
before `solve`. When using the `system` class this is handled internally based
on the components set at initialization.

## System Usage

In a system solve, the clock chip is the source for each requested clock unless
an external PLL is inserted. Typical clock chip outputs are:

- converter device or reference clocks
- converter SYSREF clocks, except for [links that get SYSREF from the FPGA or need none](#converters-sysref-source)
- FPGA reference clocks
- FPGA device clocks, except for [links whose `device_clock_source`](#device-clock-source) leaves out `external`
- external PLL reference clocks
- optional ADF4030 BSYNC reference clocks

```{mermaid}
flowchart LR
    VCXO[VCXO] --> CLK[Clock chip]
    CLK -->|converter ref/device clock| CNV[Converter]
    CLK -->|FPGA ref clock| FPGA[FPGA]
    CLK -->|device clock| FPGA
    CLK -->|SYSREF| CNV
    CLK -->|SYSREF| FPGA
```

The names in the solved `clock["output_clocks"]` dictionary are generated from
the device names and clock purpose. For example, a system may contain names such
as `AD9081_ref_clk`, `AD9081_sysref`, `AD9081_fpga_ref_clk`, and
`AD9081_fpga_device_clk`. These names can be constrained through the system
clock bundle API when the default search space is too broad.

```python
sys.clocks.constrain("AD9081_fpga_ref_clk", equal_to=250e6)
sys.clocks.constrain("AD9081_sysref", min=1e6, max=20e6)
```

Clock chip divider limits can also be narrowed directly on the clock object. This
is useful when the board design has a fixed divider plan or when the solver
should avoid divider values that are not practical in hardware.

```python
sys.clock.d = [2, 4, 8, 16, 32, 64, 128]
sys.clock.vco_min = 2.4e9
sys.clock.vco_max = 3.0e9
```

A setting changed after a solve is applied on the next `sys.solve()` when the
clock chip is an AD9528 or a [`fixed_clock`](#fixed-clock): the system builds its
model again and keeps the clock constraints.

(fixed-clock)=
## Boards without a clock chip

Some boards have no clock chip that adijif could solve: an oscillator clocks
the parts directly, or the clocks come from outside. Use `"fixed_clock"` in
place of the clock chip, with `None` as the VCXO, and give the rate of every
clock in hertz:

```{exec_code}
import adijif

sys = adijif.system("ad9680", "fixed_clock", "xilinx", None, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.sample_clock = 1e9
sys.converter.set_quick_configuration_mode("136")
sys.clock.rates = {
    "AD9680_ref_clk": 1e9,
    "AD9680_sysref": 7.8125e6,
    "zcu102_AD9680_ref_clk": 250e6,
    "zcu102_AD9680_device_clk": 250e6,
}

config = sys.solve()
print(config["clock"]["output_clocks"]["AD9680_ref_clk"])
print(config["fpga_AD9680"]["type"], config["fpga_AD9680"]["vco"])
```

The names are those of the solution. If one source clocks everything, set
`rates` to its rate alone. What is solved is the rest of the system, such as
the PLLs of the transceivers.

- A clock without a rate is an error that names it. Rates that nothing asks for
  are ignored.
- A rate that a part can't use is an error too. SYSREF has to be the multiframe
  clock over a whole number up to 1024.
- Clocks that the FPGA makes need no rate. Set
  [`device_clock_source`](#device-clock-source) for a device clock, and
  [`sysref_source`](#converters-sysref-source) for a SYSREF.
- An external PLL can take one of the clocks as its reference. Give the rate as
  `<pll>_ref_clk`.
- `vcxo` can be the rate of the oscillator on the board. It's reported with the
  solution and clocks nothing by itself.

If only the converter runs on a clock from outside and a clock chip makes the
rest, use [`external_clock`](#external-converter-clock).

(clock-chip-ad9528-sysref)=
## SYSREF of the AD9528

The AD9528 has a generator for SYSREF. It divides the input of the PLL2 phase
detector, which is the VCXO rate, doubled if the doubler is on, over R1. The
generator divides that by 2 × K:

```text
SYSREF = VCXO × (2 with the doubler) / R1 / (2 × K),  K = 1 to 65535
```

There is one K, so every output that carries this SYSREF has the same rate. A
system uses the generator, as the Linux driver does. SYSREF has to divide the
multiframe clock of every link, by any whole number up to 1024 or by one of the
[`sysref_ratios`](#converters-sysref-ratios) you set. The solver takes
the highest such rate, which is the greatest common divisor of the multiframe
clocks and VCXO / R1 / 2. It is a whole number of hertz whenever one of the
possible rates is. A 100 MHz VCXO and a multiframe clock of 31.25 MHz give
6.25 MHz, for example. GEKKO has no room for this objective and returns any rate
that fits.

```{note}
Earlier versions made SYSREF with the channel dividers of the AD9528, so the
SYSREF a system picks by default is another one now. It is often lower. Set
`sysref_from` as shown below to get the old rate back. The search for the
highest rate can also end at another transceiver reference or transceiver PLL,
if your settings leave more than one open. Constrain the reference to keep it.
```

The AD9371 and AD9375 take a SYSREF of 78125 Hz at most. The model of the
AD9371 (`ad9371`, `adrv9371` and the models of their links) knows that limit and
holds the generator to it. The solver then takes the highest whole number of
hertz within the limit. For multiframe clocks of 3.84 and 7.68 MHz that is
76.8 kHz. The driver gets to 60 kHz, because it halves the rate until it is
within the limit in the device tree (`adi,jesd204-max-sysref-frequency-hz`). A
rate you ask for above the limit is an error that names both. adijif doesn't
know the limits that device trees state for other parts.

Channel dividers, of this chip or another one, often reach no rate that low.
They aren't held to the limit: the system is solved, and a `UserWarning` names
the rate and the limit. The same goes for a SYSREF from a PLL or from the FPGA.

To ask for a rate, set it on the clock chip:

```python
import adijif

sys = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.clock.sysref = 1.92e6

clock = sys.solve()["clock"]
print(clock["k"], clock["sysref"])  # 32 1920000.0
print(clock["output_clocks"]["adc_sysref"])
```

```text
{'rate': 1920000.0, 'divider': None, 'k_divider': 32, 'source': 'sysref_generator'}
```

K is no channel divider. The output has `None` as its `divider`, and
`out_dividers` doesn't list it.

A rate that isn't a whole number of hertz can be rounded. The solver takes the
rate that lies within 1 Hz and within one part in a million.

The channel dividers of the part can make SYSREF as well. They divide the M1
output by up to 256, and each output can have its own rate:

```python
sys.clock.sysref_from = "channel_divider"
```

Use this if the converters need rates of their own, or a higher rate than the
generator can make. The solution then has no `k` and `sysref`, and SYSREF has a
`divider` like any other output. `sysref` still holds each of them to a rate, and
the solve raises a `ValueError` if no link takes its SYSREF from the chip.

With `sysref_external` the generator divides the signal at the VCXO input. The
doubler and R1 belong to PLL2 and have no part in it: SYSREF = VCXO / (2 × K).

The model leaves out the products of M1 and N2 that the VCO can't be calibrated
with: everything below 16, and 18, 19, 23 and 27.

Without a system, every clock you name in `set_requested_clocks` comes from a
channel divider. Set `clk.sysref` to run the generator next to them.
