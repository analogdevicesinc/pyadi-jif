"""Compare a solved system with the values a release ships.

Every expected value carries its source. A value whose source is
``derived`` is reported next to the solved one and not compared, except for
the two of a Versal transceiver described below; every other value is
compared:

- JESD parameters, dividers, counts and names: exactly;
- rates: within :data:`TOLERANCE_HZ`. The link rates and the rate of an
  output are rates whatever their type. Among the values of a chip, which
  are stated by key, a float or a ``Fraction`` is a rate and an integer a
  count;
- sequences (the decimations of a datapath): item by item;
- transceiver PLL names: after spelling ``XCVR_QPLL`` as ``XCVR_QPLL0``.

What the solver has no value for is held against a rule where there is
one, and the row says ``rule`` instead of ``match``:

- E of a 204C link: ``F * K = 256 * E``, unless the converter model has E;
- rate and divider of an output the model has no clock for
  (``board_only``): the solved parent over the divider. This holds the
  product of the two: half the rate with twice the divider agrees as well.
  An output of an AD9516 shares its divider with another one, so where the
  solution has that divider the output is compared with it.
  An output of the SYSREF generator of the clock chip (AD9528) has the
  solved rate and the solved K of the generator, which every output of it
  shares. With links of subclass 0 only nothing asks the solver for the
  generator: the rate is then that of the driver rule
  (:attr:`~adijif.boards.types.Variant.sysref`), and K follows from it and
  the solved reference of the chip.

The K divider of a SYSREF output the model has is compared with the K the
solver found, like any other divider.

A JESD parameter the mode table of the part has no column for (often K, N
and CS) and the subclass are set from the design and come back as they
were set. Such a row says ``design``: the reference agrees with the design
and the model has not confirmed either. A value that a part fixes and that no
file of the release states (source ``part``) says ``design`` too, whatever the
mode table has: the table and the reference are from one data sheet. The output clock select of a
transceiver is another where the link clock comes from the source of the
device clock: that output clock is then unused, and no rate follows from the
select.

An asserted value with neither is ``not_compared``. :func:`gaps` finds
those without a solver, together with what every reference has to state
and one does not. A preset with a gap is ``partial``, and the reference
declares the gap in ``not_modelled``.

The oscillator of a board without a clock chip is one more: a
``fixed_clock`` reports the rate it was given and derives nothing from it.
So are the reference and feedback dividers of a transceiver PLL (M with N,
or with N1 and N2) that the design gives
(``LinkSetup.xcvr_pll_dividers``). Several sets make one VCO rate and the
equations take each of them, so a solve has nothing to say about which one
the board has. A reference states the PLL of every link and the set for it,
and the preset is ``partial`` without them, also where the design names no
PLL. An Intel transceiver has no PLL to choose. Where the design does not give a
set that the reference asserts, a solve can come out with another one and be
a mismatch.

The solution of an AD9516 names the output that makes a clock, so a role has a
row for the channel as well (``outputs.out1.dac.device-clock.channel``). It
says ``design`` where the design gives the output (``outputs`` of the clock
chip).

The dividers of an AD9516 that the design gives (``Variant.clock_attrs``) say
``design`` too, as does the divider of an output that has given ones only. The
chip distributes a clock and has no PLL whose limits a divider could break. A
reference states its VCO divider, and both stages for an output that has two:
64 is 8 * 8 on one board and 32 * 2 on another. The rates of its outputs are
confirmed by what they clock and say ``match``.

The on-chip PLL of a converter (R, D, and the two factors of the feedback of
an AD9081; the input divider, the feedback divider and the divider of the VCO
of an AD9172) is the same: several sets make the clocks, and the driver of the part takes
one. A reference states it for every part that runs on its PLL and whose
model has the dividers. Those the design gives say ``design``, as does the
divider L of the ADC clock where it gives it, and the others follow.

A Versal transceiver has no such set in any source of a release. The HDL
project gives the lane rate, the reference, the PLL and the output clock to
the transceiver wizard of Vivado, which works the dividers out, and Linux has
no driver for these transceivers. So a reference of a Versal carrier states
the PLL and the output clock of every link and derives two values, which are
compared all the same (:func:`compared_derivations`):

- ``fpga.vco``: lane rate * D * CLKOUT_RATE / 2. It can be derived when one
  such rate only is in the range of the PLL, and is a gap when several are;
- ``fpga.sdm_data``: 0, the feedback divider is a whole number.

How the VCO is split into M, N, D and CLKOUT_RATE (:data:`VERSAL_DIVIDERS`)
is shown as the solver has it, with the verdict ``not_stated``. Where the HDL
project is built for another reference than the device tree makes, the row of
N says which N / M the bitstream has. A design and
a reference for a board of which more is known can state them, and they are
then compared as on any other carrier.

Any other row says ``match`` whether the solver chose the value or the
design gave it (``system.board.pins``, under ``pin="reference"``). That
holds for the dividers of a clock chip with a PLL (R1, N2) and for the PLL
and the output clock select of a transceiver. The equations and limits of the
part took a given value, and that is what the row confirms: the clocks of the
release come out with it. That the board has this value rests on the source
of the expected one.

A value has one path, the one :func:`iter_values` gives it
(``outputs.ADC_SYSREF.rate_hz``). The report has one row per value, except
for a clock output: each role an output serves is another clock of the
model, so the output has one row per role
(``outputs.ADC_SYSREF.rx.sysref.rate_hz``). ``ReportRow.value_path`` leads
from a row back to its value. A waiver or a ``not_modelled`` item may use
either form, and :func:`known_paths` lists both.

Under ``pin="topology"`` the solver is free to choose another clock tree
and transceiver PLL, so a difference there gets the verdict ``differs``
instead of ``mismatch``. Framing and link rates must match at both levels,
except where an override replaced them: a row whose design input an
override names (``<link>.sample_rate``, ``<link>.jesd``, ``vcxo``) and
whose value differs gets the verdict ``overridden``, which is not a
failure. The reference describes the release; the override asks for
something else.
"""

from __future__ import annotations

import dataclasses
import functools
from fractions import Fraction
from typing import Any, Iterable, Iterator, Mapping

from adijif.boards import roles, sysref_policy
from adijif.boards.types import (
    FPGA_CHIP,
    ConverterSlot,
    Deviation,
    LinkSetup,
    Preset,
    Reference,
    ReferenceReport,
    RefLink,
    RefOut,
    ReportRow,
    Val,
)
from adijif.fpgas.carriers import get_carrier
from adijif.fpgas.fpga import fpga_link_size
from adijif.fpgas.xilinx.versal import Versal
from adijif.registry import COMPONENT_REGISTRY

TOLERANCE_HZ = 1.0
"""Largest accepted difference between an expected and a solved rate."""

REQUIRED_JESD = (
    "M",
    "L",
    "F",
    "S",
    "K",
    "Np",
    "N",
    "jesd_class",
    "subclass",
)
"""JESD parameters a reference states and asserts for every link."""

_JESD_OF_THE_DESIGN = ("K", "N", "CS", "HD")
_JESD_FROM_CONFIG = ("M", "L", "F", "S", "Np", "jesd_class")


def _is_rate(value: Any) -> bool:
    """Whether an expected value of a chip is a rate.

    Args:
        value: Expected value.

    Returns:
        bool: True for a float or a ``Fraction``. Integers are counts and
        dividers.
    """
    return isinstance(value, (float, Fraction))


