# Determine ADSY1100 Configuration For RX

import adijif
from adijif.solvers import integer_var
import pprint

# Set clock to be 2^N or 3*2^N (in MHz)
vcxo_freqs = sorted(
    int(f * 1e6) for n in range(11) for f in (2**n, 3 * 2**n) if 10 <= f <= 2000
)
vcxo = adijif.types.arb_source("vcxo", b_min=1, b_max=1)
vcxo._a = integer_var(domain=vcxo_freqs, name="vcxo_a")
cddc_dec  = 4
fddc_dec  = 2
converter_rate = int(20e9)

sys = adijif.system("ad9084_rx", "ltc6952", "xilinx", vcxo, solver="CPLEX")

sys.fpga.setup_by_dev_kit_name("adsy1100")
sys.converter.sample_clock = converter_rate / (cddc_dec * fddc_dec)
sys.converter.datapath.cddc_decimations = [cddc_dec] * 4
sys.converter.datapath.fddc_decimations = [fddc_dec] * 8
sys.converter.datapath.fddc_enabled = [True] * 8

sys.converter.clocking_option = "direct"
sys.add_pll_inline("adf4382", vcxo, sys.converter)
vco_pll = sys.add_pll_inline("ltc6948", vcxo, sys.clock)
vco_pll.variant = "LTC6948-4"

sys.fpga.device_clock_and_ref_clock_relation = "ref_clock_2x_device_clock"
sys.fpga.ref_clock_constraint = "Unconstrained"

mode_rx = adijif.utils.get_jesd_mode_from_params(
    sys.converter, M=4, L=8, Np=16, jesd_class="jesd204c"
)
assert mode_rx, "No JESD mode found"
mode_rx = mode_rx[0]['mode']
print(f"RX JESD Mode: {mode_rx}")

sys.converter.set_quick_configuration_mode(mode_rx, "jesd204c")

sys.converter._check_clock_relations()

print(f"Lane rate: {sys.converter.bit_clock/1e9} Gbps")
print(f"Needed Core clock: {sys.converter.bit_clock/66} MHz")


sys.add_objective(vcxo(sys.model), sense="max", tier=-1, name="max_vcxo")

cfg = sys.solve()

print(f"Calculated VCXO: {cfg['clock']['vcxo'] / 1e6} MHz")
pprint.pprint(cfg)

## Generate make commands for HDL
mode = "64B66B" if sys.converter.jesd_class == "jesd204c" else "8B10B"
make_cmd = f"JESD_MODE={mode} " \
    +f"RX_RATE={sys.converter.bit_clock/1e9:.4f} TX_RATE={sys.converter.bit_clock/1e9:.4f} " \
    +f"RX_JESD_M={sys.converter.M} TX_JESD_M={sys.converter.M} " \
    +f"RX_JESD_L={sys.converter.L} TX_JESD_L={sys.converter.L} " \
    +f"RX_JESD_S={sys.converter.S} TX_JESD_S={sys.converter.S} " \
    +f"RX_JESD_NP={sys.converter.Np} TX_JESD_NP={sys.converter.Np} " \
    +f"RX_B_RATE={sys.converter.bit_clock/1e9:.4f} TX_B_RATE={sys.converter.bit_clock/1e9:.4f} " \
    +f"RX_B_JESD_M={sys.converter.M} TX_B_JESD_M={sys.converter.M} " \
    +f"RX_B_JESD_L={sys.converter.L} TX_B_JESD_L={sys.converter.L} " \
    +f"RX_B_JESD_S={sys.converter.S} TX_B_JESD_S={sys.converter.S} " \
    +f"RX_B_JESD_NP={sys.converter.Np} TX_B_JESD_NP={sys.converter.Np}"

print("Make command:")
print(make_cmd)
