# Determine AD9695+ZCU102 configuration: two ADCs at 1.3 GSPS over four lanes

import adijif
import pprint

vcxo = 125e6

sys = adijif.system("ad9695", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zcu102")

# M=2, L=4, S=1, 16-bit samples at 13 Gbps
sys.converter.set_quick_configuration_mode("M2L4Np16S1")
sys.converter.K = 32
sys.converter.sample_clock = 1.3e9
sys.converter.decimation = 1
assert sys.converter.bit_clock == 13e9

# The period of SYSREF is any whole number of multiframes. Ask for eight
sys.converter.sysref_ratios = 8

cfg = sys.solve()

sysref = cfg["clock"]["output_clocks"]["AD9695_sysref"]["rate"]
assert sysref == 1.3e9 / 32 / 8

pprint.pprint(cfg)