def _equal(expected: Any, actual: Any, rate: bool | None = None) -> bool:
    """Compare an expected value with a solved one.

    Args:
        expected: Value of the reference.
        actual: Value of the solved system.
        rate: True for a rate, compared within :data:`TOLERANCE_HZ`, and
            False for a count, a divider or a name, compared exactly:
            the caller knows what the row holds. ``None`` where it does
            not (the values of a chip, by key): a float or a ``Fraction``
            is then a rate and an integer a count.

    Returns:
        bool: True when they agree under the rules of this module.
    """
    if actual is None:
        return False
    if isinstance(expected, str) or isinstance(actual, str):
        return str(expected) == str(actual)
    if isinstance(expected, (list, tuple)):
        return (
            isinstance(actual, (list, tuple))
            and len(expected) == len(actual)
            and all(
                _equal(a, b, rate)
                for a, b in zip(expected, actual, strict=True)
            )
        )
    if rate is None:
        rate = _is_rate(expected)
    if rate:
        return abs(Fraction(expected) - Fraction(actual)) <= TOLERANCE_HZ
    return expected == actual


CHIP_KINDS = (
    "clock",
    "pll",
    "mirror",
    "solved",
    "named",
    "converter",
    "fpga",
)
"""What the chip of an output can be. See :func:`chip_kind`."""

CHIPS_OF_THE_MODEL = ("clock", "pll", "mirror", "solved")
"""The kinds whose clocks adijif solves. A clock of any other chip has no
counterpart in a solution."""


def chip_kind(preset: Preset, chip: str) -> str:
    """Say what the chip of an output is on a preset.

    Args:
        preset: The preset.
        chip: ``RefOut.chip``, or a key of ``Reference.upstream``.

    Returns:
        str: One of :data:`CHIP_KINDS`:

        - ``clock``: the clock chip (``""``);
        - ``pll``: a PLL node;
        - ``mirror``: an upstream chip with ``mirrors_clock``;
        - ``solved``: an upstream chip that states outputs and is solved on
          its own;
        - ``named``: any other upstream chip. Recorded, not solved;
        - ``converter``: a converter slot;
        - ``fpga``: the FPGA.

    Raises:
        ValueError: The preset has no chip of that name.
    """
    if chip == "":
        return "clock"
    if chip == FPGA_CHIP:
        return "fpga"
    if any(node.name == chip for node in preset.plls):
        return "pll"
    for node in preset.board.upstream:
        if node.name == chip:
            if node.mirrors_clock:
                return "mirror"
            return "solved" if node.outputs else "named"
    if any(slot.slot == chip for slot in preset.converters):
        return "converter"
    names = [node.name for node in preset.plls]
    names += [node.name for node in preset.board.upstream]
    names += [slot.slot for slot in preset.converters]
    raise ValueError(
        f"{preset.name} has no chip {chip!r}. Choices: '' (the clock chip),"
        f" {', '.join(names)}, {FPGA_CHIP}"
    )


def chip_values(
    reference: Reference, preset: Preset, chip: str
) -> Mapping[str, Val]:
    """Expected values of a chip, where the parent of an output is found.

    Args:
        reference: Expected values of the preset.
        preset: The preset.
        chip: ``RefOut.chip``.

    Returns:
        Mapping[str, Val]: ``Reference.clock`` for the clock chip, the
        entry of ``Reference.plls`` for a PLL node, of
        ``Reference.upstream`` for an upstream chip, of
        ``Reference.converters`` for a converter slot, and an empty
        mapping for the FPGA.
    """
    kind = chip_kind(preset, chip)
    if kind == "clock":
        return reference.clock
    if kind == "pll":
        return reference.plls.get(chip, {})
    if kind in ("mirror", "solved", "named"):
        return reference.upstream.get(chip, {})
    if kind == "converter":
        return reference.converters.get(chip, {})
    return {}


def parent_rate(
    reference: Reference, preset: Preset, output: RefOut
) -> Fraction | None:
    """Rate the divider of an output divides.

    Args:
        reference: Expected values of the preset.
        preset: The preset.
        output: The output.

    Returns:
        Fraction | None: The rate, ``None`` when ``parent`` names no
        expected value of the output's chip.
    """
    parent = output.parent
    if isinstance(parent, Val):
        return Fraction(parent.value)
    found = chip_values(reference, preset, output.chip).get(parent)
    return None if found is None else Fraction(found.value)


def iter_values(reference: Reference) -> Iterator[tuple[str, Val]]:
    """Walk every expected value of a reference with its report path.

    Args:
        reference: Expected values of a preset.

    Yields:
        tuple[str, Val]: Path and value. An output is listed once, under
        ``outputs.<label>``, whatever roles it serves.
    """
    for link in reference.links:
        for key, value in link.jesd.items():
            yield f"{link.name}.jesd.{key}", value
        yield f"{link.name}.sample_rate_hz", link.sample_rate_hz
        yield f"{link.name}.lane_rate_hz", link.lane_rate_hz
        if link.xcvr_pll is not None:
            yield f"{link.name}.xcvr_pll", link.xcvr_pll
        if link.out_clk is not None:
            yield f"{link.name}.out_clk", link.out_clk
        for section in ("converter", "fpga", "fpga_jesd"):
            for key, value in getattr(link, section).items():
                yield f"{link.name}.{section}.{key}", value
    for name, values in reference.converters.items():
        for key, value in values.items():
            yield f"converters.{name}.{key}", value
    for key, value in reference.clock.items():
        yield f"clock.{key}", value
    for name, values in reference.plls.items():
        for key, value in values.items():
            yield f"pll.{name}.{key}", value
    for name, values in reference.upstream.items():
        for key, value in values.items():
            yield f"upstream.{name}.{key}", value
    for output in reference.outputs:
        yield f"outputs.{output.label}.rate_hz", output.rate_hz
        if output.divider is not None:
            yield f"outputs.{output.label}.divider", output.divider
        if isinstance(output.parent, Val):
            yield f"outputs.{output.label}.parent", output.parent


def _is_generated(preset: Preset, output: RefOut) -> bool:
    """Whether the SYSREF generator of the clock chip makes an output.

    The model has to use the generator as well: with ``sysref_from`` set to
    ``channel_divider`` it has no K the output can be compared with.

    Args:
        preset: Preset with a design.
        output: The output.

    Returns:
        bool: True for a SYSREF output that divides a stated rate, on a
        board whose SYSREF rule is one of
        :data:`adijif.boards.sysref_policy.GENERATOR_RULES`.
    """
    policy = preset.design.sysref if preset.design else None
    node = preset.board.clock
    attrs = {
        **(node.attrs if node else {}),
        **(preset.design.clock_attrs if preset.design else {}),
    }
    return (
        policy is not None
        and attrs.get("sysref_from", "generator") == "generator"
        and policy.rule in sysref_policy.GENERATOR_RULES
        and isinstance(output.parent, Val)
        and any(role.endswith("sysref") for role in output.roles)
        and chip_kind(preset, output.chip) in ("clock", "mirror")
    )


def _clocks_made(preset: Preset, output: RefOut) -> dict[str, str]:
    """Device clocks and SYSREFs an output of the FPGA is.

    Args:
        preset: The preset.
        output: Output of the reference.

    Returns:
        dict[str, str]: Name of the link by role, for the roles of the
        output that are clocks the design makes in the FPGA. Empty for an
        output of another chip.
    """
    if output.chip != FPGA_CHIP:
        return {}
    made = {
        **roles.device_clocks_in_the_fpga(preset),
        **roles.sysrefs_in_the_fpga(preset),
    }
    return {role: made[role] for role in output.roles if role in made}


