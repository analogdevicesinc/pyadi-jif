"""FPGA parent metaclass to maintain consistency for all FPGA classes."""

from abc import ABCMeta, abstractmethod
from typing import Any, Dict, List, Optional, Tuple, Union

from adijif.common import _freeze_setting, core
from adijif.converters.converter import converter as conv
from adijif.gekko_trans import gekko_translation
from adijif.solvers import CpoSolveResult


def fpga_link_size(fpga_config: Dict, jesd_config: Dict) -> Dict[str, int]:
    """Get the converters and lanes of a solved link as the FPGA has it.

    Several identical chips share one FPGA link (``converter.instances``),
    and the ``jesd_<link>`` section of a solution describes the link of one
    of them.

    Args:
        fpga_config (Dict): The ``fpga_<link>`` section of a solution.
        jesd_config (Dict): The ``jesd_<link>`` section of the solution.

    Returns:
        Dict[str, int]: ``instances``, the number of chips, and ``M`` and
        ``L`` over all of them. Those of the link itself when the FPGA
        section states none: then there is one chip.
    """
    if "jesd" in fpga_config:
        return dict(fpga_config["jesd"])
    size = {
        key: int(jesd_config[key]) for key in ("M", "L") if key in jesd_config
    }
    return {"instances": 1, **size}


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

    makes_sysref = False
    """Whether the class models SYSREF made in the FPGA, for the links whose
    ``sysref_source`` is ``"fabric"``."""

    def _check_one_sysref(
        self, part: str, links: List[Tuple[str, conv]]
    ) -> None:
        """Check the SYSREF of links that have to get the same one.

        Called by the system for a part with one SYSREF, when the FPGA makes
        it for its links. FPGA classes with a counter per link override it.

        Args:
            part (str): Name of the part.
            links (List[Tuple[str, conv]]): Name and converter object of
                every link of the part that takes the SYSREF.
        """

    request_sysref: bool = False
    """Ask for an output with SYSREF for the FPGA, ``<fpga name>_sysref``.
    Its rate is the SYSREF of every link that takes one, so they all get one
    rate. The SYSREF PLL the FPGA is attached to (``add_pll_sysref``) makes
    it, or else the clock chip. Off by default: a solution then has the
    SYSREF of the converters only, also where the board wires one to the
    FPGA."""

    def _takes_device_clock(self, converter: conv) -> bool:
        """Say whether a link can take its device clock from the clock chip.

        The system asks the clock chip for that clock only when it can.
        FPGA classes with other sources for it override this.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            bool: True, the only source an FPGA class has by default.
        """
        return True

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
