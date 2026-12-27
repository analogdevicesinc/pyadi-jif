"""Set up an AD9516 from the register file of a board.

A register file (.stp) holds the dividers, and the wiring says which output
drives what. The rates follow from the two and the rate on the CLK input.
"""

import pathlib
import tempfile
from pprint import pprint

import adijif

# Address, value in binary, value in hexadecimal digits. A board has a file of
# its own, with a row per register
ROWS = """
"01E0","00000000","00"
"01E1","00000001","01"
"0190","00000000","00"
"0199","00110011","33"
"019B","00010001","11"
"019E","00010001","11"
"01A1","00100000","20"
"""

with tempfile.TemporaryDirectory() as folder:
    path = pathlib.Path(folder, "board.stp")
    path.write_text(ROWS)
    found = adijif.ad9516.read_register_file(path)

clk = adijif.ad9516(solver="CPLEX")
for name, value in found["dividers"].items():
    setattr(clk, name, value)
clk.outputs = {"DAC": "OUT1", "SYSREF": "OUT6", "FPGA": "OUT9"}

# 1 GHz over 2, over 8 * 4, and over 4
rates = {"DAC": 500e6, "SYSREF": 31.25e6, "FPGA": 250e6}
clk.set_requested_clocks(1e9, list(rates.values()), list(rates))
clk.solve()
pprint(clk.get_config())