def incomparable(reference: Reference, preset: Preset) -> dict[str, str]:
    """Stated values that neither the solver nor a rule has an answer for.

    Args:
        reference: Expected values.
        preset: Preset with a design.

    Returns:
        dict[str, str]: Reason by value path, whether the value is asserted
        or not.
    """
    found: dict[str, str] = {}
    for output in reference.outputs:
        base = f"outputs.{output.label}"
        try:
            kind = chip_kind(preset, output.chip)
        except ValueError:
            # A mistake of the reference, which the static tests report
            continue
        served = any(roles.is_modelled(role, preset) for role in output.roles)
        why = ""
        if kind not in CHIPS_OF_THE_MODEL:
            who = "the FPGA" if kind == "fpga" else repr(output.chip)
            why = f"{who} makes it, which adijif solves no clock of"
            names = ("rate_hz", "divider", "parent")
            made = _clocks_made(preset, output)
            if made and set(made) <= set(roles.sysrefs_in_the_fpga(preset)):
                continue
            if made:
                why = (
                    "adijif has the rate of a device clock, not how it is made"
                )
                names = ("divider", "parent")
        elif kind == "solved" or _is_generated(preset, output):
            continue
        elif isinstance(output.parent, Val):
            why = "it divides a stated rate, which the model has no value for"
            names = ("divider", "parent")
            if not served:
                names = ("rate_hz", *names)
        elif not served and (
            output.divider is None
            or output.parent not in chip_values(reference, preset, output.chip)
        ):
            why = (
                "the model has no clock for it, and no divider and parent"
                " rate it follows from are stated"
            )
            names = ("rate_hz", "divider")
        if not why:
            continue
        for name in names:
            stated = name == "rate_hz" or isinstance(getattr(output, name), Val)
            if stated:
                found[f"{base}.{name}"] = why
    for name, values in reference.upstream.items():
        try:
            named = chip_kind(preset, name) == "named"
        except ValueError:
            continue
        for key in values if named else ():
            found[f"upstream.{name}.{key}"] = (
                f"{name!r} is only named and not solved"
            )
    return found


def _served(reference: Reference, role: str, *others: str) -> bool:
    """Whether an output of the reference serves a role.

    Args:
        reference: Expected values.
        role: Role id.
        others: Other ids of the same clock.

    Returns:
        bool: True when one does.
    """
    wanted = {role, *others}
    return any(wanted & set(output.roles) for output in reference.outputs)


def required_roles(preset: Preset) -> dict[str, tuple[str, ...]]:
    """Clocks every board has, by the role an output of it states.

    Args:
        preset: Preset with a design.

    Returns:
        dict[str, tuple[str, ...]]: The converter clock of each slot, and
        the transceiver reference and, for subclass 1, the SYSREF of each
        link. Also the device clock of a link that is made in the FPGA: the
        model makes that one of whatever rate the link needs, and no clock
        it asks the clock chip for shows that the board has another. The
        value lists other ids of the same clock: the SYSREF of the one link
        of a slot can be stated as that of the slot.
    """
    links = preset.design.links if preset.design else ()
    found: dict[str, tuple[str, ...]] = {
        f"{slot.slot}.device-clock": () for slot in preset.converters
    }
    slots = [link.slot for link in links]
    for link in links:
        if link.subclass:
            alone = slots.count(link.slot) == 1
            found[f"{link.name}.sysref"] = (
                (f"{link.slot}.sysref",) if alone else ()
            )
        found[f"{link.name}.fpga-ref"] = ()
    found.update(dict.fromkeys(roles.device_clocks_in_the_fpga(preset), ()))
    return found


def _mode_columns(preset: Preset, link: Any) -> set[str]:
    """Columns of the mode table a link of the design is looked up in.

    Args:
        preset: Preset with a design.
        link: Link of the design.

    Returns:
        set[str]: Names of the columns. Empty when adijif has no model of
        the part or no such table.
    """
    parts = {slot.slot: slot.part.lower() for slot in preset.converters}
    return _columns(parts.get(link.slot, ""), link.path, link.jesd_class)


@functools.lru_cache(maxsize=None)
def _columns(part: str, path: str, jesd_class: str) -> frozenset[str]:
    """Columns of a mode table of a part.

    Args:
        part: Registry name of the converter.
        path: Attribute of the converter that holds the link, or ``""``.
        jesd_class: ``"jesd204b"`` or ``"jesd204c"``.

    Returns:
        frozenset[str]: Names of the columns, empty without such a table.
    """
    model = COMPONENT_REGISTRY["converter"].get(part)
    # A part with several links holds them on an instance only
    held: Any = model() if model else None
    for name in filter(None, path.split(".")):
        held = getattr(held, name, None)
    tables = getattr(held, "quick_configuration_modes", None) or {}
    rows = tables.get(jesd_class, {}).values()
    return frozenset(name for row in rows for name in row)


def _stated_paths(preset: Preset) -> list[str]:
    """Paths of the values a reference has to state, asserted or derived.

    Args:
        preset: Preset with a design.

    Returns:
        list[str]: CS and HD of every link whose mode table has them. Not
        every release states them, and left out in silence a difference
        would go unseen. On a Versal carrier also the VCO and the fraction
        of the transceiver PLL of every link.
    """
    found = [
        f"{link.name}.jesd.{key}"
        for link in (preset.design.links if preset.design else ())
        for key in ("CS", "HD")
        if key in _mode_columns(preset, link)
    ]
    return found + sorted(compared_derivations(preset))


PLL_SETTINGS = ("vcxo_doubler", "r1", "r2", "n2")
"""Settings between the reference and the VCO of a clock chip, those its
model has. Other settings make the same VCO rate, so the rate alone does
not tell them. The doubler of a chip that does not report it follows from
these and the rates."""


VERSAL_DIVIDERS = ("m", "n", "d", "clkout_rate")
"""Dividers of a Versal transceiver PLL, by their name in a solution. No
release states them, see the text of this module."""


def _versal_transceiver(carrier: str) -> str:
    """Transceiver type of a carrier with a Versal part.

    Args:
        carrier: adijif carrier name.

    Returns:
        str: Such as ``"GTYE5"``. Empty for a carrier with another part and
        for one adijif does not have.
    """
    try:
        found = get_carrier(carrier)
    except ValueError:
        return ""
    return found.transceiver_type if found.fpga_family == "Versal" else ""


def compared_derivations(preset: Preset) -> frozenset[str]:
    """Paths of the derived values that are compared all the same.

    Args:
        preset: Preset with a design.

    Returns:
        frozenset[str]: The VCO of the transceiver PLL and the fraction of
        its feedback divider for every link on a Versal carrier, empty on
        any other.
    """
    if not _versal_transceiver(preset.carrier) or preset.design is None:
        return frozenset()
    return frozenset(
        f"{link.name}.fpga.{name}"
        for link in preset.design.links
        for name in ("vco", "sdm_data")
    )


@functools.lru_cache(maxsize=None)
def _versal_vcos(
    transceiver: str, pll: str, lane_rate: float
) -> tuple[float, ...]:
    """VCO rates with which a Versal PLL makes a lane rate.

    Args:
        transceiver: Transceiver type.
        pll: PLL as :func:`~adijif.boards.roles.normalize_xcvr_pll` spells
            it.
        lane_rate: Lane rate in bits per second.

    Returns:
        tuple[float, ...]: Rates in hertz, rising. Empty for a PLL the
        transceiver does not have.
    """
    plls = Versal(transceiver_type=transceiver, solver="CPLEX").plls
    model = plls.get(pll.replace("XCVR_", ""))
    found = model.vcos(lane_rate) if model else ()
    return tuple(sorted({vco for vco, _, _ in found}))


