"""Converter base meta class for all converter clocking models."""

import inspect
import math
from abc import ABCMeta, abstractmethod
from collections.abc import Iterable
from numbers import Integral, Number
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..common import core
from ..draw import Layout, Node
from ..gekko_trans import RATE_TOLERANCE, _exceeds, _is_known, gekko_translation
from ..jesd import jesd


class _ConverterClockLimit:
    """A limit of the ADC or DAC clock, as one of the rate of the link.

    The rate of the link is that clock over the decimation or the
    interpolation. Data sheets limit the clock, so
    ``sample_clock_min = _ConverterClockLimit("min")`` follows
    ``converter_clock_min`` and the factor in use. Read from the class it is
    the limit without a factor. An object can still be given a number of its
    own.
    """

    def __init__(self, which: str, link: float = math.inf) -> None:
        """Take a limit of the converter clock.

        Args:
            which (str): ``"min"`` or ``"max"``.
            link (float): For ``"max"``, highest rate the link itself takes
                in hertz, whatever the factor is.
        """
        self._limit = f"converter_clock_{which}"
        self._link = link

    def __get__(
        self, part: Optional["converter"], owner: Optional[type] = None
    ) -> Any:  # noqa: ANN401
        factor = 1
        if part is not None:
            is_a_dac = part.converter_type.lower() == "dac"
            factor = part.interpolation if is_a_dac else part.decimation
        clock = getattr(owner if part is None else part, self._limit)
        return min(clock / factor, self._link)


