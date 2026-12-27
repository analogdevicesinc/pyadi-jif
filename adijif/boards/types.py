"""Data types of the board presets.

A board is described in two parts that live in different modules:

- the **design** (``adijif/boards/designs``): what is on the board and how a
  configuration of it is wired and framed. These are the solver inputs:
  :class:`BoardSpec`, :class:`Variant`, :class:`LinkSetup`.
- the **reference** (``adijif/boards/releases/<release>``): what one release
  ships for the board, value by value, each with the source it was read
  from: :class:`KuiperEntry`, :class:`Reference`, :class:`Val`.

All of them are frozen dataclasses built from Python literals. Mappings are
wrapped read-only and sequences become tuples, so a value cannot change after
it is registered. The classes compare by value and are deliberately not
hashable: they hold mappings, and nothing in the package keys on them.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Callable, Mapping, Union

Number = Union[int, float, Fraction]

SOURCES = ("dt", "runtime", "hdl", "profile", "part", "derived")
"""Where an expected value comes from.

``dt``
    the device tree the release ships.
``runtime``
    a value a Linux driver computes when it starts, read from the driver
    source. It wins over the device tree where the two disagree.
``hdl``
    a parameter of the HDL project or its ``make_parameters``.
``profile``
    a device profile file.
``part``
    fixed in the part itself. A driver of the release reads it back from the
    part, and the number is in the data sheet only: no file of the release
    states it. It is compared, and a value that agrees says ``design``,
    because the model has the number from the same data sheet.
``derived``
    worked out from the other values. It is reported and not compared,
    except for two values of a Versal transceiver, see
    :func:`adijif.boards.reference.compared_derivations`.
"""

JESD_ENCODINGS = {"jesd204b": (10, 8), "jesd204c": (66, 64)}
"""Line bits per data bits of each JESD class a link can have: 8B10B for
204B and 64B66B for 204C."""

STATUSES = ("ready", "partial", "blocked")
PINS = ("reference", "topology")


def _frozen(value: Any) -> Any:
    """Return a read-only copy of a literal.

    Args:
        value: Mapping, list, tuple or scalar.

    Returns:
        Any: Mappings as ``MappingProxyType``, lists and tuples as tuples,
        both applied to nested values as well. Everything else unchanged.
    """
    if isinstance(value, Mapping):
        return MappingProxyType({k: _frozen(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_frozen(v) for v in value)
    return value


def _freeze_fields(obj: Any) -> None:
    """Make the mapping and sequence fields of a frozen dataclass read-only.

    Args:
        obj: Instance under construction (called from ``__post_init__``).
    """
    for item in fields(obj):
        value = getattr(obj, item.name)
        if isinstance(value, (Mapping, list, tuple)):
            object.__setattr__(obj, item.name, _frozen(value))


@dataclass(frozen=True)
class Val:
    """One expected value and where it comes from.

    A bare literal in a reference means ``Val(literal, "dt")``.
    """

    value: Any
    """The value: a count or divider (an integer), a rate in hertz (a
    float, or a ``Fraction`` when it is not a whole number of hertz), a
    name, or a sequence of these. Give a rate exactly: ``Fraction(10**9,
    3)`` and not the ``333333333`` of a device tree, which goes in
    ``alt``. A rate is compared and pinned within one hertz, a count
    exactly."""

    source: str = "dt"
    """One of :data:`SOURCES`."""

    alt: Mapping[str, Any] = field(default_factory=dict)
    """Values of the sources that disagree with ``value``, by source name.
    Ex: ``{"hdl": "QPLL0"}``."""

    cite: str = ""
    """File and line the value was read from."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Check the source name and freeze ``alt``.

        Raises:
            ValueError: Unknown source name.
        """
        if self.source not in SOURCES:
            raise ValueError(
                f"Unknown source {self.source!r}. Choices: {', '.join(SOURCES)}"
            )
        _freeze_fields(self)

    @property
    def asserted(self) -> bool:
        """Whether a source of the release or the part itself has the value.

        A solved value is compared with it. One that is derived is only
        reported, except as
        :func:`adijif.boards.reference.compared_derivations` says.
        """
        return self.source != "derived"


def as_val(value: Any) -> Val:
    """Wrap a bare literal as a device tree value.

    Args:
        value: A :class:`Val` or a literal.

    Returns:
        Val: ``value`` itself when it already is one.
    """
    return value if isinstance(value, Val) else Val(value)


def _vals(mapping: Mapping[str, Any]) -> Mapping[str, Val]:
    """Wrap every value of a mapping with :func:`as_val`.

    Args:
        mapping: Values by name.

    Returns:
        Mapping[str, Val]: Read-only mapping.
    """
    return MappingProxyType({k: as_val(v) for k, v in mapping.items()})


@dataclass(frozen=True)
class ConverterSlot:
    """One converter part on the board."""

    slot: str
    """Name the links and roles use for the part. Ex: ``"adc"``."""

    part: str
    """adijif converter name. Ex: ``"ad9680"``."""

    instances: int = 1
    """How many times the links of the slot exist. Identical chips that
    share the slot (FMCOMMS8 has two), or one chip with a second,
    identical link side (side B of an AD9084). The links, rates and clocks
    are stated once, for one instance. It is set as ``instances`` on the
    converter object, which gives the FPGA link the lanes and the M and L
    of all of them (:attr:`RefLink.fpga_jesd`). The model asks for one
    clock of each kind: the outputs that clock the other chips have the
    same roles in the reference."""

    attrs: Mapping[str, Any] = field(default_factory=dict)
    """Attributes set on the converter object for every build. The dividers
    of an on-chip PLL among them are pins: they are set under
    ``pin="reference"`` only. Ex: ``{"clocking_option": "integrated_pll"}``."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the mapping fields."""
        _freeze_fields(self)