def _open_vcos(preset: Preset, reference: Reference) -> dict[str, str]:
    """Derived VCO rates of Versal links that do not follow.

    Args:
        preset: Preset with a design.
        reference: Expected values.

    Returns:
        dict[str, str]: Reason by path, for each link whose lane rate the
        PLL makes with several VCO rates, or with none.
    """
    transceiver = _versal_transceiver(preset.carrier)
    found = {}
    for link in reference.links if transceiver else ():
        vco = link.fpga.get("vco")
        if vco is None or vco.asserted or link.xcvr_pll is None:
            continue
        pll = roles.normalize_xcvr_pll(link.xcvr_pll.value)
        rates = _versal_vcos(transceiver, pll, float(link.lane_rate_hz.value))
        if len(rates) != 1:
            several = ", ".join(f"{rate / 1e9:g} GHz" for rate in rates)
            found[f"{link.name}.fpga.vco"] = (
                f"the {pll} makes the lane rate with"
                f" {several or 'no VCO rate'}, so one cannot be derived"
            )
    return found


def _has_xcvr_pll_choice(carrier: str) -> bool:
    """Whether the transceivers of a carrier have several PLLs to use.

    Args:
        carrier: adijif carrier name.

    Returns:
        bool: False for an Intel carrier and for one adijif does not have.
    """
    try:
        model = get_carrier(carrier).fpga_model
    except ValueError:
        return False
    fpga = COMPONENT_REGISTRY["fpga"].get(model)
    return bool(getattr(fpga, "sys_clk_selections", ()))


def _required_paths(reference: Reference, preset: Preset) -> list[str]:
    """Paths of the values a reference has to assert.

    Args:
        reference: Expected values.
        preset: Preset with a design.

    Returns:
        list[str]: Framing and rates of every link; M and L of the FPGA
        link where several chips share it; the transceiver PLL of every
        link, except on a carrier that has one only, and its reference and
        feedback dividers, pinned or not, on a Versal carrier only the ones
        the design gives; the output clock select the design pins, and on a
        Versal carrier that of every link; the rate into the clock chip, its PLL settings and the
        rate its channel dividers divide; rate and divider of every output
        with a role, and the rate of a device clock that is made in the
        FPGA; the dividers of a converter that runs on its on-chip PLL.
    """
    found = []
    design = preset.design
    stated = {link.name: link.xcvr_pll for link in reference.links}
    choice = _has_xcvr_pll_choice(preset.carrier)
    versal = bool(_versal_transceiver(preset.carrier))
    several = {s.slot for s in preset.converters if s.instances > 1}
    for link in design.links if design else ():
        found += [f"{link.name}.jesd.{key}" for key in REQUIRED_JESD]
        if link.slot in several:
            found += [f"{link.name}.fpga_jesd.{key}" for key in ("M", "L")]
        found += [f"{link.name}.sample_rate_hz", f"{link.name}.lane_rate_hz"]
        # Without a PLL in the design the solver chooses one, and the
        # reference alone says which one the board has
        pll = link.xcvr_pll
        if pll is None and stated.get(link.name) is not None:
            pll = stated[link.name].value
        if choice or pll is not None:
            found.append(f"{link.name}.xcvr_pll")
        if versal or link.out_clk is not None:
            found.append(f"{link.name}.out_clk")
        dividers = () if versal else roles.xcvr_pll_dividers(pll)
        dividers += tuple(link.xcvr_pll_dividers or ())
        found += [
            f"{link.name}.fpga.{name}" for name in dict.fromkeys(dividers)
        ]
    clock = preset.board.clock
    clocks = COMPONENT_REGISTRY["clock"]
    model = clocks.get(clock.part.lower()) if clock else None
    if clock and design and (clock.vcxo_hz or design.vcxo_hz):
        found.append("clock.vcxo")
    m1_out = reference.clock.get("m1_out")
    if hasattr(model, "vco_min") and not (m1_out and m1_out.asserted):
        found.append("clock.vco")
    if hasattr(model, "vco_min"):
        found += [
            f"clock.{name}" for name in PLL_SETTINGS if hasattr(model, name)
        ]
    if clock and design:
        found += [
            f"clock.{name}" for name in getattr(model, "_shared_dividers", ())
        ]
    parts = {node.name: node.part.lower() for node in preset.plls}
    for output in reference.outputs:
        if not any(
            roles.is_modelled(role, preset) for role in output.roles
        ) and not _clocks_made(preset, output):
            continue
        found.append(f"outputs.{output.label}.rate_hz")
        try:
            kind = chip_kind(preset, output.chip)
        except ValueError:
            continue
        if kind == "pll":
            pll = COMPONENT_REGISTRY["pll"].get(parts[output.chip])
            divides = any(hasattr(pll, name) for name in ("o", "rf_div"))
        else:
            divides = kind in ("clock", "mirror") and (
                hasattr(model, "d") or bool(model and model._shared_dividers)
            )
            if kind == "clock" and model:
                stages = model._dividers_of_channel(output.channel)
                found += [f"clock.{name}" for name in stages]
        if divides:
            found.append(f"outputs.{output.label}.divider")
    for slot in preset.converters:
        found += [
            f"converters.{slot.slot}.{key}" for key in _on_chip_dividers(slot)
        ]
    return found


def _on_chip_dividers(slot: ConverterSlot) -> list[str]:
    """Settings of the on-chip PLL of a converter that a reference states.

    Several sets of dividers make the same clocks, and a solve takes any of
    them. The driver of the part programs one.

    Args:
        slot: Converter slot of a preset.

    Returns:
        list[str]: Keys in the section of the converter, empty for a part
        that runs without its PLL or whose model has no dividers for it.
    """
    model = COMPONENT_REGISTRY["converter"].get(slot.part.lower())
    names = getattr(model, "_on_chip_pll_dividers", ())
    default = getattr(model, "_clocking_option", None)
    if slot.attrs.get("clocking_option", default) != "integrated_pll":
        return []
    found = ["clocking_option"] if names else []
    if names and model.converter_type == "adc":
        # The rates of the two sides of a part with both say it
        found.append("l")
    return found + [f"pll_config.{name}" for name in names]


def _given_on_chip_dividers(slot: ConverterSlot, pin: str) -> set[str]:
    """Dividers of a converter that the solver was given.

    Args:
        slot: Converter slot of a preset.
        pin: Pin level of the build.

    Returns:
        set[str]: Keys in the section of the converter. Those of the on-chip
        PLL are given under ``pin="reference"`` only.
    """
    return {
        key
        for key in _on_chip_dividers(slot)
        if (key == "l" or key.startswith("pll_config.") and pin == "reference")
        and key.removeprefix("pll_config.") in slot.attrs
    }


def gaps(preset: Preset, reference: Reference | None = None) -> dict[str, str]:
    """Find what a reference leaves uncompared, without a solver.

    Args:
        preset: The preset.
        reference: Expected values. The reference of the preset when
            omitted.

    Returns:
        dict[str, str]: Reason by path: an asserted value nothing is
        compared with, a value every reference asserts that this one lacks
        or only derives, a VCO that does not follow from what it is derived
        of, and ``roles.<role>`` for a clock every board has
        that no output states. Empty for a preset without a reference or a
        design.
    """
    if reference is None:
        reference = preset.reference
    if reference is None or preset.design is None:
        return {}
    values = dict(iter_values(reference))
    found = {
        path: why
        for path, why in incomparable(reference, preset).items()
        if values[path].asserted
    }
    for path in _required_paths(reference, preset):
        if path not in values:
            found.setdefault(path, "the reference does not state it")
        elif not values[path].asserted:
            found.setdefault(path, "it is derived and never asserted")
    for path in _stated_paths(preset):
        if path not in values:
            found.setdefault(path, "the reference does not state it")
    found.update(_open_vcos(preset, reference))
    for role, others in required_roles(preset).items():
        if not _served(reference, role, *others):
            found[f"roles.{role}"] = "no output of the reference states it"
    return found


