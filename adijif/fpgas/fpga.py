"""FPGA parent metaclass to maintain consistency for all FPGA classes."""

from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Optional, Tuple, Union

from adijif.common import core
from adijif.converters.converter import converter as conv
from adijif.gekko_trans import gekko_translation
from adijif.solvers import CpoSolveResult


def _freeze_setting(value: Any) -> Any:
    """Copy a setting into a value that can be compared later.

    Lists and dicts are copied, so a later change in place is seen. The
    entries of a dict are put in an order that does not depend on the
    order they were added in. A converter object used as key is compared
    by identity: another object of the same part is another link.

    Args:
        value (Any): Value of a setting: a scalar, a list or tuple, or a
            dict keyed by converter objects.

    Returns:
        Any: The scalar itself, or nested tuples for a list, tuple or dict.
    """
    if isinstance(value, dict):
        entries = sorted(
            value.items(),
            key=lambda item: (
                (0, str(id(item[0])))
                if isinstance(item[0], conv)
                else (1, repr(item[0]))
            ),
        )
        return tuple((key, _freeze_setting(item)) for key, item in entries)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_setting(item) for item in value)
    return value


class fpga(core, gekko_translation, metaclass=ABCMeta):
    """Parent metaclass for all FPGA classes."""

    """Generate another clock for link layer output.
    This is used when the GEARBOX is enabled in HDL within link layer core.
    """
    requires_separate_link_layer_out_clock: bool = False

    _model_settings: Tuple[str, ...] = ()
    """Names of the attributes that are read while the solver model is
    built. FPGA classes list theirs; see :meth:`_configuration_signature`."""

    def _configuration_signature(self) -> tuple:
        """Snapshot of the settings the solver model is built from.

        The system compares it on every solve and rebuilds the model when
        it differs from the one of the solve before, so that a setting
        changed between two solves is applied and checked.

        Returns:
            tuple: Name and value of every attribute in ``_model_settings``.
        """
        return tuple(
            (name, _freeze_setting(getattr(self, name)))
            for name in self._model_settings
        )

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