@dataclass(frozen=True)
class ClockNode:
    """A clock chip, or a fixed clock source."""

    name: str
    """Name on the board. Ex: ``"clk0"``."""

    part: str
    """adijif clock name. Ex: ``"ad9523_1"``."""

    vcxo_hz: Number | None = None
    """Rate into the chip in hertz: the VCXO of a clock chip with a PLL,
    the crystal of an AD9545, or the rate on the CLK input of a chip used
    as a divider tree (an AD9516 without its PLL). For a ``fixed_clock``
    the rate of the oscillator, where the board has one: it is reported,
    and a PLL can take it as ``"vcxo"``. A variant can replace it."""

    attrs: Mapping[str, Any] = field(default_factory=dict)
    """Attributes set on the clock object for every build."""

    outputs: Mapping[str, Number] = field(default_factory=dict)
    """Output rates in hertz. For a chip of :attr:`BoardSpec.upstream` that
    is solved on its own, by name. For a ``fixed_clock`` as
    :attr:`BoardSpec.clock`, by role id: it needs one for every clock the
    model asks it for. Ex: ``{"adc.device-clock": 1e9}``."""

    mirrors_clock: bool = False
    """For a chip of :attr:`BoardSpec.upstream`: it is a second chip of the
    same part as :attr:`BoardSpec.clock`, set up the same way, that drives
    further instances of a slot (the HMC7044 of an FMCOMMS8 next to the
    one of the module it is plugged on). It is not solved. Its expected
    values are compared with the solved clock chip and its outputs with
    the model clock of their role."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the mapping fields.

        Raises:
            ValueError: ``mirrors_clock`` together with ``outputs``.
        """
        if self.mirrors_clock and self.outputs:
            raise ValueError(
                f"Clock node {self.name!r} mirrors the clock chip and is not"
                " solved on its own, so it takes no outputs"
            )
        _freeze_fields(self)


PLL_REFERENCES = ("vcxo", "clock")
"""Names a PLL reference can have in place of a rate."""


@dataclass(frozen=True)
class PllNode:
    """A PLL between the clock chip and a converter or the FPGA."""

    name: str
    """Name on the board, used in ``pll.<name>.<attr>`` and role ids."""

    part: str
    """adijif PLL name. Ex: ``"adf4382"``. A board has one node per part:
    the model names the clocks of a PLL after its part.

    ``"external_clock"`` is no PLL: it stands for a clock from outside the
    board that a converter runs on. It is an ``"inline"`` node, and
    ``ref`` is the rate of the clock itself."""

    kind: str
    """``"inline"`` (makes the converter clock of one slot) or ``"sysref"``
    (makes SYSREF)."""

    ref: Any
    """Reference into the PLL:

    - a rate in hertz, for a source the model has no clock for, or of the
      clock itself with the part ``"external_clock"``;
    - ``"vcxo"``, the reference of the clock chip;
    - ``"clock"``, an output of the clock chip. The model then asks the
      clock chip for that output, and it has the role ``<name>.ref``.
    """

    drives: tuple[str, ...] = ()
    """What the PLL drives. An inline PLL: one slot. A SYSREF PLL: one
    slot, ``"fpga"``, or both. An inline PLL that clocks two slots (one
    synthesizer for the ADC and the DAC of an FMCOMMS11) names both; the
    core wires an inline PLL to one converter, so that preset is blocked
    until it can do more."""

    bsync_ref: Any = None
    """BSYNC input of a SYSREF PLL, in the forms of ``ref``. With
    ``"clock"`` the output has the role ``<name>.bsync``."""

    attrs: Mapping[str, Any] = field(default_factory=dict)
    """Attributes set on the PLL object for every build."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Check the kind and the reference names, and freeze the fields.

        Raises:
            ValueError: Unknown kind or reference name.
        """
        if self.kind not in ("inline", "sysref"):
            raise ValueError(
                f"Unknown PLL kind {self.kind!r}. Choices: inline, sysref"
            )
        for value in (self.ref, self.bsync_ref):
            if isinstance(value, str) and value not in PLL_REFERENCES:
                raise ValueError(
                    f"Unknown PLL reference {value!r}."
                    " Give a rate, 'vcxo' or 'clock'"
                )
        _freeze_fields(self)


DEVICE_CLOCKS = ("external", "link_clock", "ref_clock", "fabric")
"""Sources of the device clock of a link, as the FPGA model names them."""

LINK_CLOCKS = ("out_clk", "device_clock")
"""Sources of the link clock of a link, as the FPGA model names them."""


@dataclass(frozen=True)
class LinkSetup:
    """One JESD204 link: its framing, rate and transceiver settings."""

    name: str
    """Link name, used in role ids and override keys. Ex: ``"rx"``."""

    slot: str
    """Slot of the converter the link belongs to."""

    path: str
    """Attribute of the converter object that holds the link, or ``""`` when
    the converter object is the link. Ex: ``"adc"`` on an ``ad9081``."""

    jesd_class: str
    """``"jesd204b"`` or ``"jesd204c"``."""

    M: int
    L: int
    F: int
    S: int
    Np: int
    K: int

    sample_rate_hz: Number
    """Sample rate of the link in hertz. A ``Fraction`` is kept exact in the
    data and becomes a float when it is handed to the model."""

    N: int | None = None
    CS: int | None = None
    HD: int | None = None

    subclass: int = 1
    """JESD204 subclass. 0 turns the SYSREF request of the link off. The
    board can have a SYSREF all the same, see :attr:`Variant.sysref`."""

    datapath: Mapping[str, Any] = field(default_factory=dict)
    """Attributes set before the rate, on the link's ``datapath`` object when
    it has the attribute and on the link object otherwise.
    Ex: ``{"decimation": 1}``."""

    xcvr_pll: str | None = None
    """Transceiver PLL the release uses. A pin.

    On a Zynq or ZynqMP carrier this is ``adi,sys-clk-select`` of the
    ``axi-adxcvr`` node, in device tree spelling (``"XCVR_CPLL"``,
    ``"XCVR_QPLL"``, ``"XCVR_QPLL1"``). A Versal design has no such node:
    the PLL is a parameter of the HDL project, written ``"XCVR_LCPLL"`` or
    ``"XCVR_RPLL"``. On an Intel carrier leave it ``None``: the transmit
    side always uses the ATX PLL and the receive side the CDR, so there is
    nothing to select. The names are those of
    :func:`adijif.boards.roles.normalize_xcvr_pll`."""

    out_clk: str | None = None
    """Output clock select of the transceiver the release uses. A pin.

    ``adi,out-clk-select`` on Zynq and ZynqMP, the HDL parameter on
    Versal. Ex: ``"XCVR_REFCLK_DIV2"``. ``None`` on an Intel carrier,
    which has no such select. Given for every link of a variant or for
    none."""

    xcvr_pll_dividers: Mapping[str, int] | None = None
    """Reference and feedback dividers of the transceiver PLL the release
    uses, by their name in a solution: ``m``, ``n1`` and ``n2`` of a CPLL,
    ``m`` and ``n`` of any other. A pin, ``fpga.xcvr_pll_dividers``.

    Several sets make the same VCO, and the solver returns any of them.
    The release has the one its Linux driver finds first, or that its HDL
    project sets where no driver does. State it with the reference, which
    says where it comes from. A preset whose reference lacks the PLL or the
    set is ``partial``. Ex: ``{"m": 1, "n1": 5, "n2": 2}``."""

    device_clock: str = "external"
    """Where the device clock of the link comes from: an entry of
    ``fpga.device_clock_source``. ``"external"`` is an output of the clock
    chip. The others are made in the FPGA, and no output of the clock chip
    is requested for the link: ``"link_clock"`` is the link clock itself,
    ``"ref_clock"`` the transceiver reference and ``"fabric"`` a clock
    generator, an ``axi_clkgen`` of the HDL project. This is wiring, so it
    is set at both pin levels."""

    link_clock: str | None = None
    """Where the link clock comes from: an entry of
    ``fpga.link_clock_source``. ``"out_clk"`` is the output clock of the
    transceiver, which ties the transceiver reference to the link clock
    when :attr:`out_clk` is ``"XCVR_REFCLK"`` or ``"XCVR_REFCLK_DIV2"``.
    ``"device_clock"`` is the source of the device clock. ``None`` is
    ``"device_clock"`` for a device clock from the ``"fabric"`` and
    ``"out_clk"`` for any other. Wiring, as :attr:`device_clock`. In the HDL
    project it is the driver of the net that ``ad_xcvrcon`` has as its
    ``link_clk`` argument: ``"out_clk"`` without one, or for an
    ``rx_out_clk`` or ``tx_out_clk`` of the transceivers."""

    sysref_period: int | None = None
    """For a link whose SYSREF the FPGA makes: the period in cycles of the
    device clock, ``fpga.sysref_period``. In the HDL project it is the
    ``SYSREF_PERIOD`` of the ``ad_sysref_gen``, 128 unless the project sets
    it. The clock chip is then not asked for a SYSREF. ``None`` for one that
    comes from the clock chip or a PLL. Wiring, as :attr:`device_clock`."""

    mode_hint: Mapping[str, Any] = field(default_factory=dict)
    """Extra columns of the part's mode table that pick one mode when the
    JESD parameters match more than one. Ex: ``{"DualLink": False}``."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Check the names and freeze the mapping fields.

        Raises:
            ValueError: Unknown JESD class or source of a clock, or a
                SYSREF for a link of subclass 0.
        """
        if self.jesd_class not in JESD_ENCODINGS:
            raise ValueError(
                f"Link {self.name!r}: unknown JESD class {self.jesd_class!r}."
                f" Choices: {', '.join(JESD_ENCODINGS)}"
            )
        if self.device_clock not in DEVICE_CLOCKS:
            raise ValueError(
                f"Link {self.name!r}: unknown device clock"
                f" {self.device_clock!r}. Choices: {', '.join(DEVICE_CLOCKS)}"
            )
        if self.link_clock is not None and self.link_clock not in LINK_CLOCKS:
            raise ValueError(
                f"Link {self.name!r}: unknown link clock"
                f" {self.link_clock!r}. Choices: {', '.join(LINK_CLOCKS)}"
            )
        if self.sysref_period is not None and self.subclass == 0:
            raise ValueError(
                f"Link {self.name!r} is subclass 0 and takes no SYSREF, so"
                " it has no sysref_period"
            )
        _freeze_fields(self)

    @property
    def encoding(self) -> Fraction:
        """Line encoding overhead: 10/8 for 204B, 66/64 for 204C."""
        return Fraction(*JESD_ENCODINGS[self.jesd_class])

    @property
    def lane_rate_hz(self) -> Fraction:
        """Lane rate in hertz, exact: ``fs * M * Np * encoding / L``."""
        rate = Fraction(self.sample_rate_hz) * self.M * self.Np
        return rate * self.encoding / self.L

    @property
    def jesd(self) -> dict[str, Any]:
        """The JESD parameters that are set, by name."""
        names = ("M", "L", "F", "S", "Np", "K", "N", "CS", "HD")
        values = {name: getattr(self, name) for name in names}
        return {k: v for k, v in values.items() if v is not None}