def known_paths(reference: Reference) -> set[str]:
    """Every path a waiver, a ``not_modelled`` item or a conflict can use.

    Args:
        reference: Expected values of a preset.

    Returns:
        set[str]: The value paths of :func:`iter_values`, and the row
        paths of the report: ``outputs.<label>``, ``outputs.<label>.<role>``
        and below it ``rate_hz``, ``divider`` and ``channel``, and
        ``model_only``.
    """
    found = {path for path, _ in iter_values(reference)}
    found.add("model_only")
    for output in reference.outputs:
        base = f"outputs.{output.label}"
        found.add(base)
        if output.channel is not None:
            found.add(f"{base}.channel")
        for role in output.roles:
            found.add(f"{base}.{role}")
            found.add(f"{base}.{role}.rate_hz")
            if output.divider is not None:
                found.add(f"{base}.{role}.divider")
            if output.channel is not None:
                found.add(f"{base}.{role}.channel")
    return found


def _under(path: str, item: str) -> bool:
    """Whether a path is an item or lies below it.

    Args:
        path: Row or value path.
        item: Declared path or prefix.

    Returns:
        bool: True for the path itself and for anything below it.
    """
    return path == item or path.startswith(item + ".")


def is_not_modelled(reference: Reference, *paths: str) -> bool:
    """Whether a value or its row is under a ``not_modelled`` item.

    Args:
        reference: Expected values of a preset.
        paths: Row path and value path of the value.

    Returns:
        bool: True when an item is one of the paths or a prefix of one.
    """
    return any(
        _under(path, item) for item in reference.not_modelled for path in paths
    )


def is_waived(reference: Reference, *paths: str) -> bool:
    """Whether a value or its row is waived.

    Args:
        reference: Expected values of a preset.
        paths: Row path and value path of the value.

    Returns:
        bool: True when a waiver names one of the paths.
    """
    return any(path in reference.waived for path in paths)


def overridden_paths(
    overrides: Mapping[str, Any], reframed: Iterable[str] = ()
) -> set[str]:
    """Row paths whose design input a set of overrides replaces.

    Args:
        overrides: Override values by key, as given to ``build``.
        reframed: Links that have another framing than the design.

    Returns:
        set[str]: ``<link>.sample_rate_hz`` and ``<link>.lane_rate_hz`` for
        a rate override, the named ``<link>.jesd.<key>`` and
        ``<link>.fpga_jesd.<key>`` rows, E and HD where they follow from
        them, and the lane rate for a framing override, and ``clock.vcxo`` for ``vcxo``.
    """
    found = set()
    for key, value in overrides.items():
        link, _, rest = str(key).partition(".")
        if key == "vcxo":
            found.add("clock.vcxo")
        elif rest == "sample_rate":
            found |= {f"{link}.sample_rate_hz", f"{link}.lane_rate_hz"}
        elif rest == "jesd" and isinstance(value, Mapping):
            found.add(f"{link}.lane_rate_hz")
            names = set(value)
            if names & {"F", "K"}:
                names.add("E")
            if link in set(reframed):
                # The mode table has another one for another framing
                names.add("HD")
            for name in names:
                found |= {f"{link}.jesd.{name}", f"{link}.fpga_jesd.{name}"}
    return found


def stale(report: ReferenceReport, reference: Reference) -> tuple[str, ...]:
    """List the declared gaps of a reference that no longer exist.

    A waiver or a ``not_modelled`` item hides a difference. When the model
    is fixed the item has to go, or it would hide the next regression.

    Args:
        report: Report of a solved preset.
        reference: The reference the report was made with.

    Returns:
        tuple[str, ...]: One sentence per stale item: a waived path whose
        value now matches or that names no row, and a ``not_modelled`` item
        the model now reports a value for or that names no row.
    """
    values = {path for path, _ in iter_values(reference)}

    def _has_value(row: ReportRow) -> bool:
        """Whether a row is about a value, not about the lists of outputs."""
        return row.value_path in values or not row.path.startswith("outputs.")

    found = []
    for path in reference.waived:
        rows = [r for r in report.rows if path in (r.path, r.value_path)]
        if not rows:
            found.append(f"waived {path!r} names no reported value")
        elif not any(row.verdict == "waived" for row in rows):
            found.append(f"waived {path!r} now is {rows[0].verdict}")
    for item in reference.not_modelled:
        rows = [
            row
            for row in report.rows
            if _under(row.path, item) or _under(row.value_path, item)
        ]
        if not rows:
            found.append(f"not_modelled {item!r} names no reported value")
        elif any(row.actual is not None for row in rows if _has_value(row)):
            found.append(f"not_modelled {item!r} now has a value in the model")
    return tuple(found)


class _Rows:
    """Collects report rows and applies the waivers of a reference."""

    def __init__(
        self,
        reference: Reference,
        preset: Preset,
        free: bool,
        overridden: set[str],
    ) -> None:
        self.reference = reference
        self.preset = preset
        self.free = free
        self.overridden = overridden
        self.incomparable = incomparable(reference, preset)
        self.compared = compared_derivations(preset)
        self.rows: list[ReportRow] = []

    def add(
        self,
        path: str,
        expected: Val,
        actual: Any,
        *,
        tree: bool = False,
        same: bool | None = None,
        agrees: str = "match",
        value_path: str = "",
        rate: bool | None = None,
    ) -> None:
        """Add the row of one value.

        Args:
            path: Row path.
            expected: Expected value with its source.
            actual: Solved value, ``None`` when the model reports none.
            tree: The value belongs to the clock tree or the transceiver
                choice, which a free solve may change.
            same: Outcome of the comparison when the caller has made it.
            agrees: Verdict when the two agree: ``match``, ``rule`` when
                ``actual`` comes from a rule and not from the model,
                ``design`` when the model repeats what the design set.
            value_path: Path of the value in the reference, when it is not
                the row path.
            rate: Whether the value is a rate, see :func:`_equal`.
        """
        value = expected.value
        paths = (path, value_path or path)
        if same is None:
            same = _equal(value, actual, rate)
        if is_not_modelled(self.reference, *paths):
            verdict = "not_modelled"
        elif not expected.asserted and paths[1] not in self.compared:
            verdict = "reported"
        elif paths[1] in self.incomparable:
            verdict = "not_compared"
        elif same:
            # The model has a value of the part from the same data sheet
            verdict = "design" if expected.source == "part" else agrees
        elif path in self.overridden:
            verdict = "overridden"
        elif is_waived(self.reference, *paths):
            verdict = "waived"
        elif tree and self.free:
            verdict = "differs"
        else:
            verdict = "mismatch"
        self.rows.append(
            ReportRow(path, value, actual, expected.source, verdict, paths[1])
        )

    def add_not_stated(self, path: str, actual: Any, known: str = "") -> None:
        """Add the row of a solved value that no source of a release has.

        Args:
            path: Row path.
            actual: Solved value.
            known: What follows for it all the same.
        """
        self.rows.append(
            ReportRow(
                path,
                "not stated by the release" + known,
                actual,
                "",
                "not_stated",
            )
        )

    def add_gaps(self) -> None:
        """Add a row for each gap that has none: what is not stated."""
        seen = {row.value_path for row in self.rows}
        for path, why in gaps(self.preset, self.reference).items():
            if path not in seen:
                hidden = is_not_modelled(self.reference, path)
                verdict = "not_modelled" if hidden else "not_compared"
                self.rows.append(ReportRow(path, why, None, "", verdict))


_MISSING = object()


def _lookup(sections: Any, key: str) -> Any:
    """Find a dotted key in the first section that has it.

    Args:
        sections: Sections of a solved configuration, in search order.
            Anything that is not a mapping is skipped.
        key: Key; a dot goes one level down.

    Returns:
        Any: The value, ``None`` when no section has the key.
    """
    for section in sections:
        found = section
        for part in key.split("."):
            if not isinstance(found, Mapping) or part not in found:
                found = _MISSING
                break
            found = found[part]
        if found is not _MISSING:
            return found
    return None


