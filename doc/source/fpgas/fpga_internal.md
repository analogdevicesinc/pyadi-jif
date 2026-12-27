# FPGA Clocking

JESD204 is a protocol that is made up of layers to manage the different aspects of the data link between the converters and FPGA. On the converter side this is handled for you by the ASIC designer but the FPGA side requires a lot more work. This is heavily managed by the [ADI JESD204 Framework](https://wiki.analog.com/resources/fpga/peripherals/jesd204), but it still needs to be specifically configured and laid out correctly for a specific use case or set of use cases.

![JESD204 Chain](../_static/imgs/jesd204_chain.png)

From the diagram above, we can see in the FPGA there are explicit cores within the FPGA to manager the PHY Layer, Link Layer, and Transport Layer aspects for the JESD204 protocol. These will have specific drivers and HDL IP that need to configured for a configuration. By configuration, it primarily refers to the clocking and JESD modes. In the diagram there are both TX and RX data paths but generically they can be considered identical, data will just flow in a specific direction in each case.

## Clocking Layout

Focusing on an individual chain, we can consider the diagram below where the individual clocks are detailed. These clocks can be provided externally or internally but must meet some basic requirements. Traditionally they will come from an external clocking devices, which can drastically save power and resources, and **adijif** takes this approach.

![gearbox](../_static/imgs/gearbox.png)

The clocks will have the following constraints:

- **ref clock**: This clock's primary purpose is to drive the SERDES which will typically happen by feeding the CPLL or QPLL inside the transceiver primitives of the FPGA. Therefore, it's frequency is determined base on the PLL dividers and range limitations. The constraint here is that the **ref clock** times the PLL multiply/divide ratio must meet the lane rate of the desired link, which is fixed.
- **link clock**: This clock must be *lane rate /40* (204B) or *lane rate /66* (204C). It most cases the **ref clock** and the **link clock** will be the same value, or the **ref clock** is just selected to be equal to the **link clock** from the start for simplicity. However, this is not always possible. Therefore, the FPGA PLL clock dividers and muxes can be used to correctly meet this requirement from an upstream clock. These dividers and muxed are detailed in the diagram below, where *RXOUTCLK* is itself used to drive the link layer.
- **device clock**: This clock is unique since it must be derived from the same source as **SYSREF**, since it is used to sample **SYSREF** and be a multiple of the sample clock. The **device clock** determines the output rate of the link layer, and when this rate is different than the **link clock** it will enable the **Gearbox** inside the link layer HDL core. This will occur usually when *N'* is not 8 or 16, or when *F* != 1, 2, or 4. It is also important to select this clock with respect to desired data rate constraints for downstream logic since this is the rate application logic must consume data at. This clock will be at the *sample clock / SPC* where SPC is some integer. However, this rate should not exceed the Fmax of the FPGA logic. SPC is specific to the JESD204 mode and is calculated like so:
  - JESD204B: *SPC = (32 * L) / (M * N')*
  - JESD204C: *SPC = (64 * L) / (M * N')*
- **SYSREF**: This clock is simple the system reference and will be *lane rate / M* where M is a power of 2 and should be large. 

Technically, only the **device clock** is needed by the FPGA and all other clocks (except for **SYSREF**) could be derived from it. This assumes the necessary ratios are possible by the internal dividers. However, in most cases **SYSREF** is used for deterministic latency.

```{figure} ../_static/imgs/xilinx_pll_mux.png

[From Xilinx UG576](https://docs.amd.com/v/u/en-US/ug576-ultrascale-gth-transceivers)
```

### Search Strategy

There are two main unique cases when selecting the **ref clock** and **device clock**:
- *N'* is not 8 or 16, or when *F* != 1, 2, or 4
- Otherwise

In case (1) the **ref clock** is unlikely to be derived from the **device clock**. Therefore, two separate clocks need to be provided to the FPGA. Otherwise, only a single clock (ignoring **SYSREF**) is required. This is the general behavior based on current analysis; however, this is not a hard definition. The internal solver is configured to favor **ref clock** and **device clock** to be the same value. When this is not possible it will automatically create a secondary clock from the clock chip to be specifically used as the **device clock**. The generation of a separate clock for device clock can be forced by setting *force_separate_device_clock* in the *fpga* object instantiated in the *system* object.

## API Controls

To manage the generation of these clocks, APIs are provided in the FPGA specific classes (*adijif.fpga.xilinx*). These are:

- **out_clk_select**: Control {RX/TX}CLKSEL mux, which makes the output clock of the transceiver. See [Link Clock Source](#link-clock-source). Options are *XCVR_REFCLK*, *XCVR_REFCLK_DIV2*, *XCVR_PROGDIV_CLK*. One name, or a list of names for the solver to choose from
- **force_cpll**: Force use of CPLL (7000 Series and UltraScale/UltraScale+)
- **force_qpll**: Force use of QPLL (7000 Series and UltraScale/UltraScale+)
- **force_qpll1**: Force use of QPLL1 (UltraScale/UltraScale+ only)
- **`sys_clk_select`**: Select the transceiver PLL by name. Options are *XCVR_CPLL*, *XCVR_QPLL0* (*XCVR_QPLL*, the device tree name, is accepted for it) and *XCVR_QPLL1*, and on a Versal part *XCVR_LCPLL* and *XCVR_RPLL*. `sys_clk_selections_of(transceiver_type)` lists those of a transceiver; if it has none of the PLLs you name, building the model raises an error with the ones it has. One name is the same pin as the matching **force_** flag; a list of names lets the solver choose among them. Not set by default
- **disable_qpll1**: Never use QPLL1. ADI HDL designs wire only QPLL0 on several boards (UltraScale/UltraScale+ only)
- **qpll_clkout_rate**: Output rate of the QPLLs (the *QPLL0CLKOUT_RATE* / *QPLL1CLKOUT_RATE* attribute): *2* for HALF, where lane rate = VCO / D, or *1* for FULL, where lane rate = 2 × VCO / D. GTH transceivers have HALF only, and ADI HDL designs are built with HALF. GTY transceivers have both. Unless this is set, a GTY solve uses HALF wherever HALF can make the lane rate and FULL, with `d` = 1, only where it cannot (lane rates above the VCO range); FULL with a larger `d` is the same VCO as HALF with `d` / 2 and is reported as that, as the Linux driver does. Set to *1*, any `d` can be used at FULL. Not set by default; the rate in use is reported as `clkout_rate` (UltraScale/UltraScale+ only)
- **`xcvr_pll_dividers`**: Reference and feedback dividers of the transceiver PLL, per link. See [Dividers of the Transceiver PLL](#xcvr-pll-dividers)
- **`xcvr_pll_fractional_n`**: Let the feedback divider of an LCPLL have a fraction where no whole divider makes the lane rate (Versal only). See [Fractional Feedback Divider](#xcvr-pll-fractional-n)
- **`shared_quads`**: Groups of links whose lanes are in one transceiver quad. See [Links in One Quad](#shared-quads)
- **force_rpll**: Force use of RPLL—Ring PLL (Versal only; VCO 4.0–8.0 GHz, lane rates up to 12.5 Gbps)
- **force_lcpll**: Force use of LCPLL—LC-Tank PLL (Versal only; VCO 8.0–16.375 GHz). As with every **force_** flag, a PLL that the transceiver doesn't have is an error
- **device_clock_source**: Control the source of the **device clock**, for every link or per link. See [Device Clock Source](#device-clock-source). This would be:
    - *external*: Get clock from external clock chip
    - *link_clock*: Use **link clock** which is derived from the **PHY** layer
    - *ref_clock*: Use **ref clock** which drives the **PHY** layer
    - *fabric*: Use a clock generator (MMCM) in the FPGA
- **link_clock_source**: Control the source of the **link clock**, for every link or per link. See [Link Clock Source](#link-clock-source)
- **request_sysref**: Ask the clock chip or the SYSREF PLL for an output with **SYSREF** for the FPGA. Off by default. See [SYSREF for the FPGA](#request-sysref)
- **sysref_period**: Period of a SYSREF that the FPGA makes, in cycles of the **device clock**. See [SYSREF made in the FPGA](#sysref-period)

By default **adijif** will try to determine valid PLL settings and necessary muxing settings to meet the **link clock** and **ref clock** requirements. The **device clock source** can also be automatically be determined by the solver.

These settings are read when the solver model is built, which the first `sys.solve()` or `sys.initialize()` does. One that is changed afterwards, the development kit included, is applied on the next `sys.solve()` or `sys.initialize()`: the system sees the change and builds the model again, so the new value is also checked again. A setting that is given again in another form with the same meaning is not a change and keeps the model: one name or a list of that one name, the names of a list in another order, a dict that gives every link what the single value gave all of them. The clock constraints of the system are added to the new model, persistent or not; a `ClocksBundle` returned before the change no longer takes constraints (see [Constraints and Optimization](../optimization.md)). `sys.do_solve()` solves the model as `sys.initialize()` built it and does not build it again: after a change made in between it raises a `RuntimeError` that names the setting. Call `sys.initialize()` again before `sys.do_solve()`, or call `sys.solve()`.

Below is an example of an explicit request for a separate **device clock** and since **out_clk_select** is set to *XCVR_REFCLK* it will force the **ref clock** to be equal to the **link clock**.

```{exec_code}
:caption_output: "System output"
import adijif
import pprint

vcxo = 125e6

sys = adijif.system("ad9680", "ad9523_1", "xilinx", vcxo)
sys.Debug_Solver = False

sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.force_cpll = True
sys.fpga.out_clk_select = "XCVR_REFCLK"  # force reference to be core clock rate

sys.converter.use_direct_clocking = True
sys.converter.set_quick_configuration_mode(0x88)
assert sys.converter.S == 1

# Limit upper dividers to powers of 2
sys.clock.d = [int(2 ** i) for i in range(8)]

# Current configuration
sys.converter.sample_clock = 1e9 / 2

cfg = sys.solve()
pprint.pprint(cfg)
```

In the output, `out_clk_select` and `sys_clk_select` identify the link-layer and mux configuration.

For the QPLLs of UltraScale and UltraScale+ transceivers the output also has `vco`, the VCO frequency (reference × `n` / `m`), `clkout_rate` (*2* for HALF, *1* for FULL) and `d`, the transceiver output divider (*TXOUT_DIV* / *RXOUT_DIV*, `out_div` in the Linux driver). The lane rate is `vco` / `d` at HALF rate and 2 × `vco` / `d` at FULL rate.


### Per Part Configuration

By default individual FPGA properties will be applies to all signal chains. However, if a specific only wants to be applied to the ADC or DAC side, or ADC1 but not ADC2, this configuration is possible. This is done through dictionary parameterization as following:

```{exec_code}
:hide_output: True
#HIDE:START
import adijif
#HIDE:STOP
sys = adijif.system(["ad9680", "ad9144"], "ad9523_1", "xilinx", 125e6)

sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.force_cpll = True
# XCVR_REFCLK_DIV2 needs a reference at twice the core clock, so the
# default constraint (reference equal to the core clock) has to go
sys.fpga.ref_clock_constraint = "Unconstrained"

sys.fpga.out_clk_select = {
    sys.converter[0]: "XCVR_REFCLK",
    sys.converter[1]: "XCVR_REFCLK_DIV2",
}

sys.fpga.requires_separate_link_layer_out_clock = {
    sys.converter[0]: True,
    sys.converter[1]: False,
}

...
#HIDE:START
sys.converter[1].set_quick_configuration_mode(str(9))
sys.converter[1].sample_clock = 1e9
sys.solve()
#HIDE:STOP

```

The keys have to be the converter objects themselves (`sys.converter[0]`, or `sys.converter.adc` for one link of a part such as the AD9081), not their names. How strictly the keys are checked depends on the setting:

- **force_cpll**, **force_qpll**, **force_qpll1**, **force_lcpll**, **force_rpll**, **`sys_clk_select`**, **disable_qpll1**, **qpll_clkout_rate**, **`xcvr_pll_dividers`** and **`xcvr_pll_fractional_n`**: a link that is left out is not pinned. **device_clock_source**: a link that is left out has *external*. **link_clock_source**: a link that is left out has the default. Any key that is not a converter object is an error, and so is a converter object that is not a link of the system being solved.
- **out_clk_select** needs an entry for every link, and a key that is not a converter object is an error. A converter object that is not a link of the system is ignored.
- **requires_separate_link_layer_out_clock**: the keys are not checked.

(xcvr-pll-dividers)=
### Dividers of the Transceiver PLL

The VCO of a CPLL runs at **ref clock** × `n1` × `n2` / `m`, that of every other transceiver PLL at **ref clock** × `n` / `m`. Several sets of dividers make the same VCO. The solver returns any of them, because it has no reason to prefer one, and nothing in the solution depends on the choice.

It matters if the solution has to be what a board runs. Set `xcvr_pll_dividers` then: a dict keyed by the converter object of the link, with the dividers by the names they have in a solution.

```{exec_code}
:caption_output: "System output"
import adijif

sys = adijif.system("ad9680", "ad9523_1", "xilinx", 125e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.sample_clock = 1e9
sys.converter.set_quick_configuration_mode("136")

sys.fpga.xcvr_pll_dividers = {sys.converter: {"m": 1, "n": 40}}

link = sys.solve()["fpga_AD9680"]
print({key: link[key] for key in ("type", "m", "n", "d", "vco")})
```

- **Form**: the dividers depend on the rates of a link, so there is no form for every link at once. A divider that isn't named is left to the solver, and so is a link with `None`. The output divider `d` can't be given: it follows from the VCO and the lane rate.
- **PLL**: the dividers are those of the PLL the link uses, so they also restrict which one that is. `n1` and `n2` imply the CPLL, `n` rules it out, and a PLL that can't hold one of the values is left out. If the solver has several PLLs left, it chooses. If none is left, or only one that `sys_clk_select`, a **force_** flag or **disable_qpll1** rules out, building the model raises an error that lists what each PLL takes.
- **Rates**: a set that doesn't make the lane rate, or takes the VCO out of its range, has no solution.
- **Versal**: a given `n` is a whole number, and the PLL then has no fractional part, whatever `xcvr_pll_fractional_n` says.

The solution repeats the dividers. That they are in it means that the PLL can run with them, not that the solver has found them.

#### What the Linux driver programs

The ADI driver for 7 Series, UltraScale and UltraScale+ transceivers works the dividers out by itself, from the rate of the **ref clock** and the lane rate, and takes the first set that fits (`drivers/iio/jesd204/xilinx_transceiver.c` at Linux `4b2e305bc496`). The output dividers of all types are 1, 2, 4 and so on. The first loop in the table is the outer one.

| PLL | Search order | Transceivers |
| --- | --- | --- |
| CPLL (:397-421) | `m` 1, 2; `d` 1 to 8; `n1` 5, 4; `n2` 5 to 1 | GTXE2, GTHE3, GTHE4, GTYE4 |
| QPLL (:535-591) | `m` 1 to 4; `d` 1 to 16; `n` 16, 20, 32, 40, 64, 66, 80, 100 | GTXE2 |
| QPLL (:535-591) | the same with `n` 16, 20, 32, 40, 64, 66, 75, 80, 100, 112, 120, 125, 150, 160 | GTHE3, GTHE4 |
| QPLL (:535-591) | the same with 33, 99 and 132 as well; HALF rate before FULL rate at each `n` | GTYE4 |

A smaller `m` comes first, but that is no rule to rely on: the reference is compared in whole kilohertz with integer divisions. At the 616.67 MHz and 12.33 Gbps of the AD-FMCDAQ3-EBZ the set `m` = 1, `n` = 20 fails that comparison, and the driver takes `m` = 2, `n` = 40. The [board presets](../boards/index.md) that are `ready` state the set of each link with its source. The driver has no code for Versal. There the HDL project gives the rates to the transceiver wizard, which works the dividers out.

(xcvr-pll-fractional-n)=
### Fractional Feedback Divider

The feedback divider of a transceiver PLL is a whole number, as in the ADI HDL designs. An LCPLL of a Versal transceiver can add a fraction to it, which a sigma-delta modulator makes. Set `xcvr_pll_fractional_n` to allow one: *True* for every link, or a dict keyed by the converter object of a link.

```{exec_code}
:caption_output: "System output"
import adijif

sys = adijif.system("ad9680", "fixed_clock", "xilinx", None)
sys.fpga.setup_by_dev_kit_name("vck190")
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.converter.sample_clock = 1e9
sys.converter.decimation = 1
sys.converter.set_quick_configuration_mode("136")
sys.clock.rates = {
    "AD9680_ref_clk": 1e9,
    "AD9680_sysref": 7.8125e6,
    "vck190_AD9680_ref_clk": 256e6,
    "vck190_AD9680_device_clk": 250e6,
}
sys.fpga.xcvr_pll_fractional_n = True

link = sys.solve()["fpga_AD9680"]
keys = ("m", "n", "sdm_data", "sdm_width", "frac", "n_dot_frac", "vco")
print({key: link[key] for key in keys})
```

- **Whole dividers first**: the solver takes a fraction only where no whole divider makes the lane rate from a reference that fits. This comes before every other objective.
- **Result**: the VCO runs at **ref clock** × (`n` + `sdm_data` / 2^`sdm_width`) / `m`. `n` is the whole part, `frac` the fraction and `n_dot_frac` the two together. Without a fraction, `n_dot_frac` is `n` and the solution has no `sdm_data`, `sdm_width` or `frac`.
- **Limits**: `n` is 16 to 160 with a fraction for lane rates up to 25.78125 Gbps and 16 to 80 up to 30.5 Gbps. Above that, the LCPLL has none (AM002).
- **Exact**: the fraction has to make the lane rate exactly, because the two ends of a JESD204 link run from one clock. A reference of 100.3 MHz, for example, has no fraction of 2^24 steps for 10 Gbps.
- **RPLL**: it always has a whole divider here. AM002 allows a fraction only for a clock to the FPGA fabric, not for a PLL that drives lanes.
- **Without the setting**: a solve that fails because the lane rate needs a fraction names the link and the setting, if the reference of the link is given. If no fraction makes the rate either, the message says so, with and without the setting.

(shared-quads)=
### Links in One Quad

The QPLLs of a 7 Series, UltraScale or UltraScale+ transceiver belong to a quad of four channels. Links with lanes in one quad, such as the receive and the transmit link of one `util_adxcvr` in an ADI HDL design, share them. By default, adijif doesn't know which links do, and it can return a QPLL setting for each of them that one quad can't hold. `shared_quads` lists the groups of links that share a quad:

```{exec_code}
:caption_output: "System output"
import adijif

sys = adijif.system(["ad9680", "ad9144"], "ad9523_1", "xilinx", 125e6)
sys.fpga.setup_by_dev_kit_name("zc706")
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.fpga.force_qpll = True
adc, dac = sys.converter
adc.sample_clock = 1e9
adc.set_quick_configuration_mode("136")
dac.sample_clock = 1e9 / 2
dac.set_quick_configuration_mode("4")

sys.fpga.shared_quads = [[adc, dac]]

cfg = sys.solve()
for name in ("AD9680", "AD9144"):
    link = cfg[f"fpga_{name}"]
    ref = cfg["clock"]["output_clocks"][f"zc706_{name}_ref_clk"]["rate"]
    print(name, ref, {key: link[key] for key in ("type", "m", "n", "d", "vco")})
```

The members are the converter objects themselves, with `sys.converter.adc` for one link of a part with several. A link on several quads can be in several groups. What the links of a group share depends on the transceiver:

| Transceiver | Shared by the links on the PLL | Own setting of each link |
| --- | --- | --- |
| GTXE2 | **ref clock**, `m`, `n` of the QPLL | `d`, CPLL |
| GTHE3, GTHE4, GTYE3, GTYE4 | **ref clock**, `m`, `n`, `clkout_rate` of QPLL0 or QPLL1 | `d`, CPLL |
| GTYE5, GTYP | **ref clock**, `m`, `n` with its fractional part of the LCPLL or the RPLL, and `clkout_rate` of the LCPLL | `d` |

- **Lane rates**: they can differ by a power of two, which `d` makes. Links with other ratios can't be on one QPLL. Links with different lane rates also need a **ref clock** that isn't tied to the **link clock** of each: set `ref_clock_constraint` to *Unconstrained*, and don't pin **out_clk_select** of both to *XCVR_REFCLK* or of both to *XCVR_REFCLK_DIV2*. Otherwise the references differ, and the solver finds no solution on the QPLL.
- **CPLL**: it belongs to a channel, so a link on it has a **ref clock** and dividers of its own. The lanes of a receive and a transmit link that use the same channels share the CPLL as well, and adijif doesn't check that.
- **QPLL0 and QPLL1**: a quad of UltraScale or UltraScale+ has both, but `util_adxcvr` gives them one reference and powers one of them down. Two links of a group therefore can't use one each.
- **Versal**: a quad has two LCPLLs and two RPLLs, each for two channels. A link on the LCPLL and one on the RPLL are independent. Links with the same kind of PLL are taken to use the same one, as in the ADI HDL projects.
- **Reference**: the system still asks the clock chip for a **ref clock** per link. For links on one QPLL these have the same rate, and the board can use one of them.

If no choice of PLLs can work, for example because the lane rates don't fit or `xcvr_pll_dividers` gives two values of `n`, building the model raises an error that says why.

### Separate SYSREF Sources

With ADF4030, it is possible to split the source of **SYSREF** and **ref clock**.
This is configured with `add_pll_sysref` on the system object. The external
SYSREF topology, ADF4030 example, and BSYNC reference usage are covered in
[External SYSREF Usage](../clocking/external_sysref.md).

(device-clock-source)=
## Device Clock Source

The main variation in the clock architecture is the source of the **device clock**. This can change due to availability of external clocks, subclass 1 requirements, and simplicity of the design. The **device clock** can be derived from the **ref clock**, **link clock**, a clock generator in the FPGA, or an external clock source. The default behavior is to use the **external** source as the **device clock** because it arguable provides the most flexibility and simplified in FPGA clock generation. However, this can be changed by setting the *device_clock_source* property in the FPGA object. It takes one source, a list of sources for the solver to choose from, or a dict keyed by converter object as described above, in which a link that is left out has *external*.

The system asks the clock chip for a device clock (`<converter>_fpga_device_clk`) only for the links that have *external* among their sources. The other sources are in the FPGA, and each comes with a condition:

- *link_clock*: the device clock must have the rate of the link clock. With the **Gearbox** it doesn't, and the system refuses the setting.
- *ref_clock*: the **ref clock** must have the rate of the **device clock**.
- *fabric*: a clock generator, such as the `axi_clkgen` of the ADI HDL designs, makes the **device clock** from another clock. It can't be one source of a list. adijif reports the rate the generator has to make and doesn't check that it can: the input clock, the VCO range, the multiplier and dividers, and the jitter of the MMCM aren't modelled.

The solved FPGA configuration of a link has the source as `device_clock_source`. Where that isn't *external*, no clock chip output shows the rate, so the configuration has it as `device_clock_rate`.

(link-clock-source)=
### Link Clock Source

The **link clock** runs the input of the link layer and the user side of the transceivers. `link_clock_source` says where it comes from, and with that whether **out_clk_select** ties the **ref clock** to it:

- *out_clk*: the output clock of the transceiver, {RX/TX}OUTCLK. *XCVR_REFCLK* then needs a **ref clock** at the rate of the **link clock**, and *XCVR_REFCLK_DIV2* one at twice that rate.
- *device_clock*: the source of the **device clock**. The output clock of the transceiver is unused, so **out_clk_select** is reported and says nothing about the **ref clock**. The solver doesn't choose between several selects, and no `progdiv` is reported. The **link clock** and the **device clock** are then one clock, so a link with the **Gearbox** is refused. A clock generator (*fabric*) is the exception, because it has an output for each.
- `None`, the default: *device_clock* for a link whose **device clock** comes from the *fabric*, and *out_clk* for the others.

JESD204C on a GTH transceiver (GTHE3 and GTHE4, such as on the ZCU102) is different: its PCS needs a clock of *lane rate / 33*, so the output clock runs at twice the **link clock**, and the HDL divides it by two for the link layer. *XCVR_REFCLK* then needs a **ref clock** at *lane rate / 33*, *XCVR_REFCLK_DIV2* one at twice that rate, and `progdiv` is *33* instead of *66*. With **ref_clock_constraint** at *CORE_CLOCK* or *CORE_CLOCK_DIV2* only *XCVR_PROGDIV_CLK* is left. The **link clock** can't come from the *device_clock* there. JESD204B links, GTY transceivers and the Versal transceivers don't have this.

A select also has to leave the **ref clock** between `ref_clock_min` and `ref_clock_max` of the transceiver. At 16.22 Gbps, for example, *XCVR_REFCLK_DIV2* on the ZCU102 would need 983.04 MHz, and a GTHE4 takes up to 820 MHz. Such a select is left out, and if no other is allowed the solve stops with an error that gives both rates.

`progdiv` is the lane rate over the output clock. It isn't the value of the PROGDIV divider in the transceiver, which the Linux driver works out from this ratio and the output divider of the PLL.

In an ADI HDL design, look at the link clock in the `ad_xcvrcon` call of the link, and trace that net to what drives it:

- If it's an `rx_out_clk` or `tx_out_clk` of the transceivers (`util_adxcvr`), the source is *out_clk*. The link clock of `ad9083_evb` has a name of its own and is such a clock.
- If it's the output of a clock generator, or a port with a clock of the clock chip, the source is *device_clock*.
- If the call has no link clock, the source is *out_clk*, also when a clock generator makes the device clock.

| HDL project | Link clock | Device clock | Settings |
| --- | --- | --- | --- |
| `adrv9009`, `adrv9371x` | clock generator | the same clock | `device_clock_source = "fabric"` |
| `fmcomms8`, `adrv9009zu11eg`, `ad9695_fmc` | clock chip | the same clock | `link_clock_source = "device_clock"` |
| `ad9083_evb` | transceiver | clock chip | the defaults |
| `ad6676evb`, `fmcomms11` | transceiver | the same clock | `device_clock_source = "link_clock"` |
| `adrv9026` | transceiver | clock generator | `device_clock_source = "fabric"`, `link_clock_source = "out_clk"` |

**ref_clock_constraint** is a separate rule and holds with every source. Its default, *CORE_CLOCK*, still makes the **ref clock** the **link clock**, so a **ref clock** at another rate needs *Unconstrained*. This is the transmit link of the ADRV9009 on the ZCU102, with a **ref clock** of twice the **link clock**:

```{exec_code}
:caption_output: "System output"
import adijif

sys = adijif.system("adrv9009_tx", "ad9528", "xilinx", 122.88e6)
sys.converter.sample_clock = 245.76e6
sys.converter.set_quick_configuration_mode("7", "jesd204b")

sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.out_clk_select = "XCVR_REFCLK"
sys.fpga.ref_clock_constraint = "Unconstrained"
sys.fpga.device_clock_source = "fabric"

cfg = sys.solve({"ADRV9009_TX_fpga_ref_clk": 245.76e6})
print("link clock  ", cfg["jesd_ADRV9009_TX"]["bit_clock"] / 40)
print("device clock", cfg["fpga_ADRV9009_TX"]["device_clock_rate"])
print("ref clock   ", cfg["clock"]["output_clocks"]["zcu102_ADRV9009_TX_ref_clk"]["rate"])
```

(request-sysref)=
### SYSREF for the FPGA

The link layer in the FPGA needs the same SYSREF as the converter, and most boards wire an output of the clock chip to it. A system asks for the SYSREF of the converters only. Set `request_sysref` for an output to the FPGA as well:

```{exec_code}
:caption_output: SYSREF outputs
import adijif

sys = adijif.system("adrv9009", "ad9528", "xilinx", 122.88e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.request_sysref = True

cfg = sys.solve()
for name, output in cfg["clock"]["output_clocks"].items():
    if name.endswith("_sysref"):
        print(name, output["rate"], output["source"])
```

- **Name**: the output is `<fpga name>_sysref` in a solution and `fpga_sysref` in the clocks that `sys.initialize()` returns. `clocks.constrain()` takes both names, and `sys.solve()` the second one.
- **Rate**: it's the SYSREF of every link that takes one ([`sysref_source`](#converters-sysref-source) is `"clock"`). All these links then have one rate, where they could have different ones without the setting. If no link takes a SYSREF, the solve raises an error.
- **Source**: a SYSREF PLL that you gave the FPGA to with [`add_pll_sysref`](../clocking/external_sysref.md) makes it. Without one the clock chip does, as it makes SYSREF for the converters. An AD9528 uses its generator, which has one K for all outputs.

There's one output for all links. A board with one FPGA SYSREF per converter, such as the AD-FMCDAQ2-EBZ, needs a second output at the same rate and divider.

(sysref-period)=
### SYSREF made in the FPGA

A board without a clock chip that makes SYSREF can have a counter for it in the FPGA. The ADI HDL has `ad_sysref_gen` for this, and `ad6676evb` uses it. Set [`sysref_source`](#converters-sysref-source) of the link to `"fabric"`. The counter runs on the **device clock** of the link, whatever the source of that clock, and drives the converter and the link layer.

`sysref_period` is the period in cycles of that clock. It's a parameter of the design, `SYSREF_PERIOD`, so the solver doesn't choose it. The default is 128, as in the HDL. The counter takes even numbers up to 512. Give a dict to set it per link.

SYSREF has to divide the LMFC or LEMC, so a period has to be a whole number of multiframes. The solve stops with an error if it isn't. An AD9371 or ADRV9042 has one SYSREF for all of its links: they have to take it from one place, and the periods have to make it at one rate. The device clocks of the links can differ, so this can need a period per link. The error names the periods that do. The configuration of the link in the FPGA has the result:

```{exec_code}
:caption_output: "SYSREF of the FPGA"
import adijif

sys = adijif.system("ad9680", "hmc7044", "xilinx", 125e6)
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.converter.sample_clock = 1e9
sys.converter.set_quick_configuration_mode("136")
sys.converter.sysref_source = "fabric"
sys.fpga.sysref_period = 320

cfg = sys.solve()
print("LMFC  ", cfg["jesd_AD9680"]["multiframe_clock"])
print("SYSREF", cfg["fpga_AD9680"]["sysref_rate"])
```

### Topologies

Topologically the different configurations look like this:

```{exec_code}
:caption_output: "External Device Clock"
:hide_output: True
#HIDE:START
import adijif as jif
device_clock_source = "external"
# device_clock_source = "link_clock"
# device_clock_source = "ref_clock"
fpga = jif.xilinx()
fpga.setup_by_dev_kit_name("vcu118")
fpga.device_clock_source = device_clock_source
dc = jif.ad9680()
fpga_ref = jif.types.arb_source("FPGA_REF")
link_out_ref = jif.types.arb_source("LINK_OUT_REF")
clocks = fpga.get_required_clocks(dc, fpga_ref(fpga.model), link_out_ref(fpga.model))
solution = fpga.model.solve(LogVerbosity="Quiet")
settings = {}
# Get clock values
clock_values = {}
for clk in [fpga_ref, link_out_ref]:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
settings['fpga'] = fpga.get_config(dc, settings['clocks']['FPGA_REF'], solution)
image_data = fpga.draw(settings)
with open("xilinx_example_external.svg", "w") as f:
    f.write(image_data)
import os
import shutil
# Move to source
if os.path.exists("xilinx_example_external.svg"):
    shutil.move("xilinx_example_external.svg", "source/fpgas/xilinx_example_external.svg")
else:
    print("File not found")
#HIDE:STOP
```

```{figure} xilinx_example_external.svg
:name: xilinx_example_external_device_clock
:width: 80%

FPGA configuration with external device clock
```


```{exec_code}
:caption_output: "Link Clock Sourced Device Clock"
:hide_output: True
#HIDE:START
import adijif as jif
device_clock_source = "link_clock"
# device_clock_source = "ref_clock"
fpga = jif.xilinx()
fpga.setup_by_dev_kit_name("vcu118")
fpga.device_clock_source = device_clock_source
dc = jif.ad9680()
fpga_ref = jif.types.arb_source("FPGA_REF")
link_out_ref = jif.types.arb_source("LINK_OUT_REF")
clocks = fpga.get_required_clocks(dc, fpga_ref(fpga.model), link_out_ref(fpga.model))
solution = fpga.model.solve(LogVerbosity="Quiet")
settings = {}
# Get clock values
clock_values = {}
for clk in [fpga_ref, link_out_ref]:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
settings['fpga'] = fpga.get_config(dc, settings['clocks']['FPGA_REF'], solution)
image_data = fpga.draw(settings)
with open("xilinx_example_link.svg", "w") as f:
    f.write(image_data)
import os
import shutil
# Move to source
if os.path.exists("xilinx_example_link.svg"):
    shutil.move("xilinx_example_link.svg", "source/fpgas/xilinx_example_link.svg")
else:
    print("File not found")
#HIDE:STOP
```

```{figure} xilinx_example_link.svg
:name: xilinx_example_link_device_clock
:width: 80%

FPGA configuration with link clock sourced device clock
```


```{exec_code}
:caption_output: "Reference Clock Sourced Device Clock"
:hide_output: True
#HIDE:START
import adijif as jif
device_clock_source = "ref_clock"
fpga = jif.xilinx()
fpga.setup_by_dev_kit_name("vcu118")
fpga.device_clock_source = device_clock_source
dc = jif.ad9680()
fpga_ref = jif.types.arb_source("FPGA_REF")
link_out_ref = jif.types.arb_source("LINK_OUT_REF")
clocks = fpga.get_required_clocks(dc, fpga_ref(fpga.model), link_out_ref(fpga.model))
solution = fpga.model.solve(LogVerbosity="Quiet")
settings = {}
# Get clock values
clock_values = {}
for clk in [fpga_ref, link_out_ref]:
    clock_values.update(clk.get_config(solution))
settings["clocks"] = clock_values
settings['fpga'] = fpga.get_config(dc, settings['clocks']['FPGA_REF'], solution)
image_data = fpga.draw(settings)
with open("xilinx_example_ref.svg", "w") as f:
    f.write(image_data)
import os
import shutil
# Move to source
if os.path.exists("xilinx_example_ref.svg"):
    shutil.move("xilinx_example_ref.svg", "source/fpgas/xilinx_example_ref.svg")
else:
    print("File not found")
#HIDE:STOP
```

```{figure} xilinx_example_ref.svg
:name: xilinx_example_ref_device_clock
:width: 80%

FPGA configuration with reference clock sourced device clock
```