@dataclass(frozen=True)
class Deviation:
    """A setting of the shipped board that the model's defaults forbid.

    It is part of how the board is wired, so it is applied at both pin
    levels. Ex: a board whose link clock is the output clock of the
    transceiver sets ``fpga.ref_clock_constraint`` to ``"Unconstrained"``,
    because its transceiver reference need not be the link clock.

    ``<link>.jesd.HD`` is for a release that sets the high density bit of a
    link other than the mode table of the part has it for the framing. The
    mode is then looked up without HD, and the ``HD`` of the
    :class:`LinkSetup` is left out. It is the one JESD parameter that can
    deviate, since no rate follows from it. The report gives the value the
    verdict ``design``, because the mode table does not confirm it.

    ``<link>.bit_clock_min`` is for a release that runs a link below the
    lowest lane rate the data sheet of the converter has for its JESD class.
    The value is the lane rate of the link, in bits per second, so that the
    limit is lowered no further than the release goes.
    """

    key: str
    """``clock.<attr>``, ``pll.<name>.<attr>``, ``fpga.<attr>``,
    ``<link>.jesd.HD`` or ``<link>.bit_clock_min``.
    Ex: ``"fpga.speed_grade"``."""

    value: Any

    reason: str
    """Why the board is allowed to do it, with the source."""

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class ProfileRef:
    """A device profile the numbers of a variant were taken from.

    The file itself is not shipped with adijif.
    """

    name: str
    sha256: str = ""
    source: str = ""

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class SysrefPolicy:
    """Which driver rule gives the SYSREF rate, and its inputs."""

    rule: str
    """Name of a rule in :mod:`adijif.boards.sysref_policy`."""

    params: Mapping[str, Any] = field(default_factory=dict)
    """Inputs of the rule, as the device tree states them."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the mapping fields."""
        _freeze_fields(self)


@dataclass(frozen=True)
class Variant:
    """One configuration of a board on one carrier."""

    name: str
    """Variant name. The first variant of a carrier is its default."""

    links: tuple[LinkSetup, ...]

    vcxo_hz: Number | None = None
    """Reference of the clock chip when it differs from the board's."""

    clock_attrs: Mapping[str, Any] = field(default_factory=dict)
    """Clock chip attributes the release uses. Pins."""

    pll_attrs: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    """PLL attributes the release uses, by PLL name. Pins."""

    fpga_attrs: Mapping[str, Any] = field(default_factory=dict)
    """FPGA attributes the release uses. Pins."""

    shared: tuple[tuple[str, ...], ...] = ()
    """Groups of roles that one physical clock output serves. Wiring: it
    holds at both pin levels."""

    shared_quads: tuple[tuple[str, ...], ...] = ()
    """Groups of links whose lanes are in one transceiver quad, by name:
    ``fpga.shared_quads``. Those on one kind of quad PLL have one setting
    for it. State it where the HDL project has two links in a quad and more
    than one set of dividers makes their VCO, as on a Versal carrier, whose
    dividers no source states. Wiring: it holds at both pin levels. Ex:
    ``(("rx", "tx"),)``."""

    sysref: SysrefPolicy | None = None
    """How the SYSREF rate is decided at run time. Stated when a clock chip
    or a PLL of the board makes SYSREF, whatever the subclass of the links,
    and left out when the FPGA makes it or nothing does."""

    configure: Callable[[Any, Any], None] | None = None
    """``configure(system, preset)``: called after the links are set, at both
    pin levels, for wiring the fields above cannot express."""

    deviations: tuple[Deviation, ...] = ()

    requires: tuple[str, ...] = ()
    """Capabilities the variant needs, as ``"module:attribute.path"``. The
    preset is blocked while one does not resolve.
    Ex: ``"adijif.converters.converter:converter.instances"``."""

    profile: ProfileRef | None = None

    same_as: str | None = None
    """Another variant of the carrier with the same clocking and framing."""

    converters: tuple[ConverterSlot, ...] | None = None
    """Converter slots when they differ from the board's (a board that
    takes one of two parts)."""

    plls: tuple[PllNode, ...] | None = None
    """PLL nodes when they differ from the board's: ``()`` for a variant
    that runs without them, or the nodes only this variant has (an
    external clock source that one of two device trees uses)."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the fields and check the link names.

        Raises:
            ValueError: Two links share a name, or a group of
                ``shared_quads`` names a link the variant does not have.
        """
        _freeze_fields(self)
        names = [link.name for link in self.links]
        if len(set(names)) != len(names):
            raise ValueError(f"Variant {self.name!r} repeats a link name")
        for name in (name for group in self.shared_quads for name in group):
            if name not in names:
                raise ValueError(
                    f"Variant {self.name!r}: shared_quads names {name!r},"
                    f" which is no link. Choices: {', '.join(names)}"
                )


