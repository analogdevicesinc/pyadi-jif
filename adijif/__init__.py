"""Top-level package for pyadi-jif."""

__author__ = """Analog Devices, Inc."""
__email__ = "travis.collins@analog.com"
__version__ = "0.1.8"

import adijif.solvers
import adijif.utils
from adijif import boards
from adijif.clocks.ad9516 import ad9516
from adijif.clocks.ad9523 import ad9523_1
from adijif.clocks.ad9528 import ad9528
from adijif.clocks.ad9545 import ad9545
from adijif.clocks.fixed import fixed_clock
from adijif.clocks.hmc7044 import hmc7044
from adijif.clocks.ltc6952 import ltc6952
from adijif.clocks.ltc6953 import ltc6953
from adijif.converters.ad9081 import (
    ad9081,
    ad9081_rx,
    ad9081_tx,
    ad9082,
    ad9082_rx,
    ad9082_tx,
    ad9209,
    ad9209_rx,
)
from adijif.converters.ad9084 import (
    ad9084,
    ad9084_rx,
    ad9084_tx,
    ad9088_rx,
    ad9088_tx,
)
from adijif.converters.ad9144 import ad9144
from adijif.converters.ad9152 import ad9152
from adijif.converters.ad9154 import ad9154
from adijif.converters.ad9172 import ad9172
from adijif.converters.ad9371 import ad9371, ad9371_obs, ad9371_rx, ad9371_tx
from adijif.converters.ad9680 import ad9680
from adijif.converters.ad9695 import ad9695
from adijif.converters.adrv9009 import adrv9009, adrv9009_rx, adrv9009_tx
from adijif.converters.adrv9042 import (
    adrv9042,
    adrv9042_obs,
    adrv9042_rx,
    adrv9042_tx,
)
from adijif.converters.adrv9371 import adrv9371, adrv9371_rx, adrv9371_tx
from adijif.fpgas.xilinx import xilinx
from adijif.fpgas.xilinx.bf import xilinx_bf
from adijif.jif_dt import (
    ClockRequirement,
    JesdLink,
    JesdParameters,
    JifDtContract,
    Producer,
)
from adijif.plls.adf4030 import adf4030
from adijif.plls.adf4371 import adf4371
from adijif.plls.adf4382 import adf4382
from adijif.plls.external import external_clock
from adijif.sys.verification import SolutionVerificationError
from adijif.system import system
from adijif.types import range

# Uppercase aliases used by the MCP server registry
AD9081 = ad9081
AD9081_RX = ad9081_rx
AD9081_TX = ad9081_tx
AD9082 = ad9082
AD9082_RX = ad9082_rx
AD9082_TX = ad9082_tx
AD9209 = ad9209
AD9209_RX = ad9209_rx
AD9084 = ad9084
AD9084_RX = ad9084_rx
AD9084_TX = ad9084_tx
AD9088_RX = ad9088_rx
AD9088_TX = ad9088_tx
AD9144 = ad9144
AD9152 = ad9152
AD9154 = ad9154
AD9172 = ad9172
AD9680 = ad9680
AD9695 = ad9695
AD9371 = ad9371
AD9371_OBS = ad9371_obs
AD9371_RX = ad9371_rx
AD9371_TX = ad9371_tx
ADRV9009 = adrv9009
ADRV9009_RX = adrv9009_rx
ADRV9009_TX = adrv9009_tx
ADRV9042 = adrv9042
ADRV9042_RX = adrv9042_rx
ADRV9042_TX = adrv9042_tx
ADRV9042_OBS = adrv9042_obs
ADRV9371 = adrv9371
ADRV9371_RX = adrv9371_rx
ADRV9371_TX = adrv9371_tx
AD9516 = ad9516
AD9523_1 = ad9523_1
AD9528 = ad9528
AD9545 = ad9545
HMC7044 = hmc7044
LTC6952 = ltc6952
LTC6953 = ltc6953
FIXED_CLOCK = fixed_clock
XILINX = xilinx
XILINX_BF = xilinx_bf
ADF4030 = adf4030
ADF4371 = adf4371
ADF4382 = adf4382
EXTERNAL_CLOCK = external_clock
