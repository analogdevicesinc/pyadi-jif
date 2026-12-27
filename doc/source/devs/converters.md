# Converter Reference

(adijif-converters-ad9081)=
## AD9081

### AD9081 RX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9081_rx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9081_rx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9081_rx_diagram.svg"):
    shutil.move("ad9081_rx_diagram.svg", "source/devs/ad9081_rx_diagram.svg")
#HIDE:STOP
```

```{figure} ad9081_rx_diagram.svg
---
name: ad9081_rx_diagram
width: 80%
---
AD9081 RX clock tree
```

### AD9081 TX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9081_tx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9081_tx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9081_tx_diagram.svg"):
    shutil.move("ad9081_tx_diagram.svg", "source/devs/ad9081_tx_diagram.svg")
#HIDE:STOP
```

```{figure} ad9081_tx_diagram.svg
---
name: ad9081_tx_diagram
width: 80%
---
AD9081 TX clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9081.ad9081
   :members:
   :show-inheritance:
```

(adijif-converters-ad9082)=
## AD9082

### AD9082 RX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9082_rx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9082_rx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9082_rx_diagram.svg"):
    shutil.move("ad9082_rx_diagram.svg", "source/devs/ad9082_rx_diagram.svg")
#HIDE:STOP
```

```{figure} ad9082_rx_diagram.svg
---
name: ad9082_rx_diagram
width: 80%
---
AD9082 RX clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9081.ad9082
   :members:
   :show-inheritance:
```

(adijif-converters-ad9209)=
## AD9209

The receive side of an AD9081 as a part of its own: four ADCs and no DACs. The model is `ad9209_rx`, and `ad9209` is another name for it. See [Dividers of the on-chip PLL](#converters-clock-dividers) for its clock tree.

### AD9209 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9209_rx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9209_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9209_diagram.svg"):
    shutil.move("ad9209_diagram.svg", "source/devs/ad9209_diagram.svg")
#HIDE:STOP
```

```{figure} ad9209_diagram.svg
---
name: ad9209_diagram
width: 80%
---
AD9209 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9081.ad9209_rx
   :members:
   :show-inheritance:
```

(adijif-converters-ad9084)=
## AD9084

See {ref}`AD9084 Apollo profiles <ad9084-apollo-profiles>` for importing
Apollo/ACE JSON profiles and solving the surrounding clocks and FPGA interface.

The mode tables of the AD9084 and the AD9088 have defaults for `K`, `N`, and `HD`, which you can change after choosing a mode:

- `K` of a JESD204C link is the smallest one that fills whole multiblocks, `256 * E / F` with `E = F / gcd(F, 256)`. `K` of a JESD204B link is 32.
- `N` is `Np`.
- `HD` is 1 when a lane doesn't carry whole samples in a frame.

A `K` that doesn't fit `F` is refused when the model is built.

### AD9084 RX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9084_rx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9084_rx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9084_rx_diagram.svg"):
    shutil.move("ad9084_rx_diagram.svg", "source/devs/ad9084_rx_diagram.svg")
#HIDE:STOP
```

```{figure} ad9084_rx_diagram.svg
---
name: ad9084_rx_diagram
width: 80%
---
AD9084 RX clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9084.ad9084_rx
   :members:
   :show-inheritance:
```

(adijif-converters-ad9088)=
## AD9088

### AD9088 RX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9088_rx()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9088_rx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9088_rx_diagram.svg"):
    shutil.move("ad9088_rx_diagram.svg", "source/devs/ad9088_rx_diagram.svg")
#HIDE:STOP
```

```{figure} ad9088_rx_diagram.svg
---
name: ad9088_rx_diagram
width: 80%
---
AD9088 RX clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9084.ad9088_rx
   :members:
   :show-inheritance:
```

(adijif-converters-ad9680)=
## AD9680

### AD9680 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9680()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9680_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9680_diagram.svg"):
    shutil.move("ad9680_diagram.svg", "source/devs/ad9680_diagram.svg")
#HIDE:STOP
```

```{figure} ad9680_diagram.svg
---
name: ad9680_diagram
width: 80%
---
AD9680 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9680
   :members:
   :show-inheritance:
```

(adijif-converters-ad9695)=
## AD9695

Two ADCs up to 1.4 GSPS with the clock tree of an AD9680, and up to four lanes of 16 Gbps. The input clock divides by 1, 2, or 4, and any whole number of multiframes can be the period of SYSREF.

The part has no register that selects a numbered mode, so the names of its modes state the framing: `M2L4Np16S1` has two converters, four lanes, 16-bit samples, and one sample per frame. The model has the 21 output configurations of the data sheet with N' = 16. It doesn't have those with N' = 12 and N' = 8.

The data sheet lists which decimation ratios go with M, L, and the lane rate. The model refuses any other when it checks the configuration. `get_max_sample_rates` and `find_extreme_rate` keep the decimation that is set and don't check it. Call `validate_config` for the rate that they return.

### AD9695 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9695()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9695_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9695_diagram.svg"):
    shutil.move("ad9695_diagram.svg", "source/devs/ad9695_diagram.svg")
#HIDE:STOP
```

```{figure} ad9695_diagram.svg
---
name: ad9695_diagram
width: 80%
---
AD9695 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9695
   :members:
   :show-inheritance:
```

(adijif-converters-ad9144)=
## AD9144

### AD9144 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9144()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9144_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9144_diagram.svg"):
    shutil.move("ad9144_diagram.svg", "source/devs/ad9144_diagram.svg")
#HIDE:STOP
```

```{figure} ad9144_diagram.svg
---
name: ad9144_diagram
width: 80%
---
AD9144 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9144
   :members:
   :show-inheritance:
