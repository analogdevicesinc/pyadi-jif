"""AD9154 high speed DAC clocking model."""

from adijif.converters.ad9144 import ad9144
from adijif.converters.converter import _ConverterClockLimit


class ad9154(ad9144):
    """AD9154 high speed DAC model.

    Four 16-bit DACs with the clocks, the on-chip PLL and the JESD204B modes
    of an AD9144, and lower limits. One Linux driver serves both parts.

    The limits are those of the data sheet, Rev. D, for supplies of 1.3 V
    +/- 2% (DVDD12, CVDD12, PVDD12 and SVDD12). The model doesn't know the
    supplies of a board and doesn't check them:

    ================  ===============  ===============  ===============
    Supply            DAC clock        Lane rate        Data sheet
    ================  ===============  ===============  ===============
    1.3 V +/- 2%      2.4 GHz          10.96 Gbps       Tables 3 and 4
    1.2 V +/- 2%      2.07 GHz         9.65 Gbps        Tables 3 and 4
    1.2 V +/- 5%      1.93 GHz         9.04 Gbps        Tables 3 and 4
    ================  ===============  ===============  ===============

    The Linux driver has 2.8 GHz and 12.4 Gbps for this part too, which are
    the limits of the AD9144.
    """

    name = "AD9154"

    # Modes 0 to 7, 9 and 10 (Tables 26 and 27, and Tables 34 and 35), and
    # K 32 for modes 0, 4 and 9, are those of the AD9144. The registers for N
    # and N' "must be set to 16", and there are no control bits
    M_available = [1, 2, 4]
    N_available = [16]
    _N = 16
    Np_available = [16]
    F_available = [1, 2, 4]
    CS_available = [0]

    # Table 2 and Table 3. The Linux driver has 2.8 GHz
    # (drivers/iio/frequency/ad9144.c), which is the AD9144
    converter_clock_max = 2.4e9
    # Table 2 and Table 4. One sentence of the text says 1.42 to 10.64 Gbps
    bit_clock_min_available = {"jesd204b": 1.44e9}
    bit_clock_max_available = {"jesd204b": 10.96e9}
    # Table 2, adjusted DAC update rate: 1096 MSPS with an interpolation of 1
    # and 2. With 4 and 8 the DAC clock leaves 600 and 300 MSPS
    sample_clock_max = _ConverterClockLimit("max", 1.096e9)

    # Table 23
    _lo_div_modes = (
        (1, 1500e6, 2400e6),
        (2, 750e6, 1500e6),
        (3, 420e6, 750e6),
    )
