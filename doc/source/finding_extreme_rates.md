# Finding Extreme Lane and Sample Rates

`adijif.utils.find_extreme_rate(...)` answers "what is the fastest (or
slowest) this converter can run?" by replacing the converter's scalar
`sample_clock` with a solver variable and asking CPLEX to push it to the
boundary. Unlike `adijif.utils.get_max_sample_rates`, which iterates
modes outside the solver, `find_extreme_rate` routes through the same
objective framework used by [Constraints and Optimization](optimization.md),
so its results respect every constraint the solver knows about—including,
optionally, a full clock-chain through a real clock chip.

The function has two modes:

- **Constraint-only**: no `clock` argument. Builds a minimal model
  bounded by the JESD-class limits and (optionally) an FPGA's QPLL VCO
  cap. Fast. Most PLL settings of the FPGA are not looked at; see Step 2.
- **Full clock-chain**: pass `clock`, `fpga`, and `vcxo`. The solver
  additionally requires the result to be reachable by the clock chip's
  dividers.

When `mode` is omitted, every entry in `conv.quick_configuration_modes`
is enumerated and the best result is returned.

## Prerequisites

- pyadi-jif installed with the CPLEX extra (`pip install 'pyadi-jif[cplex]'`).
  `find_extreme_rate` is CPLEX-only.
- Familiarity with [Usage Flows](flow.md).

## Step 1: Maximize lane rate without any FPGA

The simplest call takes only a converter and asks for the largest lane
rate achievable across every JESD mode it supports:

```{exec_code}
:caption_output: Max lane rate, AD9081_RX

import adijif

conv = adijif.ad9081_rx()
result = adijif.utils.find_extreme_rate(
    conv, target="lane", sense="max"
)
print(f"bit_clock    = {result['bit_clock']:.4e}")
print(f"sample_clock = {result['sample_clock']:.4e}")
print(f"mode         = {result['mode']} ({result['jesd_class']})")
print(f"M={result['M']}, L={result['L']}, Np={result['Np']}")
```

The result is whichever mode achieves the highest `bit_clock` within the
JESD204C class limits.

The input `conv` is not mutated—the function deep-copies it for each
attempt—so it is safe to call against an object you intend to use
afterward.

## Step 2: Apply an FPGA lane-rate cap

Pass an `fpga` to bound the search by the FPGA's QPLL VCO ceiling (and
its `max_serdes_lanes`):

```{exec_code}
:caption_output: Max lane rate, AD9081_RX + ZC706

import adijif

conv = adijif.ad9081_rx()
fpga = adijif.xilinx()
fpga.setup_by_dev_kit_name("zc706")

result = adijif.utils.find_extreme_rate(
    conv, target="lane", sense="max", fpga=fpga
)
print(f"bit_clock    = {result['bit_clock']:.4e}")
print(f"sample_clock = {result['sample_clock']:.4e}")
print(f"mode         = {result['mode']} ({result['jesd_class']})")
```

With ZC706 in the loop the cap drops from the JESD204C maximum to the
QPLL-derived bit-rate limit (10.3125 GHz for 7-Series GTX).

### Which FPGA settings count without a clock chain

Without a `clock` the FPGA model is not built. Two numbers are taken from
the FPGA object: `max_serdes_lanes`, and the highest lane rate its QPLL0
can make. `adijif.utils.get_max_sample_rates` uses the same two.

- **Taken into account:** the development kit (transceiver type, speed grade, lane
  count), and `qpll_clkout_rate` when it is one rate or a list of rates
  for every link. A GTY (`vcu118`, `adsy1100`) pinned to HALF,
  `fpga.qpll_clkout_rate = 2`, stops at 16.375 Gbps where the unpinned
  one reaches 32.75 Gbps at FULL rate. A rate the transceiver does not
  have raises `ValueError`, as it does in a solve.
- **Not taken into account:** the settings that choose or restrict the PLL
  of a link (`sys_clk_select`, `force_cpll`, `force_qpll`, `force_qpll1`,
  `force_lcpll`, `force_rpll`, `disable_qpll1`), a `qpll_clkout_rate` given as a dict per link,
  `xcvr_pll_dividers`, `xcvr_pll_fractional_n`, `shared_quads`,
  `out_clk_select` and
  `ref_clock_constraint`. The
  cap stays that of QPLL0 even when the link is pinned to the CPLL, so with
  one of these set the result can be a rate that a system with that FPGA
  cannot solve.

To have every setting applied, add a clock chain (Step 5): the search
then solves a full `adijif.system`.

## Step 3: Pin a JESD mode

Pass `mode=` (and `jesd_class=` if the mode key is ambiguous across
JESD204B and JESD204C) to skip enumeration and solve for one mode only.
This is the fast path when you already know which mode you want and just
need the maximum achievable rate within it:

```{exec_code}
:caption_output: Max lane rate in a specific mode

import adijif

conv = adijif.ad9081_rx()
fpga = adijif.xilinx()
fpga.setup_by_dev_kit_name("zc706")

result = adijif.utils.find_extreme_rate(
    conv,
    target="lane",
    sense="max",
    mode="19.0",
    jesd_class="jesd204b",
    fpga=fpga,
)
print(f"bit_clock    = {result['bit_clock']:.4e}")
print(f"sample_clock = {result['sample_clock']:.4e}")
```

## Step 4: Minimize instead

Set `sense="min"` to find the slowest valid rate, or `target="sample"`
to optimize the sample rate directly instead of the lane rate:

