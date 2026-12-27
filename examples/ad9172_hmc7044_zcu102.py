# Determine AD9172+ZCU102 configuration: a DAC clock of 11796.48 MHz from the
# on-chip PLL, and two complex channels at 368.64 MSPS over four lanes

import adijif
import pprint

vcxo = 122.88e6

sys = adijif.system("ad9172", "hmc7044", "xilinx", vcxo, solver="CPLEX")
sys.fpga.setup_by_dev_kit_name("zcu102")
sys.fpga.ref_clock_constraint = "Unconstrained"

# Mode 4: M=4, L=4, S=1, 16-bit samples
sys.converter.set_quick_configuration_mode("4")
# Not every pair of the two goes with a mode. A pair that doesn't is refused
sys.converter.datapath.channel_interpolation = 4
sys.converter.datapath.main_interpolation = 8
sys.converter.sample_clock = 11796.48e6 / 32
assert sys.converter.bit_clock == 7372.8e6

# The on-chip PLL multiplies the reference: 8 * n_div / m_div / vco_div.
# Leave its reference undivided, and ask the clock chip for 368.64 MHz
sys.converter.clocking_option = "integrated_pll"
sys.converter.m_div = 1

cfg = sys.solve({"AD9172_ref_clk": 368.64e6})

pll = cfg["converter_AD9172"]["pll_config"]
assert pll == {"m_div": 1, "n_div": 4, "vco_div": 1}

pprint.pprint(cfg)
