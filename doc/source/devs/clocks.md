# Clock Chip Reference

(adijif-clocks-ad9516)=
## AD9516

The model is the clock distribution of the chip, from the CLK input to the ten outputs. Set the rate on CLK as the `vcxo`. The on-chip PLL and its VCO aren't modelled, and setting `n2` or `r2` raises an error.

The five channel dividers have two outputs each, so the chip makes five different rates at most. If you know the wiring of your board, name the output of each clock in `outputs`. The solver places the others. GEKKO needs an output for every clock.

```{exec_code}
:caption_output: "Three clocks, one of them on a known output"
import adijif

clk = adijif.ad9516(solver="CPLEX")
clk.outputs = {"SYSREF": "OUT6"}
clk.set_requested_clocks(1e9, [1e9, 250e6, 7.8125e6], ["DAC", "FPGA", "SYSREF"])
clk.solve()
config = clk.get_config()
print("VCO divider", config["vco_divider"])
for name, clock in config["output_clocks"].items():
    print(name, clock["output"], clock["rate"], clock["divider"])
print("SYSREF", config["d3_1"], "*", config["d3_2"])
```

The limits are those of the AD9516-1 data sheet:

| Setting | Limit | Default |
| --- | --- | --- |
| `clk_max` | CLK | 2.4 GHz |
| `channel_divider_max` | Input of the channel dividers, which is CLK over the VCO divider | 1.6 GHz |
| `lvpecl_max` | OUT0 to OUT5 | 1.6 GHz |
| `lvds_max` | OUT6 to OUT9 | 800 MHz |
| `cmos_max` | OUT6 to OUT9, where named in `cmos_outputs` | 250 MHz |

Raise a limit only for a board that is known to run past it. The AD9144-FMC-EBZ and AD9154-FMC-EBZ presets do, and their report lists it as a deviation: they have 2 GHz on CLK with the VCO divider bypassed, and on OUT1.

To take the dividers of a board from the register file (`.stp`) of its Linux driver, use `read_register_file`. It also lists the outputs that the file switches on. An output that is off there can be in use, because the driver switches it on when another driver asks for the clock.

### AD9516 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ad9516()
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["DAC", "FPGA", "SYSREF"]
clk.set_requested_clocks(1000000000, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ad9516_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9516_diagram.svg"):
    shutil.move("ad9516_diagram.svg", "source/devs/ad9516_diagram.svg")
#HIDE:STOP
```

```{figure} ad9516_diagram.svg
---
name: ad9516_diagram
width: 80%
---
AD9516 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ad9516
   :members:
   :show-inheritance:
```

(adijif-clocks-ad9523)=
## AD9523

### AD9523-1 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ad9523_1()
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["ADC", "FPGA", "SYSREF"]
clk.set_requested_clocks(125000000, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ad9523_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9523_diagram.svg"):
    shutil.move("ad9523_diagram.svg", "source/devs/ad9523_diagram.svg")
#HIDE:STOP
```

```{figure} ad9523_diagram.svg
---
name: ad9523_diagram
width: 80%
---
AD9523-1 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ad9523
   :members:
   :show-inheritance:
```

(adijif-clocks-ad9528)=
## AD9528

### AD9528 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ad9528()
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["ADC", "FPGA", "SYSREF"]
clk.set_requested_clocks(125000000, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ad9528_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9528_diagram.svg"):
    shutil.move("ad9528_diagram.svg", "source/devs/ad9528_diagram.svg")
#HIDE:STOP
```

```{figure} ad9528_diagram.svg
---
name: ad9528_diagram
width: 80%
---
AD9528 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ad9528
   :members:
   :show-inheritance:

```

(adijif-clocks-ad9545)=
## AD9545

### AD9545 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ad9545()
input_refs = [(0, 1), (1, 10e6)]
output_clocks = [(0, 30720000)]
clk.set_requested_clocks(input_refs, output_clocks)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ad9545_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ad9545_diagram.svg"):
    shutil.move("ad9545_diagram.svg", "source/devs/ad9545_diagram.svg")
#HIDE:STOP
```

```{figure} ad9545_diagram.svg
---
name: ad9545_diagram
width: 80%
---
AD9545 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ad9545
   :members:
   :show-inheritance:

```

(adijif-clocks-hmc7044)=
## HMC7044

### HMC7044 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.hmc7044()
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["ADC", "FPGA", "SYSREF"]
clk.set_requested_clocks(125000000, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("hmc7044_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("hmc7044_diagram.svg"):
    shutil.move("hmc7044_diagram.svg", "source/devs/hmc7044_diagram.svg")
#HIDE:STOP
```

```{figure} hmc7044_diagram.svg
---
name: hmc7044_diagram
width: 80%
---
HMC7044 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.hmc7044
   :members:
   :show-inheritance:

```

(adijif-clocks-ltc6952)=
## LTC6952

### LTC6952 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ltc6952()
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["ADC", "FPGA", "SYSREF"]
clk.set_requested_clocks(125000000, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ltc6952_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ltc6952_diagram.svg"):
    shutil.move("ltc6952_diagram.svg", "source/devs/ltc6952_diagram.svg")
#HIDE:STOP
```

```{figure} ltc6952_diagram.svg
---
name: ltc6952_diagram
width: 80%
---
LTC6952 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ltc6952
   :members:
   :show-inheritance:

```

(adijif-clocks-ltc6953)=
## LTC6953

### LTC6953 diagram

```{exec_code}
:hide_output: True
import adijif as jif

clk = jif.ltc6953()
ref_in = jif.types.range(1000000000, 4500000000, 1000000, "ref_in")
output_clocks = [1000000000, 500000000, 7812500]
clock_names = ["ADC", "FPGA", "SYSREF"]
clk.set_requested_clocks(ref_in, output_clocks, clock_names)
clk.solve()
clk.get_config()
image_data = clk.draw()
with open("ltc6953_diagram.svg", "w") as f:
    f.write(image_data)
#HIDE:START
import os, shutil
if os.path.exists("ltc6953_diagram.svg"):
    shutil.move("ltc6953_diagram.svg", "source/devs/ltc6953_diagram.svg")
#HIDE:STOP
```

```{figure} ltc6953_diagram.svg
---
name: ltc6953_diagram
width: 80%
---
LTC6953 clock tree
```

```{eval-rst}
.. automodule:: adijif.clocks.ltc6953
   :members:
   :show-inheritance:

```

(adijif-clocks-fixed)=
## Fixed clock

For a board that has no clock chip. See [Boards without a clock chip](#fixed-clock).

```{eval-rst}
.. automodule:: adijif.clocks.fixed
   :members:
   :show-inheritance:

```