@dataclass(frozen=True)
class BoardSpec:
    """A board: its parts, and its variants per carrier."""

    name: str
    """Registry name. Ex: ``"daq2"``."""

    title: str
    """Product name. Ex: ``"AD-FMCDAQ2-EBZ"``."""

    aliases: tuple[str, ...] = ()

    hdl_project: str = ""
    """Directory under ``projects/`` of the HDL repository."""

    converters: tuple[ConverterSlot, ...] = ()

    clock: ClockNode | None = None
    """The clock chip the system solves: the one that clocks the
    converters. A board has one. A board without any, whose clocks come
    from oscillators or from outside, has the part ``fixed_clock`` here."""

    plls: tuple[PllNode, ...] = ()
    """PLLs between the clock chip and the converters or the FPGA. A
    variant can replace them (:attr:`Variant.plls`)."""

    upstream: tuple[ClockNode, ...] = ()
    """The other clock chips of the board. Three kinds:

    - a chip that feeds ``clock`` and states ``outputs``: it is solved on
      its own for those rates;
    - a second chip like ``clock`` (``mirrors_clock``): not solved,
      compared with the solved clock chip;
    - a chip that only needs a name for the outputs a reference lists
      (neither ``outputs`` nor ``mirrors_clock``): recorded, not solved.
    """

    carriers: Mapping[str, tuple[Variant, ...]] = field(default_factory=dict)
    """Variants by adijif carrier name."""

    notes: str = ""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the fields and check the variant names.

        Raises:
            ValueError: Two variants of a carrier share a name.
        """
        _freeze_fields(self)
        for carrier, variants in self.carriers.items():
            names = [variant.name for variant in variants]
            if len(set(names)) != len(names):
                raise ValueError(
                    f"Board {self.name!r} repeats a variant name on {carrier}"
                )


FPGA_CHIP = "fpga"
"""``RefOut.chip`` of a clock the FPGA makes."""


@dataclass(frozen=True)
class RefOut:
    """One physical clock output of the shipped configuration."""

    label: str
    """Name of the output in the device tree. Ex: ``"ADC_SYSREF"``. Unique
    in a reference, over all chips."""

    channel: int | None
    """Channel number on its chip, unique per chip. ``None`` for an output
    that has none: the one output of a PLL, a fixed source, a clock the
    FPGA or a converter makes. It is compared where the solution names the
    output of a clock, as that of an AD9516 does."""

    roles: tuple[str, ...]
    """Role ids the output serves. Ex: ``("adc.device-clock",)``. Empty for
    an output with no use on the board, or one that is switched off
    (listed in ``board_only``).

    ``<link>.fpga-sysref``, and ``<link>.sysref`` of a subclass 0 link, are
    clocks a preset does not request (``fpga.request_sysref`` stays off, and
    it is one output for all links). An output that is wired to one still
    states the role, so that its rate is held to :attr:`Variant.sysref`, and
    is listed in ``board_only``.

    A role is on one output, unless its slot has several instances: then
    each chip has its own output for it (``DEV_REFCLK_A`` and
    ``DEV_REFCLK_B``), all at one rate, and each is compared with the one
    clock of the model.

    The model takes the clock of a role from the clock chip or a PLL node.
    An output of the FPGA is ``<link>.fpga-link`` of a link whose
    :attr:`LinkSetup.device_clock` is made there. A reference has to state
    it, or the preset is ``partial``; its rate is compared with
    the one the solution has for the link, and its divider and parent, which
    adijif does not have, are given with the source ``derived`` or left out.
    It is also ``<link>.sysref`` and ``<link>.fpga-sysref`` of a link with a
    :attr:`LinkSetup.sysref_period`. The divider of that output is the
    period and its parent the device clock, and both are compared.
    Any other output of another chip (a fixed source that is only named, a
    converter, the FPGA) can state the role it serves on the board; adijif
    cannot reproduce it. Such a preset is blocked, unless the reference
    lists the output in ``not_modelled``: then the clock chip of the model
    makes the clock, unpinned, and the preset is ``partial``."""

    rate_hz: Val
    """Rate of the output in hertz, exact: a ``Fraction`` when it is not a
    whole number of hertz (``Fraction(3_700_000_000, 3)``, not
    ``1233333333``; the rounded figure of a device tree goes in ``alt``)."""

    divider: Val | None = None
    """Divider of the output, an integer. Rate and divider are a pair from
    one source, the one that programs the chip, so ``rate * divider`` is
    the parent rate. They are never mixed: where the device tree divides
    by 8 for 360 MHz and an HDL parameter expects 180 MHz, the output is
    ``360 MHz`` and ``8``, the other rate goes in ``rate_hz.alt`` and a
    :class:`Conflict` says which one holds."""

    parent: Any = ""
    """The rate the divider divides: a key in the expected values of the
    output's chip (``"m1_out"``, ``"vco"``), or the rate itself as a
    :class:`Val` when the chip reports no such value (the AD9528 SYSREF
    generator divides ``VCXO / 2``:
    ``Val(61_440_000, "derived")``). The divider of a SYSREF output is
    then compared with the K divider the solver found for the generator,
    or, when every link is subclass 0 and none asks for it, with the K the
    driver rule leads to; the divider of any other output has nothing to be
    compared with."""

    chip: str = ""
    """The chip the output belongs to. ``""`` is the clock chip
    (:attr:`BoardSpec.clock`). Otherwise the name of a PLL node, of a chip
    in :attr:`BoardSpec.upstream`, of a converter slot (a clock the
    converter makes, such as a divided sample clock), or ``"fpga"`` (a
    SYSREF or a device clock made in the fabric)."""

    enabled: bool = True
    """False for a channel the release programs and leaves switched off
    (the SYSREF outputs of some subclass 0 designs). It keeps its rate and
    divider, serves no role and is listed in ``board_only``."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Wrap bare literals, check the divider and freeze the fields.

        Raises:
            ValueError: A divider that is not an integer, or a disabled
                output with a role.
        """
        object.__setattr__(self, "rate_hz", as_val(self.rate_hz))
        if self.divider is not None:
            divider = as_val(self.divider)
            if isinstance(divider.value, bool) or not isinstance(
                divider.value, int
            ):
                raise ValueError(
                    f"Output {self.label!r}: the divider {divider.value!r}"
                    " is not an integer. Dividers and counts are integers;"
                    " only rates are floats or fractions"
                )
            object.__setattr__(self, "divider", divider)
        if not self.enabled and self.roles:
            raise ValueError(
                f"Output {self.label!r} is disabled and cannot serve"
                f" {', '.join(self.roles)}"
            )
        _freeze_fields(self)


@dataclass(frozen=True)
class RefLink:
    """The shipped settings of one JESD204 link."""

    name: str
    """Name of the :class:`LinkSetup` it describes."""

    jesd: Mapping[str, Val]
    """Expected JESD parameters of the link of one chip. Keys: ``M L F S K
    Np N``, ``jesd_class`` and ``subclass``, and where the release states
    them ``CS``, ``HD`` and, for a 204C link, ``E``. ``E`` is compared
    with that of the converter model, or with ``F * K / 256`` when the
    model has none. Every key but ``CS``, ``HD`` and ``E`` has to be
    asserted, or the preset is ``partial``: see
    :func:`adijif.boards.reference.gaps`. ``CS`` and ``HD`` have to be
    stated where the mode table of the part has a column for them, but can
    be ``derived``."""

    sample_rate_hz: Val
    """Sample rate of the link, after decimation or before
    interpolation."""

    lane_rate_hz: Val
    """Lane rate. Exact: ``sample rate * M * Np * encoding / L``."""

    xcvr_pll: Val | None = None
    """Transceiver PLL, as :attr:`LinkSetup.xcvr_pll`. ``None`` on an
    Intel carrier. On any other the preset is ``partial`` without it, also
    where the design names none: the solver then chooses one."""

    out_clk: Val | None = None
    """Output clock select, as :attr:`LinkSetup.out_clk`."""

    converter: Mapping[str, Val] = field(default_factory=dict)
    """Expected values of the link's side of the converter: converter
    clock, decimation or interpolation. Each key is looked up in the JESD
    section of the link in the solved configuration, then in its datapath
    section, then in its converter section; a dot goes one level down.
    Ex: ``{"converter_clock": 4e9, "cddc.decimations": [4, 4, 4, 4]}``,
    ``{"decimation": 1}``."""

    fpga: Mapping[str, Val] = field(default_factory=dict)
    """Expected values of the transceiver of the link, by their name in
    the FPGA section of the link in the solved configuration.
    Ex: ``{"vco": Val(10e9, "hdl", cite=...), "progdiv": Val(40,
    "derived")}``. Several sets of ``m`` with ``n``, or with ``n1`` and
    ``n2``, make the same VCO. Assert the set the driver works out for the
    PLL of the link (:attr:`xcvr_pll`), or the preset is ``partial``, and pin it there (:attr:`LinkSetup.xcvr_pll_dividers`), or
    a solve may return another. The rates and what follows from them can
    have the source ``derived``.

    No source of a release has the dividers of a Versal transceiver. State
    ``vco`` and ``sdm_data`` there, both ``derived``: ``{"vco":
    Val(12.375e9, "derived", cite="24.75 Gbps / 2"), "sdm_data": Val(0,
    "derived", cite="375 MHz * 33")}``. They are compared, and the preset is
    ``partial`` without them."""

    fpga_jesd: Mapping[str, Val] = field(default_factory=dict)
    """The link as the FPGA has it, where it differs from ``jesd``: chips
    that share a slot share one FPGA link, with the converters and lanes
    of all of them. Ex: two chips with ``M4 L2`` each:
    ``{"M": Val(8, "hdl", cite=...), "L": Val(4, "hdl", cite=...)}``.
    ``M`` and ``L`` are those of ``jesd`` times
    :attr:`ConverterSlot.instances`; any other key equals ``jesd``. They
    are compared with the FPGA part of the solution, and a slot with
    several instances has to state them."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Wrap bare literals and freeze the fields."""
        for name in ("jesd", "converter", "fpga", "fpga_jesd"):
            object.__setattr__(self, name, _vals(getattr(self, name)))
        for name in ("sample_rate_hz", "lane_rate_hz", "xcvr_pll", "out_clk"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, as_val(value))


