# FPGA Configuration

FPGA clock models focus upon the PLLs inside different FPGA variants that drive different transceivers which connect to data converters. Currently, only specific Xilinx FPGA models are supported, but more are planned. However, the configurations determined by **pyadi-jif** are in the context of the [ADI JESD Interface Framework](https://wiki.analog.com/resources/tools-software/linux-drivers/jesd204/jesd204-fsm-framework) and their related HDL cores. This is important since IP from different vendors have different supported modes.

The FPGA models are similar to converter models but they require converter objects to be passed to them for configuration. From the converter objects the FPGA classes can derive the dependent clocks and JESD configuration. Due to this limitation, FPGA classes cannot be used standalone like data converter or clock chip classes.

The second primary limitation is that the FPGA hardware model must be known and set beforehand. The FPGA hardware model determines clock ranges, internal PLL limits, and transceiver constraints. Since these can vary widely, making the internal solvers directly determine supported FPGAs would be a very burdensome task. However, **pyadi-jif** could be called in a loop to validate against different FPGA hardware models.

!!! note "**pyadi-jif** is not endorsed or verified by Xilinx or Intel"

## Xilinx FPGAs

For Xilinx FPGAs both 7000 and UltraScale device types can be parameterized. However, since specifications can vary widely depending on chip model or board, extensive configuration needs to be provided. A pre-existing table of boards can be leveraged through the `setup_by_dev_kit_name` method. This includes support for:

-   ZC706
-   ZCU102
-   VCU118
-   ADSY1100
-   VCK190
-   VPK180

The table is `adijif.fpgas.carriers.CARRIERS`: each entry holds the transceiver type, speed grade, reference clock range and lane count that `setup_by_dev_kit_name` sets on the FPGA object. `adijif.fpgas.carriers.list_carriers("xilinx")` returns the names. See [Carrier boards](#adijif-fpgas-carriers) in the FPGA reference.

Otherwise to manually configure an FPGA object requires setting the following:

```python
fpga.transceiver_voltage = 800
fpga.transciever_type = "GTX2"
fpga.fpga_family = "Zynq"
fpga.fpga_package = "FF"
fpga.speed_grade = -2
fpga.ref_clock_min = 60000000
fpga.ref_clock_max = 670000000
fpga.max_serdes_lanes = 8

```

### Selecting QPLL or CPLL (7000 Series and UltraScale/UltraScale+)

Both CPLL and QPLL types are supported and can either be automatically determined or forced to use either. This is done through two class properties:

```python
sys = adijif.system("ad9680", "ad9523_1", "xilinx", vcxo)
...
sys.fpga.force_cpll = 1 # Force use of CPLL
# or
sys.fpga.force_qpll = 1 # Force use of QPLL
# or (Default) let solver select
sys.fpga.force_cpll = 0
sys.fpga.force_qpll = 0
```

The solver tries to use the CPLL since it is more flexible architecturally. For more detail on the 7000 Series PLL architecture consult [ug476](https://www.xilinx.com/support/documentation/user_guides/ug476_7Series_Transceivers.pdf).

### Line-rate limits

Each transceiver type enforces its serializer line-rate ceiling (max speed
grade, per the Xilinx family datasheets): GTXE2 12.5, GTHE2 13.1,
GTHE3/GTHE4 16.375, GTYE3 30.5, and GTYE4 32.75 Gb/s. The ceiling of a
[Versal transceiver](#fpgas-versal) follows `speed_grade`, and it has a lowest
rate as well. A solve whose JESD lane rate is outside these limits raises
immediately with a descriptive error rather than emitting a configuration
the GT wizard would reject. `max_lane_rate` and `min_lane_rate` of the FPGA
object have the two rates.

### Current known limitations

-   When multiple converters are connected to the same FPGA, or RX and TX from the same converter, the solver doesn't know which links have lanes in one transceiver quad. Name them in `shared_quads`, see [Links in One Quad](#shared-quads).

(fpgas-versal)=
## Versal FPGAs

Versal devices use a different PLL architecture from previous generations. Instead of CPLL/QPLL, Versal transceivers have:

-   **RPLL (Ring PLL)**: VCO range 4.0–8.0 GHz. Simpler design for lower speeds,
    up to 12.5 Gb/s.
-   **LCPLL (LC-Tank PLL)**: VCO range 8.0–16.375 GHz. Higher frequency capability
    with an additional LCPLL_CLKOUTRATE (full/half-rate) divider.

Both PLLs use whole feedback dividers, and the LCPLL can have a
[fraction](#xcvr-pll-fractional-n) if you allow it. Versal also introduces two
transceiver variants:

-   **GTYE5**: the GTY, as in the Versal AI Core part of the VCK190
-   **GTYP**: as in the Versal Premium part of the VPK180

Their lanes run from 1.2 Gb/s up to a rate that depends on the speed grade
(DS957 and DS959). Both kits have a -2:

| `speed_grade` | GTYE5 | GTYP |
| --- | --- | --- |
| -1 | 26.5625 Gb/s | 26.5625 Gb/s |
| -2 | 28.21 Gb/s | 32 Gb/s |
| -3 | As a -2, because the data sheet has no -3 | 32.75 Gb/s |

A -1 on its lowest supply voltage ends at 25.78125 Gb/s, which the model doesn't
check. The LCPLL of a GTYE5 has a further limit: at full rate (`clkout_rate` 1)
its VCO ends at half the highest lane rate, 14.105 GHz for a -2.

By default the solver selects between RPLL and LCPLL automatically. To force a
specific PLL use `force_rpll` or `force_lcpll` on the FPGA object, or its name in
`sys_clk_select`:

```python
sys.fpga.force_rpll = True   # Force use of Ring PLL
# or
sys.fpga.force_lcpll = True  # Force use of LC-Tank PLL
# or
sys.fpga.sys_clk_select = "XCVR_LCPLL"  # The same, by name
```

All three also take a dict keyed by the converter object of a link. The ADI HDL
designs for Versal use the LCPLL. The receive and the transmit link of a design
share the PLLs of a quad, see [Links in One Quad](#shared-quads).

The evaluation kits VCK190 (XCVC1902-2VSVA2197E, GTYE5) and VPK180
(xcvp1802-lsvc4072-2MP-e-S, GTYP) can be configured via `setup_by_dev_kit_name`.
The VPK180 has eight lanes there, as in the ADI HDL designs. Both take a transceiver
reference of 60 to 820 MHz. The [board presets](#board-versal) have complete boards
for both. Below is a complete example:

```{exec_code}
:caption_output: "VCK190 + AD9680 output"
import adijif
import pprint
vcxo = 100e6
sys = adijif.system("ad9680", "ad9523_1", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("vck190")
sys.converter.sample_clock = 1000e6
sys.converter.L = 4
sys.converter.M = 2
sys.converter.Np = 16
cfg = sys.solve()
pprint.pprint(cfg[f"fpga_{sys.converter.name}"])
```

For architecture details see [AM002 Versal GTY Transceivers](https://docs.amd.com/r/en-US/am002-versal-gty-transceivers).

## Intel FPGAs

**pyadi-jif** has no model of an Intel transceiver. A system needs one of the Xilinx FPGA models above. You can still solve a clock chip on its own, without an FPGA.

## Example usage

As mentioned the FPGA classes can not be used standalone. Therefore, the system class must be used when interfacing with the solvers. Below is a simple example based around using the [AD-FMCDAQ2-EBZ](https://www.analog.com/en/resources/evaluation-hardware-and-software/evaluation-boards-kits/eval-ad-fmcdaq2-ebz.html) and a Xilinx ZC706.

```{exec_code}
:caption_output: "FPGA output"
import adijif
import pprint
# Create instance of system class with desired parts
sys = adijif.system("ad9680", "ad9523_1", "xilinx", 125000000)
# Set Converter clocking requirements
sys.converter.sample_clock = 1e9
sys.converter.decimation = 1
sys.converter.L = 4
sys.converter.M = 2
sys.converter.N = 14
sys.converter.Np = 16
sys.converter.K = 32
sys.converter.F = 1
# Set FPGA clocking requirements
sys.fpga.setup_by_dev_kit_name("zc706")
# Call solver and collect configuration
config = sys.solve()
pprint.pprint(config[f"fpga_{sys.converter.name}"])
```

The output in this case shows that the QPLL is used (probably required) and all the necessary dividers are provided for configuration.