```

(adijif-converters-ad9152)=
## AD9152

### AD9152 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9152()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9152_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9152_diagram.svg"):
    shutil.move("ad9152_diagram.svg", "source/devs/ad9152_diagram.svg")
#HIDE:STOP
```

```{figure} ad9152_diagram.svg
---
name: ad9152_diagram
width: 80%
---
AD9152 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9152
   :members:
   :show-inheritance:
```

(adijif-converters-ad9154)=
## AD9154

Four 16-bit DACs with the modes, the direct clock, and the on-chip PLL of an AD9144. The part is slower: a DAC clock up to 2.4 GHz, sample rates up to 1.096 GSPS, or 600 and 300 MSPS with an interpolation of 4 and 8, and lanes of 1.44 Gbps to 10.96 Gbps.

These limits are those of the data sheet for supplies of 1.3 V. At 1.2 V the part ends at 2.07 GHz and 9.65 Gbps, which the model doesn't check: it doesn't know the supplies of a board. The Linux driver has the limits of the AD9144 for this part, 2.8 GHz and 12.4 Gbps.

### AD9154 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9154()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9154_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9154_diagram.svg"):
    shutil.move("ad9154_diagram.svg", "source/devs/ad9154_diagram.svg")
#HIDE:STOP
```

```{figure} ad9154_diagram.svg
---
name: ad9154_diagram
width: 80%
---
AD9154 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9154
   :members:
   :show-inheritance:
```

(adijif-converters-ad9172)=
## AD9172

Two DACs up to 12.6 GSPS with an on-chip PLL, and up to eight JESD204B lanes of 15.4 Gbps. The model has the modes with one link, 0 to 12 and 18 to 21. It doesn't have the dual-link modes, the CLKOUT output, or the NCOs.

The data goes through a channel datapath and a main datapath, and each interpolates. Set both factors on `datapath`: `channel_interpolation` and `main_interpolation`. `interpolation` is their product, and a solution reports the two in `datapath_AD9172`. Each mode allows some pairs, and the model refuses any other with a list of those that the data sheet has. `get_max_sample_rates` and `find_extreme_rate` keep the pair that is set, and leave out the modes that don't have it. Without a clock chip they don't look at the gaps between the ranges of the on-chip PLL. Call `validate_config` for the rate that they return.

The highest rate depends on the mode, the pair, the lane rate, and the source of the DAC clock:

| Limit | Rate |
| --- | --- |
| DAC clock, `clocking_option = "direct"` | 2.91 to 12.6 GHz |
| DAC clock with the on-chip PLL | 2.91 to 4.14 GHz, 4.37 to 6.21 GHz, and 8.74 to 12.42 GHz |
| DAC clock with lanes faster than 11 Gbps | 11.79 GHz |
| Output of a channel that interpolates | 1.575 GHz |
| Sample rate in mode 4 with a `channel_interpolation` of 4 | 385 MSPS |
| Sample rate in mode 12 | 4100 MSPS |

The limits are those for a supply within 2.5 %. The [dividers of the PLL](#converters-clock-dividers) are settings.

The AD9171 and the AD9173 to AD9176 have no model of their own.

### AD9172 diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.ad9172()
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("ad9172_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9172_diagram.svg"):
    shutil.move("ad9172_diagram.svg", "source/devs/ad9172_diagram.svg")
#HIDE:STOP
```

```{figure} ad9172_diagram.svg
---
name: ad9172_diagram
width: 80%
---
AD9172 clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.ad9172
   :members:
   :show-inheritance:
```

(adijif-converters-ad9371)=
## AD9371

See {ref}`AD9371 profiles <ad9371-profiles>` for loading canonical profile-wizard files into the combined RX/TX model.

```{eval-rst}
.. automodule:: adijif.converters.ad9371
   :members:
   :show-inheritance:
```

(adijif-converters-adrv9009)=
## ADRV9009

See {ref}`ADRV9009 TES profiles <adrv9009-tes-profiles>` for mapping
TES-generated sample-rate, datapath, and JESD204 settings into the RX and TX
models.

### ADRV9009 RX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.adrv9009_rx()
conv.sample_clock = 122.88e6
conv.decimation = 4
conv.set_quick_configuration_mode("17", "jesd204b")
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("adrv9009_rx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("adrv9009_rx_diagram.svg"):
    shutil.move("adrv9009_rx_diagram.svg", "source/devs/adrv9009_rx_diagram.svg")
#HIDE:STOP
```

```{figure} adrv9009_rx_diagram.svg
---
name: adrv9009_rx_diagram
width: 80%
---
ADRV9009 RX clock tree
```

### ADRV9009 TX diagram

```{exec_code}
:hide_output: True
import adijif as jif

conv = jif.adrv9009_tx()
conv.sample_clock = 122.88e6
conv.interpolation = 4
conv.set_quick_configuration_mode("6", "jesd204b")
conv.validate_config()
required_clocks = conv.get_required_clocks()
required_clock_names = conv.get_required_clock_names()
clks = []
for clock, name in zip(required_clocks, required_clock_names):
    clk = jif.types.arb_source(name)
    conv._add_equation(clk(conv.model) == clock)
    clks.append(clk)
solution = conv.model.solve(LogVerbosity="Quiet")
settings = conv.get_config(solution)
clock_values = {}
for clk in clks:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
image_data = conv.draw(settings["clocks"])
with open("adrv9009_tx_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("adrv9009_tx_diagram.svg"):
    shutil.move("adrv9009_tx_diagram.svg", "source/devs/adrv9009_tx_diagram.svg")
#HIDE:STOP
```

```{figure} adrv9009_tx_diagram.svg
---
name: adrv9009_tx_diagram
width: 80%
---
ADRV9009 TX clock tree
```

```{eval-rst}
.. automodule:: adijif.converters.adrv9009
   :members:
   :show-inheritance:

```