@dataclass(frozen=True)
class Conflict:
    """A value two sources state differently, and which one is used."""

    path: str
    """What the conflict is about: the path of a value of the reference
    (``"rx.xcvr_pll"``, ``"outputs.ADC_SYSREF.divider"``), an output
    (``"outputs.ADC_CLK_FMC"``) or one role of an output
    (``"outputs.ADC_CLK_FMC.rx.fpga-ref"``). A value that keeps the losing
    alternative in ``Val.alt`` has a conflict with its own path."""

    chosen: str
    """Source whose value is used."""

    values: Mapping[str, Any]
    """Value per source. At least two."""

    cites: Mapping[str, str]
    """File and line per source."""

    note: str = ""
    """Why the chosen source wins."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the mapping fields."""
        _freeze_fields(self)


@dataclass(frozen=True)
class Reference:
    """Everything one release ships for one preset."""

    links: tuple[RefLink, ...]

    clock: Mapping[str, Val] = field(default_factory=dict)
    """Expected clock chip values, by their name in the solved
    configuration. Ex: ``{"m1": 3, "m1_out": 1e9}``. A rate is a float or
    a ``Fraction``, a divider or count an integer: the two are compared
    differently. ``"vcxo"`` is the rate into the chip
    (:attr:`ClockNode.vcxo_hz`); leave it out when the release states
    none."""

    outputs: tuple[RefOut, ...] = ()

    plls: Mapping[str, Mapping[str, Val]] = field(default_factory=dict)
    """Expected PLL values, by PLL node name and by their name in the
    solved configuration of the PLL."""

    upstream: Mapping[str, Mapping[str, Val]] = field(default_factory=dict)
    """Expected values of the chips in :attr:`BoardSpec.upstream`, by chip
    name and by their name in the solved configuration of the chip. Its
    outputs are :class:`RefOut` entries with ``chip`` set."""

    converters: Mapping[str, Mapping[str, Val]] = field(default_factory=dict)
    """Expected values of a converter as a whole, by slot name and by
    their place in the converter's section of the solved configuration (a
    dot goes one level down): clocking option, on-chip PLL.
    Ex: ``{"mxfe": {"clocking_option": "integrated_pll",
    "pll_config.m_vco": Val(8, "derived")}}``. Values of one link side go
    in :attr:`RefLink.converter`. A fact the model has no value for (a
    driver that switches the on-chip PLL off above 3 GHz) is a sentence in
    ``evidence``."""

    model_only: tuple[str, ...] = ()
    """Roles the model asks the clock chip for that the board does not
    have. The converter clock, SYSREF or transceiver reference of a board
    is none of those: listed here instead of on an output, it makes the
    preset ``partial``."""

    board_only: tuple[str, ...] = ()
    """Output labels of the board that the model does not request. Rate and
    divider are compared with the solved parent all the same."""

    not_modelled: Mapping[str, str] = field(default_factory=dict)
    """Paths the model cannot produce a value for, with the reason: a value
    path, a row path, or a prefix of either (``"clock"`` covers every clock
    chip value). A preset with one is ``partial``. A value the model does
    produce, and produces differently, goes in :attr:`waived`."""

    waived: Mapping[str, str] = field(default_factory=dict)
    """Paths that are known to differ, with the reason. A path is the
    path of a value (``"outputs.ADC_SYSREF.divider"``, which covers the
    row of every role of the output) or of one row
    (``"outputs.ADC_SYSREF.rx.sysref.divider"``). A preset with one is
    ``partial``."""

    conflicts: tuple[Conflict, ...] = ()
    evidence: tuple[str, ...] = ()
    """Files and lines the values were read from."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Wrap bare literals and freeze the fields.

        Raises:
            TypeError: ``not_modelled`` or ``waived`` is not a mapping, or
                a string is given for a sequence.
        """
        for name in ("not_modelled", "waived"):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise TypeError(
                    f"{name} takes a mapping of path to reason, not"
                    f" {type(value).__name__}"
                )
            object.__setattr__(self, name, _frozen(value))
        for name in ("model_only", "board_only", "evidence"):
            if isinstance(getattr(self, name), str):
                raise TypeError(f"{name} takes a sequence of strings, not str")
        object.__setattr__(self, "clock", _vals(self.clock))
        for field_name in ("plls", "upstream", "converters"):
            chips = getattr(self, field_name)
            wrapped = {name: _vals(values) for name, values in chips.items()}
            object.__setattr__(self, field_name, MappingProxyType(wrapped))
        for name in ("links", "outputs", "conflicts"):
            object.__setattr__(self, name, tuple(getattr(self, name)))
        for name in ("model_only", "board_only", "evidence"):
            object.__setattr__(self, name, tuple(getattr(self, name)))


