# Data converters

For ADRV9042 JESD204B/C transport and external clock planning, see
[ADRV9042](devs/adrv9042.md).

Four types of data converters are supported: ADCs, DACs, transceivers, and ADC/DAC combinations. However, fundamentally from a clocking perspective, it does not matter if a component is a DAC or ADC, and integrated parts like transceivers only have more constraints. It is also possible to connect multiple converters into the same system and jointly present these requirements to clock chips and FPGAs also in the system.

## Clocking architectures

**pyadi-jif** supports both direct clocking and on-board PLL generation for different converters. Assuming the desired parts support those features. Usually, an external clock generation source, like a PLL, is used to have better phase noise performance. However, routing faster clocks can be challenging above 10 GHz. If a part does support both options (like the [AD9081](https://www.analog.com/en/products/ad9081.html)) the internal solver does not look across both options. One mode must be selected before the solver is called. If both options are available the internal PLL is used by default. This is set through the property **clocking_option**.

With the on-chip PLL bypassed, the device clock of an AD9081, AD9082, or AD9209 is the DAC clock. It has to be above 3 GHz, because the driver turns the PLL on for any device clock of 3 GHz and below, and it ends at 12 GHz. The ADC clock is still that clock divided by 1 to 4, also on a part that only receives, and the two links still share one SERDES PLL. The solver keeps to both rules in either mode.

```{exec_code}
#HIDE:START
import adijif
import pprint
vcxo = 125000000
#HIDE:STOP
sys = adijif.system("ad9081_rx", "hmc7044", "xilinx", vcxo)
# Enable internal PLL
#HIDE:START
assert sys.converter.clocking_option == "integrated_pll"
#HIDE:STOP
sys.converter.clocking_option = "direct"
```

Below is a diagram of the [AD9081](https://www.analog.com/en/products/ad9081.html) internal clock generation PLL. **pyadi-jif** determines the necessary input clock (CLOCK RECEIVER) and dividers (D,M,N,R,L) for a given data rate specification.

![AD9081 PLL](imgs/ad9081_pll.svg)

## Configuring converters

Currently converter objects cannot be used outside of the system class when leveraging solvers. Standalone they could be used to evaluate basic JESD parameters and clocks, but you cannot solve for internal dividers standalone. Here is an example below of examining different effective rates based on the JESD configuration:

```{exec_code}
:caption_output: Clock output
#HIDE:START
import adijif
import pprint
#HIDE:STOP
cnv = adijif.ad9680()
cnv.sample_clock = 1e9
cnv.decimation = 1
cnv.L = 4
cnv.M = 2
cnv.N = 14
cnv.Np = 16
cnv.K = 32
cnv.F = 1

print(cnv.bit_clock, cnv.multiframe_clock, cnv.device_clock)
```

## Nested converters

For devices with both ADCs and DACs like transceivers or mixed-signal front-ends, nested models are used that model both ADC and DAC paths together. This is important since they can share a common device clock or reference clock but have different JESD link configurations. [AD9081](https://www.analog.com/en/products/ad9081.html) is an example of a part that has such an implementation. AD9081 also has RX or TX only models.


When using a nested converter model there are sub-properties **adc** and **dac** which handle the individual configurations. When the solver is called the cross configurations are validated first then possible clocking configurations are explored. Below is an example of this type of converter model in use:

```{exec_code}
#HIDE:START
import adijif
import pprint
#HIDE:STOP
# Set up system model with nested AD9081 model
sys = adijif.system("ad9081", "hmc7044", "xilinx", 125000000)
sys.fpga.setup_by_dev_kit_name("zc706")
# Use built in PLLs
sys.converter.dac.clocking_option = "integrated_pll"
sys.converter.adc.clocking_option = "integrated_pll"
# Set DAC clocking requirements
sys.converter.dac.sample_clock = 250e6
sys.converter.dac.datapath.cduc_interpolation = 4
sys.converter.dac.L = 4
sys.converter.dac.M = 8
sys.converter.dac.N = 16
sys.converter.dac.Np = 16
sys.converter.dac.K = 32
sys.converter.dac.F = 4
# Set ADC clocking requirements
sys.converter.adc.sample_clock = 250e6
sys.converter.adc.datapath.cddc_decimations = [4]*4
sys.converter.adc.datapath.fddc_decimations = [4]*8
sys.converter.adc.datapath.fddc_enabled = [False]*8
sys.converter.adc.L = 4
sys.converter.adc.M = 8
sys.converter.adc.N = 16
sys.converter.adc.Np = 16
sys.converter.adc.K = 32
sys.converter.adc.F = 4
```

(converters-clock-dividers)=
## Dividers of the on-chip PLL

An AD9081, and every part of its family, makes its converter clocks from the device clock with an integer PLL:

- DAC clock = device clock / `r` * `m_vco` * `n_vco` / `d`
- ADC clock = DAC clock / `l`

A receiver on its own has the same tree: its PLL still runs at the rate of a DAC clock, 2.9 to 12 GHz. The solver chooses the dividers. To have the ones that a driver programs, set them to one value each, or to a list to choose from. `None` gives a divider all its values back.

```{exec_code}
:caption_output: Clock tree of the receiver
import adijif

sys = adijif.system("ad9081_rx", "hmc7044", "xilinx", 100e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.converter.set_quick_configuration_mode("10.0", "jesd204c")
sys.converter.datapath.cddc_decimations = [4] * 4
sys.converter.datapath.fddc_decimations = [4] * 8
sys.converter.sample_clock = 250e6
sys.converter.l = 3  # the PLL runs at 3 * 4 GHz
sys.converter.r = 1
config = sys.solve({"AD9081_RX_ref_clk": 375e6})
print(config["converter_AD9081_RX"])
```

On a combined part the dividers belong to the part, `sys.converter.r`, and not to its `adc` or `dac`, which refuse them. Its `l` follows from the two converter rates. With the PLL bypassed (`clocking_option = "direct"`), the device clock is the DAC clock and `l` is the only divider. The next solve after a change builds the model again and keeps your clock constraints.

The VCO runs at 5.8 to 12 GHz and the phase detector at 25 to 750 MHz. The ADC clock ends at 4 GHz, on an AD9082 at 6 GHz, with and without the PLL.

An [AD9172](#adijif-converters-ad9172) has an integer PLL with other dividers, by the names of its Linux driver. Set them in the same way:

- DAC clock = 8 * `n_div` * device clock / `m_div` / `vco_div`

The VCO runs at 8.74 to 12.42 GHz and the phase detector at 25 to 770 MHz, or up to 225 MHz with the VCO at 9.96 to 10.87 GHz. A DAC clock that none of the three `vco_div` makes, such as 7 GHz, raises a `ValueError` that lists the ranges.

(converters-lane-rate-minimum)=
## Lane rates below the data sheet

A lane rate below the documented minimum of a part is refused. If you know that your link runs there, lower the limit of that one link with **bit_clock_min**, after you choose the JESD204 mode:

```{exec_code}
:caption_output: Lane rate
import adijif

cnv = adijif.ad9081_rx()
cnv.set_quick_configuration_mode("1.0", "jesd204c")
cnv.datapath.cddc_decimations = [6] * 4
cnv.datapath.fddc_decimations = [8] * 8
cnv.sample_clock = 2.9e9 / 48
cnv.bit_clock_min = 5.98e9  # the data sheet has 6 Gbps
cnv.validate_config()
print(cnv.bit_clock)
```

The limit holds for this object and its JESD204 class. Other links keep that of the part. A part with several links, such as an `ad9081` or an `adrv9009`, has none of its own: set it on the link, for example `sys.converter.adc.bit_clock_min`.

(converters-sysref-source)=
## Where a link gets SYSREF from

A link asks the clock chip for a SYSREF clock named `<link>_sysref`, or the PLL that you added with [add_pll_sysref](clocking/external_sysref.md). Some boards make SYSREF in the FPGA, and a JESD204 subclass 0 link doesn't need one. Set **sysref_source** to say so:

| Value | Meaning |
| --- | --- |
| `"clock"` | The default. SYSREF comes from the clock chip or the SYSREF PLL, at a rate that divides the LMFC or LEMC of the link |
| `"fabric"` | A counter in the FPGA makes SYSREF. The clock chip isn't asked for it. See [SYSREF made in the FPGA](#sysref-period) |
| `"none"` | Subclass 0. The link has no SYSREF clock, and no rule for its rate is in the model |

A part with several links has one setting per link, so one link can go without SYSREF of the clock chip while the other keeps it. The part itself refuses the setting.

```{exec_code}
:caption_output: SYSREF clocks
import adijif

sys = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.adc.sysref_source = "none"
config = sys.solve()
print([name for name in config["clock"]["output_clocks"] if "sysref" in name])
```

You can change the setting after a solve. The next `sys.solve()` builds the model again and keeps your clock constraints. A constraint on a SYSREF clock that is gone raises a `KeyError`: call `sys.clear_clock_constraints()` and add the others again.

(converters-sysref-ratios)=
## Which SYSREF rates a link offers

A link takes a SYSREF at its LMFC or LEMC over any whole number. The model of a part offers the solver some of them, and no objective prefers one. Set **sysref_ratios** to a list of ratios of your own, or to one number:

```{exec_code}
:caption_output: SYSREF at an eighth of the LMFC
import adijif

sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.sample_clock = 1e9
print(sys.converter.sysref_ratios)
sys.converter.sysref_ratios = 8
config = sys.solve()
lmfc = config["jesd_AD9680"]["multiframe_clock"]
print(lmfc, config["clock"]["output_clocks"]["AD9680_sysref"]["rate"])
```

| Part | Default ratios |
| --- | --- |
| AD9680 | The squares of 1 to 10 |
| AD9084 and AD9088 | The squares of 1 to 20 |
| `adrv9009_rx`, `adrv9009_tx`, `adrv9371_rx`, `adrv9371_tx` | The squares of 1 to 19 |
| `adrv9009` | 1 to 19 |
| `adrv9371` | 1 to 19, 32, 64, 128, and 256 |
| AD9371 | 1 to 64 |
| AD9081, AD9082, and AD9209 | Powers of two up to 1024 |
| All others | 1 to 20 |

- The SYSREF generator of an [AD9528](#clock-chip-ad9528-sysref) and a `fixed_clock` get every whole number up to 1024 instead of the defaults. A list that you set holds for them as well.
- A part with several links has one setting per link, such as `sys.converter.adc.sysref_ratios`. The links of an AD9371 share one SYSREF, and so do links on one SYSREF PLL. Its rate then has to suit the lists of all of them.
- `None` brings the default back. After a change, the next `sys.solve()` builds the model again and keeps your clock constraints.
- The ADRV9042 has [`sysref_dividers`](devs/adrv9042.md) instead.

(converters-instances)=
## Several identical chips on one FPGA link

Some boards have two or four identical converters that share one JESD204 link of the FPGA. The AD-FMCOMMS8-EBZ has two ADRV9009, and its HDL design has one receive and one transmit link over the lanes of both. The two sides of an AD9084 are used in the same way. Configure the converter as one of the chips, and set **instances** to how many there are:

```{exec_code}
:caption_output: Links of one chip and of the FPGA
import adijif

sys = adijif.system("adrv9009", "hmc7044", "xilinx", 122.88e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.converter.adc.set_quick_configuration_mode("17", "jesd204b")
sys.converter.dac.set_quick_configuration_mode("7", "jesd204b")
sys.converter.adc.sample_clock = 245.76e6
sys.converter.dac.sample_clock = 245.76e6
sys.converter.instances = 2
config = sys.solve()
for link in ("adc", "dac"):
    chip = config[f"jesd_{link}"]
    print(link, "chip:", {"M": chip["M"], "L": chip["L"]})
    print(link, "FPGA:", config[f"fpga_{link}"]["jesd"])
```

| Part of the model | With `instances` set to n |
| --- | --- |
| `M` and `L` of the FPGA link | n times those of one chip, in `config["fpga_<link>"]["jesd"]`. The entry isn't there for a single chip |
| Lanes counted against `fpga.max_serdes_lanes` | n times those of one chip |
| `config["jesd_<link>"]` and the settings of the converter | Those of one chip |
| `F`, `S`, `K`, lane rate, LMFC, samples per clock, all clock rates | The same as for one chip |

A part with several links has one number for all of them. Set it on the part, `sys.converter.instances`, and not on one of its links. The next solve after a change builds the model again and keeps your clock constraints.

The number doesn't model:

- the clock chip outputs of the other chips. The system asks for one clock of each kind. The board needs an output with the same rate and divider for every chip, so check that the clock chip has enough of them.
- chips that differ in rate, mode, or data path. Use a list of converters for those: each has its own FPGA link.
- the synchronization of the chips, such as SYSREF delays between them.

(converters-several)=
## Several converters in one system

Pass a list of names to put several converters, each with its own FPGA links, in one system. The clocks and the results of a converter are kept under its **name**, so two of the same model need names of their own:

```{exec_code}
:caption_output: Results and clocks of two receivers
import adijif

sys = adijif.system(["adrv9009_rx", "adrv9009_rx"], "hmc7044", "xilinx", 122.88e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.ref_clock_constraint = "Unconstrained"
for name, converter in zip(("rx_a", "rx_b"), sys.converter):
    converter.name = name
config = sys.solve()
print([key for key in config if key.startswith("jesd_")])
print([key for key in config["clock"]["output_clocks"] if key.endswith("_sysref")])
```

Set the names before the first solve. A system with two converters of one name raises an error.

The clocks and the results of a part with several links are kept under the name of the link (`adc_sysref`, `fpga_adc`), and the name of the part isn't in them. Two parts with the same links, such as two ADRV9009 or an ADRV9009 and an AD9081, therefore can't be in one system, and `solve()` raises an error that names the links. Use [instances](#converters-instances) for identical chips on one FPGA link, or models of a single link, such as `adrv9009_rx` and `adrv9009_tx`.

The solver variables of a converter have the name of the converter in front (`rx_a.lmfc_divisor_sysref`) when the system has several, and the short name (`lmfc_divisor_sysref`) when it has one.

## External PLL Clocking

Sometimes it is necessary to use an external PLL to clock a converter which may not necessarily come directly from a clock chip. This is done be inserting a PLL between the clock chip and the converter. The API do insert an external PLL is done through the system class's **add_pll_inline** method. Below is a basic example with the ADF4371:

```{exec_code}
#HIDE:START
import adijif
import pprint
#HIDE:STOP
vcxo = 100e6
sys = adijif.system("ad9081", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.clocking_option = "direct"

sys.add_pll_inline("adf4371", sys.clock, sys.converter)
```

The **add_pll_inline** method requires a name of a desired PLL, the object of the clock chip, and the object of the target converter you wish to drive with the PLL. To clock a converter from outside the system, at a rate you know, see [A converter clock from outside](#external-converter-clock).

## Profile-based Configuration

Externally generated converter profiles can be used as the source for datapath,
sample-rate, and JESD204 settings. AD9084 Apollo JSON profiles are imported
directly, while ADRV9009 TES profile values are mapped into the RX and TX
models. See [Using externally generated converter profiles](converter_profiles.md)
for the complete generation, import, solve, and validation process.
