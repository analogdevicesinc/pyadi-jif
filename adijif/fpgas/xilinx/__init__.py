"""Xilinx FPGA clocking model."""

from fractions import Fraction
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from docplex.cp.modeler import if_then

from ...common import _freeze_setting
from ...converters.converter import converter as conv
from ...gekko_trans import _exceeds, _is_known
from ...solvers import (
    CpoIntVar,
    CpoSolveResult,
    GK_Intermediate,
    GK_Operators,
    GKVariable,
)
from ..carriers import get_carrier, list_carriers
from .bf import CPLLConfigurationError, xilinx_bf
from .sevenseries import SevenSeries as SSTransceiver
from .shared_quads import xilinx_shared_quads
from .ultrascaleplus import UltraScalePlus as USPTransceiver
from .versal import MAX_LANE_RATES as VERSAL_MAX_LANE_RATES
from .versal import MIN_LANE_RATE, get_max_lane_rate
from .versal import Versal as VersalTransceiver
from .xilinx_draw import xilinx_draw


def _ranges(values: List[int]) -> str:
    """Write a sorted list of whole numbers, for an error message.

    Args:
        values (List[int]): The numbers.

    Returns:
        str: The numbers, with three or more in a row as "5 to 25".
    """
    runs: List[List[int]] = []
    for value in values:
        if runs and value == runs[-1][-1] + 1:
            runs[-1].append(value)
        else:
            runs.append([value])
    return ", ".join(
        f"{run[0]} to {run[-1]}"
        if len(run) > 2
        else ", ".join(str(value) for value in run)
        for run in runs
    )