class converter(core, jesd, gekko_translation, metaclass=ABCMeta):
    """Converter base meta class used to enforce all converter classes.

    This class should be inherited from for all converters: ADCs, DACs,
    and transceivers.

    """

    """Nested device with multiple dependent converters. Includes MxFE and
    transceivers"""
    _nested = False

    _one_sysref = False
    """Whether the links of the part get one common SYSREF, as its model has
    it. They then take it from one place, at one rate."""

    @property
    def nested_links(self) -> List[str]:
        """Names of the attributes that hold the links of the part.

        A part with several links (an MxFE, a transceiver) keeps each one
        in an object of its own, such as ``adc`` and ``dac``.

        Returns:
            List[str]: Attribute names in the order the part lists them.
            Empty for a part that is its own link.
        """
        return list(self._nested or [])

    def _link_attributes(self) -> List[str]:
        """Names of every link of the part, those switched off included.

        Returns:
            List[str]: Attribute names, empty for a part that is its own
            link.
        """
        return list(getattr(self, "_link_names", None) or self.nested_links)

    @classmethod
    def link_parts(cls) -> Optional[List[str]]:
        """Names of the link parts, as far as the class states them.

        The same names as :attr:`nested_links`, without an object of the
        part.

        Returns:
            Optional[List[str]]: Attribute names, empty for a part that is
            its own link. ``None`` for a part whose links are known on an
            object only.
        """
        nested = inspect.getattr_static(cls, "_nested", False)
        if isinstance(nested, (list, tuple)):
            return list(nested)
        return None if nested else []

    """DSP data path of device"""
    datapath = None

    _model_settings: Tuple[str, ...] = ()
    """Settings the solver model of the part is built from. A system
    rebuilds the model when one is changed after a solve. Converter classes
    list those that are nothing else to a system, see
    ``system._settings_signatures``."""

    _states_datapath = False
    """Whether the solution has the settings of :attr:`datapath` when the
    part is its own link. For one link of a part with several it always
    has them."""

    """Show rates on drawing diagrams."""
    show_rates = True

    config: Dict = {}
    _jesd_params_to_skip = [
        "E",
        "global_index",
    ]  # Params in table not to set
    _jesd_params_to_skip_check = [
        "DualLink",
        "E",
        "decimations",
        "global_index",
    ]

    def draw_dac(
        self, clocks: Dict, lo: Layout = None, clock_chip_node: Node = None
    ) -> str:
        """Generic Draw converter DAC model.

        Args:
            clocks (Dict): Clocking configuration
            lo (Layout): Layout object to draw on
            clock_chip_node (Node): Clock chip node to add to. Defaults to None.

        Returns:
            str: Path to image file

        Raises:
            Exception: If no solution is saved
        """
        system_draw = lo is not None
        name = self.name.lower()

        if not system_draw:
            lo = Layout(f"{name} Example", theme=self.diagram_theme)
            lo.show_rates = self.show_rates
        else:
            assert isinstance(lo, Layout), "lo must be a Layout object"

        ic_node = Node(self.name)
        lo.add_node(ic_node)

        # Match exactly: an `endswith` check would also match the FPGA's
        # `{fpga.name}_{name}_ref_clk` and the converter would later
        # `lo.remove_node` it, breaking the FPGA draw.
        ref_clk_name = None
        for key in clocks.keys():
            if self._is_ref_clk(key):
                ref_clk_name = key
                break
        if ref_clk_name is None:
            raise Exception(
                f"No clock found for {name}_ref_clk\n.Options: {clocks.keys()}"
            )

        sysref_clk_name = None
        for key in clocks.keys():
            if key.lower() == f"{name.lower()}_sysref":
                sysref_clk_name = key
                break
        if sysref_clk_name is None and self._takes_sysref:
            raise Exception(
                f"No clock found for {name}_sysref\n.Options: {clocks.keys()}"
            )

        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
        else:
            to_node = lo.get_node(ref_clk_name)
            from_node = lo.get_connection(to=to_node.name)
            assert from_node, "No connection found"
            assert isinstance(from_node, list), "Connection must be a list"
            assert len(from_node) == 1, "Only one connection allowed"
            ref_in = from_node[0]["from"]
            # Remove to_node since it is not needed
            lo.remove_node(to_node.name)

        rate = clocks[ref_clk_name]

        lo.add_connection({"from": ref_in, "to": ic_node, "rate": rate})

        # Add deframer
        jesd204_deframer = Node("JESD204 Deframer", ntype="jesd204deframer")
        ic_node.add_child(jesd204_deframer)

        # Add DAC
        dac = Node("DAC", ntype="dac")
        ic_node.add_child(dac)
        ic_node.add_connection({"from": jesd204_deframer, "to": dac})

        # SYSREF
        self._draw_sysref(
            clocks, sysref_clk_name, lo, jesd204_deframer, system_draw
        )

        # WIP Add remote framer
        jesd204_framer = Node("JESD204 Framer", ntype="framer")
        lo.add_node(jesd204_framer)

        # Add connect for each lane
        for _ in range(self.L):
            lane_rate = self.bit_clock
            lo.add_connection(
                {
                    "from": jesd204_framer,
                    "to": jesd204_deframer,
                    "rate": lane_rate,
                }
            )

        if not system_draw:
            return lo.draw()

    def draw_adc(
        self, clocks: Dict, lo: Layout = None, clock_chip_node: Node = None
    ) -> str:
        """Generic Draw converter ADC model.

        Args:
            clocks (Dict): Clocking configuration
            lo (Layout): Layout object to draw on
            clock_chip_node (Node): Clock chip node to add to. Defaults to None.

        Returns:
            str: Path to image file

        Raises:
            Exception: If no solution is saved
        """
        system_draw = lo is not None
        name = self.name.lower()

        if not system_draw:
            lo = Layout(f"{name} Example", theme=self.diagram_theme)
            lo.show_rates = self.show_rates
        else:
            assert isinstance(lo, Layout), "lo must be a Layout object"

        ic_node = Node(self.name)
        lo.add_node(ic_node)

        # Match exactly — see DAC draw above for rationale.
        ref_clk_name = None
        for key in clocks.keys():
            if self._is_ref_clk(key):
                ref_clk_name = key
                break
        if ref_clk_name is None:
            raise Exception(
                f"No clock found for {name}_ref_clk\n.Options: {clocks.keys()}"
            )

        sysref_clk_name = None
        for key in clocks.keys():
            if key.lower() == f"{name.lower()}_sysref":
                sysref_clk_name = key
                break
        if sysref_clk_name is None and self._takes_sysref:
            raise Exception(
                f"No clock found for {name}_sysref\n.Options: {clocks.keys()}"
            )

        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
        else:
            to_node = lo.get_node(ref_clk_name)
            from_node = lo.get_connection(to=to_node.name)
            assert from_node, "No connection found"
            assert isinstance(from_node, list), "Connection must be a list"
            assert len(from_node) == 1, "Only one connection allowed"
            ref_in = from_node[0]["from"]
            # Remove to_node since it is not needed
            lo.remove_node(to_node.name)

        rate = clocks[ref_clk_name]

        lo.add_connection({"from": ref_in, "to": ic_node, "rate": rate})

        # Add ADC
        adc = Node("ADC", ntype="adc")
        ic_node.add_child(adc)

        # Add framer
        jesd204_framer = Node("JESD204 Framer", ntype="jesd204framer")
        ic_node.add_child(jesd204_framer)
        ic_node.add_connection({"from": adc, "to": jesd204_framer})

        # SYSREF
        self._draw_sysref(
            clocks, sysref_clk_name, lo, jesd204_framer, system_draw
        )

        # WIP Add remote deframer
        jesd204_deframer = Node("JESD204 Deframer", ntype="deframer")
        lo.add_node(jesd204_deframer)

        # Add connect for each lane
        for _ in range(self.L):
            lane_rate = self.bit_clock
            lo.add_connection(
                {
                    "from": jesd204_framer,
                    "to": jesd204_deframer,
                    "rate": lane_rate,
                }
            )

        if not system_draw:
            return lo.draw()

    def draw(
        self, clocks: Dict, lo: Layout = None, clock_chip_node: Node = None
    ) -> str:
        """Generic Draw converter model.

        Args:
            clocks (Dict): Clocking configuration
            lo (Layout): Layout object to draw on
            clock_chip_node (Node): Clock chip node to add to. Defaults to None.

        Returns:
            str: Path to image file

        Raises:
            Exception: If no solution is saved
        """
        if self.converter_type.lower() == "adc":
            return self.draw_adc(clocks, lo, clock_chip_node)
        elif self.converter_type.lower() == "dac":
            return self.draw_dac(clocks, lo, clock_chip_node)
        else:
            raise Exception("Unknown converter type")

    def validate_config(self) -> None:
        """Validate device configuration including JESD and clocks.

        This check only is for static configuration that does not include
        variables which are solved.
        """
        self._check_valid_jesd_mode()
        self._check_valid_internal_configuration()  # type: ignore
        self.validate_clocks()

    def _check_settings_of_the_mode(self) -> None:
        """Check the settings that a JESD mode rules out at any rate.

        A search over the modes leaves out one that this refuses. A part
        whose data sheet lists other settings by mode overrides it.

        Raises:
            ValueError: The mode doesn't go with a setting.
        """
        return

    def set_quick_configuration_mode(
        self, mode: Union[str, int], jesd_class: str = "jesd204b"
    ) -> None:
        """Set JESD configuration based on preset mode table.

        Args:
            mode (str): Integer of desired mode.
            jesd_class (str): JESD class to use. Default is jesd204b.

        Raises:
            Exception: Invalid mode selected
        """
        self._last_config = None
        smode = str(mode)
        if jesd_class not in self.available_jesd_modes:
            raise Exception(
                f"{jesd_class} not available for JESD class for {self.name}"
            )

        if smode not in self.quick_configuration_modes[jesd_class].keys():
            raise Exception(
                f"Mode {smode} not among configurations for {jesd_class}"
            )

        self.jesd_class = jesd_class

        cfg = self.quick_configuration_modes[jesd_class][smode]
        for jparam in cfg:
            if jparam in self._jesd_params_to_skip:
                continue
            setattr(self, jparam, cfg[jparam])

    def _check_valid_jesd_mode(self) -> str:
        """Verify current JESD configuration for part is valid.

        Raises:
            Exception: Invalid JESD configuration

        Returns:
            str: Current JESD mode
        """
        # Check to make sure JESD clocks in range
        self._check_jesd_config()
        return self._mode_of_the_framing()

    def _mode_of_the_framing(self) -> str:
        """Find the JESD mode by its parameters, whatever the rates are.

        Raises:
            Exception: The parameters are those of no mode of the part

        Returns:
            str: Current JESD mode
        """
        # Pull current mode
        k = next(iter(self.quick_configuration_modes[self.jesd_class]))
        attrs = self.quick_configuration_modes[self.jesd_class][k].keys()

        current_config = {}
        for attr in attrs:
            if attr in self._jesd_params_to_skip_check:
                continue
            current_config[attr] = getattr(self, attr)

        # Check mode in supported modes
        for mode in self.quick_configuration_modes[self.jesd_class].keys():
            cmode = self.quick_configuration_modes[self.jesd_class][mode].copy()
            for k in self._jesd_params_to_skip_check:
                if hasattr(cmode, k) or k in cmode:
                    del cmode[k]
                if hasattr(current_config, k) or k in current_config:
                    del current_config[k]
            if current_config == cmode:
                return mode
        raise Exception(
            f"Invalid JESD configuration for {self.name}\n{current_config}"
        )

    def get_current_jesd_mode_settings(self) -> Dict:
        """Get current JESD mode settings.

        Returns:
            Dict: Every setting ``set_quick_configuration_mode`` sets, also
            those the mode check skips, so that a caller can restore the
            converter with them.
        """
        k = next(iter(self.quick_configuration_modes[self.jesd_class]))
        attrs = self.quick_configuration_modes[self.jesd_class][k].keys()
        return {
            attr: getattr(self, attr)
            for attr in attrs
            if attr not in self._jesd_params_to_skip and hasattr(self, attr)
        }

    @property
    @abstractmethod
    def converter_type(self) -> str:
        """Type of converter. ADC or DAC.

        Returns:
            str: Type of converter
        """
        raise NotImplementedError

    @property
    @abstractmethod
    def clocking_option_available(self) -> List[str]:
        """Supported clocking modes.

        Returns:
            List: List of string of clocking modes
        """
        raise NotImplementedError  # pragma: no cover

    _clocking_option = "direct"

    @property
    def clocking_option(self) -> str:
        """Get clocking mode for device.

        Returns:
            str: Clocking mode for device (integrated_pll, direct)
        """
        return self._clocking_option

    @clocking_option.setter
    def clocking_option(self, value: str) -> None:
        """Set clocking mode for device.

        Args:
            value (str): Clocking mode for device (integrated_pll, direct)

        Raises:
            Exception: clocking_option not supported by device
        """
        if value not in self.clocking_option_available:
            raise Exception("clocking_option not available for device")
        self._clocking_option = value

    sysref_source_available = ("clock", "fabric", "none")
    """Values :attr:`sysref_source` takes."""

    _sysref_source = "clock"

    @property
    def sysref_source(self) -> str:
        """Where the link gets its SYSREF from.

        ``"clock"``, the default, is a JESD204 subclass 1 link: SYSREF
        comes from the clock chip, or from the SYSREF PLL the converter is
        attached to, at a rate that divides the LMFC or LEMC of the link.
        ``"fabric"`` is a subclass 1 link whose SYSREF the FPGA makes, with
        a counter on the device clock of the link
        (``fpga.sysref_period``). The clock chip is not asked for it, and
        the FPGA configuration of the link has its rate.
        ``"none"`` is a subclass 0 link: it asks for no SYSREF, so there
        is no ``<link>_sysref`` clock and no rule on its rate.

        A part with several links, such as an MxFE or a transceiver, has
        one setting per link: ``converter.adc.sysref_source``.

        Returns:
            str: ``"clock"``, ``"fabric"`` or ``"none"``.
        """
        self._check_is_a_link("sysref_source")
        return self._sysref_source

    @sysref_source.setter
    def sysref_source(self, value: str) -> None:
        """Set where the link gets its SYSREF from.

        Args:
            value (str): ``"clock"``, ``"fabric"`` or ``"none"``.

        Raises:
            ValueError: Any other value.
        """
        self._check_is_a_link("sysref_source")
        if value not in self.sysref_source_available:
            raise ValueError(
                f"sysref_source must be one of "
                f"{', '.join(map(repr, self.sysref_source_available))}, "
                f"got {value!r}"
            )
        self._sysref_source = value

    @property
    def _takes_sysref(self) -> bool:
        """Whether this link asks the clock chip or a PLL for SYSREF."""
        return self.sysref_source == "clock"

    _instances = 1

    @property
    def instances(self) -> int:
        """How many identical chips share the FPGA links of the converter.

        With two ADRV9009 on one FPGA (AD-FMCOMMS8-EBZ) the HDL design has
        one JESD204 link per direction, over the lanes of both chips. The
        same goes for the two sides of an AD9084, which have a link each.
        ``M`` and ``L`` of the FPGA link are then those of one chip times
        this number. All that is a ratio of the two is that of one chip:
        ``F``, ``S``, ``K``, the lane rate, the LMFC, and the samples per
        clock of the transport layer.

        The settings of the converter are those of one chip, and so is its
        part of a solution. The totals are in the FPGA part
        (``config["fpga_<link>"]["jesd"]``) when there is more than one
        chip.

        A part with several links, such as an MxFE or a transceiver, has
        one number for all of them: ``converter.instances``. Its links
        report the same number, and refuse another one when the system is
        solved.

        The system still asks for one clock of each kind. Not modelled:
        the clock chip outputs of the other chips, a difference in the
        settings of the chips, and their synchronisation.

        Returns:
            int: Number of chips, 1 by default.
        """
        return self._instances

    @instances.setter
    def instances(self, value: int) -> None:
        """Set how many identical chips share the FPGA links.

        Args:
            value (int): Number of chips.

        Raises:
            ValueError: Not a whole number of 1 or more.
        """
        if (
            isinstance(value, bool)
            or not isinstance(value, Integral)
            or value < 1
        ):
            raise ValueError(
                "instances is the number of identical chips on one FPGA"
                f" link, a whole number of 1 or more, got {value!r}"
            )
        self._instances = int(value)
        for name in self._link_attributes():
            getattr(self, name).instances = value

    def _check_instances(self) -> None:
        """Check that every link of the part has the number of the part.

        Raises:
            ValueError: ``instances`` was set on a link of the part, or a
                link was replaced after it was set on the part.
        """
        for name in self._link_attributes():
            count = getattr(self, name).instances
            if count != self.instances:
                raise ValueError(
                    f"{name}.instances is {count} and that of the"
                    f" {self.name} is {self.instances}. The chips share"
                    " every link of the part, so there is one number: set"
                    " instances on the converter itself"
                )

    _variable_scope = ""
    """Prefix of the names of the solver variables of this part. The system
    sets it on every part and link each time it builds the model: the name
    of the part in a system with several converters, empty otherwise."""

    def _variable_name(self, name: str) -> str:
        """Name of a solver variable of this part, unique in the system.

        Every variable a converter model names has to get its name here.
        The solver has one namespace for all parts of a system, so the
        same name in two of them is an error (``already exists in model``)
        or, worse, the value of the other part.

        Args:
            name (str): Name of the variable within the part.

        Returns:
            str: The name itself for a part alone or the only converter
            of a system, ``<converter name>.<name>`` in a system with
            several converters.
        """
        if not self._variable_scope:
            return name
        return f"{self._variable_scope}.{name}"

    _sysref_max_hz: Optional[int] = None
    """Highest SYSREF the part takes, in hertz. None where the model states
    no limit. The SYSREF generator of a clock chip is held to it. Channel
    dividers reach 256 to 4094 and often make no rate that low, so a system
    with one above the limit is solved, with a warning that names both."""

    _generator_sysref_max: Optional[int] = None
    """Lowest limit of the links on the generator that makes the SYSREF of
    this one. The system sets it with :attr:`_sysref_from_generator`: one
    generator has one rate."""

    _sysref_from_generator = False
    """A clock chip makes the SYSREF of this link with a generator. The
    system sets it on every link each time it builds the model."""

    _generator_lmfc_divisors = range(1, 1025)
    """Divisors of the LMFC a link offers a SYSREF generator, see
    :meth:`_offered_sysref_ratios`."""

    _sysref_ratios: Tuple[int, ...] = tuple(range(1, 21))
    """Ratios of LMFC (LEMC) over SYSREF the class of a part offers a
    channel divider, see :attr:`sysref_ratios`."""

    _set_sysref_ratios: Optional[Tuple[int, ...]] = None
    """What :attr:`sysref_ratios` was set to, None for the default."""

    @property
    def sysref_ratios(self) -> Tuple[int, ...]:
        """Ratios of LMFC (LEMC) over SYSREF the solver can choose from.

        A link accepts a SYSREF at its LMFC over any whole number. Each part
        offers some of them, and nothing prefers one: the solver returns
        what fits the clock chip. Set another list for a rate that is not
        among them, or one number for one rate.

        Without a value of its own a link offers the list of its part to
        the channel dividers of a clock chip, and every whole number to the
        SYSREF generator of an AD9528, which takes the highest rate, and to
        a ``fixed_clock``. A list that is set holds for all of them. None
        takes it back. The setting has no part in a SYSREF the FPGA makes.

        A part with several links, such as an MxFE or a transceiver, has
        one setting per link: ``converter.adc.sysref_ratios``.

        Returns:
            Tuple[int, ...]: The ratios, lowest first.
        """
        self._check_is_a_link("sysref_ratios")
        if self._set_sysref_ratios is not None:
            return self._set_sysref_ratios
        return self._sysref_ratios

    @sysref_ratios.setter
    def sysref_ratios(self, value: Union[int, Sequence[int], None]) -> None:
        """Set the ratios of LMFC (LEMC) over SYSREF to choose from.

        Args:
            value (int, Sequence[int], None): Whole numbers of 1 or more,
                or None for the default.

        Raises:
            ValueError: No number, or one that is not a whole number of 1
                or more.
        """
        self._check_is_a_link("sysref_ratios")
        if value is None:
            self._set_sysref_ratios = None
            return
        ratios = (
            [value]
            if isinstance(value, (Number, str, bytes))
            or not isinstance(value, Iterable)
            else list(value)
        )
        if not ratios or any(
            isinstance(ratio, bool)
            or not isinstance(ratio, Integral)
            or ratio < 1
            for ratio in ratios
        ):
            raise ValueError(
                "sysref_ratios takes whole numbers of 1 or more, LMFC over"
                f" SYSREF, got {value!r}"
            )
        self._set_sysref_ratios = tuple(sorted({int(r) for r in ratios}))

    def _takes_sysref_ratio(self, ratio: float) -> bool:
        """Say whether :attr:`sysref_ratios` allows a ratio, if it was set.

        Args:
            ratio (float): LMFC over SYSREF.

        Returns:
            bool: False for a ratio that is not in the list that was set.
        """
        return self._set_sysref_ratios is None or any(
            math.isclose(ratio, offered, rel_tol=RATE_TOLERANCE)
            for offered in self._set_sysref_ratios
        )

    def _offered_sysref_ratios(self) -> List[int]:
        """Ratios of LMFC over SYSREF for the source this link has.

        A generator divides the reference of the chip, so the ratio is what
        the two rates leave: with a sample clock of reference * N2 / (R1 *
        D), 2 * N2 at most. N2 of the AD9528 has 8 bits, so 1024 values hold
        every ratio it can need, and every one a model offers. Where a part
        limits SYSREF they start at the first one within the limit. In a
        rate search the LMFC is not known here, and the system writes the
        limit into the model.

        Returns:
            List[int]: 1024 whole numbers in a row for the SYSREF of a
            generator, from 1 on without a limit, and those of
            :attr:`sysref_ratios` for any other and where it was set.

        Raises:
            ValueError: None of the ratios that were set keeps SYSREF
                within the limit of the links on the generator.
        """
        if not self._sysref_from_generator:
            return list(self.sysref_ratios)
        limit, lmfc = self._generator_sysref_max, self.multiframe_clock
        limited = limit is not None and _is_known(lmfc)
        if self._set_sysref_ratios is None:
            above = 0
            if limited:
                first = math.ceil(lmfc / limit * (1 - RATE_TOLERANCE))
                above = max(1, first) - 1
            return [above + n for n in self._generator_lmfc_divisors]
        within = [
            ratio
            for ratio in self._set_sysref_ratios
            if not limited or not _exceeds(lmfc / ratio, limit)
        ]
        if not within:
            raise ValueError(
                f"sysref_ratios of the {self.name} is"
                f" {[*self._set_sysref_ratios]}, and its LMFC of {lmfc} Hz"
                f" over none of them is within the {limit} Hz that the links"
                " on this SYSREF can take"
            )
        return within

    def _lmfc_divisors(self) -> List[int]:
        """Values of the solver variable :meth:`_lmfc_ratio` takes.

        Returns:
            List[int]: The ratios of :meth:`_offered_sysref_ratios`, or
            their roots where all of them are square.
        """
        ratios = self._offered_sysref_ratios()
        if self._are_squares(ratios):
            return [math.isqrt(ratio) for ratio in ratios]
        return ratios

    def _lmfc_ratio(self, divisor: Any) -> Any:  # noqa: ANN401
        """LMFC over SYSREF, from the variable that has :meth:`_lmfc_divisors`.

        Nothing prefers one SYSREF, so the solver returns the first it comes
        to. Square numbers are the default of several parts, and as the
        product of one variable they are found as they always were.

        Args:
            divisor (Any): The variable.

        Returns:
            Any: The variable, or its square where it holds the roots.
        """
        if self._are_squares(self._offered_sysref_ratios()):
            return divisor * divisor
        return divisor

    def _whole_sysrefs(self) -> List[float]:
        """List the SYSREF rates in whole hertz, for GEKKO.

        Returns:
            List[float]: LMFC over each of the ratios that leaves none over.

        Raises:
            ValueError: No ratio does.
        """
        rates = [
            self.multiframe_clock / ratio
            for ratio in self._offered_sysref_ratios()
        ]
        rates = [rate for rate in rates if rate == int(rate)]
        if not rates:
            raise ValueError(
                f"The LMFC of the {self.name}, {self.multiframe_clock} Hz,"
                f" over none of its sysref_ratios {[*self.sysref_ratios]} is"
                " a whole number of hertz, which GEKKO needs"
            )
        return rates

    @staticmethod
    def _are_squares(ratios: List[int]) -> bool:
        return all(math.isqrt(ratio) ** 2 == ratio for ratio in ratios)

    def _check_is_a_link(self, setting: str) -> None:
        """Refuse a setting of a link on a part that holds several.

        The value would be kept on the part, where no link reads it.

        Args:
            setting: Name of the setting.

        Raises:
            AttributeError: The part has links of its own. The message
                names them.
        """
        if type(self).link_parts() == []:
            return
        names = self._link_attributes()
        raise AttributeError(
            f"{self.name} has several links and each has its own {setting}: "
            + ", ".join(f"{name}.{setting}" for name in names)
        )

    def _is_ref_clk(self, clock_name: str) -> bool:
        """Tell whether a clock is the device clock of this converter.

        Args:
            clock_name (str): Name of a clock in a solution.

        Returns:
            bool: True for the output of the clock chip, and for that of
            an inline PLL or a clock from outside.
        """
        name = f"{self.name.lower()}_ref_clk"
        return clock_name.lower() in (name, f"{name}_from_ext_pll")

    def _draw_sysref(
        self,
        clocks: Dict,
        clock_name: Optional[str],
        lo: Layout,
        jesd_node: Node,
        system_draw: bool,
    ) -> None:
        """Connect SYSREF to the framer or deframer of the converter.

        Draws nothing for a link that takes no SYSREF, or takes it from
        the FPGA, whose drawing connects it.

        Args:
            clocks (Dict): Clocking configuration, rates by clock name.
            clock_name (Optional[str]): Name SYSREF has in ``clocks``.
            lo (Layout): Layout object to draw on.
            jesd_node (Node): Framer or deframer of the converter.
            system_draw (bool): The layout already holds the clock chip.
                Its node for the clock is replaced by the connection.
        """
        if not self._takes_sysref:
            return
        if not system_draw:
            sysref_in = Node("SYSREF_IN", ntype="input")
        else:
            to_node = lo.get_node(clock_name)
            from_node = lo.get_connection(to=to_node.name)
            assert from_node, "No connection found"
            assert isinstance(from_node, list), "Connection must be a list"
            assert len(from_node) == 1, "Only one connection allowed"
            sysref_in = from_node[0]["from"]
            # Remove to_node since it is not needed
            lo.remove_node(to_node.name)

        lo.add_connection(
            {
                "from": sysref_in,
                "to": jesd_node,
                "rate": clocks[clock_name],
            }
        )

    @property
    @abstractmethod
    def quick_configuration_modes(self) -> Dict:
        """Supported JESD mode table.

        Returns:
            Dict: Dictionary of supported modes
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def _check_valid_internal_configuration(self) -> None:
        """Check current device mode is valid."""
        raise NotImplementedError  # pragma: no cover

    @property
    @abstractmethod
    def converter_clock_min(self) -> Union[int, float]:
        """Minimum rate of data converter.

        Returns:
            Union[int, float]: converter min rate
        """
        raise NotImplementedError  # pragma: no cover

    @property
    @abstractmethod
    def converter_clock_max(self) -> Union[int, float]:
        """Maximum rate of data converter.

        Returns:
            Union[int, float]: converter max rate
        """
        raise NotImplementedError  # pragma: no cover

    @property
    @abstractmethod
    def name(self) -> str:
        """Name of supported by device.

        Must be a string

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def device_clock_available(self) -> Union[List[int], None]:
        """Allowable K settings for device.

        Must be a list ints

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def device_clock_ranges(self) -> Any:
        """Allowable ranges for device clocks based on config.

        This is only used for brute-force implementations and not solver based

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def get_required_clocks(self) -> List:
        """Get the clocks the part requires.

        The device clock first, then the SYSREF of each link in the order
        of ``nested_links``. The place of a link whose ``sysref_source``
        is ``"none"`` holds ``None``.

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def get_required_clock_names(self) -> List[str]:
        """Generate list of required clock names.

        This is a list of strings

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    @abstractmethod
    def get_config(self, solution=None) -> Dict:
        """Extract configuration from solver solution.

        Return dictionary of clocking config for converter

        Raises:
            NotImplementedError: If child classes do not implement method/property
        """
        raise NotImplementedError  # pragma: no cover

    def _get_converters(self) -> Union["converter", List["converter"]]:
        return self

    def __str__(self) -> str:
        """Get string description of converter object.

        Returns:
            str: Description string
        """
        return f"{self.name} data converter model"