def _mode_row(binding: Any, jesd: Mapping[str, Any]) -> Mapping[str, Any]:
    """Row of the mode table a link was solved with.

    Args:
        binding: Link binding of the system.
        jesd: JESD section of the link in the solved configuration.

    Returns:
        Mapping[str, Any]: Values by column, empty when the mode is not in
        the table.
    """
    tables = binding.link.quick_configuration_modes
    table = tables.get(jesd.get("jesd_class"), {})
    return table.get(jesd.get("jesd_mode"), {})


def _jesd_value(
    key: str, binding: Any, jesd: Mapping[str, Any]
) -> tuple[Any, str]:
    """Value of a JESD parameter of a link, and where it comes from.

    Args:
        key: Parameter name.
        binding: Link binding.
        jesd: JESD section of the link in the solved configuration.

    Returns:
        tuple[Any, str]: The value, ``None`` when there is none, and the
        verdict of a value that agrees with it: ``match`` for one of the
        model, ``rule`` for E worked out from F and K, ``design`` for a
        parameter the mode table of the part does not have, or has with
        another value (a deviation of the design).
    """
    if key in _JESD_OF_THE_DESIGN:
        # N is an attribute of the link and not in the configuration
        value = binding.link.N if key == "N" else jesd.get(key)
        confirmed = _equal(value, _mode_row(binding, jesd).get(key), False)
        return value, "match" if confirmed else "design"
    if key in _JESD_FROM_CONFIG:
        return jesd.get(key), "match"
    if key == "E" and getattr(binding.link, key, None) is not None:
        return binding.link.E, "match"
    if key == "E" and jesd.get("jesd_class") == "jesd204c":
        # A multiblock is 256 octets of a lane, and an extended multiblock
        # holds E of them and K frames of F octets
        return _whole(Fraction(jesd["F"] * jesd["K"], 256)), "rule"
    return None, "match"


def _whole(value: Fraction) -> Any:
    """Write a fraction as an integer when it is one.

    Args:
        value: The value.

    Returns:
        Any: An integer or the fraction.
    """
    return int(value) if value.denominator == 1 else value


def _given_dividers(system: Any, binding: Any) -> Mapping[str, int]:
    """Dividers of the transceiver PLL of a link that the solver was given.

    Args:
        system: Solved system.
        binding: Link binding, ``None`` when the system has no such link.

    Returns:
        Mapping[str, int]: Divider by name, empty without any.
    """
    if binding is None or not hasattr(system.fpga, "xcvr_pll_dividers"):
        return {}
    get = system.fpga._get_for_converter
    return get("xcvr_pll_dividers", binding.link) or {}


def _built_ratio(reference: Reference, link: RefLink) -> str:
    """Say which feedback ratio a Versal bitstream has, where it is another.

    The transceiver PLL of a bitstream is generated for the reference that
    the HDL project states. Where the device tree makes another one, the
    dividers that fit the tree are not those of the bitstream.

    Args:
        reference: Expected values.
        link: Expected values of the link, with the VCO.

    Returns:
        str: Text for the row of the feedback divider, empty where the two
        sources agree.
    """
    vco = link.fpga.get("vco")
    for output in reference.outputs if vco else ():
        built = output.rate_hz.alt.get("hdl")
        if built and f"{link.name}.fpga-ref" in output.roles:
            ratio = Fraction(vco.value) / Fraction(built)
            return f", and n / m is {_whole(ratio)} in its bitstream"
    return ""


def _extra_link_rows(
    rows: _Rows,
    ref: Any,
    binding: Any,
    config: Mapping[str, Any],
    given: Mapping[str, int],
) -> None:
    """Add the converter, transceiver and FPGA link rows of one link.

    Args:
        rows: Row collector.
        ref: Expected values of the link.
        binding: Link binding, ``None`` when the system has no such link.
        config: Solved configuration.
        given: Dividers of the transceiver PLL the solver was given.
    """
    prefix = binding.prefix if binding else ""
    jesd = config.get(f"jesd_{prefix}", {})
    sections = (
        jesd,
        config.get(f"datapath_{prefix}"),
        config.get(f"converter_{prefix}"),
    )
    for key, expected in ref.converter.items():
        actual = _lookup(sections, key) if binding else None
        rows.add(f"{ref.name}.converter.{key}", expected, actual, tree=True)
    fpga = (config.get(f"fpga_{prefix}"),)
    for key, expected in ref.fpga.items():
        actual = _lookup(fpga, key) if binding else None
        if key == "sdm_data" and actual is None and _lookup(fpga, "n"):
            # A solution has the fraction only where the divider has one
            actual = 0
        rows.add(
            f"{ref.name}.fpga.{key}",
            expected,
            actual,
            tree=True,
            agrees="design" if key in given else "match",
        )
    if binding and _versal_transceiver(rows.preset.carrier):
        for key in VERSAL_DIVIDERS:
            actual = _lookup(fpga, key)
            stated = key in ref.fpga or key in given
            if not stated and actual is not None:
                known = _built_ratio(rows.reference, ref) if key == "n" else ""
                rows.add_not_stated(f"{ref.name}.fpga.{key}", actual, known)
    # Over all chips of the slot. The framing is that of one of them.
    size = fpga_link_size(fpga[0], jesd) if fpga[0] and jesd else {}
    for key, expected in ref.fpga_jesd.items():
        actual, agrees = None, "match"
        if key in ("M", "L"):
            actual = size.get(key)
        elif binding:
            actual, agrees = _jesd_value(key, binding, jesd)
        rows.add(
            f"{ref.name}.fpga_jesd.{key}",
            expected,
            actual,
            agrees=agrees,
            rate=False,
        )


def _link_rows(rows: _Rows, system: Any, config: Mapping[str, Any]) -> None:
    """Add the rows of the JESD links.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
    """
    board = system.board
    for ref in rows.reference.links:
        binding = board.links.get(ref.name)
        if binding is None:
            for key, expected in ref.jesd.items():
                rows.add(f"{ref.name}.jesd.{key}", expected, None)
            rows.add(f"{ref.name}.sample_rate_hz", ref.sample_rate_hz, None)
            rows.add(f"{ref.name}.lane_rate_hz", ref.lane_rate_hz, None)
            _extra_link_rows(rows, ref, None, config, {})
            continue
        jesd = config.get(f"jesd_{binding.prefix}", {})
        fpga = config.get(f"fpga_{binding.prefix}", {})
        for key, expected in ref.jesd.items():
            if key == "subclass":
                sysref = (
                    f"{binding.prefix}_sysref" in board.clocks
                    or "sysref_rate" in fpga
                )
                actual, agrees = (1 if sysref else 0), "design"
            else:
                actual, agrees = _jesd_value(key, binding, jesd)
            rows.add(
                f"{ref.name}.jesd.{key}",
                expected,
                actual,
                agrees=agrees,
                rate=False,
            )
        _extra_link_rows(
            rows, ref, binding, config, _given_dividers(system, binding)
        )
        rows.add(
            f"{ref.name}.sample_rate_hz",
            ref.sample_rate_hz,
            jesd.get("sample_clock"),
            rate=True,
        )
        rows.add(
            f"{ref.name}.lane_rate_hz",
            ref.lane_rate_hz,
            jesd.get("bit_clock"),
            rate=True,
        )
        if ref.xcvr_pll is not None:
            actual = fpga.get("sys_clk_select")
            wanted = roles.normalize_xcvr_pll(ref.xcvr_pll.value)
            rows.add(
                f"{ref.name}.xcvr_pll",
                ref.xcvr_pll,
                actual,
                tree=True,
                same=actual == wanted,
            )
        if ref.out_clk is not None:
            # No clock of the model follows from a select whose output clock
            # is unused, so the solve does not confirm it
            unused = fpga.get("link_clock_source") == "device_clock"
            rows.add(
                f"{ref.name}.out_clk",
                ref.out_clk,
                fpga.get("out_clk_select"),
                tree=True,
                agrees="design" if unused else "match",
            )


