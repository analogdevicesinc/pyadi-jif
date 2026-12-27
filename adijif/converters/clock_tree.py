"""Clock tree settings of the converters that state their dividers."""

from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Optional, Tuple, Union

Limits = Tuple[Union[int, float], Union[int, float]]


def divider(name: str, text: str) -> property:
    """Make the setting of one divider of the clock tree of a part.

    The solver chooses from what it holds: one value, or a list of them. A
    new part has every value of ``<name>_available``.

    Args:
        name (str): Name of the divider.
        text (str): What the divider does, for the documentation.

    Returns:
        property: The setting.
    """

    def get(self: Any) -> Union[int, List[int]]:  # noqa: ANN401
        value = getattr(self, f"_{name}")
        if value is None:
            return [*getattr(self, f"{name}_available")]
        return [*value] if isinstance(value, list) else value

    def put(self: Any, value: Union[int, List[int], None]) -> None:  # noqa: ANN401
        if self._side_of:
            raise ValueError(
                f"{name} of the {self.name} has no effect on a combined part: "
                f"its ADCs and DACs have one clock tree. Set {name} on the "
                f"{self._side_of} itself, as in sys.converter.{name}"
            )
        if value is not None:
            self._check_in_range(
                value, getattr(self, f"{name}_available"), name
            )
        if isinstance(value, list):
            if not value:
                raise ValueError(f"{name} takes a divider or a list of them")
            value = [*value]
        setattr(self, f"_{name}", value)

    return property(get, put, doc=text)


class clock_tree(metaclass=ABCMeta):
    """Part whose DAC clock comes from its on-chip PLL or from outside.

    The part makes its settings with :func:`divider` and lists them in
    ``_divider_settings``. What it says of its clocks here is what
    :func:`adijif.sys.verification.check_converter_clock_tree` works out again
    after a solve.
    """

    _side_of: Union[str, None] = None
    """Class of the combined part this one is the adc or the dac of."""

    _divider_settings: Tuple[str, ...] = ()
    """Names of the dividers of the clock tree."""

    def _choices(self, name: str) -> List[int]:
        """Get the values a divider can have, as a list the solver can sort.

        Args:
            name (str): Name of the divider.

        Returns:
            List[int]: The values, one for a divider that is set.
        """
        value = getattr(self, name)
        return [*value] if isinstance(value, list) else [value]

    def _clock_dividers(self) -> Dict[str, List[int]]:
        """Get the values the settings of the clock tree leave.

        Returns:
            Dict[str, List[int]]: Values by the name of the divider.
        """
        return {name: self._choices(name) for name in self._divider_settings}

    def _receiver(self) -> Optional[Any]:  # noqa: ANN401
        """Get the side that has the ADCs.

        Returns:
            Optional[Any]: The part itself, its adc, or None for a
            transmitter.
        """
        return getattr(self, "adc", None)

    @abstractmethod
    def _dac_clock_limits(self) -> Limits:
        """Get the limits of the DAC clock, the output of the on-chip PLL.

        Returns:
            Limits: Lowest and highest rate in hertz.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    @abstractmethod
    def _dac_clock_of(self, section: Dict) -> Union[int, float]:
        """Work out the DAC clock a solution stands for.

        Args:
            section (Dict): Configuration of the part, from get_config.

        Returns:
            Union[int, float]: Rate in hertz the converters of the part
            need.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError

    @abstractmethod
    def _on_chip_pll_rules(
        self,
        pll: Dict[str, int],
        dac_clock: Union[int, float],
        reference: Union[int, float],
    ) -> Tuple[Union[int, float], str, List[Tuple[str, float, Limits]]]:
        """Work out what the dividers of the on-chip PLL ask for.

        Args:
            pll (Dict[str, int]): Dividers by name, the ``pll_config`` of a
                solution.
            dac_clock (int, float): Rate of the DAC clock in hertz.
            reference (int, float): Rate of the device clock in hertz.

        Returns:
            Tuple[Union[int, float], str, List[Tuple[str, float, Limits]]]:
            Device clock in hertz the dividers need for the DAC clock, the
            equation behind it, and the name, rate and limits of each clock
            inside the PLL.

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError
