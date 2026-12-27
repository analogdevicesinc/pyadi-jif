"""FPGA parent metaclass to maintain consistency for all FPGA classes."""

from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Optional, Tuple, Union

from adijif.common import core
from adijif.converters.converter import converter as conv
from adijif.gekko_trans import gekko_translation
from adijif.solvers import CpoSolveResult


def _freeze_setting(value: Any, selection: bool = False) -> Any:
    """Copy a setting into a value that can be compared later.

    Lists and dicts are copied, so a later change in place is seen. A dict
    becomes a set of its entries: neither the order they were added in nor
    the address of a key has a part in it, so the copy of a frozen dict
    still equals what the copied setting freezes to. A converter object
    used as key is compared by identity: another object of the same part
    is another link.

    Args:
        value (Any): Value of a setting: a scalar, a list or tuple, or a
            dict keyed by converter objects.
        selection (bool): The setting is a selection: one item, or a list
            of items of which the order says nothing. One item is then
            frozen as a list of one, and a list in sorted order. A
            repeated item still counts; None stays None.

    Returns:
        Any: The scalar itself, nested tuples for a list or tuple, a
        frozenset of (key, value) pairs for a dict.
    """
    if isinstance(value, dict):
        return frozenset(
            (key, _freeze_setting(item, selection))
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        items = tuple(_freeze_setting(item) for item in value)
        if selection:
            items = tuple(sorted(items, key=repr))
        return items
    if selection and value is not None:
        return (value,)
    return value


class fpga(core, gekko_translation, metaclass=ABCMeta):
    """Parent metaclass for all FPGA classes."""

    requires_separate_link_layer_out_clock: bool = False
    """Generate another clock for link layer output.
    This is used when the GEARBOX is enabled in HDL within link layer core.
    """

    _model_settings: Tuple[str, ...] = ()
    """Names of the attributes that are read while the solver model is
    built. FPGA classes list theirs; see :meth:`_configuration_signature`."""

    def _configuration_signature(
        self, links: Optional[List[conv]] = None
    ) -> tuple:
        """Snapshot of the settings the solver model is built from.

        The system compares it on every solve and rebuilds the model when
        it differs from the one of the solve before, so that a setting
        changed between two solves is applied and checked. Two snapshots
        are meant to be equal when the build makes the same model from
        both, whatever form a setting was given in.

        Args:
            links (List[conv]): Converter object of every link of the
                system, in the order the model is built in. With them a
                setting given per converter is read as the build reads
                it. Signatures taken with and without links do not
                compare.

        Returns:
            tuple: Name and value of every attribute in ``_model_settings``.
        """
        return tuple(
            (name, self._freeze_model_setting(name, links))
            for name in self._model_settings
        )

    def _freeze_model_setting(
        self, name: str, links: Optional[List[conv]] = None
    ) -> Any:
        """Freeze one setting for :meth:`_configuration_signature`.

        FPGA classes override this for the settings whose forms they know.

        Args:
            name (str): Name of the setting (attribute of this object).
            links (List[conv]): Converter object of every link of the
                system, when known.

        Returns:
            Any: Value that compares equal to that of an equal setting.
        """
        return _freeze_setting(getattr(self, name))

    def _check_link_settings(self, links: List[conv]) -> None:
        """Check the per-converter settings against the links of a system.

        Called by the system before the model is built. FPGA classes with
        settings keyed by converter override it; there are none here.

        Args:
            links (List[conv]): Converter object of every link of the
                system, the sub-converters of a part with several links.
        """

    @abstractmethod
    def determine_cpll(self, bit_clock: int, fpga_ref_clock: int) -> Dict:
        """Try to use CPLL for clocking.

        This method is only used in brute-force classes

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def determine_qpll(self, bit_clock: int, fpga_ref_clock: int) -> Dict:
        """Try to use QPLL for clocking.

        This method is only used in brute-force classes

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def get_config(  # type: ignore
        self,
        converter: conv,
        fpga_ref: Union[float, int],
        solution: Optional[CpoSolveResult] = None,
    ) -> Union[List[Dict], Dict]:
        """Extract clocking configuration from solutions.

        Args:
            converter (conv): Converter object connected to FPGA who config is
                collected
            fpga_ref (int or float): Reference clock generated for FPGA for specific
                converter
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Raises:
            NotImplementedError: Method not implemented
        """
        raise NotImplementedError  # pragma: no cover
