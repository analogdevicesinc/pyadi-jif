# Constraints and Optimization

In this tutorial you will steer the JIF solver toward the configuration *you*
want by layering two complementary tools on top of `sys.solve()`:

- **Custom clock constraints**—`clocks.constrain(...)` narrows the set of
  *valid* solutions by pinning, ranging, or restricting inter-component
  clocks (for example "the FPGA reference clock must be between 250 and 350 MHz").
- **Optimization objectives**—`sys.add_objective(...)` (and the built-in
  per-component defaults) tell the solver which of the still-many valid
  solutions to *prefer* (for example "among valid configurations, minimize the
  VCO frequency").

Both tools share the same two-phase pattern: call `sys.initialize()` to
build the solver model, modify it (constraints or objectives), then call
`sys.do_solve()` to run the solver. By the end of this tutorial you will
have a working AD9680 + HMC7044 system that uses both tools together.

## Prerequisites

- pyadi-jif installed with the CPLEX extra (`pip install 'pyadi-jif[cplex]'`).
  Multi-tier (lexicographic) optimization requires the CPLEX backend.
- Familiarity with [Usage Flows](flow.md)—you should know how to build a
  `system` and call `sys.solve()`.

## Step 1: Solve with defaults

Every component class registers built-in objectives when its constraints
are set up—for example, the HMC7044 model registers a "minimize R2 input
divider" objective so the solver naturally biases toward simpler clock
trees. Build a baseline system without touching either API:

```{exec_code}
:caption_output: Default-objective solve

import adijif
import pprint

vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")

sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1

cfg = sys.solve()
pprint.pprint(cfg["clock"])
```

Note the chosen `r2` divider and the rates inside `output_clocks`—the
next steps will steer them.

## Step 2: Constrain an inter-component clock

`sys.initialize()` returns a `ClocksBundle`: a dict-like view of every
clock that flows between high-level components (clock chip → converter,
clock chip → FPGA, etc.). Use `clocks.constrain(name, ...)` to narrow what
the solver can pick.

Pin the FPGA reference clock to a range and the converter sysref to an
exact value, then call `do_solve()` to honor them:

```{exec_code}
:caption_output: Constrained solve

import adijif
import pprint

vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1

clocks = sys.initialize()
clocks.constrain("AD9680_fpga_ref_clk", range=(100e6, 200e6))
clocks.constrain("AD9680_sysref", equal_to=15_625_000)

cfg = sys.do_solve()
pprint.pprint(cfg["clock"]["output_clocks"])
```

Print `clocks.keys()` after `initialize()` to discover the exact names
available for your configuration. Common names include
`{converter}_ref_clk`, `{converter}_sysref`, `{converter}_fpga_ref_clk`,
and `{converter}_fpga_device_clk`.

`constrain` accepts:

- `equal_to=`—a number, another solver expression, or another clock name
  in the bundle.
- `min=`, `max=`—lower / upper bound on the rate.
- `range=(lo, hi)`—sugar for `min=lo, max=hi`.
- `choices=[...]`—list of allowed exact rates (CPLEX only).

For shapes not covered by these helpers, index the bundle directly and
add an expression to `sys.model` using the solver's native API.

### What happens to a constraint after it is added

- **It lasts as long as the solver model.** The model is rebuilt after a PLL
  is added or a converter profile changes, and by `sys._model_reset()`; the
  constraints added before that are gone, so a reset followed by other
  constraints starts from none. The same holds for rates passed as
  `sys.solve({...})`. A system that is solved again with nothing changed
  keeps its model and the constraints in it. For the AD9084, AD9088, and
  ADRV9042 a new sample rate, JESD204 mode, or `K` counts as a changed
  profile.
- **A changed setting keeps it.** When a setting of `sys.fpga` changes
  (a development kit, `ref_clock_constraint`, `out_clk_select`, a PLL pin),
  or one of `sys.clock` when the clock chip is an AD9516 or an AD9528, or the
  sample rate, data path rate, JESD204 mode, or `K` of an AD9680, AD9695,
  AD9144, AD9152, AD9154, or AD9172, the next
  `sys.solve()` or `sys.initialize()` also builds the model again, but that
  is no reset you asked for: every clock constraint is added to the new
  model, also when an error in the new setting has to be corrected first.
  Two things cannot follow. A constraint whose value is a solver expression
  (`equal_to=clocks[...]`) belongs to the old model; it is dropped with a
  `UserWarning` that names it. Anything written to `sys.model` directly is
  not tracked and is lost without notice, so add it again.
- **A bundle belongs to its model.** After any rebuild the `ClocksBundle`
  you hold is out of date: `constrain` on it raises `RuntimeError`. Call
  `sys.initialize()` again for the current bundle, or pass a `constrain`
  callback to `sys.solve()`, which is always handed the current one.
- **An objective goes with its model as well.** An objective that
  `sys.add_objective(...)` takes after `sys.initialize()` (Steps 4 and 5) is
  made of variables of that model, so every rebuild drops it, the one
  after a changed setting included: call `sys.initialize()` and
  `sys.add_objective(...)` again. A rebuild you did not ask for names each
  dropped objective in a `UserWarning`; `sys._model_reset()` drops them
  without one. An objective added before the first `sys.initialize()` or
  `sys.solve()`, which can only be a constant or a variable of your own,
  stays with the system.
- **`persistent=True` keeps it with the system.** A constraint added with
  `clocks.constrain(..., persistent=True)` is added again to every rebuilt
  model, so it has to be added only once. Persistent constraints add up:
  remove one with `replace=True` on its clock, or all constraints with
  `sys.clear_clock_constraints()`.
- **One equality per clock.** A second `equal_to` with a different rate on
  the same clock raises `ValueError`; pass `replace=True` to swap the earlier
  constraints on that clock for the new ones.
- **Every solve is checked.** After the solver returns, the rates in the
  result are compared with your constraints, with the arithmetic of the
  clock chip, of the transceiver PLLs and of the on-chip PLL of an AD9081,
  and with the FPGA
  reference rules (`ref_clock_constraint` and
  the reported `out_clk_select`, where the link clock is the output clock of
  the transceiver). A result that breaks one of them raises
  `adijif.SolutionVerificationError`, which names the clock, the expected
  rate and the returned rate. Its `violations` attribute holds one
  `adijif.sys.Violation` per broken rule, with the fields `clock`,
  `expected`, `actual`, `rule`, `relation` and `unit`. The usual cause is a pin
  that contradicts a built-in rule: with the default
  `sys.fpga.ref_clock_constraint = "CORE_CLOCK"` the FPGA reference must be
  the lane rate / 40 (or / 66), so set it to `"Unconstrained"` before
  pinning the reference to another rate.
  The checks are the functions in `sys.solution_checks`, and
  `sys.verify_solution(config)` runs them again on a configuration, for
  example one that was stored or edited after the solve.
- **Names from a solution work too.** A solve reports the FPGA clocks as
  `{fpga}_{converter}_ref_clk` and `{fpga}_{converter}_device_clk`.
  `constrain` accepts those names, and `clocks.solution_name(name)` gives the
  reported name of a clock. To pass the `output_clocks` of an earlier solve
  back into `sys.solve(...)`, set `sys.strict_clock_constraints = True`: every
  key must then name a clock, and an unknown key raises `KeyError` with the
  valid names instead of being printed and skipped. Every value must be a
  number, bare or as `{"rate": number}`; anything else raises `ValueError`.

## Step 3: Inspect active objectives

Constraints rule out invalid configurations; *objectives* rank the
remaining valid ones. Call `sys.list_objectives()` after `solve()` (or
after `initialize()`) to see every `Objective` the framework will apply.
Each entry carries its tier, sense, name, and the component that
registered it.

```{exec_code}
:caption_output: Active objectives

# --- hide: start ---
import adijif
vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1
sys.solve()
# --- hide: stop ---
for obj in sys.list_objectives():
    print(f"{obj.component:>10}  tier={obj.tier}  sense={obj.sense:>3}  name={obj.name}")
```

Lower tier numbers have higher priority. Tier 0 is solved first; tier 1
only matters as a tie-breaker when tier 0 has multiple optima.

## Step 4: Add a custom user objective

Use `sys.add_objective(expr, sense=, tier=, name=)` to register your own
preference. The expression must reference solver variables that already
exist on a component (look in `sys.clock.config`, `sys.fpga.config`, etc.,
after the model is built).

To prefer configurations whose VCO runs as low as possible—for instance
to keep PLL bandwidth low—add a tier-0 objective that minimizes the VCO
expression:

```{exec_code}
:caption_output: Solve with a user objective

import adijif
import pprint

vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1

sys.initialize()
sys.add_objective(
    sys.clock.config["vcxod"] * sys.clock.config["n2"] / sys.clock.config["r2"],
    sense="min",
    tier=0,
    name="user.vco_min",
)

cfg = sys.do_solve()
pprint.pprint(cfg["clock"])
```

The `user.vco_min` objective sits at tier 0, ahead of every built-in
(which start at tier 1). Compare the resulting `vco` field against
Step 1—it should be lower or equal.

An objective counts from the next solve on. You can add one after a solve as
well and call `sys.do_solve()` again: the model stays, and the solver gets all
objectives that are registered then.

The expression is made of variables of the model that `sys.initialize()`
built, so the objective lasts as long as that model; see "What happens to
a constraint after it is added" in Step 2.

## Step 5: Optimize over inter-component clocks

The same `ClocksBundle` you used for constraints in Step 2 doubles as an
objective source. Each bundle entry is a solver expression, so passing
`clocks[name]` to `sys.add_objective` works identically to passing a
component-internal expression. The same clock can be both *constrained*
(`clocks.constrain("AD9680_fpga_ref_clk", range=...)`) and *optimized
over* (`sys.add_objective(clocks["AD9680_fpga_ref_clk"], ...)`)—both
APIs reference the same underlying solver variable.

Drive the FPGA reference clock as low as possible while breaking ties
with the smallest sysref:

```{exec_code}
:caption_output: Multi-tier optimization over bundle clocks

import adijif

vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1

clocks = sys.initialize()
sys.add_objective(
    clocks["AD9680_fpga_ref_clk"], sense="min", tier=0, name="user.min_fpga_ref"
)
sys.add_objective(
    clocks["AD9680_sysref"], sense="min", tier=1, name="user.min_sysref"
)

cfg = sys.do_solve()
print("fpga_ref =", cfg["clock"]["output_clocks"]["zc706_AD9680_ref_clk"]["rate"])
print("sysref   =", cfg["clock"]["output_clocks"]["AD9680_sysref"]["rate"])
```

Bundle-expression objectives let you steer the *interfaces* between
components without reaching into a particular component's internal config.

## Step 6: Disable a default objective

Sometimes a built-in objective conflicts with what you actually want.
`disable_objective(name)` on any component suppresses one of its
defaults by name; the names are stable identifiers from `list_objectives()`.

Disable HMC7044's R2 minimization and re-solve:

```{exec_code}
:caption_output: Solve without r2 minimization

# --- hide: start ---
import adijif
vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1
# --- hide: stop ---
sys.clock.disable_objective("hmc7044.r2_min")
cfg = sys.solve()
print(f"r2 = {cfg['clock']['r2']}")
```

The solver is now free to pick any valid R2.

The objective of the AD9528 for the highest SYSREF its generator can make is
`ad9528.sysref_max`. It comes after every other objective, so your own always
go first, whatever tier you give them. The solver works with floating-point
rates, so next to an objective of your own it can miss the highest SYSREF. Set
`sys.clock.sysref` if the rate matters. With a part that limits its SYSREF,
`ad9528.sysref_whole` is in front of it: a whole number of hertz before a higher
rate. GEKKO models have neither.

## Step 7: Combine constraints with multi-tier objectives

The two tools compose. A realistic flow constrains the clocks you care
about, then layers ordered preferences on top so the solver picks the
best feasible configuration:

```{exec_code}
:caption_output: Constraints plus multi-tier objectives

import adijif
import pprint

vcxo = 125_000_000
sys = adijif.system("ad9680", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zc706")
sys.converter.sample_clock = 1e9 / 2
sys.converter.datapath_decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
sys.converter.HD = 1

clocks = sys.initialize()

# Hard constraints: narrow what's *valid*.
clocks.constrain("AD9680_fpga_ref_clk", range=(100e6, 200e6))
clocks.constrain("AD9680_sysref", equal_to=15_625_000)

# Soft preferences: rank what's *desirable* among valid solutions.
sys.add_objective(
    sys.clock.config["vcxod"] * sys.clock.config["n2"] / sys.clock.config["r2"],
    sense="min",
    tier=0,
    name="user.vco_min",
)
sys.add_objective(
    sys.clock.config["vcxo_doubler"],
    sense="max",
    tier=1,
    name="user.prefer_doubled_vcxo",
)

cfg = sys.do_solve()
print(f"vco = {cfg['clock']['vco']:.0f}")
print(f"vcxo_doubler = {cfg['clock']['vcxo_doubler']}")
pprint.pprint(cfg["clock"]["output_clocks"])
```

If the VCO minimum is achievable with both `vcxo_doubler=1` and
`vcxo_doubler=2`, tier 1 breaks the tie in favor of the doubled input.
If only one doubler value reaches the VCO optimum, tier 0 wins
unconditionally—and the constrained clock rates always hold.

You can also express the same flow with a callback to `sys.solve()`:

```python
def constrain(clocks):
    clocks.constrain("AD9680_fpga_ref_clk", range=(100e6, 200e6))
    clocks.constrain("AD9680_sysref", equal_to=15_625_000)

cfg = sys.solve(constrain=constrain)
```

## What's next

- The {py:class}`adijif.optimization.Objective` dataclass is the type
  returned by `list_objectives()`; its fields (`expr`, `sense`, `tier`,
  `weight`, `name`, `component`) are documented in the source.
- For nested converters (MxFE / transceivers) the converter name in
  `ClocksBundle` keys is replaced by the nested channel name (for example
  `adc_sysref`, `dac_fpga_ref_clk`). Print `clocks.keys()` after
  `initialize()` to see the exact names available for your configuration.
- The GEKKO solver backend supports a single objective tier only; passing
  multi-tier objectives on `solver="gekko"` raises `NotImplementedError`.
  Use `solver="CPLEX"` whenever you need lexicographic priorities or the
  `choices=[...]` constraint helper.
