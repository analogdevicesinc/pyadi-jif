"""AD9695 high speed ADC clocking model."""

from typing import Dict, Tuple

from adijif.converters.ad9680 import ad9680
from adijif.gekko_trans import _exceeds


def _mode(L: int, M: int, F: int, S: int, HD: int) -> Dict:
    return {
        "L": L,
        "M": M,
        "F": F,
        "S": S,
        "HD": HD,
        "Np": 16,
        "jesd_class": "jesd204b",
    }


# Table 35 of the data sheet, Rev. C: the output configurations with N' = 16.
# The part has no register with a number for each of them, as the AD9680 has
# with 0x0570, so the keys say what the mode is.
quick_configuration_modes = {
    # M = 1
    "M1L1Np16S1": _mode(1, 1, 2, 1, 0),
    "M1L1Np16S2": _mode(1, 1, 4, 2, 0),
    "M1L2Np16S1": _mode(2, 1, 1, 1, 1),
    "M1L2Np16S2": _mode(2, 1, 2, 2, 0),
    "M1L4Np16S2": _mode(4, 1, 1, 2, 1),
    "M1L4Np16S4": _mode(4, 1, 2, 4, 0),
    # M = 2
    "M2L1Np16S1": _mode(1, 2, 4, 1, 0),
    "M2L1Np16S2": _mode(1, 2, 8, 2, 0),
    "M2L2Np16S1": _mode(2, 2, 2, 1, 0),
    "M2L2Np16S2": _mode(2, 2, 4, 2, 0),
    "M2L4Np16S1": _mode(4, 2, 1, 1, 1),
    "M2L4Np16S2": _mode(4, 2, 2, 2, 0),
    # M = 4
    "M4L1Np16S1": _mode(1, 4, 8, 1, 0),
    "M4L2Np16S1": _mode(2, 4, 4, 1, 0),
    "M4L2Np16S2": _mode(2, 4, 8, 2, 0),
    "M4L4Np16S1": _mode(4, 4, 2, 1, 0),
    "M4L4Np16S2": _mode(4, 4, 4, 2, 0),
    # M = 8
    "M8L1Np16S1": _mode(1, 8, 16, 1, 0),
    "M8L2Np16S1": _mode(2, 8, 8, 1, 0),
    "M8L4Np16S1": _mode(4, 8, 4, 1, 0),
    "M8L4Np16S2": _mode(4, 8, 8, 2, 0),
}

# The chip decimation ratios Table 35 lists for M and L, by lane rate: below
# 3.375 Gbps, below 6.75 Gbps, up to 13.5 Gbps, and above. Each of them keeps
# to the two rules of the footnote: lane rate / 40 is not above the ADC clock,
# and lcm(20 * decimation * sample rate / lane rate, decimation) is at most 64
_DECIMATIONS: Dict[Tuple[int, int], Tuple[Tuple[int, ...], ...]] = {
    (1, 1): (
        (2, 4, 5, 6, 8, 10, 12),
        (1, 2, 3, 4, 5, 6, 8),
        (1, 2, 3, 4),
        (1, 2),
    ),
    (1, 2): ((1, 2, 3, 4, 5, 6, 8), (1, 2, 3, 4), (1, 2), (1,)),
    (1, 4): ((1, 2, 3, 4), (1, 2), (1,), ()),
    (2, 1): (
        (4, 8, 10, 12, 15, 16, 20, 24, 30),
        (2, 4, 5, 6, 8, 10, 12, 15, 16),
        (1, 2, 3, 4, 5, 6, 8),
        (1, 2, 3, 4),
    ),
    (2, 2): (
        (2, 4, 5, 6, 8, 10, 12, 15, 16),
        (1, 2, 3, 4, 5, 6, 8),
        (1, 2, 3, 4),
        (1, 2),
    ),
    (2, 4): ((1, 2, 3, 4, 5, 6, 8), (1, 2, 3, 4), (1, 2), (1,)),
    (4, 1): (
        (8, 16, 20, 24, 30, 40, 48),
        (4, 8, 10, 12, 16, 20, 24, 30),
        (2, 4, 6, 8, 10, 12, 16),
        (2, 4, 6, 8),
    ),
    (4, 2): (
        (4, 8, 10, 12, 15, 16, 20, 24, 30),
        (2, 4, 5, 6, 8, 10, 12, 15, 16),
        (1, 2, 3, 4, 5, 6, 8),
        (1, 2, 3, 4),
    ),
    (4, 4): (
        (2, 4, 5, 6, 8, 10, 12, 15, 16),
        (1, 2, 3, 4, 5, 6, 8),
        (1, 2, 3, 4),
        (1, 2),
    ),
    (8, 1): (
        (16, 40, 48),
        (8, 16, 20, 24, 40, 48),
        (4, 8, 12, 16, 20, 24),
        (4, 8, 12, 16),
    ),
    (8, 2): (
        (8, 16, 20, 24, 40, 48),
        (4, 8, 10, 12, 16, 20, 24),
        (2, 4, 6, 8, 10, 12, 16),
        (2, 4, 6, 8),
    ),
    (8, 4): (
        (4, 8, 10, 12, 16, 20, 24),
        (2, 4, 6, 8, 10, 12, 16),
        (2, 4, 6, 8),
        (2, 4),
    ),
}