def _pll_section(system: Any, config: Mapping[str, Any], name: str) -> Any:
    """Section of a PLL in the solved configuration.

    Args:
        system: Solved system.
        config: Solved configuration.
        name: Name of the PLL node.

    Returns:
        Any: The section, empty when there is none.
    """
    part = getattr(system.board.plls.get(name), "name", name)
    section = config.get(f"clock_ext_pll_{part}")
    if section is None:
        section = config.get(f"clock_ext_pll_sysref_{part}", {})
    return section


def _links_in_effect(system: Any) -> list[LinkSetup]:
    """Links of the design as the system runs them.

    Args:
        system: Solved system.

    Returns:
        list[LinkSetup]: The links, with the framing and the sample rate an
        override replaced. A rate that was not replaced stays exact.
    """
    found = []
    for link in system.board.preset.design.links:
        obj = system.board.links[link.name].link
        # Some mode tables have F as a float, and the driver rule takes the
        # common divisor of whole numbers
        changed: dict[str, Any] = {
            key: int(getattr(obj, key))
            for key in ("M", "L", "F", "S", "K", "Np")
            if getattr(obj, key) != getattr(link, key)
        }
        if obj.jesd_class != link.jesd_class:
            changed["jesd_class"] = obj.jesd_class
        if obj.sample_clock != float(link.sample_rate_hz):
            changed["sample_rate_hz"] = obj.sample_clock
        found.append(dataclasses.replace(link, **changed))
    return found


def _generated_by_rule(
    system: Any, section: Mapping[str, Any]
) -> tuple[Fraction, int | Fraction] | None:
    """Rate of the SYSREF generator that no link of the model asks for.

    With links of subclass 0 only the model leaves the generator alone, and
    the solution has neither its rate nor K. The driver sets it up all the
    same, from the rates of those links.

    Args:
        system: Solved system.
        section: Solved configuration of the clock chip.

    Returns:
        tuple[Fraction, int | Fraction] | None: Rate in hertz as the rule of the
        design gives it for the solved settings of the chip, and the K it
        takes to make that. ``None`` when a link does ask for SYSREF, or the
        driver rejects the links.
    """
    board = system.board
    if any(
        binding.link.sysref_source == "clock"
        for binding in board.links.values()
    ):
        return None
    clock = system.clock
    solved = {key: section[key] for key in ("vcxo", "m1", "n2", "r1")}
    solved["use_vcxo_double"] = clock.use_vcxo_double
    if clock.sysref_external:
        # The generator divides the VCXO itself, as with neither of the two
        solved.update(r1=1, use_vcxo_double=False)
    policy = sysref_policy.with_chip_inputs(board.preset.design.sysref, solved)
    try:
        rate = sysref_policy.evaluate(policy, _links_in_effect(system))
    except ValueError:
        return None
    k = sysref_policy.source_hz(policy) / rate
    return rate, int(k) if k.denominator == 1 else k


def _rule_rows(
    rows: _Rows,
    system: Any,
    output: RefOut,
    section: Mapping[str, Any],
    served: bool,
) -> None:
    """Add the rows of an output's values that follow from other values.

    Args:
        rows: Row collector.
        system: Solved system.
        output: The output.
        section: Solved configuration of the chip that makes it.
        served: The model has a clock for the output: its rate and its
            divider have a row already.
    """
    base = f"outputs.{output.label}"
    source = rate = divider = None
    if _is_generated(rows.preset, output):
        # The solved generator. Every output of it has its rate and its K
        rate, divider = section.get("sysref"), section.get("k")
        if rate is None and divider is None and section:
            rate, divider = _generated_by_rule(system, section) or (None, None)
        if rate is not None and divider is not None:
            source = rate * divider
    elif "sysref_rate" in section:
        # A counter in the FPGA. What it divides is the device clock
        source = section["sysref_rate"] * section["sysref_period"]
    elif not isinstance(output.parent, Val) and (
        f"{base}.rate_hz" not in rows.incomparable
    ):
        # The solved parent over the divider, and the other way round
        parent = section.get(output.parent)
        shared = None
        if section and chip_kind(rows.preset, output.chip) == "clock":
            shared = system.clock._made_at_channel(section, output.channel)
        if shared is not None:
            # Another output has the same divider, and the solution has that
            rate, divider = shared
        elif parent is not None and output.divider is not None:
            rate = Fraction(parent) / output.divider.value
            divider = round(Fraction(parent) / Fraction(output.rate_hz.value))
    if not served:
        actual = None if rate is None else float(rate)
        rows.add(
            f"{base}.rate_hz",
            output.rate_hz,
            actual,
            tree=True,
            agrees="rule",
            rate=True,
        )
        if output.divider is not None:
            rows.add(
                f"{base}.divider",
                output.divider,
                divider,
                tree=True,
                agrees="rule",
                rate=False,
            )
    if isinstance(output.parent, Val):
        rows.add(
            f"{base}.parent",
            output.parent,
            source,
            tree=True,
            agrees="rule",
            rate=True,
        )