class xilinx(xilinx_shared_quads, xilinx_bf, xilinx_draw):
    """Xilinx FPGA clocking model.

    This model captures different limitations of the Xilinx
    PLLs and interfaces used for JESD.

    Currently only Zynq 7000 devices have been fully tested.

    The transceiver PLL of each link is left to the solver unless it is
    pinned. All of these take one value for every link, or a dict keyed by
    the converter object of a link (``sys.converter``, or
    ``sys.converter.adc`` for a part with several links); links left out of
    a dict are not pinned, and a key that is not a link of the system is an
    error:

    - ``force_cpll``, ``force_qpll``, ``force_qpll1``, and on a Versal part
      ``force_lcpll``, ``force_rpll``: use that PLL.
    - ``sys_clk_select``: the PLL, or list of PLLs to choose from, by name
      ("XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1", and on a Versal part
      "XCVR_LCPLL", "XCVR_RPLL").
    - ``disable_qpll1``: never use QPLL1. ADI HDL designs wire only QPLL0
      on several boards.

    ``qpll_clkout_rate`` pins the output rate of the UltraScale and
    UltraScale+ QPLLs in the same way: 2 for HALF (lane rate = VCO / D, the
    rate ADI HDL designs are built with), 1 for FULL (GTY only). Unpinned,
    a GTY uses FULL only where HALF cannot make the lane rate.

    ``xcvr_pll_dividers`` pins the reference and feedback dividers of the
    transceiver PLL, in a dict keyed by the converter object of a link.
    Several sets make the same VCO, and the solver returns any of them.
    ``xcvr_pll_fractional_n`` lets the feedback divider of a Versal LCPLL
    have a fraction where no whole divider makes the lane rate.

    ``shared_quads`` says which links are in one transceiver quad. Those
    that run from its QPLL then have one setting for it.

    ``out_clk_select`` pins the link clock mux in the same way, except that
    a dict has to name every link.

    ``device_clock_source`` says where the device clock of each link comes
    from: the clock chip ("external"), which a link left out of a dict has
    as well, the link clock, the transceiver reference or a clock generator
    in the FPGA fabric ("fabric"). ``link_clock_source`` says whether the
    link clock is the output clock of the transceiver or comes from the
    source of the device clock.

    ``sysref_period`` is the period of a SYSREF that the FPGA makes, in
    cycles of the device clock, for the links whose ``sysref_source`` is
    "fabric".

    ``request_sysref`` asks the clock chip, or the SYSREF PLL the FPGA is
    attached to, for an output with SYSREF for the FPGA.

    The settings are read when a system builds its solver model. A system
    that is solved again after one of them changed builds the model again,
    so the change is applied and checked.
    """

    name = "Xilinx-FPGA"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize solver state and per-instance FPGA build state."""
        super().__init__(*args, **kwargs)
        self._clock_names = []
        self._used_progdiv = {}
        self._device_clock_source = list(type(self)._device_clock_source)
        self._out_clk_select = list(type(self)._out_clk_select)
        self.configs = []
        self._transceiver_models = {}
        self._use_gearbox = {}
        self._sps = {}
        self._link_sizes = {}
        self._link_plls = {}

    force_separate_device_clock: bool = False
    """Force generation of separate device clock from the clock chip. In many
    cases, the ref clock and device clock can be the same."""

    _ref_clock_constraint = "CORE_CLOCK"
    """Constrain reference clock to be specific values. Options:
    - CORE_CLOCK: Make reference clock the same as the core clock (LR/40 or LR/66)
    - CORE_CLOCK_DIV2: Make reference clock the same as the core clock divided by 2
    - Unconstrained: No constraints on reference clock. Simply meet PLL constraints
    """

    max_serdes_lanes = 24

    hdl_core_version = 2.1

    available_speed_grades = [-1, -2, -3]
    speed_grade = -2

    transceiver_voltage = 800

    ref_clock_min = -1  # Not set
    ref_clock_max = -1  # Not set

    available_fpga_packages = [
        "Unknown",
        "RF",
        "FL",
        "FF",
        "FB",
        "HC",
        "FH",
        "CS",
        "CP",
        "FT",
        "FG",
        "SB",
        "RB",
        "RS",
        "CL",
        "SF",
        "BA",
        "FA",
        "SV",
    ]
    fpga_package = "FB"

    available_fpga_families = [
        "Unknown",
        "Artix",
        "Kintex",
        "Virtex",
        "Zynq",
        "Versal",
    ]
    fpga_family = "Zynq"

    available_transceiver_types = [
        "GTXE2",
        "GTHE2",
        "GTHE3",
        "GTYE3",
        "GTHE4",
        "GTYE4",
        "GTYE5",
        "GTYP",
    ]
    transceiver_type = "GTXE2"

    # Serializer line-rate ceilings per transceiver type (max speed grade),
    # from the Xilinx family datasheets (DS181/DS191 7-series, DS892/DS925
    # UltraScale(+)). Those of a Versal part follow its speed grade, see
    # versal.MAX_LANE_RATES. The PLL models only bound the VCO, which
    # permits line rates the SERDES itself cannot do (e.g. a GTHE4 QPLL VCO
    # of 11.9625 GHz with D=1 implies 23.925 Gbps, beyond GTH's 16.375).
    _max_lane_rates = {
        "GTXE2": 12.5e9,
        "GTHE2": 13.1e9,
        "GTHE3": 16.375e9,
        "GTHE4": 16.375e9,
        "GTYE3": 30.5e9,
        "GTYE4": 32.75e9,
    }

    @property
    def max_lane_rate(self) -> float:
        """Maximum serializer line rate for the configured transceiver type.

        On a Versal part it is that of ``speed_grade``. On any other part it
        is that of the fastest speed grade.

        Returns:
            float: Line-rate ceiling in bits/second.

        Raises:
            Exception: If the transceiver type has no known ceiling.
        """
        if self.transceiver_type in VERSAL_MAX_LANE_RATES:
            return get_max_lane_rate(self.transceiver_type, self.speed_grade)
        if self.transceiver_type not in self._max_lane_rates:
            raise Exception(
                "Unknown max lane rate for transceiver type "
                f"{self.transceiver_type}"
            )
        return self._max_lane_rates[self.transceiver_type]

    @property
    def min_lane_rate(self) -> float:
        """Minimum serializer line rate for the configured transceiver type.

        Returns:
            float: Lowest line rate in bits/second of a Versal part, and 0
            for any other part, where the model has no limit but the PLLs.
        """
        if self.transceiver_type in VERSAL_MAX_LANE_RATES:
            return MIN_LANE_RATE
        return 0.0

    def trx_gen(self) -> int:
        """Get transceiver generation (2,3,4,5).

        Returns:
            int: generation of transceiver
        """
        return self._generation_of(self.transceiver_type)

    @staticmethod
    def _generation_of(transceiver_type: str) -> int:
        """Get the generation of a transceiver type.

        Args:
            transceiver_type (str): Such as "GTHE4".

        Returns:
            int: The digit at its end, 5 for the GTYP of a Versal part.
        """
        if transceiver_type == "GTYP":
            return 5
        return int(transceiver_type[-1])

    def trx_variant(self) -> str:
        """Get transceiver variant (GTX, GTH, GTY, ...).

        Returns:
            str: Transceiver variant
        """
        trxt = self.transceiver_type[:3]
        return trxt

    def fpga_generation(self) -> str:
        """Get FPGA generation 7000, US, US+... based on transceiver type.

        Returns:
            str: FPGA generation

        Raises:
            Exception: Unknown transceiver generation
        """
        if self.trx_gen() == 2:
            return "7000"
        elif self.trx_gen() == 3:
            return "Ultrascale"
        elif self.trx_gen() == 4:
            return "Ultrascale+"
        elif self.trx_gen() == 5:
            return "Versal"
        raise Exception(f"Unknown transceiver generation {self.trx_gen()}")

    sys_clk_selections = [
        "XCVR_CPLL",
        "XCVR_QPLL0",
        "XCVR_QPLL1",
        "XCVR_LCPLL",
        "XCVR_RPLL",
    ]
    """Names of the transceiver PLLs that sys_clk_select accepts. A
    transceiver has some of them, see sys_clk_selections_of."""

    _sys_clk_select_aliases = {"XCVR_QPLL": "XCVR_QPLL0"}
    """Other spellings sys_clk_select accepts. XCVR_QPLL is the device tree
    (adxcvr) name of QPLL0."""

    _sys_clk_select_plls = {
        "XCVR_CPLL": "cpll",
        "XCVR_QPLL0": "qpll",
        "XCVR_QPLL1": "qpll1",
        "XCVR_LCPLL": "lcpll",
        "XCVR_RPLL": "rpll",
    }
    """Transceiver PLL behind each sys_clk_select name, spelled as in the
    force_<pll> flags and in the reported PLL type."""

    _plls_of_a_generation = {
        2: ("cpll", "qpll"),
        3: ("cpll", "qpll", "qpll1"),
        4: ("cpll", "qpll", "qpll1"),
        5: ("lcpll", "rpll"),
    }
    """PLLs of a transceiver by its generation, see trx_gen."""

    @classmethod
    def sys_clk_selections_of(cls, transceiver_type: str) -> List[str]:
        """List the PLLs of a transceiver, as sys_clk_select names them.

        Args:
            transceiver_type (str): Such as "GTHE4", or ``transceiver_type``
                of a configured FPGA.

        Returns:
            List[str]: Names, in the order of ``sys_clk_selections``.
        """
        plls = cls._plls_of_a_generation[cls._generation_of(transceiver_type)]
        return [
            name
            for name, pll in cls._sys_clk_select_plls.items()
            if pll in plls
        ]

    _sys_clk_select = None

    _qpll_clkout_rates = {1: "FULL", 2: "HALF"}
    """QPLL_CLKOUTRATE values qpll_clkout_rate accepts, with the spelling
    of the QPLL0CLKOUT_RATE / QPLL1CLKOUT_RATE attribute."""

    _out_clk_selections = [
        # "XCVR_OUTCLK_PCS",
        # "XCVR_OUTCLK_PMA",
        "XCVR_REFCLK",
        "XCVR_REFCLK_DIV2",
        "XCVR_PROGDIV_CLK",
    ]
    _out_clk_select = [
        # "XCVR_OUTCLK_PCS",
        # "XCVR_OUTCLK_PMA",
        "XCVR_REFCLK",
        "XCVR_REFCLK_DIV2",
        "XCVR_PROGDIV_CLK",
    ]

    force_qpll = False
    """ Force use of QPLL for transceiver source.
        Like force_qpll1 and force_cpll: True for every link, or a dict
        {converter: bool} keyed by the converter object of each link """

    force_qpll1 = False
    """ Force use of QPLL1 for transceiver source (GTHE3,GTHE4,GTYE4)"""

    force_cpll = False
    """ Force use of CPLL for transceiver source """

    force_lcpll = False
    """ Force use of LCPLL for transceiver source (GTYE5,GTYP). A flag for a
        PLL that the transceiver does not have is an error when the model is
        built """

    force_rpll = False
    """ Force use of RPLL for transceiver source (GTYE5,GTYP) """

    disable_qpll1 = False
    """ Keep QPLL1 out of the PLLs the solver may choose (GTHE3,GTHE4,GTYE4).
        ADI HDL designs wire only QPLL0 on several boards. True for every
        link, or a dict {converter: bool} like the force_* flags """

    _qpll_clkout_rate = None
    """ QPLL output rate (QPLL0CLKOUT_RATE / QPLL1CLKOUT_RATE) of GTHE3,
        GTHE4, GTYE3 and GTYE4: 2 is HALF, 1 is FULL, None (default) leaves
        the solver every rate the transceiver has. See the qpll_clkout_rate
        property """

    _xcvr_pll_dividers = None

    _pll_divider_names = ("m", "n", "n1", "n2")
    """ Dividers that xcvr_pll_dividers names, spelled as in a solution. The
        output divider D is none: it follows from the VCO and the lane
        rate """

    xcvr_pll_fractional_n = False
    """ Let the feedback divider of the LCPLL of a Versal transceiver have a
        fraction where no whole divider makes the lane rate. True for every
        link, or a dict {converter: bool} like the force_* flags.

        By default the divider is a whole number, as in the ADI HDL designs,
        and a lane rate that needs a fraction is not solved. The solution of
        a link with one has the divider as n + sdm_data / 2**sdm_width: the
        whole part in n, the fraction in frac and the two together in
        n_dot_frac. A divider n given in xcvr_pll_dividers stays whole. The
        RPLL never has a fraction, because AM002 does not allow one for a
        PLL that drives lanes """

    _per_converter_settings = {
        "force_cpll": False,
        "force_qpll": False,
        "force_qpll1": False,
        "force_lcpll": False,
        "force_rpll": False,
        "disable_qpll1": False,
        "sys_clk_select": None,
        "qpll_clkout_rate": None,
        "xcvr_pll_dividers": None,
        "xcvr_pll_fractional_n": False,
        "device_clock_source": ["external"],
        "link_clock_source": None,
        "sysref_period": 128,
    }
    """ Settings that take a {converter: value} dict in which a link may be
        left out, each with the value such a link gets: the one the setting
        has when nothing is set. out_clk_select is not one: its dict names
        every link """

    _per_converter_checks = {
        "sys_clk_select": "_check_sys_clk_select",
        "qpll_clkout_rate": "_check_qpll_clkout_rate",
        "xcvr_pll_dividers": "_check_xcvr_pll_dividers",
        "device_clock_source": "_check_device_clock_source",
        "link_clock_source": "_check_link_clock_source",
        "sysref_period": "_check_sysref_counter",
    }
    """ Method that checks what one link gets from a setting. The setter
        calls it for every entry, and the build for the entry it reads: a
        dict is kept, and can be changed in place after it was set """

    _selection_settings = (
        "out_clk_select",
        "device_clock_source",
        "sys_clk_select",
        "qpll_clkout_rate",
    )
    """ Settings that take one item or a list of items to choose from. The
        build tests what is in the list and how long it is, never the
        order, and reads one item as a list of one """

    _link_not_named = "<link not named>"
    """ Stands in the signature for a link that an out_clk_select dict
        leaves out """

    _model_settings = (
        # Set by setup_by_dev_kit_name
        "name",
        "transceiver_type",
        "fpga_family",
        "fpga_package",
        "speed_grade",
        "ref_clock_min",
        "ref_clock_max",
        "max_serdes_lanes",
        "_out_clk_selections",
        # Link clock and reference clock rules
        "ref_clock_constraint",
        "out_clk_select",
        "device_clock_source",
        "link_clock_source",
        "sysref_period",
        "device_clock_and_ref_clock_relation",
        "requires_separate_link_layer_out_clock",
        "request_device_clock",
        "request_sysref",
        "force_single_quad_tile",
        # Transceiver PLL of each link
        "force_cpll",
        "force_qpll",
        "force_qpll1",
        "force_lcpll",
        "force_rpll",
        "disable_qpll1",
        "sys_clk_select",
        "qpll_clkout_rate",
        "xcvr_pll_dividers",
        "xcvr_pll_fractional_n",
        "shared_quads",
    )
    """Every setting that is read while the solver model is built, by the
    system (name, lane count, link keys) and by this class. A system
    rebuilds its model when one of them changes between two solves. A
    setting the build starts to read has to be added here, and to
    _selection_settings when it is a selection.
    requires_separate_link_layer_out_clock is listed although the build
    does not read it at present: the system asks for a separate link
    layer output clock for every link."""

    force_single_quad_tile = False
    """ Force all transceiver sources to be from a single PLL quad.
        This will try to leverage the output dividers of the PLLs
    """

    request_device_clock = False
    """ Request that clock chip generated device clock
        device clock == LMFC/40
        NOTE: THIS IS NOT FPGA REF CLOCK
    """

    _clock_names: List[str] = []

    _used_progdiv = {}
    """When PROGDIV, this will be set to lane rate over output clock"""

    target_Fmax = 500e6
    """FPGA target Fmax rate use to determine link layer output rate"""

    _device_clock_and_ref_clock_relation_options = [
        "NA",
        "ref_clock_2x_device_clock",
        "ref_clock_eq_device_clock",
    ]
    """Device and reference clock relation"""

    _device_clock_and_ref_clock_relation = "NA"

    @property
    def device_clock_and_ref_clock_relation(self) -> str:
        """Get device clock and reference clock relation.

        Device clock and reference clock relation can be set to:
        - NA: No relation
        - ref_clock_2x_device_clock: Reference clock is 2x device clock
        - ref_clock_eq_device_clock: Reference clock is equal to device clock

        Returns:
            str: Device clock and reference clock relation.
        """
        return self._device_clock_and_ref_clock_relation

    @device_clock_and_ref_clock_relation.setter
    def device_clock_and_ref_clock_relation(self, value: str) -> None:
        """Set device clock and reference clock relation.

        Device clock and reference clock relation can be set to:
        - NA: No relation
        - ref_clock_2x_device_clock: Reference clock is 2x device clock
        - ref_clock_eq_device_clock: Reference clock is equal to device clock

        Args:
            value (str): Device clock and reference clock relation.

        Raises:
            Exception: Invalid device clock and reference clock relation selection.
        """
        if value not in self._device_clock_and_ref_clock_relation_options:
            raise Exception(
                f"Invalid device_clock_and_ref_clock_relation {value}, "
                + f"options are {self._device_clock_and_ref_clock_relation_options}"
            )
        self._device_clock_and_ref_clock_relation = value

    # """Require generation of separate clock specifically for link layer"""
    # requires_separate_link_layer_out_clock = True

    requires_core_clock_from_device_clock = False
    """Require generation of separate core clock (LR/40 or LR/66)"""

    _device_clock_source_options = [
        "external",
        "link_clock",
        "ref_clock",
        "fabric",
    ]
    _device_clock_source = ["external"]

    _link_clock_source_options = ["out_clk", "device_clock"]
    _link_clock_source = None

    makes_sysref = True
    _sysref_period_max = 512
    _sysref_period = 128

    configs = []  # type: ignore
    _transceiver_models = {}  # type: ignore
    _use_gearbox = {}  # type: ignore
    _sps = {}  # type: ignore
    _link_sizes = {}  # type: ignore

    @property
    def device_clock_source(self) -> Union[List[str], Dict[conv, List[str]]]:
        """Get the source of the device clock of each link.

        The device clock runs the transport layer and the output of the
        link layer. It can come from:

        - "external" (default): an output of the clock chip.
        - "link_clock": the link clock. Only possible when the two have the
          same rate, that is without a gearbox in the link layer.
        - "ref_clock": the transceiver reference, which then has to run at
          the rate of the device clock.
        - "fabric": a clock generator (MMCM) in the FPGA, such as the
          axi_clkgen of the ADI HDL designs. It makes the rate the link
          needs. The input of the generator, its VCO and its dividers are
          not modelled: whether it can make the rate is not checked. The
          generator makes the link clock as well, unless
          ``link_clock_source`` says otherwise.

        The setting takes one name, a list of names for the solver to
        choose from, or a dict {converter: name or list} keyed by the
        converter object of the link (``sys.converter``, or
        ``sys.converter.adc`` for a part with several links). A link left
        out of a dict has "external", and a key that is not a link of the
        system is an error. "fabric" cannot be one name of several: a
        design has the generator or it has not.

        A system asks the clock chip for a device clock only for the links
        that have "external" among their sources. The solved configuration
        of the other links reports the rate of their device clock as
        ``device_clock_rate``.

        Returns:
            list(str), dict: Device clock sources as a list, also when one
                name was set, or a dict of such lists.
        """
        return self._device_clock_source

    @device_clock_source.setter
    def device_clock_source(
        self, value: Union[str, List[str], Dict[conv, Union[str, List[str]]]]
    ) -> None:
        """Set the source of the device clock of each link.

        Valid options are: "external", "link_clock", "ref_clock", "fabric".
        See the getter for what they mean and for the forms the value can
        take.

        Args:
            value (str, List[str], dict): Device clock source.
        """
        if isinstance(value, dict):
            self._check_converter_keys("device_clock_source", value)
            self._device_clock_source = {
                converter: self._check_device_clock_source(item)
                for converter, item in value.items()
            }
        else:
            self._device_clock_source = self._check_device_clock_source(value)

    def _check_device_clock_source(
        self, value: Union[str, List[str]]
    ) -> List[str]:
        """Check one device_clock_source value: a name or a list of names.

        Args:
            value (str, List[str]): Device clock source.

        Returns:
            List[str]: The names, as a new list.

        Raises:
            ValueError: Invalid device clock source selection.
        """
        names = list(value) if isinstance(value, (list, tuple)) else [value]
        if not names:
            # Nothing for the link to choose from
            raise ValueError(
                "Invalid device clock source [], "
                + f"options are {self._device_clock_source_options}"
            )
        for item in names:
            if item not in self._device_clock_source_options:
                raise ValueError(
                    f"Invalid device clock source {item}, "
                    + f"options are {self._device_clock_source_options}"
                )
        if "fabric" in names and set(names) != {"fabric"}:
            raise ValueError(
                f"Invalid device clock source {names}: a link with a clock "
                + "generator in the fabric has no other source to choose. "
                + "Give 'fabric' alone"
            )
        return names

    def _takes_device_clock(self, converter: conv) -> bool:
        """Say whether a link can take its device clock from the clock chip.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            bool: True when "external" is among the sources of the link.
        """
        return "external" in self._get_for_converter(
            "device_clock_source", converter
        )

    @property
    def link_clock_source(
        self,
    ) -> Union[None, str, Dict[conv, Optional[str]]]:
        """Get the source of the link clock of each link.

        The link clock runs the input of the link layer and the user side
        of the transceivers, at lane rate / 40 (JESD204B) or lane rate / 66
        (JESD204C). It can come from:

        - "out_clk": the output clock of the transceiver (RXOUTCLK or
          TXOUTCLK), which ``out_clk_select`` makes from the reference or
          from the transceiver PLL. XCVR_REFCLK then needs a reference at
          the rate of the link clock, XCVR_REFCLK_DIV2 one of twice that.
          For a JESD204C link on a GTH transceiver (GTHE3, GTHE4) the
          output clock is twice the link clock, and so are these rates.
        - "device_clock": the source of the device clock. Nothing runs from
          the output clock of the transceiver, so ``out_clk_select`` says
          nothing about the reference; it is reported and not solved for.
          The two clocks then have one rate, and there can be no gearbox.
          A clock generator in the fabric makes one output for each, so
          with "fabric" they can differ. A JESD204C link on a GTH
          transceiver cannot have this source: its PCS also needs a clock
          of twice the rate, which only the output clock is.
        - None (default): "device_clock" for a link whose
          ``device_clock_source`` is "fabric", "out_clk" for the others.

        In an ADI HDL design, find what drives the net that ``ad_xcvrcon``
        has as its ``link_clk`` argument. An ``rx_out_clk`` or
        ``tx_out_clk`` of the transceivers (util_adxcvr) is "out_clk", as on
        the AD9083, and so is an empty argument, as on the ADRV9025, whose
        clock generators make the device clock only. The output of a clock
        generator or of the clock chip is "device_clock".

        ``ref_clock_constraint`` is another rule and holds with either: it
        has to be "Unconstrained" for a reference that is not the link
        clock.

        The setting takes one name for every link, or a dict
        {converter: name} like ``device_clock_source``. A link left out of
        a dict has the default. The solved configuration of a link has
        ``link_clock_source`` when it is "device_clock".

        Returns:
            None, str, dict: Link clock source, in the form it was set.
        """
        return self._link_clock_source

    @link_clock_source.setter
    def link_clock_source(
        self, value: Union[None, str, Dict[conv, Optional[str]]]
    ) -> None:
        """Set the source of the link clock of each link.

        Valid options are: "out_clk", "device_clock" and None. See the
        getter for what they mean and for the forms the value can take.

        Args:
            value (None, str, dict): Link clock source.

        Raises:
            ValueError: Invalid link_clock_source.
        """
        given = value
        if isinstance(value, dict):
            self._check_converter_keys("link_clock_source", value)
            given = value = dict(value)
        for item in given.values() if isinstance(given, dict) else [given]:
            self._check_link_clock_source(item)
        self._link_clock_source = value

    def _check_link_clock_source(self, value: Optional[str]) -> Optional[str]:
        """Check one link_clock_source value.

        Args:
            value (None, str): Link clock source.

        Returns:
            None, str: The value.

        Raises:
            ValueError: Invalid link_clock_source.
        """
        if value is not None and value not in self._link_clock_source_options:
            raise ValueError(
                f"Invalid link_clock_source {value!r}, options are "
                + f"{self._link_clock_source_options} and None"
            )
        return value

    @property
    def sysref_period(self) -> Union[int, Dict[conv, int]]:
        """Get the period of a SYSREF made in the FPGA.

        A link whose ``sysref_source`` is "fabric" gets SYSREF from a
        counter that runs on the device clock of the link, the
        ad_sysref_gen of the ADI HDL designs. The period is a number of
        cycles of that clock, and a parameter of the design
        (SYSREF_PERIOD): the solver does not choose it. The default, 128,
        is that of the HDL. The counter has 8 bits for half a period, so
        the period is even and at most 512.

        SYSREF has to divide the LMFC or LEMC of the link, so the period
        has to be a whole number of multiframes. A period that is not is
        an error that names one that is.

        The setting takes one number for every link, or a dict
        {converter: number} like ``device_clock_source``. A link left out
        of a dict has 128. No other link reads it.

        Returns:
            int, dict: Period in cycles of the device clock, in the form
                it was set.
        """
        return self._sysref_period

    @sysref_period.setter
    def sysref_period(self, value: Union[int, Dict[conv, int]]) -> None:
        """Set the period of a SYSREF made in the FPGA.

        Args:
            value (int, dict): Period in cycles of the device clock.

        Raises:
            ValueError: The counter cannot have the period.
        """
        given = value
        if isinstance(value, dict):
            self._check_converter_keys("sysref_period", value)
            given = value = dict(value)
        for item in given.values() if isinstance(given, dict) else [given]:
            self._check_sysref_counter(item)
        self._sysref_period = value

    def _check_sysref_counter(self, value: int) -> int:
        """Check that the counter for SYSREF can have a period.

        Args:
            value (int): Period in cycles of the device clock.

        Returns:
            int: The value.

        Raises:
            ValueError: The counter cannot have the period.
        """
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value % 2
            or not 2 <= value <= self._sysref_period_max
        ):
            raise ValueError(
                f"Invalid sysref_period {value!r}: the counter takes an "
                f"even number from 2 to {self._sysref_period_max}"
            )
        return value

    def _check_sysref_period(self, converter: conv) -> None:
        """Check the SYSREF the FPGA makes against the multiframe of a link.

        The framing says how many cycles of the device clock a multiframe
        has, whatever the sample rate: a lane has F octets per frame, and
        the transport layer takes a fixed number of them per cycle.

        Args:
            converter (conv): Converter object connected to FPGA

        Raises:
            ValueError: The period is no whole number of multiframes.
        """
        period = self._get_for_converter("sysref_period", converter)
        cycles = self._get_multiframe_cycles(converter)
        if (period / cycles).denominator == 1:
            return
        fits = cycles.numerator * (1 + cycles.numerator % 2)
        advice = (
            f"A multiple of {fits} up to {self._sysref_period_max} does"
            if fits <= self._sysref_period_max
            else f"No period up to {self._sysref_period_max} does"
        )
        raise ValueError(
            f"sysref_period of {converter.name}: SYSREF has to divide the "
            f"LMFC or LEMC, and {period} cycles of the device clock are "
            f"{float(period / cycles):g} multiframes of {float(cycles):g} "
            f"cycles. {advice}"
        )

    def _get_multiframe_cycles(self, converter: conv) -> Fraction:
        """Get the length of a multiframe in cycles of the device clock.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            Fraction: Cycles per multiframe, or per extended multiblock.
        """
        octets, _, transport_width = self._get_data_path(converter)
        return Fraction(octets) * converter.K / Fraction(transport_width)

    def _check_one_sysref(
        self, part: str, links: List[Tuple[str, conv]]
    ) -> None:
        """Check that the counters of links with one SYSREF give one rate.

        Every link has a counter on its device clock. The device clocks of
        the links of a part can differ, and one period for all of them then
        makes as many rates.

        Args:
            part (str): Name of the part.
            links (List[Tuple[str, conv]]): Name and converter object of
                every link of the part that takes the SYSREF.

        Raises:
            ValueError: The rates differ.
        """
        if not all(_is_known(link.multiframe_clock) for _, link in links):
            # The check of the solution compares them
            return
        rates = {}
        options = {}
        for name, link in links:
            cycles = self._get_multiframe_cycles(link)
            clock = Fraction(link.multiframe_clock) * cycles
            period = self._get_for_converter("sysref_period", link)
            rates[name] = clock / period
            options[name] = {
                clock / count: count
                for count in range(2, self._sysref_period_max + 1, 2)
                if (count / cycles).denominator == 1
            }
        if max(rates.values()) - min(rates.values()) <= 1:
            return
        # The multiframe clocks are rounded, so equal rates differ in the
        # last bit. The hertz above goes for the rates to choose from too
        common = {}
        for rate in options[links[0][0]]:
            near = {
                name: min(option, key=lambda other: abs(other - rate))
                for name, option in options.items()
                if option
            }
            if len(near) == len(options) and (
                max(near.values()) - min(near.values()) <= 1
            ):
                common[rate] = {
                    name: options[name][other] for name, other in near.items()
                }
        advice = (
            f"No sysref_period up to {self._sysref_period_max} gives them "
            "one rate"
        )
        if common:
            slower = [
                rate for rate in common if rate <= min(rates.values()) + 1
            ]
            rate = max(slower) if slower else min(common)
            advice = (
                f"A sysref_period per link gives {float(rate) / 1e3:g} kHz "
                "with "
                + ", ".join(
                    f"{name} {count}" for name, count in common[rate].items()
                )
            )
        raise ValueError(
            f"{part} has one SYSREF for its links, and the counters in the "
            "FPGA make "
            + ", ".join(
                f"{name} {float(rate) / 1e3:g} kHz"
                for name, rate in rates.items()
            )
            + f": sysref_period counts the device clock of each link. {advice}"
        )

    def _get_link_clock_source(self, converter: conv) -> str:
        """Get the source of the link clock of one link.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            str: "out_clk" or "device_clock".
        """
        source = self._get_for_converter("link_clock_source", converter)
        if source is None:
            fabric = "fabric" in self._get_for_converter(
                "device_clock_source", converter
            )
            source = "device_clock" if fabric else "out_clk"
        return source

    def _get_out_clk_ratio(self, jesd_class: str) -> int:
        """Get how often the link clock goes into the XCVR output clock.

        The PCS of a GTH transceiver needs a clock of lane rate / 33 in
        64B66B. The ADI HDL makes that the output clock and divides it by
        two for the link clock, on GTHE3 and GTHE4 only
        (projects/scripts/adi_board.tcl, use_2x_clk). Linux sets the output
        clock of XCVR_PROGDIV_CLK to lane rate / 33 on these two and to lane
        rate / 66 on the GTYE4 (axi_adxcvr.c). The ``progdiv`` of a solution
        is that ratio. The PROGDIV divider of the transceiver is another
        number: it also takes in the output divider of the PLL.

        Args:
            jesd_class (str): "jesd204b" or "jesd204c".

        Returns:
            int: 2 for JESD204C on GTHE3 and GTHE4, else 1.
        """
        gth = self.transceiver_type in ("GTHE3", "GTHE4")
        return 2 if gth and jesd_class == "jesd204c" else 1

    @property
    def ref_clock_constraint(self) -> str:
        """Get reference clock constraint.

        Reference clock constraint can be set to:
        - CORE_CLOCK: Make reference clock the same as the core clock (LR/40 or LR/66)
        - CORE_CLOCK_DIV2: Make reference clock the same as the core clock divided by 2
        - Unconstrained: No constraints on reference clock. Simply meet PLL constraints

        Returns:
            str: Reference clock constraint.
        """
        return self._ref_clock_constraint

    _ref_clock_constraint_options = [
        "CORE_CLOCK",
        "CORE_CLOCK_DIV2",
        "Unconstrained",
    ]

    @ref_clock_constraint.setter
    def ref_clock_constraint(self, value: str) -> None:
        """Set reference clock constraint.

        Reference clock constraint can be set to:
        - CORE_CLOCK: Make reference clock the same as the core clock (LR/40 or LR/66)
        - CORE_CLOCK_DIV2: Make reference clock the same as the core clock divided by 2
        - Unconstrained: No constraints on reference clock. Simply meet PLL constraints

        Args:
            value (str): Reference clock constraint.

        Raises:
            Exception: Invalid ref_clock_constraint selection.
        """
        if value not in self._ref_clock_constraint_options:
            raise Exception(
                f"Invalid ref_clock_constraint {value}, "
                + f"options are {self._ref_clock_constraint_options}"
            )
        self._ref_clock_constraint = value

    @property
    def out_clk_select(
        self,
    ) -> Union[str, List[str], Dict[conv, Union[str, List[str]]]]:
        """Get current PLL clock output mux options for link layer clock.

        Valid options are: "XCVR_REFCLK", "XCVR_REFCLK_DIV2", "XCVR_PROGDIV_CLK"
        If a list of these is provided, the solver will determine one to use.
        A dict {converter: name or list} sets this per link and has to name
        every link.

        The value reads back in the form it was set: a name set as a string
        is returned as that string, not as a one-item list. Each link
        treats a string as a list of one.

        Returns:
            str, list(str), dict: Mux selection for link layer clock.
        """
        return self._out_clk_select

    @out_clk_select.setter
    def out_clk_select(
        self, value: Union[str, List[str], Dict[conv, Union[str, List[str]]]]
    ) -> None:
        """Set current PLL clock output mux options for link layer clock.

        Valid options are: "XCVR_REFCLK", "XCVR_REFCLK_DIV2", "XCVR_PROGDIV_CLK"
        If a list of these is provided, the solver will determine one to use.
        A dict {converter: name or list} sets this per link and has to name
        every link.

        Every name is checked against the selections of the configured
        board and a copy of the value is kept.

        Args:
            value (str, List[str], dict): Mux selection for link layer clock.

        Raises:
            ValueError: Invalid out_clk_select selection.
        """
        if isinstance(value, dict):
            for converter in value:
                if not isinstance(converter, conv):
                    raise ValueError(
                        "Keys of out_clk_select must be of type converter, "
                        + f"not {converter!r}"
                    )
            value = {
                converter: self._check_out_clk_select(item)
                for converter, item in value.items()
            }
        else:
            value = self._check_out_clk_select(value)

        self._out_clk_select = value

    def _check_out_clk_select(
        self, value: Union[str, List[str]]
    ) -> Union[str, List[str]]:
        """Check one out_clk_select value: a name or a list of names.

        Args:
            value (str, List[str]): Mux selection for link layer clock.

        Returns:
            str, List[str]: The value, copied when it is a list.

        Raises:
            ValueError: Invalid out_clk_select selection.
        """
        is_list = isinstance(value, (list, tuple))
        if is_list and not value:
            # Nothing for the link to choose from
            raise ValueError(
                f"Invalid out_clk_select {value}, "
                + f"options are {self._out_clk_selections}"
            )
        for item in value if is_list else [value]:
            if item not in self._out_clk_selections:
                raise ValueError(
                    f"Invalid out_clk_select {item}, "
                    + f"options are {self._out_clk_selections}"
                )
        return list(value) if is_list else value

    def _get_out_clk_select(self, converter: conv) -> List[str]:
        """Get the link clock mux selections allowed for one converter.

        This is the one place that turns out_clk_select, whatever form it
        was given in, into a list of names. Test membership on the result,
        never on a string.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            List[str]: Allowed mux selections, as a new list.

        Raises:
            ValueError: Link layer output clock select invalid, or not given
                for the converter
        """
        out_clk_select = self._out_clk_select
        if isinstance(out_clk_select, dict):
            if converter not in out_clk_select:
                raise ValueError(
                    "Link layer out_clk_select invalid for converter "
                    + converter.name
                    + ": a dict has to name every link, by the converter "
                    + "object of the system"
                )
            out_clk_select = out_clk_select[converter]
        # The dict or list is the one in use, and can be changed in place
        out_clk_select = self._check_out_clk_select(out_clk_select)
        if isinstance(out_clk_select, str):
            return [out_clk_select]
        return list(out_clk_select)

    @property
    def sys_clk_select(
        self,
    ) -> Union[None, str, List[str], Dict[conv, Union[None, str, List[str]]]]:
        """Get the transceiver PLL selection for the SERDES clock.

        Valid options are: "XCVR_CPLL", "XCVR_QPLL0" and "XCVR_QPLL1", and
        "XCVR_LCPLL" and "XCVR_RPLL" for a Versal part.
        :meth:`sys_clk_selections_of` lists those of a transceiver type.
        "XCVR_QPLL", the device tree name of QPLL0, is accepted as well and
        reads back as "XCVR_QPLL0".

        - None (default): the solver chooses among the transceiver's PLLs.
        - One name: every link uses that PLL. This is the same pin as the
          flag that forces the PLL, such as force_cpll or force_lcpll.
        - A list of names: the solver chooses among them. Names of PLLs
          the transceiver does not have are skipped.
        - A dict {converter: name or list}: per link, keyed by the
          converter object of the link. Links left out are not restricted.

        A selection none of whose PLLs exists on the transceiver, or which
        contradicts a force flag or disable_qpll1, is an error when the
        model is built. The PLL each link ends up on is reported as
        ``sys_clk_select`` in the solved FPGA configuration.

        Returns:
            None, str, list(str), dict: PLL selection, in the form it was
                set.
        """
        return self._sys_clk_select

    @sys_clk_select.setter
    def sys_clk_select(
        self,
        value: Union[
            None, str, List[str], Dict[conv, Union[None, str, List[str]]]
        ],
    ) -> None:
        """Set the transceiver PLL selection for the SERDES clock.

        Valid options are: "XCVR_CPLL", "XCVR_QPLL0", "XCVR_QPLL1",
        "XCVR_LCPLL" and "XCVR_RPLL", with "XCVR_QPLL" accepted for
        "XCVR_QPLL0". See the getter for the forms the value can take.

        Args:
            value (None, str, List[str], dict): PLL selection.
        """
        if isinstance(value, dict):
            self._check_converter_keys("sys_clk_select", value)
            value = {
                converter: self._check_sys_clk_select(item)
                for converter, item in value.items()
            }
        else:
            value = self._check_sys_clk_select(value)

        self._sys_clk_select = value

    def _check_sys_clk_select(
        self, value: Union[None, str, List[str]]
    ) -> Union[None, str, List[str]]:
        """Check one sys_clk_select value: None, a name or a list of names.

        Args:
            value (None, str, List[str]): PLL selection.

        Returns:
            None, str, List[str]: The value with "XCVR_QPLL" spelled
                "XCVR_QPLL0", copied when it is a list.

        Raises:
            ValueError: Invalid sys_clk_select selection.
        """
        if value is None:
            return None
        is_list = isinstance(value, (list, tuple))
        names = []
        for item in value if is_list else [value]:
            name = item
            if isinstance(item, str):
                name = self._sys_clk_select_aliases.get(item, item)
            if not isinstance(name, str) or name not in self.sys_clk_selections:
                raise ValueError(
                    f"Invalid sys_clk_select {item!r}, options are "
                    + f"{self.sys_clk_selections} "
                    + f"(also {list(self._sys_clk_select_aliases)})"
                )
            names.append(name)
        if not names:
            raise ValueError(
                "Invalid sys_clk_select []: name at least one of "
                + f"{self.sys_clk_selections}, or use None for no restriction"
            )
        return names if is_list else names[0]

    @property
    def qpll_clkout_rate(
        self,
    ) -> Union[None, int, List[int], Dict[conv, Union[None, int, List[int]]]]:
        """Get the QPLL output rate of UltraScale/UltraScale+ transceivers.

        This is the QPLL0CLKOUT_RATE / QPLL1CLKOUT_RATE attribute of the
        GTHE3, GTHE4, GTYE3 and GTYE4 COMMON primitives. The value is the
        QPLL_CLKOUTRATE factor of the user guide equations (UG576 and UG578
        Table 2-13), which is also what the solved FPGA configuration
        reports as ``clkout_rate``:

        - 2: HALF rate. The QPLL output is the VCO divided by two and
          lane rate = VCO / D. The only rate GTH transceivers have, and
          the rate ADI HDL builds GTHE4 and GTYE4 designs with.
        - 1: FULL rate. The QPLL output is the VCO itself and
          lane rate = 2 * VCO / D. GTY transceivers only; needed for lane
          rates above 16.375 Gbps. Pinned to FULL, every D is open.
        - None (default): the solver chooses among the rates the
          transceiver has: HALF on GTH. On GTY, HALF wherever HALF can
          make the lane rate and FULL, with D = 1, where it cannot. FULL
          with a larger D is the same VCO as HALF with D / 2 and is
          reported as that, which is what the Linux driver programs.
        - A list of rates: the solver chooses among them, in the same
          way. Rates the transceiver does not have are skipped.
        - A dict {converter: any of the above}: per link, keyed by the
          converter object of the link. Links left out are not pinned.

        A rate that the transceiver does not have, or any rate on a
        transceiver without the setting (GTXE2, Versal), is an error when
        the model is built.

        Returns:
            None, int, list(int), dict: QPLL output rate, in the form it
                was set.
        """
        return self._qpll_clkout_rate

    @qpll_clkout_rate.setter
    def qpll_clkout_rate(
        self,
        value: Union[
            None, int, List[int], Dict[conv, Union[None, int, List[int]]]
        ],
    ) -> None:
        """Set the QPLL output rate of UltraScale/UltraScale+ transceivers.

        2 is HALF, 1 is FULL, None leaves the choice to the solver. See
        the getter for the forms the value can take.

        Args:
            value (None, int, List[int], dict): QPLL output rate.
        """
        if isinstance(value, dict):
            self._check_converter_keys("qpll_clkout_rate", value)
            value = {
                converter: self._check_qpll_clkout_rate(item)
                for converter, item in value.items()
            }
        else:
            value = self._check_qpll_clkout_rate(value)

        self._qpll_clkout_rate = value

    def _check_qpll_clkout_rate(
        self, value: Union[None, int, List[int]]
    ) -> Union[None, int, List[int]]:
        """Check one qpll_clkout_rate value: None, a rate or a list of rates.

        Args:
            value (None, int, List[int]): QPLL output rate.

        Returns:
            None, int, List[int]: The value, copied when it is a list.

        Raises:
            ValueError: Invalid qpll_clkout_rate.
        """
        if value is None:
            return None
        is_list = isinstance(value, (list, tuple))
        rates = list(value) if is_list else [value]
        for rate in rates:
            if type(rate) is not int or rate not in self._qpll_clkout_rates:
                raise ValueError(
                    f"Invalid qpll_clkout_rate {rate!r}, options are "
                    + ", ".join(
                        f"{option} ({name})"
                        for option, name in self._qpll_clkout_rates.items()
                    )
                )
        if not rates:
            raise ValueError(
                "Invalid qpll_clkout_rate []: give at least one rate, or use "
                + "None for no restriction"
            )
        return rates if is_list else rates[0]

    def _pin_qpll_clkout_rate(self, converter: conv) -> None:
        """Apply qpll_clkout_rate to the transceiver model of a converter.

        The transceiver model is created for each link when the model is
        built, so this is the only place the pin can reach its QPLLs.

        Args:
            converter (conv): Converter object connected to FPGA

        Raises:
            ValueError: The transceiver has no QPLL output rate setting, or
                none of the selected rates.
        """
        rate = self._get_for_converter("qpll_clkout_rate", converter)
        if rate is None:
            return
        transceiver = self._transceiver_models[converter.name]
        qplls = [
            pll
            for pll in transceiver.plls.values()
            if hasattr(pll, "QPLL_CLKOUTRATE")
        ]
        if not qplls:
            raise ValueError(
                f"qpll_clkout_rate {rate} for {converter.name} cannot be "
                + f"applied: {self.transceiver_type} has no QPLL output "
                + "rate setting. Leave it at None"
            )
        rates = rate if isinstance(rate, list) else [rate]
        for pll in qplls:
            available = pll.QPLL_CLKOUTRATE_available
            selection = [item for item in rates if item in available]
            if not selection:
                raise ValueError(
                    f"qpll_clkout_rate {rate} for {converter.name} is not "
                    + f"available on {self.transceiver_type}, which has "
                    + ", ".join(
                        f"{option} ({self._qpll_clkout_rates[option]})"
                        for option in available
                    )
                )
            pll.QPLL_CLKOUTRATE = selection

    @property
    def xcvr_pll_dividers(
        self,
    ) -> Optional[Dict[conv, Optional[Dict[str, int]]]]:
        """Get the dividers that are given for the transceiver PLLs.

        A CPLL has ``m``, ``n1`` and ``n2`` with VCO = reference * N1 * N2
        / M, the other PLLs have ``m`` and ``n`` with VCO = reference * N /
        M. Several sets make one VCO: a 250 MHz reference makes 10 GHz with
        N = 40 and M = 1, and with N = 80 and M = 2. The solver returns any
        of them. The Linux driver takes the first in a search order of its
        own, so a design that has to report what a board runs gives the
        set here.

        - None (default): the solver chooses every divider.
        - A dict {converter: dividers}, keyed by the converter object of
          the link, with the dividers by the name they have in a solution:
          ``{"m": 1, "n": 40}``. Dividers that are not named, and links
          left out or given None, are not pinned. There is no form for
          every link: the dividers depend on the rates of the link.

        The output divider ``d`` cannot be given. It follows from the VCO
        and the lane rate.

        The dividers are those of the PLL the link uses, so they also say
        which PLL that can be: one that has all of them and can hold their
        values. ``n1`` or ``n2`` imply the CPLL and ``n`` rules it out. The
        solver chooses among the PLLs that are left, and it is an error
        when the model is built if none is, or if the other settings
        (``sys_clk_select``, the ``force_`` flags, ``disable_qpll1``) leave
        only others.

        On a Versal transceiver a feedback divider that is given is a
        whole number: the PLL then has no fractional part, whatever
        ``xcvr_pll_fractional_n`` says.

        Returns:
            None, dict: Dividers per link.
        """
        return self._xcvr_pll_dividers

    @xcvr_pll_dividers.setter
    def xcvr_pll_dividers(
        self, value: Optional[Dict[conv, Optional[Dict[str, int]]]]
    ) -> None:
        """Set the dividers of the transceiver PLLs.

        See the getter for what can be given.

        Args:
            value (None, dict): Dividers per link.

        Raises:
            ValueError: The value is no dict per link, or an entry of it
                is no set of dividers.
        """
        if value is not None:
            if not isinstance(value, Mapping):
                raise ValueError(
                    f"Invalid xcvr_pll_dividers {value!r}: the dividers are "
                    + "given per link, as {converter: {'m': 1, 'n': 40}}, "
                    + "or None for no restriction"
                )
            self._check_converter_keys("xcvr_pll_dividers", value)
            value = {
                converter: self._check_xcvr_pll_dividers(item)
                for converter, item in value.items()
            }
        self._xcvr_pll_dividers = value

    def _check_xcvr_pll_dividers(
        self, value: Optional[Dict[str, int]]
    ) -> Optional[Dict[str, int]]:
        """Check the xcvr_pll_dividers of one link.

        What a PLL can hold is checked when the model is built, because the
        transceiver type can still change.

        Args:
            value (None, dict): Dividers by name.

        Returns:
            None, dict: The value, copied when it is a dict.

        Raises:
            ValueError: The value names no divider or an unknown one, or a
                divider is no whole number above zero.
        """
        if value is None:
            return None
        names = ", ".join(self._pll_divider_names)
        if not isinstance(value, Mapping) or not value:
            raise ValueError(
                f"Invalid xcvr_pll_dividers {value!r}, which has no divider: "
                + f"give a dict with at least one of {names}, or None for no "
                + "restriction"
            )
        for name, divider in value.items():
            if name not in self._pll_divider_names:
                raise ValueError(
                    f"Invalid divider {name!r} in xcvr_pll_dividers, options "
                    + f"are {names}. The output divider d follows from the "
                    + "VCO and the lane rate"
                )
            if type(divider) is not int or divider < 1:
                raise ValueError(
                    f"Invalid xcvr_pll_dividers: {name} {divider!r} is not a "
                    + "whole number above zero"
                )
        return dict(value)

    def _refused_dividers(self, pll: Any, dividers: Dict[str, int]) -> str:
        """Say why a transceiver PLL cannot have a set of dividers.

        Args:
            pll (Any): Model of the PLL.
            dividers (Dict[str, int]): Dividers by name.

        Returns:
            str: What it lacks or takes instead, empty when it can have
                them.
        """
        choices = {
            name: getattr(pll, name.upper() + "_available")
            for name in self._pll_divider_names
            if hasattr(pll, name.upper() + "_available")
        }
        found = []
        for name, value in dividers.items():
            if name not in choices:
                found.append(f"has no {name} (it has {', '.join(choices)})")
            elif value not in choices[name]:
                found.append(f"takes {name} {_ranges(choices[name])}")
        return " and ".join(found)

    def _get_plls_without_dividers(
        self, converter: conv, candidates: List[str]
    ) -> List[str]:
        """Find the PLLs that cannot have the xcvr_pll_dividers of a link.

        Args:
            converter (conv): Converter object connected to FPGA
            candidates (List[str]): PLLs the other settings leave the link.

        Returns:
            List[str]: Those of the candidates the link may not use.

        Raises:
            ValueError: None of the candidates can have the dividers.
        """
        dividers = self._get_for_converter("xcvr_pll_dividers", converter)
        if dividers is None:
            return []
        plls = self._transceiver_models[converter.name].plls
        refused = {
            pll: self._refused_dividers(plls[pll.upper()], dividers)
            for pll in candidates
        }
        if all(refused.values()):
            raise ValueError(
                f"xcvr_pll_dividers {dividers} for {converter.name} fit no "
                + f"PLL this link can use on {self.transceiver_type}: "
                + "; ".join(f"{pll} {why}" for pll, why in refused.items())
            )
        return [pll for pll, why in refused.items() if why]

    def _pin_xcvr_pll_dividers(
        self, converter: conv, excluded_plls: List[str]
    ) -> None:
        """Apply xcvr_pll_dividers to the transceiver model of a converter.

        Args:
            converter (conv): Converter object connected to FPGA
            excluded_plls (List[str]): PLLs the link may not use, as
                _get_pll_pins gives them.
        """
        dividers = self._get_for_converter("xcvr_pll_dividers", converter)
        if dividers is None:
            return
        for name, pll in self._transceiver_models[converter.name].plls.items():
            if name.lower() in excluded_plls or self._refused_dividers(
                pll, dividers
            ):
                continue
            for divider, value in dividers.items():
                setattr(pll, divider.upper(), [value])

    def _allows_fractional_n(self, converter: conv) -> bool:
        """Whether the feedback divider of a link can have a fraction.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            bool: What xcvr_pll_fractional_n says for the link, False when
                xcvr_pll_dividers gives the divider.
        """
        dividers = self._get_for_converter("xcvr_pll_dividers", converter)
        return bool(
            self._get_for_converter("xcvr_pll_fractional_n", converter)
        ) and "n" not in (dividers or {})

    def _set_fractional_n(self, converter: conv) -> None:
        """Apply xcvr_pll_fractional_n to the transceiver model of a link.

        Args:
            converter (conv): Converter object connected to FPGA

        Raises:
            ValueError: The transceiver is not one the setting is for.
        """
        if not self._get_for_converter("xcvr_pll_fractional_n", converter):
            return
        if self.fpga_generation() != "Versal":
            raise ValueError(
                f"xcvr_pll_fractional_n for {converter.name} cannot be "
                + "applied: it is for the LCPLL of a Versal transceiver, "
                + f"and this is a {self.transceiver_type}. Leave it at False"
            )
        lcpll = self._transceiver_models[converter.name].plls["LCPLL"]
        lcpll.force_integer_mode = not self._allows_fractional_n(converter)

    def _missing_divider(
        self, converter: conv, fpga_ref: Union[int, float]
    ) -> str:
        """Tell which feedback divider a lane rate needs and does not have.

        For the message of a solve that found nothing.

        Args:
            converter (conv): Converter object connected to FPGA
            fpga_ref (int, float): Reference of the transceiver in hertz.

        Returns:
            str: "fraction" when no whole feedback divider the settings of
                the link leave makes its lane rate, and xcvr_pll_fractional_n
                would help. "settings" when the transceiver has a divider
                that does and the settings exclude it, and "settings and
                fraction" when that one needs xcvr_pll_fractional_n too.
                "any" when it has none. Empty when a divider the link may
                have does, or when that cannot be told.
        """
        model = self._transceiver_models.get(converter.name)
        plls = self._link_plls.get(converter.name, [])
        dividers = self._get_for_converter("xcvr_pll_dividers", converter)
        if (
            self.fpga_generation() != "Versal"
            or "n" in (dividers or {})
            or not _is_known(converter.bit_clock)
            or not self.ref_clock_min <= fpga_ref <= self.ref_clock_max
        ):
            return ""
        candidates = [model.plls[pll.upper()] for pll in plls]
        link = (converter.bit_clock, fpga_ref)
        if not any(pll.vcos(converter.bit_clock) for pll in candidates) or any(
            pll.makes(*link) for pll in candidates
        ):
            return ""
        allowed = self._allows_fractional_n(converter)
        # A lane never runs from an RPLL with a fraction
        if "lcpll" in plls and model.plls["LCPLL"].makes(*link, fraction=True):
            return "" if allowed else "fraction"
        # The settings are in the dividers of the model of the link
        every = VersalTransceiver(
            parent=self,
            transceiver_type=self.transceiver_type,
            speed_grade=self.speed_grade,
        ).plls
        if any(pll.makes(*link) for pll in every.values()):
            return "settings"
        if every["LCPLL"].makes(*link, fraction=True):
            return "settings" if allowed else "settings and fraction"
        return "any"

    def _pll_settings(self, converter: conv) -> List[str]:
        """List the settings that restrict the transceiver PLL of a link.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            List[str]: Names of those that are set on a Versal part.
        """
        names = (
            "force_rpll",
            "force_lcpll",
            "sys_clk_select",
            "xcvr_pll_dividers",
        )
        return [
            name for name in names if self._get_for_converter(name, converter)
        ]

    def _check_converter_keys(
        self, name: str, value: Dict, links: Optional[List[conv]] = None
    ) -> None:
        """Check that a per-converter setting is keyed by link converters.

        The model handles one link at a time and looks a setting up by the
        converter object of that link. A key of any other kind never
        matches, so the setting would be ignored without notice.

        Args:
            name (str): Name of the setting, for the error message.
            value (Dict): Setting keyed by converter.
            links (List[conv]): Converter objects of the links of the
                system, when they are known. Every key then has to be one
                of them.

        Raises:
            ValueError: A key is not a converter object, is a part that
                has several links, or is not a link of the system.
        """
        valid = ""
        if links is not None:
            valid = ". The links of this system are: " + ", ".join(
                link.name for link in links
            )
        for key in value:
            if not isinstance(key, conv):
                raise ValueError(
                    f"{name} key {key!r} is not a converter object. Key the "
                    + "dict by the converter itself: sys.converter, or "
                    + "sys.converter.adc for one link of a part with several"
                    + valid
                )
            if key._nested:
                nested = ", ".join(
                    f"{link} ({getattr(key, link).name})"
                    for link in key._nested
                )
                raise ValueError(
                    f"{name} key {key.name} is a part with several links. "
                    + f"Key the dict by a link of it instead: {nested}"
                )
            if links is not None and not any(key is link for link in links):
                raise ValueError(
                    f"{name} key {key.name} is another converter object, "
                    + "not one this system has a link for. Key the dict by "
                    + "the converters of the system itself"
                    + valid
                )

    def _check_link_settings(self, links: List[conv]) -> None:
        """Check the per-converter settings against the links of a system.

        A setting keyed by a converter object that is not one of the links
        would be left out of every link without notice. out_clk_select has
        to have one for every link; it is read here as each link reads it,
        before anything is built that could fail in another way.

        Args:
            links (List[conv]): Converter object of every link of the
                system, the sub-converters of a part with several links.

        Raises:
            ValueError: A per-converter setting has a key that is not one
                of the links, or a group of shared_quads an entry, or
                out_clk_select is no selection or leaves a link out.
        """
        for name in self._per_converter_settings:
            value = getattr(self, name)
            if isinstance(value, dict):
                self._check_converter_keys(name, value, links)
        for link in links:
            self._get_out_clk_select(link)
        self._check_shared_quads(links)

    def _get_for_converter(self, name: str, converter: conv) -> Any:
        """Get a setting that can be given per converter, for one converter.

        Args:
            name (str): Name of the setting: one of the names in
                _per_converter_settings.
            converter (conv): Converter object connected to FPGA

        Returns:
            Any: The setting itself when it is not a dict, else the entry
                of the converter. A converter the dict leaves out gets the
                value _per_converter_settings has for the setting. Checked
                as the setter does, and copied when it is a list or a dict.
        """
        value = getattr(self, name)
        if isinstance(value, dict):
            self._check_converter_keys(name, value)
            value = value.get(converter, self._per_converter_settings[name])
        check = self._per_converter_checks.get(name)
        return getattr(self, check)(value) if check else value

    def _freeze_model_setting(
        self, name: str, links: Optional[List[conv]] = None
    ) -> Any:
        """Freeze one setting for the configuration signature.

        A selection is frozen without the order of its list, and one item
        as a list of one. With the links of the system known, a setting
        that can be given per converter is frozen as what each link gets
        from it, which is how the build reads it: ``False``, ``{}`` and
        ``{converter: False}`` are then the same force flag. The keys that
        are no link are kept next to that: where a link may be left out,
        the build refuses such a key whatever its value.

        Args:
            name (str): Name of the setting (attribute of this object).
            links (List[conv]): Converter object of every link of the
                system, when known.

        Returns:
            Any: Value that compares equal to that of a setting the build
            makes the same model from.
        """
        if name == "shared_quads":
            return self._freeze_shared_quads()
        value = getattr(self, name)
        selection = name in self._selection_settings
        if name in self._per_converter_settings:
            left_out = self._per_converter_settings[name]
        elif name == "out_clk_select":
            left_out = self._link_not_named
        else:
            return _freeze_setting(value, selection)
        if links is None:
            return _freeze_setting(value, selection)

        if not isinstance(value, dict):
            frozen = _freeze_setting(value, selection)
            return tuple(frozen for _ in links), frozenset()
        return (
            tuple(
                _freeze_setting(value.get(link, left_out), selection)
                for link in links
            ),
            frozenset(
                key for key in value if not any(key is link for link in links)
            ),
        )

    def _get_pll_pins(
        self, converter: conv
    ) -> Tuple[Dict[str, Any], List[str]]:
        """Work out which transceiver PLLs the link of a converter may use.

        Combines the force_ flags, sys_clk_select, disable_qpll1 and
        xcvr_pll_dividers for the transceiver model of the converter. With
        none of them set nothing is forced and nothing is excluded.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            Tuple: Force flag per PLL ("cpll", "qpll", ...) of the
                transceiver, and the PLLs of it that the solver must not
                use.

        Raises:
            ValueError: The settings contradict each other, select only
                PLLs the transceiver does not have, force one it does not
                have, or give dividers that none of the PLLs left can have.
                Or the lane rate is above what the PLLs left may drive.
        """
        names = {pll: name for name, pll in self._sys_clk_select_plls.items()}
        transceiver = self._transceiver_models[converter.name]
        available = [pll for pll in names if pll.upper() in transceiver.plls]

        force = {
            pll: self._get_for_converter("force_" + pll, converter)
            for pll in names
        }
        for pll in names:
            if force.get(pll) and pll not in available:
                raise ValueError(
                    f"force_{pll} for {converter.name} cannot be applied: "
                    + f"{self.transceiver_type} has no {pll.upper()}. It has "
                    + f"{[names[found] for found in available]}, with a "
                    + "force_ flag each: "
                    + ", ".join(f"force_{found}" for found in available)
                )
        both = [f"force_{pll}" for pll in available if force[pll]]
        if len(both) > 1:
            raise ValueError(
                f"{' and '.join(both)} are both set for {converter.name}, and "
                + "a link runs from one PLL. Set one of them"
            )

        allowed = list(available)
        select = self._get_for_converter("sys_clk_select", converter)
        if select is not None:
            if isinstance(select, str):
                select = [select]
            allowed = [pll for pll in available if names[pll] in select]
            if not allowed:
                raise ValueError(
                    f"sys_clk_select {select} for {converter.name} is not "
                    + f"available on {self.transceiver_type}, which has "
                    + f"{[names[pll] for pll in available]}"
                )
        if self._get_for_converter("disable_qpll1", converter):
            if allowed == ["qpll1"]:
                raise ValueError(
                    f"sys_clk_select {select} for {converter.name} leaves "
                    + "only QPLL1, which disable_qpll1 excludes"
                )
            allowed = [pll for pll in allowed if pll != "qpll1"]

        for pll in available:
            if force[pll] and pll not in allowed:
                by_select = select is not None and names[pll] not in select
                raise ValueError(
                    f"force_{pll} for {converter.name} contradicts "
                    + (
                        f"sys_clk_select {select}"
                        if by_select
                        else "disable_qpll1"
                    )
                )

        excluded = [pll for pll in available if pll not in allowed]
        if select is not None and len(allowed) == 1:
            # One PLL left: the same pin as its force flag
            force[allowed[0]] = True
            excluded = []

        forced = [pll for pll in available if force[pll]]
        left = forced or [pll for pll in available if pll not in excluded]
        too_slow = self._get_plls_below_the_lane_rate(converter, left)
        excluded += too_slow
        left = [pll for pll in left if pll not in too_slow]
        refused = self._get_plls_without_dividers(converter, left)
        self._link_plls[converter.name] = [
            pll for pll in left if pll not in refused
        ]
        return {pll: force[pll] for pll in available}, excluded + refused

    def _get_plls_below_the_lane_rate(
        self, converter: conv, candidates: List[str]
    ) -> List[str]:
        """Find the PLLs that may not drive a link because it is too fast.

        Args:
            converter (conv): Converter object connected to FPGA
            candidates (List[str]): PLLs the settings leave the link.

        Returns:
            List[str]: Those of the candidates the link may not use. None
                for a lane rate that is not known yet.

        Raises:
            ValueError: None of the candidates is left.
        """
        if not _is_known(converter.bit_clock):
            return []
        plls = self._transceiver_models[converter.name].plls
        highest = {pll: plls[pll.upper()].max_lane_rate for pll in candidates}
        found = [
            pll
            for pll, rate in highest.items()
            if _exceeds(converter.bit_clock, rate)
        ]
        if found and found == candidates:
            raise ValueError(
                f"{converter.name} runs at {converter.bit_clock / 1e9:g} Gbps, "
                + f"and the PLL its settings leave it on {self.transceiver_type}"
                + " may drive less: "
                + ", ".join(
                    f"{pll.upper()} up to {highest[pll] / 1e9:g} Gbps"
                    for pll in found
                )
            )
        return found

    @property
    def _ref_clock_max(self) -> int:
        """Get maximum reference clock for config.

        Returns:
            int: Rate in samples per second.

        Raises:
            Exception: Unsupported transceiver type configured.
        """
        # https://www.xilinx.com/support/documentation/data_sheets/ds191-XC7Z030-XC7Z045-data-sheet.pdf # noqa: B950
        if self.transceiver_type == "GTXE2":
            if str(self.speed_grade) == "-3E":
                return 700000000
            else:
                return 670000000
        else:
            raise Exception(
                f"Unknown ref_clock_max for transceiver type {self.transceiver_type}"
            )
            # raise Exception(f"Unknown transceiver type {self.transceiver_type}")

    @property
    def _ref_clock_min(self) -> int:
        """Get minimum reference clock for config.

        Returns:
            int: Rate in samples per second.

        Raises:
            Exception: Unsupported transceiver type configured.
        """
        # https://www.xilinx.com/support/documentation/data_sheets/ds191-XC7Z030-XC7Z045-data-sheet.pdf # noqa: B950
        if self.transceiver_type == "GTXE2":
            return 60000000
        else:
            raise Exception(
                f"Unknown ref_clock_min for transceiver type {self.transceiver_type}"
            )
            # raise Exception(f"Unknown transceiver type {self.transceiver_type}")

    _available_dev_kit_names = list_carriers(vendor="xilinx")

    def setup_by_dev_kit_name(self, name: str) -> None:
        """Configure object based on board name. Ex: zc706, zcu102.

        The board values come from the carrier table in
        :mod:`adijif.fpgas.carriers`.

        Args:
            name (str): Name of dev kit. Ex: zc706, zcu102

        Raises:
            Exception: Unsupported board requested.

        """
        board_name = name.lower()
        if board_name not in self._available_dev_kit_names:
            raise Exception(f"No boardname found in library for {name}")

        get_carrier(board_name).apply(self)
        self.name = name

    def determine_pll(self, bit_clock: int, fpga_ref_clock: int) -> Dict:
        """Determine if configuration is possible with CPLL or QPLL.

        CPLL is checked first and will check QPLL if that case is
        invalid.

        This is only used for brute-force implementations.

        Args:
            bit_clock (int): Equivalent to lane rate in bits/second
            fpga_ref_clock (int): System reference clock

        Returns:
            Dict: Dictionary of PLL configuration
        """
        try:
            info = self.determine_cpll(bit_clock, fpga_ref_clock)
        except CPLLConfigurationError:
            info = self.determine_qpll(bit_clock, fpga_ref_clock)
        return info

    def get_required_clock_names(self) -> List[str]:
        """Get list of strings of names of requested clocks.

        This list of names is for the clocks defined by get_required_clocks

        Returns:
            List[str]: List of strings of clock names in order

        Raises:
            Exception: Clock have not been enumerated aka get_required_clocks not
                not called yet.
        """
        if not self._clock_names:
            raise Exception(
                "get_required_clocks must be run to generated"
                + " dependent clocks before names are available"
            )
        return self._clock_names

    def get_config(
        self,
        converter: conv,
        fpga_ref: Union[float, int],
        solution: Optional[CpoSolveResult] = None,
    ) -> Union[List[Dict], Dict]:
        """Extract configurations from solver results.

        Collect internal FPGA configuration and output clock definitions.

        Args:
            converter (conv): Converter object connected to FPGA who config is
                collected
            fpga_ref (int or float): Reference clock generated for FPGA for specific
                converter
            solution (CpoSolveResult): CPlex solution and only needed for CPlex
                solver

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration.

        Raises:
            Exception: Invalid PLL configuration.
        """
        out = []
        if solution:
            self._solution = solution

        self._last_config = solution  # needed for draw

        for config in self.configs:
            pll_config: Dict[str, Union[str, int, float]] = {}

            # Filter out other converters
            # FIXME: REIMPLEMENT BETTER
            if (
                converter.name + "_use_cpll" not in config.keys()
                and converter.name + "_use_rpll" not in config.keys()
            ):
                continue

            pll_config = self._transceiver_models[converter.name].get_config(
                config, converter, fpga_ref
            )
            # cpll = self._get_val(config[converter.name + "_use_cpll"])
            # qpll = self._get_val(config[converter.name + "_use_qpll"])
            # if converter.name + "_use_qpll1" in config.keys():
            #     qpll1 = self._get_val(config[converter.name + "_use_qpll1"])
            # else:
            #     qpll1 = False

            # SERDES output mux
            if pll_config["type"] == "cpll":
                pll_config["sys_clk_select"] = "XCVR_CPLL"
            elif pll_config["type"] == "qpll":
                pll_config["sys_clk_select"] = "XCVR_QPLL0"
            elif pll_config["type"] == "qpll1":
                pll_config["sys_clk_select"] = "XCVR_QPLL1"
            elif pll_config["type"] == "rpll":
                pll_config["sys_clk_select"] = "XCVR_RPLL"
            elif pll_config["type"] == "lcpll":
                pll_config["sys_clk_select"] = "XCVR_LCPLL"
            else:
                raise Exception("Invalid PLL type")

            pll_config["out_clk_select"] = self._get_val(
                config[converter.name + "_out_clk_select"]
            )
            pll_config["out_clk_select"] = self._out_clk_selections[
                pll_config["out_clk_select"]
            ]

            from_device_clock = (
                self._get_link_clock_source(converter) == "device_clock"
            )
            if (
                pll_config["out_clk_select"] == "XCVR_PROGDIV_CLK"
                and not from_device_clock
            ):
                progdiv = self._get_val(
                    config[converter.name + "_progdiv_times2"]
                )
                if float(int(progdiv / 2) * 2) != float(progdiv):
                    raise Exception(
                        f"PROGDIV divider {progdiv} is not an integer, "
                        + "this is not supported by the solver"
                    )
                progdiv = progdiv / 2
                progdiv = int(progdiv)

                # Check if we need progdiv really
                out_clk_select = self._get_out_clk_select(converter)
                if progdiv == 1 and "XCVR_REFCLK" in out_clk_select:
                    # Change to XCVR_REFCLK
                    pll_config["out_clk_select"] = "XCVR_REFCLK"
                elif progdiv == 2 and "XCVR_REFCLK_DIV2" in out_clk_select:
                    # Change to XCVR_REFCLK_DIV2
                    pll_config["out_clk_select"] = "XCVR_REFCLK_DIV2"
                else:
                    if progdiv not in self._get_progdiv():
                        raise Exception(
                            f"PROGDIV divider {progdiv} not available for "
                            + f"transceiver type {self.transceiver_type}"
                        )
                    pll_config["progdiv"] = progdiv

            source = self._get_val(
                config[converter.name + "_device_clock_source"]
            )
            pll_config["device_clock_source"] = (
                self._device_clock_source_options[source]
            )
            if pll_config["device_clock_source"] != "external":
                # No clock chip output says so
                pll_config["device_clock_rate"] = self._get_link_layer_output(
                    converter
                )[0]
            if from_device_clock:
                pll_config["link_clock_source"] = "device_clock"
            if converter.sysref_source == "fabric":
                # No clock chip output has it
                period = self._get_for_converter("sysref_period", converter)
                device_clock = self._get_link_layer_output(converter)[0]
                pll_config["sysref_source"] = "fabric"
                pll_config["sysref_period"] = period
                pll_config["sysref_rate"] = device_clock / period
            pll_config["transport_samples_per_clock"] = self._sps[
                converter.name
            ]
            pll_config["use_gearbox"] = self._use_gearbox[converter.name]
            size = self._link_sizes[converter.name]
            if size["instances"] > 1:
                # A link of one chip has the M and L of its converter
                pll_config["jesd"] = dict(size)

            out.append(pll_config)

        if len(out) == 1:
            out = out[0]  # type: ignore
        return out

    def _get_conv_prop(
        self, conv: conv, prop: Union[str, dict]
    ) -> Union[int, float, str]:
        """Helper to extract nested properties if present.

        Args:
            conv (conv): Converter object
            prop (str,dict): Property to extract

        Raises:
            Exception: Converter does not have property

        Returns:
            Union[int,float,str]: Value of property
        """
        if isinstance(prop, dict):
            if conv not in prop:
                raise Exception(f"Converter {conv.name} not found in config")
            return prop[conv]
        return prop

    def _get_progdiv(self) -> Union[List[int], List[float]]:
        """Get programmable SERDES dividers for FPGA.

        Raises:
            Exception: PRODIV is not available for transceiver type.

        Returns:
            List[int,float]: Programmable dividers for FPGA
        """
        if self.transceiver_type in ["GTYE3", "GTHE3"]:
            return [1, 4, 5, 8, 10, 16, 16.5, 20, 32, 33, 40, 64, 66, 80, 100]
        elif self.transceiver_type in ["GTYE4", "GTHE4"]:
            return [
                1,
                4,
                5,
                8,
                10,
                16,
                16.5,
                20,
                32,
                33,
                40,
                64,
                66,
                80,
                100,
                128,
                132,
            ]
        elif self.transceiver_type in ["GTYE5", "GTYP"]:
            # Versal PROGDIV - extended range for higher data rates
            return [
                1,
                4,
                5,
                8,
                10,
                16,
                16.5,
                20,
                32,
                33,
                40,
                64,
                66,
                80,
                100,
                128,
                132,
                160,
                165,
            ]
        else:
            raise Exception(
                "PROGDIV is not available for FPGA transciever type "
                + str(self.transceiver_type)
            )

    def _get_link_size(self, converter: conv) -> Dict[str, int]:
        """Get the converters and lanes of one link of the FPGA.

        Identical chips share the link: the link layer has the lanes and
        the transport layer the converters of all of them.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            Dict[str, int]: ``instances``, the number of chips, and ``M``
            and ``L`` over all of them.
        """
        chips = converter.instances
        return {
            "instances": chips,
            "M": int(chips * converter.M),
            "L": int(chips * converter.L),
        }

    def _get_data_path(self, converter: conv) -> Tuple[float, int, float]:
        """Get the octets per lane each layer of an FPGA link works on.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            Tuple: Octets of a lane per frame (F), per cycle of the link
                clock and per cycle of the device clock.

        Raises:
            Exception: Invalid JESD class.
        """
        size = self._get_link_size(converter)
        if converter.jesd_class == "jesd204b":
            data_path_width = 4  # Bytes
        elif converter.jesd_class == "jesd204c":
            data_path_width = 8  # Bytes
        else:
            raise Exception("Invalid JESD class")

        # From https://github.com/analogdevicesinc/hdl/blob/807916e03713ea56d8c869c792fd0491a5313e1c/library/jesd204/scripts/jesd204.tcl#L426 # noqa: B950
        F = size["M"] * converter.S * converter.Np / (8 * size["L"])
        if F in [3, 6, 12, 24]:
            tpl_data_path_width = F
            while tpl_data_path_width < data_path_width:
                tpl_data_path_width = tpl_data_path_width * 2
        else:
            tpl_data_path_width = max(F, data_path_width)
        return F, data_path_width, tpl_data_path_width

    def _get_link_layer_output(self, converter: conv) -> Tuple[Any, Any, bool]:
        """Work out the clock at the output of the link layer of one link.

        This is the device clock. It is the link clock, unless the frames
        need a wider data path than the link layer has: then the gearbox of
        the link layer changes the width, and the rate with it.

        Args:
            converter (conv): Converter object connected to FPGA

        Returns:
            Tuple: Rate of the device clock, a solver expression when the
                sample clock is one, samples per device clock, which follow
                from the framing alone, and whether the gearbox is used.
        """
        size = self._get_link_size(converter)
        L, M, Np = size["L"], size["M"], converter.Np
        _, data_path_width, tpl_data_path_width = self._get_data_path(converter)
        link_layer_div = 40 if converter.jesd_class == "jesd204b" else 66

        if data_path_width == tpl_data_path_width:
            sps = L * 8 * data_path_width / (M * Np)
            assert float(int(sps)) == float(sps), "SPS must be an integer"
            return converter.sample_clock / sps, sps, False

        rate = (
            converter.bit_clock
            / link_layer_div
            * data_path_width
            / tpl_data_path_width
        )
        # As above for the width behind the gearbox: the coding takes the
        # same part of the lane rate in the 40 or 66 bits of a link clock
        return rate, L * 8 * tpl_data_path_width / (M * Np), True

    def _check_link_clock_from_device_clock(
        self, converter: conv, sources: List[str], use_gearbox: bool
    ) -> None:
        """Check a link whose link clock comes from the device clock source.

        Args:
            converter (conv): Converter object connected to FPGA
            sources (List[str]): Sources of its device clock.
            use_gearbox (bool): The link layer changes the data width.

        Raises:
            ValueError: The device clock would come from the link clock and
                the link clock from the device clock, or the two are one
                clock and have different rates.
        """
        if "link_clock" in sources:
            raise ValueError(
                f"The clocks of {converter.name} have no source: "
                "device_clock_source link_clock takes the device clock from "
                "the link clock, and link_clock_source device_clock the "
                "link clock from the device clock"
            )
        if use_gearbox and "fabric" not in sources:
            raise ValueError(
                f"link_clock_source device_clock for {converter.name} needs "
                "a device clock at the rate of the link clock, and the "
                "gearbox this framing needs makes them different. Only a "
                "clock generator in the fabric (device_clock_source fabric) "
                "makes both"
            )

    def _check_given_ref_clock(
        self,
        converter: conv,
        fpga_ref: Any,  # noqa: ANN401
    ) -> None:
        """Compare a reference whose rate is a number with its rules.

        The solver could only say that there is no solution.

        Args:
            converter (conv): Converter object connected to FPGA
            fpga_ref (Any): Transceiver reference, a number or an expression.

        Raises:
            ValueError: The transceiver does not take the rate, or
                ref_clock_constraint asks for another one.
        """
        if not _is_known(fpga_ref):
            return
        what = f"The transceiver reference of {converter.name} is {fpga_ref} Hz"
        if not self.ref_clock_min <= fpga_ref <= self.ref_clock_max:
            raise ValueError(
                f"{what}, and a {self.transceiver_type} takes "
                f"{self.ref_clock_min} to {self.ref_clock_max} Hz"
            )
        if not _is_known(converter.bit_clock):
            return
        link_clock = converter.bit_clock / (
            40 if converter.jesd_class == "jesd204b" else 66
        )
        wanted = {
            "CORE_CLOCK": link_clock,
            "CORE_CLOCK_DIV2": link_clock / 2,
        }.get(self.ref_clock_constraint, fpga_ref)
        if not self._same_rate(fpga_ref, wanted):
            raise ValueError(
                f"{what}, and ref_clock_constraint "
                f"{self.ref_clock_constraint} asks for {wanted} Hz. Set it "
                "to Unconstrained for a reference that is not tied to the "
                "link clock"
            )

    def _drop_selects_beyond_the_reference(
        self, converter: conv, options: List[int], out_clk_rate: Any
    ) -> List[int]:
        """Leave out the selects whose reference the transceiver cannot take.

        XCVR_REFCLK and XCVR_REFCLK_DIV2 fix the reference to a multiple of
        the lane rate. Next to a limit it does not meet that is a
        contradiction on one clock, which CP Optimizer can return a
        solution for.

        Args:
            converter (conv): Converter object connected to FPGA
            options (List[int]): Indices of the output clock selects.
            out_clk_rate (Any): Rate the output clock needs. In a rate
                search it is a solver expression, and nothing is left out:
                the check after the solve has the limits as well.

        Returns:
            List[int]: The selects with a reference within the limits.

        Raises:
            ValueError: None is left.
        """
        if not isinstance(out_clk_rate, (int, float)):
            return options
        references = {0: out_clk_rate, 1: 2 * out_clk_rate}
        beyond = {
            option: references[option]
            for option in options
            if option in references
            and not self.ref_clock_min
            <= references[option]
            <= self.ref_clock_max
        }
        left = [option for option in options if option not in beyond]
        if left:
            return left
        needs = " and ".join(
            f"{self._out_clk_selections[option]} needs a reference of "
            f"{rate / 1e6:g} MHz"
            for option, rate in beyond.items()
        )
        raise ValueError(
            f"No out_clk_select is left for {converter.name} at "
            f"{converter.bit_clock / 1e9:g} Gbps: {needs}, and the "
            f"{self.transceiver_type} takes {self.ref_clock_min / 1e6:g} to "
            f"{self.ref_clock_max / 1e6:g} MHz. Allow another one, such as "
            "XCVR_PROGDIV_CLK where the transceiver has it"
        )

    def _set_link_layer_requirements(
        self,
        converter: conv,
        fpga_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ],
        config: Dict,
        link_out_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ] = None,
    ) -> Dict:
        """Set link layer constraints for downstream FPGA logic.

        The link layer is driven from the XCVR core which can route the
        following signals to the link layer input:
        - External Ref
        - External Ref / 2
        - {CPLL,QPLL0,QPLL1} / PROGDIV

        The link layer input has a hard requirement that is must be at:
        - JESD204B: lane rate (bit clock) / 40 or lane rate (bit clock) / 80
        - JESD204C: lane rate (bit clock) / 66

        The link layer output rate will be equivalent to sample clock / N, where
        N is an integer. Note the smaller N, the more channeling it can be to
        synthesize the design. This output clock can be separate or be the same
        as the XCVR reference.

        Based on this info, we set up the problem where we define N (sample per
        clock increase), and set the lane rate based on the current converter
        JESD config.

        A link whose link clock comes from the source of the device clock
        leaves the XCVR output unused. There is then nothing to route, and
        of several output clock selects the first is reported.

        In 64B66B the XCVR output of a GTH runs at twice the link layer
        input, which is that output divided by two in the fabric.

        Args:
            converter (conv): Converter object connected to FPGA
            fpga_ref (int or GKVariable): Reference clock generated for FPGA
            config (Dict): Dictionary of clocking rates and dividers for link
                layer
            link_out_ref (int or GKVariable): Reference clock generated for FPGA
                link layer output

        Returns:
            Dict: Dictionary of clocking rates extended with dividers for link
                layer

        Raises:
            Exception: Link layer output clock select invalid
            ValueError: No output clock select is left for the constraint
                on the reference clock or for its limits, or the link
                clock of a GTH in 64B66B is not to come from the XCVR
                output.
        """
        if converter.jesd_class == "jesd204b":
            link_layer_div = 40
        elif converter.jesd_class == "jesd204c":
            link_layer_div = 66
        link_layer_input_rate = converter.bit_clock / link_layer_div

        # Always a list, so the tests below are on whole names
        out_clk_select = self._get_out_clk_select(converter)

        out_clk_select_options = []
        if "XCVR_REFCLK" in out_clk_select:
            out_clk_select_options.append(0)
        if "XCVR_REFCLK_DIV2" in out_clk_select:
            out_clk_select_options.append(1)
        if "XCVR_PROGDIV_CLK" in out_clk_select:
            out_clk_select_options.append(2)

        ratio = self._get_out_clk_ratio(converter.jesd_class)
        if self._get_link_clock_source(converter) == "device_clock":
            if ratio != 1:
                raise ValueError(
                    f"The link clock of {converter.name} has to come from "
                    f"the output clock of the transceiver: a "
                    f"{self.transceiver_type} needs a clock of twice the "
                    "link clock in 64B66B, which a device clock is not. Set "
                    "link_clock_source to out_clk"
                )
            config[converter.name + "_out_clk_select"] = out_clk_select_options[
                0
            ]
            return config, link_layer_input_rate

        # Do not multiply by one: in a rate search this is an expression
        out_clk_rate = link_layer_input_rate
        if ratio != 1:
            out_clk_rate = link_layer_input_rate * ratio
            if self.ref_clock_constraint != "Unconstrained":
                # The reference is the link clock or half of it, and the
                # output clock is more than that
                out_clk_select_options = [
                    option for option in out_clk_select_options if option == 2
                ]
            if not out_clk_select_options:
                raise ValueError(
                    f"out_clk_select {out_clk_select} for {converter.name} "
                    "contradicts ref_clock_constraint "
                    f"{self.ref_clock_constraint}: in 64B66B the output "
                    f"clock of a {self.transceiver_type} is twice the link "
                    "clock, so the reference is at least lane rate / 33. "
                    "Set ref_clock_constraint to Unconstrained, or allow "
                    "XCVR_PROGDIV_CLK"
                )

        out_clk_select_options = self._drop_selects_beyond_the_reference(
            converter, out_clk_select_options, out_clk_rate
        )

        # Quick check for progdiv since it doesn't require the solver
        if out_clk_select_options == [2]:
            progdiv = self._get_progdiv()
            # Not bit_clock / link_layer_input_rate: in a rate search the
            # lane rate is a solver expression
            div = link_layer_div // ratio
            if div not in progdiv:
                raise Exception(
                    f"Cannot use PROGDIV since required divider {div},"
                    + f" only available {progdiv}"
                )

        config[converter.name + "_out_clk_select"] = self._convert_input(
            out_clk_select_options, converter.name + "_out_clk_select"
        )

        if "XCVR_PROGDIV_CLK" in out_clk_select:
            progdiv = self._get_progdiv()
            progdiv_times2 = [i * 2 for i in progdiv]
            # Check that casting to int is valid
            for i in progdiv_times2:
                if i != int(i):
                    raise Exception(
                        f"PROGDIV times 2 divider {i} is not an integer, "
                        + "this is not supported by the solver"
                    )
            progdiv_times2 = [int(i) for i in progdiv_times2]
            config[converter.name + "_progdiv_times2"] = self._convert_input(
                progdiv_times2, converter.name + "_progdiv"
            )

        self._add_equation(
            [
                if_then(
                    config[converter.name + "_out_clk_select"]
                    == 0,  # XCVR_REFCLK
                    self._same_rate(fpga_ref, out_clk_rate),
                ),
                if_then(
                    config[converter.name + "_out_clk_select"]
                    == 1,  # XCVR_REFCLK_DIV2
                    self._same_rate(fpga_ref, out_clk_rate * 2),
                ),
            ]
        )

        if "XCVR_PROGDIV_CLK" in out_clk_select:
            self._add_equation(
                [
                    if_then(
                        config[converter.name + "_out_clk_select"]
                        == 2,  # XCVR_PROGDIV_CLK
                        converter.bit_clock * 2
                        == out_clk_rate
                        * config[converter.name + "_progdiv_times2"],
                    ),
                ]
            )

        return config, link_layer_input_rate

    def _setup_quad_tile(
        self,
        converter: conv,
        fpga_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ],
        link_out_ref: Union[
            None, int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ] = None,
    ) -> Dict:
        """Configure FPGA {Q/C}PLL tile.

        Args:
            converter (conv): Converter object(s) connected to FPGA
            fpga_ref: Reference clock for FPGA. ``int`` or one of
                ``GKVariable``, ``GK_Intermediate``, ``GK_Operators``,
                ``CpoIntVar`` for a solver expression.
            link_out_ref: Link layer output reference clock. Same type
                set as ``fpga_ref``, or ``None`` to omit the separate
                link clock.

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration

        Raises:
            Exception: Unsupported solver, or the converter's lane rate
                is outside the line rates of the transceiver.
        """
        # The GT wizard rejects out-of-range line rates; fail the solve
        # early with a clear message instead of emitting an unbuildable
        # configuration. In rate-search flows bit_clock is a solver
        # expression, so the limits become solver constraints there.
        if isinstance(converter.bit_clock, (int, float)):
            if _exceeds(converter.bit_clock, self.max_lane_rate):
                raise Exception(
                    f"Lane rate {converter.bit_clock / 1e9:.4f} Gbps for "
                    f"converter {converter.name} exceeds the "
                    f"{self.transceiver_type} maximum of "
                    f"{self.max_lane_rate / 1e9} Gbps"
                )
            if _exceeds(self.min_lane_rate, converter.bit_clock):
                raise Exception(
                    f"Lane rate {converter.bit_clock / 1e9:.4f} Gbps for "
                    f"converter {converter.name} is below the "
                    f"{self.transceiver_type} minimum of "
                    f"{self.min_lane_rate / 1e9} Gbps"
                )
        else:
            self._add_equation([converter.bit_clock <= self.max_lane_rate])
            if self.min_lane_rate:
                self._add_equation([converter.bit_clock >= self.min_lane_rate])

        # Add reference clock constraints
        self._check_given_ref_clock(converter, fpga_ref)
        self._add_equation(
            [fpga_ref >= self.ref_clock_min, fpga_ref <= self.ref_clock_max]
        )

        if converter.jesd_class == "jesd204b":
            core_clock = converter.bit_clock / 40
        else:
            core_clock = converter.bit_clock / 66

        if self.ref_clock_constraint == "CORE_CLOCK":
            self._add_equation([self._same_rate(fpga_ref, core_clock)])
        elif self.ref_clock_constraint == "CORE_CLOCK_DIV2":
            self._add_equation([self._same_rate(fpga_ref, core_clock / 2)])

        # Add transceiver
        config = {}
        if self.fpga_generation() == "7000":
            self._transceiver_models[converter.name] = SSTransceiver(
                parent=self,
                transceiver_type=self.transceiver_type,
                speed_grade=self.speed_grade,
            )
        elif self.fpga_generation() in ["Ultrascale", "Ultrascale+"]:
            self._transceiver_models[converter.name] = USPTransceiver(
                parent=self,
                transceiver_type=self.transceiver_type,
                speed_grade=self.speed_grade,
            )
        elif self.fpga_generation() == "Versal":
            self._transceiver_models[converter.name] = VersalTransceiver(
                parent=self,
                transceiver_type=self.transceiver_type,
                speed_grade=self.speed_grade,
            )
        else:
            raise Exception(
                f"Unsupported FPGA generation {self.fpga_generation()}"
            )

        # Handle force PLLs for nested devices and multiple converters
        force, excluded_plls = self._get_pll_pins(converter)

        for pll, forced in force.items():
            setattr(
                self._transceiver_models[converter.name],
                f"force_{pll}",
                forced,
            )

        self._transceiver_models[converter.name].shares_a_quad = bool(
            self._quad_mates(converter)
        )

        self._pin_qpll_clkout_rate(converter)
        self._pin_xcvr_pll_dividers(converter, excluded_plls)
        self._set_fractional_n(converter)

        config = self._transceiver_models[converter.name].add_constraints(
            config, fpga_ref, converter
        )
        config[converter.name + "_fpga_ref"] = fpga_ref

        # Keep the solver off the PLLs this link may not use
        for pll in excluded_plls:
            self._add_equation([config[converter.name + "_use_" + pll] == 0])

        # Add constraints for link clock and transport clock
        # Link clock in must be lane rate / 40 or lane rate / 66
        # Link clock out and transport must be sample rate / SPS

        # Add constraints for link clock input
        config, link_layer_input_rate = self._set_link_layer_requirements(
            converter, fpga_ref, config, None
        )

        # Add device clock constraints
        # Device clock drives the output clock for the link layer and the
        # transport clock. It is sample_rates / SPS
        device_clock_rate, sps, use_gearbox = self._get_link_layer_output(
            converter
        )
        self._sps[converter.name] = sps
        self._use_gearbox[converter.name] = use_gearbox
        self._link_sizes[converter.name] = self._get_link_size(converter)
        if converter.sysref_source == "fabric":
            self._check_sysref_period(converter)

        sources = self._get_for_converter("device_clock_source", converter)
        if self._get_link_clock_source(converter) == "device_clock":
            self._check_link_clock_from_device_clock(
                converter, sources, use_gearbox
            )
        if "external" in sources and link_out_ref is None:
            raise Exception(
                f"The device clock of {converter.name} can come from the "
                "clock chip (device_clock_source external), and no clock "
                "was given for it"
            )
        # Quick check for non-solver case(s)
        if set(sources) == {"link_clock"} and use_gearbox:
            raise Exception(
                "Configuration not possible if device_clock_source is link_clock\n"
                + f"Device clock rate {device_clock_rate} != Link layer input "
                + f"rate {link_layer_input_rate}"
            )
        if set(sources) == {"external"} and _is_known(link_out_ref):
            self._connect_rates(
                link_out_ref,
                device_clock_rate,
                f"The device clock of {converter.name}",
            )
        options = self._device_clock_source_options
        source = self._convert_input(
            [index for index, name in enumerate(options) if name in sources],
            converter.name + "_device_clock_source",
        )
        config[converter.name + "_device_clock_source"] = source
        rules = [
            if_then(
                source == options.index("link_clock"),
                link_layer_input_rate == device_clock_rate,
            ),
        ]
        if link_out_ref is not None:
            rules = [
                if_then(
                    source == options.index("external"),
                    self._same_rate(link_out_ref, device_clock_rate),
                ),
                *rules,
                if_then(
                    source == options.index("ref_clock"),
                    self._same_rate(fpga_ref, link_out_ref),
                ),
            ]
        if "ref_clock" in sources:
            rules.append(
                if_then(
                    source == options.index("ref_clock"),
                    self._same_rate(fpga_ref, device_clock_rate),
                )
            )
        self._add_equation(rules)

        # Add device clock and ref clock interaction
        device_clock = (
            link_out_ref if "external" in sources else device_clock_rate
        )
        if not self.device_clock_and_ref_clock_relation == "NA":
            if (
                self.device_clock_and_ref_clock_relation
                == "ref_clock_2x_device_clock"
            ):
                self._add_equation(
                    [self._same_rate(fpga_ref, 2 * device_clock)]
                )
            elif (
                self.device_clock_and_ref_clock_relation
                == "ref_clock_eq_device_clock"
            ):
                self._add_equation([self._same_rate(fpga_ref, device_clock)])
            else:
                raise Exception(
                    "Invalid device clock and reference clock \n"
                    + f"relation {self.device_clock_and_ref_clock_relation}"
                )

        return config

    def get_required_clocks(
        self,
        converter: conv,
        fpga_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ],
        link_out_ref: Union[
            int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar
        ] = None,
    ) -> List:
        """Get necessary clocks for QPLL/CPLL configuration.

        Args:
            converter (conv): Converter object of converter connected to
                FPGA
            fpga_ref (int, GKVariable, GK_Intermediate, GK_Operators, CpoIntVar):
                Abstract or concrete reference to FPGA reference clock
            link_out_ref (int or GKVariable): Reference clock generated for FPGA
                link layer output, also called device clock

        Returns:
            List: List of solver variables and constraints

        Raises:
            Exception: If solver is not valid
            Exception: Link layer out clock required
        """
        if self.ref_clock_min == -1 or self.ref_clock_max == -1:
            raise Exception("ref_clock_min or ref_clock_max not set")
        if "_get_converters" in dir(converter):
            converter = (
                converter._get_converters()  # type: ignore
            )  # Handle nested converters

        if not isinstance(converter, list):
            converter = [converter]  # type: ignore

        # if self.solver == "gekko":
        #     self.config = {
        #         "fpga_ref": self.model.Var(
        #             # integer=True,
        #             lb=self.ref_clock_min,
        #             ub=self.ref_clock_max,
        #             value=self.ref_clock_min,
        #         )
        #     }
        # elif self.solver == "CPLEX":
        #     # self.config = {
        #     #     "fpga_ref": integer_var(
        #     #         self.ref_clock_min, self.ref_clock_max, "fpga_ref"
        #     #     )
        #     # }
        #     pass
        # else:
        #     raise Exception(f"Unknown solver {self.solver}")

        # https://www.xilinx.com/support/documentation/user_guides/ug476_7Series_Transceivers.pdf # noqa: B950

        # clock_names = ["fpga_ref"]
        clock_names = []
        self.config = {}
        if self.force_single_quad_tile:
            raise Exception("force_single_quad_tile==1 not implemented")
        else:
            #######################
            # self.configs = []
            self.dev_clocks = []
            self.ref_clocks = []
            # obs = []
            for cnv in converter:  # type: ignore
                # rsl = self._get_conv_prop(
                #     cnv, self.requires_separate_link_layer_out_clock
                # )
                # if link_out_ref is None and rsl:
                #     raise Exception("Link layer out clock required")

                clock_names.append(cnv.name + "fpga_ref")
                # self.config[cnv.name+"fpga_ref"] = interval_var(
                #     self.ref_clock_min, self.ref_clock_max, name=cnv.name+"fpga_ref"
                # )
                self.config[cnv.name + "fpga_ref"] = fpga_ref
                self.ref_clocks.append(self.config[cnv.name + "fpga_ref"])
                if (
                    link_out_ref is not None
                ):  # self.requires_separate_link_layer_out_clock:
                    self.config[cnv.name + "link_out_ref"] = link_out_ref
                    self.ref_clocks.append(
                        self.config[cnv.name + "link_out_ref"]
                    )
                    config = self._setup_quad_tile(
                        cnv,
                        self.config[cnv.name + "fpga_ref"],
                        self.config[cnv.name + "link_out_ref"],
                    )
                else:
                    config = self._setup_quad_tile(
                        cnv, self.config[cnv.name + "fpga_ref"]
                    )
                self.configs.append(config)
                self._share_quads(cnv)
                # FPGA also requires clock at device clock rate
                if self.request_device_clock:
                    self.dev_clocks.append(cnv.device_clock)
                    clock_names.append(cnv.name + "_fpga_device_clock")

        self._clock_names = clock_names

        # return [self.config["fpga_ref"]] + self.dev_clocks
        return self.ref_clocks + self.dev_clocks