```{exec_code}
:caption_output: Minimum sample rate

import adijif

conv = adijif.ad9081_rx()
result = adijif.utils.find_extreme_rate(
    conv, target="sample", sense="min",
    mode="19.0", jesd_class="jesd204b",
)
print(f"sample_clock = {result['sample_clock']:.4e}")
print(f"bit_clock    = {result['bit_clock']:.4e}")
```

The minimum sample rate is whatever brings `bit_clock` down to the
JESD204B class minimum (1.5 GHz here) or the device's
`sample_clock_min`, whichever binds first.

## Step 5: Solve with a full clock chain

Adding a `clock` chip (plus `vcxo`) takes the analysis from "what's
theoretically achievable" to "what's actually reachable end-to-end." The
solver now also has to satisfy the clock chip's dividers, so a mode that
needs an awkward fractional reference clock can become infeasible. When
`clock` is supplied, `fpga` and `vcxo` are required:

```{exec_code}
:caption_output: Max lane rate, AD9680 + HMC7044 + ZC706

import adijif

conv = adijif.ad9680()
clock = adijif.hmc7044()
fpga = adijif.xilinx()
fpga.setup_by_dev_kit_name("zc706")

result = adijif.utils.find_extreme_rate(
    conv,
    target="lane",
    sense="max",
    mode="64",
    jesd_class="jesd204b",
    clock=clock,
    fpga=fpga,
    vcxo=125e6,
)
print(f"bit_clock     = {result['bit_clock']:.4e}")
print(f"sample_clock  = {result['sample_clock']:.4e}")
print(f"clock_config keys: {list(result['clock_config'].keys())}")
print(f"fpga_config keys:  {list(result['fpga_config'].keys())}")
```

In clock-chain mode the result dict includes `clock_config` (HMC7044
dividers and output rates) and `fpga_config` (FPGA transceiver PLL
selection)—everything you need to reproduce the solution in a full
`adijif.system` solve.

Every setting of `fpga` is applied here as in a system solve, a dict keyed
by the converter you pass (`fpga.force_cpll = {conv: True}`) included. A
setting the transceiver cannot do, or one that contradicts another, raises
`ValueError` with the same message as `sys.solve()`. A setting can also
suit some modes and not others: a [SYSREF made in the FPGA](#sysref-period)
needs a period of whole multiframes, whose length depends on the mode. A
mode that is refused, or that the solver finds no solution for, is skipped.

The clock-chain mode doesn't work with every part. Some models need the
sample clock as a number, and here it is a variable of the solver. A mode
such a model stops on is skipped as well, but that says nothing about the
mode. So the search tells you what it left out:

- If a mode was solved, one `UserWarning` counts the modes that were refused
  and those that stopped with an error in a model, and gives the reason for
  the first of each. One of them could have a better rate, for refused modes
  with another setting.
- If no mode was solved and a model stopped with an error, the search raises
  `RuntimeError`. It names the error, which is also its `__cause__`.
- If modes were only refused, the error is the `ValueError` of these. It names
  the first of them if they were refused for different reasons.
- `No feasible JESD configuration found` means that the solver found no
  solution for any mode.

Each solved mode is checked like any solve (see
[Constraints and Optimization](optimization.md)).

## Result shape

Every call returns the same dict shape:

| key                | meaning                                                       |
| ------------------ | ------------------------------------------------------------- |
| `sample_clock`     | Sample rate (Hz) of the winning configuration                 |
| `bit_clock`        | Lane rate (Hz)                                                |
| `mode`             | JESD quick-configuration mode key                             |
| `jesd_class`       | `"jesd204b"` or `"jesd204c"`                                  |
| `M`, `L`, `Np`, `F`, `S`, `K` | Resolved JESD parameters                           |
| `clock_config`     | Clock chip config (full chain mode only; otherwise `None`)    |
| `fpga_config`      | FPGA transceiver config (full chain mode only)                |
| `objective_value`  | Numerical value the solver optimized—`bit_clock` when `target="lane"`, `sample_clock` when `target="sample"` |

## Choosing the right mode

| Goal                                                | Arguments                                |
| --------------------------------------------------- | ----------------------------------- |
| Quick JESD-class ceiling check                      | `target`, `sense`                   |
| Add an FPGA lane-rate cap                           | `+ fpga=`                           |
| Pin a specific mode                                 | `+ mode=, jesd_class=`              |
| Require the clock chip to actually produce the ref  | `+ clock=, fpga=, vcxo=`            |

## Relationship to `get_max_sample_rates`

`adijif.utils.get_max_sample_rates` returns one entry per `M`
(channel count) and uses a closed-form check rather than the solver, so
it is faster for "give me the per-channel-count summary" workflows. Use
`find_extreme_rate` when you want a single global winner, a `min`
sense, or a clock-chain-aware result. The two agree on the constraint-only
path for the configurations they both cover, and they read the same FPGA
settings there (see "Which FPGA settings count without a clock chain"
above).

## What's next

- The {py:class}`adijif.optimization.Objective` framework
  (see [Constraints and Optimization](optimization.md)) is what
  `find_extreme_rate` ultimately calls into; everything you can express
  by hand with `sys.add_objective` is available there.
- Nested converters (full MxFE / transceiver devices) are rejected by
  `find_extreme_rate`; pass the RX or TX side directly (for example
  `adijif.ad9081_rx()`).
- The GEKKO solver backend is not supported—the function requires
  `solver="CPLEX"` and the `[cplex]` extra.