def _output_rows(
    rows: _Rows,
    system: Any,
    config: Mapping[str, Any],
    upstream: Mapping[str, Any],
) -> None:
    """Add the rows of the clock outputs and of the ``model_only`` list.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
        upstream: Configuration of the solved upstream chips, by name.
    """
    reference = rows.reference
    preset = system.board.preset
    clocks = system.board.clocks
    given = system._given_rates()

    covered = set()
    for output in reference.outputs:
        kind = chip_kind(preset, output.chip)
        base = f"outputs.{output.label}"
        # Only the chip that makes the output on the board is asked for it
        section: Mapping[str, Any] = {}
        if kind in ("clock", "mirror"):
            section = config.get("clock", {})
        elif kind == "pll":
            section = _pll_section(system, config, output.chip)
        elif kind == "solved":
            section = upstream.get(output.chip, {})
        made = section.get("output_clocks")
        made = made if isinstance(made, Mapping) else {}
        if kind == "solved":
            # An output of a chip that is solved on its own: found by its
            # label in the configuration of that chip
            found = made.get(output.label, {})
            rows.add(
                f"{base}.rate_hz",
                output.rate_hz,
                found.get("rate"),
                tree=True,
                rate=True,
            )
            if output.divider is not None:
                rows.add(
                    f"{base}.divider",
                    output.divider,
                    found.get("divider"),
                    tree=True,
                    rate=False,
                )
            continue
        listed = output.label in reference.board_only
        served = False
        if not output.roles:
            rows.add(
                base,
                Val("a role, or the label in board_only", "dt"),
                "no role",
                same=listed,
            )
        generated = _is_generated(preset, output)
        in_the_fpga = _clocks_made(preset, output)
        for role in output.roles:
            path = f"{base}.{role}"
            if role in in_the_fpga:
                # No clock of the model. The FPGA configuration of the link
                # has its rate and nothing of what makes it
                served = True
                link = system.board.links[in_the_fpga[role]]
                made_there = config[f"fpga_{link.prefix}"]
                sysref = role.endswith("sysref")
                rows.add(
                    f"{path}.rate_hz",
                    output.rate_hz,
                    made_there.get(
                        "sysref_rate" if sysref else "device_clock_rate"
                    ),
                    tree=True,
                    value_path=f"{base}.rate_hz",
                    rate=True,
                )
                if sysref:
                    # The design states the period, and the model repeats it
                    if output.divider is not None:
                        rows.add(
                            f"{path}.divider",
                            output.divider,
                            made_there.get("sysref_period"),
                            tree=True,
                            agrees="design",
                            value_path=f"{base}.divider",
                            rate=False,
                        )
                    section = made_there
                    continue
                if output.divider is not None:
                    rows.add(f"{base}.divider", output.divider, None)
                continue
            try:
                name = clocks.solution_name(roles.clock_key(role, system))
            except roles.RoleNotModelled:
                rows.add(
                    path,
                    Val("a model clock, or the label in board_only", "dt"),
                    "no model clock",
                    same=listed,
                )
                continue
            served = True
            covered.add(role)
            found = made.get(name, {})
            rows.add(
                f"{path}.rate_hz",
                output.rate_hz,
                found.get("rate"),
                tree=True,
                agrees="design" if name in given else "match",
                value_path=f"{base}.rate_hz",
                rate=True,
            )
            channel = system.clock._channel_of(found)
            if kind == "clock" and not (
                channel is None or output.channel is None
            ):
                rows.add(
                    f"{path}.channel",
                    Val(output.channel, "dt"),
                    channel,
                    tree=True,
                    agrees="design"
                    if name in system.clock.outputs
                    else "match",
                    value_path=f"{base}.channel",
                    rate=False,
                )
            if output.divider is None:
                continue
            divider = found.get("divider")
            was_given = system.clock._has_given_divider(found)
            if generated:
                # K of the AD9528, which is no channel divider. None, and
                # so a mismatch, when the solve made SYSREF another way
                divider = found.get("k_divider")
            elif isinstance(output.parent, Val):
                divider = None
            rows.add(
                f"{path}.divider",
                output.divider,
                divider,
                tree=True,
                agrees="design" if was_given else "match",
                value_path=f"{base}.divider",
                rate=False,
            )
        _rule_rows(rows, system, output, section, served)

    extra = sorted(
        role for role in roles.model_roles(system) if role not in covered
    )
    declared = sorted(reference.model_only)
    rows.add(
        "model_only",
        Val(tuple(declared), "hdl"),
        tuple(extra),
        same=extra == declared,
    )


def _chip_rows(
    rows: _Rows,
    system: Any,
    config: Mapping[str, Any],
    upstream: Mapping[str, Any],
) -> None:
    """Add the rows of the converters, the clock chip and the other chips.

    Args:
        rows: Row collector.
        system: Solved system.
        config: Solved configuration.
        upstream: Configuration of the solved upstream chips, by name.
    """
    slots = roles.slot_objects(system, system.board.preset)
    given = {
        slot.slot: _given_on_chip_dividers(slot, system.board.pin)
        for slot in system.board.preset.converters
    }
    for name, values in rows.reference.converters.items():
        part = getattr(slots.get(name), "name", "")
        # A part with one link has a section of its own; a part that holds
        # its links in parts has the section "converter"
        sections = (config.get(f"converter_{part}"), config.get("converter"))
        for key, expected in values.items():
            rows.add(
                f"converters.{name}.{key}",
                expected,
                _lookup(sections, key),
                tree=True,
                agrees="design" if key in given.get(name, ()) else "match",
            )
    clock = config.get("clock", {})
    fixed = roles.is_a_fixed_source(system.board.preset.board.clock)
    dividers = system.clock._given_dividers()
    for key, expected in rows.reference.clock.items():
        rows.add(
            f"clock.{key}",
            expected,
            clock.get(key),
            tree=True,
            agrees="design" if fixed or key in dividers else "match",
        )
    for name, values in rows.reference.plls.items():
        section = _pll_section(system, config, name)
        for key, expected in values.items():
            rows.add(f"pll.{name}.{key}", expected, section.get(key), tree=True)
    for name, values in rows.reference.upstream.items():
        kind = chip_kind(system.board.preset, name)
        # A mirror is set up like the clock chip and compared with it
        section = clock if kind == "mirror" else upstream.get(name, {})
        for key, expected in values.items():
            rows.add(
                f"upstream.{name}.{key}",
                expected,
                section.get(key),
                tree=True,
            )


def _needs_upstream(reference: Reference, preset: Preset) -> bool:
    """Whether a reference states a value of a solved upstream chip.

    Args:
        reference: Expected values.
        preset: The preset.

    Returns:
        bool: True when an output or a chip value has to be compared with
        the configuration of an upstream chip.
    """
    chips = [output.chip for output in reference.outputs]
    chips += list(reference.upstream)
    return any(chip_kind(preset, chip) == "solved" for chip in chips)


def _is_in_effect(
    item: Deviation, system: Any, config: Mapping[str, Any]
) -> bool:
    """Whether a solve did what a deviation of the design says.

    Args:
        item: The deviation.
        system: Solved system.
        config: Solved configuration.

    Returns:
        bool: For HD of a link, whether the link has that value and its mode
        another one. For the lowest lane rate, whether the link runs below
        that of its part. For a setting of a chip or the FPGA, whether no
        override gave it another value.
    """
    board = system.board
    name, _, rest = item.key.partition(".")
    binding = board.links.get(name)
    if binding is None:
        return board.overrides.get(item.key, item.value) == item.value
    jesd = config.get(f"jesd_{binding.prefix}", {})
    if rest == "bit_clock_min":
        # The build lowered the limit of the object, not that of its class
        lowest = type(binding.link).bit_clock_min_available
        return jesd["bit_clock"] < lowest[jesd["jesd_class"]]
    in_mode = _mode_row(binding, jesd).get("HD")
    return jesd.get("HD") == item.value != in_mode


def check(
    system: Any,
    config: Mapping[str, Any],
    *,
    reference: Reference | None = None,
    upstream: Mapping[str, Any] | None = None,
) -> ReferenceReport:
    """Compare a solved preset with a reference.

    Args:
        system: System returned by ``adijif.boards.build``, solved.
        config: Configuration ``system.solve()`` returned.
        reference: Expected values. The reference of the system's preset
            when omitted.
        upstream: Configuration of the upstream clock chips, as
            :func:`adijif.boards.solve_upstream` returns it. When omitted
            and the reference states a value of such a chip, the chips are
            solved here.

    Returns:
        ReferenceReport: One row per expected value, with the conflicts of
        the reference and the deviations of the design. Empty when the
        preset has no reference.

    Raises:
        ValueError: The system was not built by ``adijif.boards.build``,
            or an output names a chip the preset does not have.
    """
    board = getattr(system, "board", None)
    if board is None:
        raise ValueError(
            "check() needs a system built by adijif.boards.build: it has no"
            " 'board' attribute"
        )
    if reference is None:
        reference = board.preset.reference
    if reference is None:
        return ReferenceReport()
    if upstream is None:
        upstream = {}
        if _needs_upstream(reference, board.preset):
            from adijif.boards.builder import solve_upstream

            upstream = solve_upstream(
                board.preset, getattr(system, "solver", "CPLEX")
            )
    rows = _Rows(
        reference,
        board.preset,
        free=board.pin == "topology",
        # An override only restates a pin under pin="reference"
        overridden=(
            overridden_paths(board.overrides, board.reframed)
            if board.pin == "topology"
            else set()
        ),
    )
    _link_rows(rows, system, config)
    _chip_rows(rows, system, config, upstream)
    _output_rows(rows, system, config, upstream)
    rows.add_gaps()
    design = board.preset.design
    return ReferenceReport(
        tuple(rows.rows),
        reference.conflicts,
        tuple(
            item
            for item in (design.deviations if design else ())
            if _is_in_effect(item, system, config)
        ),
    )