@dataclass(frozen=True)
class KuiperEntry:
    """One boot directory of a Kuiper Linux release."""

    release: str
    """Release name. Ex: ``"kuiper_2026_r1"``."""

    arch: str
    """Kuiper architecture: ``zynqmp``, ``zynq``, ``versal``, ``arria10``."""

    kuiper_name: str
    """Project name in the release's project table."""

    kuiper_carrier: str
    """Carrier name in the release's project table."""

    boot_dir: str
    """Directory of the device tree, below ``/boot``."""

    board: str
    """Name of the :class:`BoardSpec`."""

    carrier: str
    """adijif carrier name."""

    variant: str
    """Variant name. Unique per board and carrier."""

    reference: Reference | None = None
    """What the release ships. ``None`` until it is entered."""

    blockers: tuple[str, ...] = ()
    """What still stops adijif from reproducing the entry, in words, where
    the registry cannot work it out from the data. The preset stays
    ``blocked`` while this is not empty. A missing part model, carrier or
    capability, and a clock of the model that a chip without a model makes
    on the board, need no sentence here; the registry finds those. A
    SYSREF rate the clock chip of the release makes and its model does not
    is a blocker."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Freeze the sequence fields."""
        object.__setattr__(self, "blockers", tuple(self.blockers))


@dataclass(frozen=True)
class Preset:
    """A board on a carrier in one variant, resolved against a release."""

    board: BoardSpec
    carrier: str
    variant: str

    design: Variant | None
    """Solver inputs. ``None`` when no design is entered."""

    entry: KuiperEntry | None
    """The Kuiper entry the preset reproduces, if it is one."""

    status: str
    """``ready``, ``partial`` or ``blocked``. Worked out from the data
    without running the solver. A preset with a reference is ``ready`` when
    every value the reference asserts can be compared and every value a
    reference needs is asserted; see
    :func:`adijif.boards.reference.gaps`."""

    blockers: tuple[str, ...] = ()
    """Why the preset is blocked."""

    provisional: bool = False
    """True when a limit of the carrier still needs to be confirmed."""

    family: str = ""
    """Name of the family module that declares the board."""

    __hash__ = None  # type: ignore[assignment]

    @property
    def name(self) -> str:
        """``board/carrier/variant``."""
        return f"{self.board.name}/{self.carrier}/{self.variant}"

    @property
    def reference(self) -> Reference | None:
        """Expected values of the release, when they are entered."""
        return self.entry.reference if self.entry else None

    @property
    def converters(self) -> tuple[ConverterSlot, ...]:
        """Converter slots of this preset."""
        if self.design is not None and self.design.converters is not None:
            return self.design.converters
        return self.board.converters

    @property
    def plls(self) -> tuple[PllNode, ...]:
        """PLL nodes of this preset."""
        if self.design is not None and self.design.plls is not None:
            return self.design.plls
        return self.board.plls


@dataclass(frozen=True)
class ReportRow:
    """One compared or reported value."""

    path: str
    """Where the row sits. For most values the path of the value in the
    reference. A clock output has one row per role it serves, because each
    role is another clock of the model:
    ``"outputs.ADC_SYSREF.rx.sysref.rate_hz"``."""

    expected: Any
    actual: Any
    source: str
    """Source of the expected value."""

    verdict: str
    """How the value compares:

    - ``match``: equal to the value of the model. The design may have
      given the value to the model (``system.board.pins``: the PLL of a
      transceiver, the settings of a clock chip, a clock rate). The solver has then not found it. That there is a solution
      says that the value fits the rates and limits of the parts, and not
      that no other does;
    - ``rule``: equal to what a rule gives where the model has no value
      (E of a 204C link, the rate and divider of an output the model has no
      clock for);
    - ``design``: equal to what the design sets and the model only
      repeats (the subclass, a JESD parameter the mode table of the part
      has no column for, often K, N and CS, the output clock select of
      a transceiver whose output clock is unused, a value with the source
      ``part``, the reference and
      feedback dividers of a transceiver PLL, the dividers of a converter
      clock that the converter slot gives, the output of an AD9516 that
      makes a clock and the dividers in front of it, the oscillator of a
      ``fixed_clock``, the rate of a clock from outside the board, and the
      period of a SYSREF made in the FPGA);
    - ``reported``: derived in the reference, shown and not compared;
    - ``not_stated``: a value of the solver that no source of the release
      has, shown and not compared: how the VCO of a Versal transceiver is
      split into M, N, D and CLKOUT_RATE. ``expected`` says so, and
      which ratio the bitstream has if that is known to be another one;
    - ``not_compared``: asserted, with nothing to compare it with, or
      missing from the reference. The preset is ``partial``;
    - ``not_modelled``: the same, declared in the reference;
    - ``waived``: differs, and the reference says why;
    - ``differs``: a free solve chose another value;
    - ``overridden``: an override replaced the design input of the row;
    - ``mismatch``: differs. The only failure."""

    value_path: str = ""
    """Path of the value in the reference, as
    :func:`adijif.boards.reference.iter_values` gives it:
    ``"outputs.ADC_SYSREF.rate_hz"`` for the row above. Equal to ``path``
    for every other row."""

    __hash__ = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        """Default the value path to the row path."""
        if not self.value_path:
            object.__setattr__(self, "value_path", self.path)


