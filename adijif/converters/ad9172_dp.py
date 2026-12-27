"""AD9172 Data Path Description Class."""

from typing import Any, Dict


class ad9172_dp:
    """AD9172 data path: channel datapaths into a main datapath.

    A sample of the link goes through one interpolation stage per channel, the
    summing node of the channels, and the main interpolation stage of the DAC.
    A stage with an interpolation of 1 is bypassed. Every channel in use has
    the same interpolation.
    """

    # Table 34 of the data sheet, Rev. C, registers 0x111[3:0] and [7:4]
    channel_interpolations_available = [1, 2, 3, 4, 6, 8]
    channel_interpolation = 4
    main_interpolations_available = [1, 2, 4, 6, 8, 12]
    main_interpolation = 8

    __isfrozen = False

    def __init__(self) -> None:
        """Initialize the AD9172 datapath."""
        self.__isfrozen = True

    def __setattr__(self, key: str, value: Any) -> None:  # noqa: ANN401
        """Set attribute intercept.

        Only allow setting of attributes that already exist.

        Args:
            key (str): attribute name
            value (Any): attribute value

        Raises:
            TypeError: The attribute does not exist, or its stage does not
                have the interpolation.
        """
        if self.__isfrozen and not hasattr(self, key):
            raise TypeError("Property %r does not exist" % key)
        available = getattr(self, f"{key}s_available", None)
        if available is not None and (
            isinstance(value, bool) or value not in available
        ):
            raise TypeError(f"{key} must be one of {available}, got {value!r}")
        object.__setattr__(self, key, value)

    def get_config(self) -> Dict:
        """Get the datapath configuration for the AD9172.

        Returns:
            Dict: Interpolation of both stages
        """
        return {
            "channel_interpolation": self.channel_interpolation,
            "main_interpolation": self.main_interpolation,
        }

    @property
    def interpolation_overall(self) -> int:
        """Overall interpolation factor.

        Returns:
            int: Channel times main interpolation
        """
        return self.channel_interpolation * self.main_interpolation