class ad9695(ad9680):
    """AD9695 high speed ADC model.

    Two ADCs with direct clocks, four digital downconverters and one
    JESD204B link, as in the AD9680, with faster ADCs and lanes. The limits
    are those of the data sheet, Rev. C, for the 1300 MSPS grade. ADCs of the
    625 MSPS grade end at 640 MSPS, which the model doesn't check.

    The model has the output configurations with N' = 16 (Table 35 of the
    data sheet). It doesn't have those with N' = 12 and N' = 8 (Tables 36
    and 37).

    Clocking: the sample rate follows from the input clock as

        baseband_sample_rate = (input_clock / input_clock_divider) / datapath_decimation
    """

    name = "AD9695"

    # JESD parameters
    N_available = [*range(8, 17)]
    Np_available = [16]

    # Clock constraints, Table 5. The Linux driver holds the ADC clock to
    # 625 MHz to 3.1 GHz, limits it shares between several parts
    converter_clock_min = 240e6
    converter_clock_max = 1.4e9
    # Table 5, Table 33 and the Linux driver (drivers/iio/adc/ad9208.c) say
    # 16 Gbps. A footnote of Table 35 says 15.5 Gbps, and in the same note
    # how to set the part up for up to 16 Gbps
    bit_clock_min_available = {"jesd204b": 1.6875e9}
    bit_clock_max_available = {"jesd204b": 16e9}
    # Register 0x0201
    decimation_available = [
        *(1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 16, 20, 24, 30, 40, 48)
    ]
    # The period of SYSREF is any whole number of multiframes
    _sysref_ratios = tuple(range(1, 21))

    quick_configuration_modes = {"jesd204b": quick_configuration_modes}

    # Input clock requirements: Table 5 and register 0x0108
    input_clock_divider_available = [1, 2, 4]
    input_clock_max = 2.8e9

    # The full bandwidth example of the data sheet: 14 bits, 13 Gbps
    _default_mode = "M2L4Np16S1"
    _default_sample_clock = 1.3e9
    _N = 14

    def _check_valid_internal_configuration(self) -> None:
        """Verify the ADC clock, and the decimation at the lane rate in use.

        Raises:
            ValueError: The data sheet does not list the decimation for the
                converters, lanes and lane rate of the link.
        """
        super()._check_valid_internal_configuration()
        rate = self.bit_clock
        # A lane rate at 6.75 or 13.5 Gbps is in the range between the two
        if _exceeds(rate, 13.5e9):
            lane_range = 3
        elif not _exceeds(6.75e9, rate):
            lane_range = 2
        elif not _exceeds(3.375e9, rate):
            lane_range = 1
        else:
            lane_range = 0
        listed = _DECIMATIONS[(self.M, self.L)][lane_range]
        if self.decimation not in listed:
            raise ValueError(
                f"{self.name} has no decimation of {self.decimation} for M"
                f" {self.M} and L {self.L} at {rate / 1e9:g} Gbps. The data"
                f" sheet lists {', '.join(map(str, listed)) or 'none'}"
                " (Table 35)"
            )