@dataclass(frozen=True)
class ReferenceReport:
    """Outcome of comparing a solved system with a reference.

    A row that matches can still need a word: the release may contradict
    itself there, or the board may do something its parts are not specified
    for. The two other fields say so.
    """

    rows: tuple[ReportRow, ...] = ()

    conflicts: tuple[Conflict, ...] = ()
    """Values the sources of the release state differently
    (:attr:`Reference.conflicts`)."""

    deviations: tuple[Deviation, ...] = ()
    """Rules of the models that this solution does not keep
    (:attr:`Variant.deviations`), without those that an override replaced or
    made unnecessary."""

    __hash__ = None  # type: ignore[assignment]

    @property
    def mismatches(self) -> tuple[ReportRow, ...]:
        """Rows whose asserted value was not reproduced."""
        return tuple(row for row in self.rows if row.verdict == "mismatch")

    @property
    def ok(self) -> bool:
        """True when no asserted value differs."""
        return not self.mismatches

    def row(self, path: str) -> ReportRow:
        """Row at a path.

        Args:
            path: Report path. Ex: ``"clock.m1"``.

        Returns:
            ReportRow: The row.

        Raises:
            KeyError: No row has the path.
        """
        for row in self.rows:
            if row.path == path:
                return row
        raise KeyError(path)

    def __str__(self) -> str:
        """Render one line per row, then one per conflict and deviation."""
        lines = [
            f"{row.verdict:<12} {row.path}: expected {row.expected!r}"
            f" ({row.source}), got {row.actual!r}"
            for row in self.rows
        ]
        for item in self.conflicts:
            values = ", ".join(
                f"{source} {value!r}" for source, value in item.values.items()
            )
            lines.append(
                f"{'conflict':<12} {item.path}: {values}. Used:"
                f" {item.chosen}. {item.note}".rstrip()
            )
        lines += [
            f"{'deviation':<12} {item.key} = {item.value!r}: {item.reason}"
            for item in self.deviations
        ]
        return "\n".join(lines)


@dataclass(frozen=True)
class BoardSolution:
    """A solved preset."""

    system: Any
    """The ``adijif.system`` that was solved."""

    config: Mapping[str, Any]
    """Configuration ``system.solve()`` returned."""

    upstream: Mapping[str, Any] = field(default_factory=dict)
    """Configuration of each upstream clock chip, by its name."""

    report: ReferenceReport = field(default_factory=ReferenceReport)

    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class BoardContext:
    """What ``build`` attaches to the system as ``system.board``."""

    preset: Preset
    pin: str
    links: Mapping[str, Any]
    """Link bindings by link name (:class:`adijif.boards.roles.LinkBinding`)."""

    plls: Mapping[str, Any] = field(default_factory=dict)
    """PLL objects by the name the board gives them."""

    overrides: Mapping[str, Any] = field(default_factory=dict)
    clocks: Any = None
    """The ``ClocksBundle`` the build initialised."""

    pins: tuple[str, ...] = ()
    """What ``pin="reference"`` fixed, one sentence per pin: dividers of the
    on-chip PLL of a converter, transceiver PLLs and output clocks, attributes of the variant, and the rates of
    the reference. Empty under ``pin="topology"``."""

    reframed: tuple[str, ...] = ()
    """Links that an override gave another framing than the design."""

    __hash__ = None  # type: ignore[assignment]


class BoardNotBuildable(NotImplementedError):
    """The preset cannot be built with this version of adijif."""

    def __init__(self, name: str, blockers: tuple[str, ...]) -> None:
        self.name = name
        self.blockers = tuple(blockers)
        listing = "\n".join(f"  - {blocker}" for blocker in self.blockers)
        super().__init__(f"{name} is blocked:\n{listing}")


class PinnedSolveFailed(Exception):
    """A preset has no solution with the pins of its reference applied."""

    def __init__(self, name: str, system: Any) -> None:
        self.name = name
        self.system = system
        self.pins = tuple(system.board.pins)
        listing = "\n".join(f"  - {pin}" for pin in self.pins)
        super().__init__(
            f"{name} has no solution under pin='reference'. The pins:\n"
            f"{listing}\n"
            "One of them cannot be met together with the others. Solve with"
            " pin='topology' to see what the solver chooses without them"
        )


class ReferenceMismatch(AssertionError):
    """A solved value differs from the value the release ships."""

    def __init__(self, name: str, report: ReferenceReport) -> None:
        self.name = name
        self.report = report
        self.rows = report.mismatches
        listing = "\n".join(
            f"  - {row.path}: expected {row.expected!r} ({row.source}),"
            f" got {row.actual!r}"
            for row in self.rows
        )
        super().__init__(f"{name} does not reproduce its reference:\n{listing}")


def to_jsonable(value: Any) -> Any:
    """Convert board data to JSON-safe values.

    Args:
        value: A dataclass of this module, a container or a scalar.

    Returns:
        Any: Dictionaries, lists, strings, numbers, booleans and ``None``.
        A ``Fraction`` becomes an integer when it is one and a float
        otherwise; a callable becomes its qualified name.
    """
    if is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: to_jsonable(getattr(value, item.name))
            for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, Fraction):
        return int(value) if value.denominator == 1 else float(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if callable(value):
        module = getattr(value, "__module__", "")
        return f"{module}.{getattr(value, '__qualname__', repr(value))}"
    return repr(value)
