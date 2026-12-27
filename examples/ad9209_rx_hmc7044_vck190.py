# Determine AD9209+VCK190 configuration: four ADCs at 4 GSPS without decimation

import adijif
import pprint

vcxo = 100e6

sys = adijif.system("ad9209", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("vck190")

# Mode 27: M=4, L=8, 12-bit samples at 24.75 Gbps
sys.converter.set_quick_configuration_mode("27.0", "jesd204c")
sys.converter.datapath.cddc_decimations = [1] * 4
sys.converter.datapath.fddc_decimations = [1] * 8
sys.converter.sample_clock = 4e9
assert sys.converter.bit_clock == 24.75e9

# The part has no DACs, but its on-chip PLL still makes the DAC clock that the
# ADC clock is divided from: run it at 3 * 4 GHz
sys.converter.clocking_option = "integrated_pll"
sys.converter.l = 3

cfg = sys.solve()

pprint.pprint(cfg)
