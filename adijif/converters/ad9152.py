"""AD9152 high speed DAC clocking model."""

from typing import Any

from adijif.converters.ad9144 import _convert_to_config, ad9144
from adijif.converters.ad9152_dp import ad9152_dp
from adijif.converters.converter import _ConverterClockLimit

# AD9152 Specific Quick Configuration Modes (Table 15 in datasheet)
quick_configuration_modes = {
    str(4): _convert_to_config(DualLink=False, M=2, L=4, S=1, F=1, N=16, Np=16),
    str(5): _convert_to_config(DualLink=False, M=2, L=4, S=2, F=2, N=16, Np=16),
    str(6): _convert_to_config(DualLink=False, M=2, L=2, S=1, F=2, N=16, Np=16),
    str(7): _convert_to_config(DualLink=False, M=2, L=1, S=1, F=4, N=16, Np=16),
    str(9): _convert_to_config(DualLink=False, M=1, L=2, S=1, F=1, N=16, Np=16),
    str(10): _convert_to_config(
        DualLink=False, M=1, L=1, S=1, F=2, N=16, Np=16
    ),
}


class ad9152(ad9144):
    """AD9152 high speed DAC model.

    This model inherits from AD9144 but with AD9152 specific constraints.
    """

    name = "AD9152"

    converter_clock_max = 2.25e9
    sample_clock_max = _ConverterClockLimit("max")

    # The VCO runs from 6.75 GHz to 12.3 GHz, which leaves a gap between the
    # first two modes
    _lo_div_modes = (
        (1, 1687.5e6, 2250e6),
        (2, 843.75e6, 1537.5e6),
        (3, 421.875e6, 768.75e6),
    )

    datapath = ad9152_dp()

    quick_configuration_modes = {"jesd204b": quick_configuration_modes}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize AD9152 class.

        Args:
            *args (Any): Pass through arguments
            **kwargs (Any): Pass through keyword arguments
        """
        super().__init__(*args, **kwargs)
        self.datapath = ad9152_dp()

    @property
    def interpolation(self) -> int:
        """Interpolation factor.

        Returns:
            int: interpolation factor
        """
        return self.datapath.interpolation

    @interpolation.setter
    def interpolation(self, value: int) -> None:
        """Set interpolation factor.

        Args:
            value (int): interpolation factor
        """
        self.datapath.interpolation = value
