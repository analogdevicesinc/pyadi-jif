"""Versioned pyadi-jif producer model for the pyadi-dt handoff."""

from __future__ import annotations

import json
import re
import warnings
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from adijif.fpgas.fpga import fpga_link_size
from adijif.registry import COMPONENT_REGISTRY

CONTRACT_NAME = "adi.jif-dt"
CONTRACT_VERSION = "1.0"


def _semantic_id(value: str) -> str:
    """Normalize a component or clock name into a stable contract ID segment."""
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _integer_hz(value: Any, field_name: str) -> int:
    """Convert an integral solver rate to integer hertz without truncation."""
    converted = int(value)
    if converted <= 0 or float(value) != converted:
        raise ValueError(f"{field_name} must be a positive integral Hz value")
    return converted


@dataclass(frozen=True)
class Producer:
    """Identity of the package that generated a contract."""

    version: str
    name: Literal["pyadi-jif"] = "pyadi-jif"

    def __post_init__(self) -> None:
        """Validate producer identity and version provenance."""
        if self.name != "pyadi-jif" or not self.version:
            raise ValueError("producer must identify a pyadi-jif version")


@dataclass(frozen=True)
class JesdParameters:
    """JESD transport parameters shared by converter and FPGA endpoints."""

    F: int
    K: int
    L: int
    M: int
    N: int
    Np: int
    S: int
    HD: int
    CS: int = 0
    CF: int = 0

    def __post_init__(self) -> None:
        """Validate positive integer framing values and transport identity."""
        values = (self.F, self.K, self.L, self.M, self.N, self.Np, self.S)
        if any(type(value) is not int or value <= 0 for value in values):
            raise ValueError("JESD parameters must be positive integers")
        if self.HD not in (0, 1):
            raise ValueError("HD must be 0 or 1")
        if self.M * self.S * self.Np != 8 * self.L * self.F:
            raise ValueError("M*S*Np must equal 8*L*F")


@dataclass(frozen=True)
class JesdLink:
    """One solved unidirectional JESD link."""

    id: str
    direction: Literal["adc-to-fpga", "fpga-to-dac"]
    converter: str
    fpga: str
    standard: Literal["jesd204b", "jesd204c"]
    sample_rate_hz: int
    lane_rate_hz: int
    parameters: JesdParameters
    fpga_config: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate the solved lane rate against framing and encoding."""
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", self.id):
            raise ValueError(f"invalid JESD link ID: {self.id}")
        if type(self.sample_rate_hz) is not int or self.sample_rate_hz <= 0:
            raise ValueError("sample_rate_hz must be a positive integer")
        if type(self.lane_rate_hz) is not int or self.lane_rate_hz <= 0:
            raise ValueError("lane_rate_hz must be a positive integer")
        ratio = (10, 8) if self.standard == "jesd204b" else (66, 64)
        p = self.parameters
        expected_num = self.sample_rate_hz * p.M * p.Np * ratio[0]
        expected_den = p.L * ratio[1]
        if abs(self.lane_rate_hz * expected_den - expected_num) > expected_den:
            raise ValueError(
                "lane_rate_hz is inconsistent with JESD parameters"
            )


@dataclass(frozen=True)
class ClockRequirement:
    """A solved semantic clock requirement, independent of output placement.

    ``rate_hz`` is a whole number. For a SYSREF that isn't one, it is the
    nearest, and ``divider`` is what makes the clock.
    """

    id: str
    role: Literal[
        "converter-device",
        "converter-sysref",
        "fpga-ref",
        "fpga-link",
        "pll-ref",
        "other",
    ]
    sink: str
    rate_hz: int
    source: str
    divider: int | None = None

    def __post_init__(self) -> None:
        """Validate semantic identity and solved integer values."""
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", self.id):
            raise ValueError(f"invalid clock requirement ID: {self.id}")
        if type(self.rate_hz) is not int or self.rate_hz <= 0:
            raise ValueError("rate_hz must be a positive integer")
        if self.divider is not None and (
            type(self.divider) is not int or self.divider <= 0
        ):
            raise ValueError("divider must be a positive integer")


@dataclass(frozen=True)
class JifDtContract:
    """Portable solved electrical intent for a pyadi-dt consumer."""

    producer: Producer
    jesd_links: tuple[JesdLink, ...]
    clock_requirements: tuple[ClockRequirement, ...]
    metadata: dict[str, Any] = field(default_factory=dict)
    schema: Literal["adi.jif-dt"] = CONTRACT_NAME
    version: Literal["1.0"] = CONTRACT_VERSION

    def __post_init__(self) -> None:
        """Reject duplicate IDs and values that cannot cross a JSON boundary."""
        if self.schema != CONTRACT_NAME or self.version != CONTRACT_VERSION:
            raise ValueError(
                f"unsupported contract identity: {self.schema} {self.version}"
            )
        for kind, entries in (
            ("JESD link", self.jesd_links),
            ("clock requirement", self.clock_requirements),
        ):
            ids = [entry.id for entry in entries]
            duplicates = sorted({item for item in ids if ids.count(item) > 1})
            if duplicates:
                raise ValueError(f"duplicate {kind} IDs: {duplicates}")
        # Reject backend objects hidden in extension dictionaries.
        json.dumps(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        """Return a detached JSON-compatible snapshot."""
        return asdict(self)

    def to_json(self, *, indent: int = 2) -> str:
        """Serialize the contract deterministically."""
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True) + "\n"

    def to_json_file(self, path: str | Path) -> None:
        """Write deterministic interchange JSON to *path*."""
        Path(path).write_text(self.to_json())

    @classmethod
    def from_system_solution(
        cls, system: Any, solution: dict[str, Any]
    ) -> "JifDtContract":
        """Project a solved single-converter system into the 1.0 contract.

        Physical clock output channels and device-tree labels are intentionally
        absent. A pyadi-dt board profile binds these semantic requirements later.
        """
        _check_board_topology(system)
        converter = system.converter
        if isinstance(converter, list) or getattr(converter, "_nested", None):
            raise ValueError(
                "from_system_solution currently supports one non-nested converter"
            )

        name = converter.name
        jesd = solution[f"jesd_{name}"]
        fpga_config = solution[f"fpga_{name}"]
        chips = fpga_link_size(fpga_config, jesd)["instances"]
        if chips > 1:
            raise ValueError(
                f"{CONTRACT_NAME} {CONTRACT_VERSION} cannot describe {chips}"
                f" chips on one FPGA link ({name}.instances): a"
                " link has one set of JESD parameters for the converter and"
                " the FPGA, and each clock one sink"
            )

        converter_type = converter.converter_type.lower()
        if converter_type == "adc":
            direction = "adc-to-fpga"
            direction_id = "rx"
        elif converter_type == "dac":
            direction = "fpga-to-dac"
            direction_id = "tx"
        else:
            raise ValueError(f"unsupported converter type: {converter_type}")

        parameters = JesdParameters(
            F=int(jesd["F"]),
            K=int(jesd["K"]),
            L=int(jesd["L"]),
            M=int(jesd["M"]),
            N=int(converter.N),
            Np=int(jesd["Np"]),
            S=int(jesd["S"]),
            HD=int(jesd["HD"]),
            CS=int(jesd.get("CS", 0)),
            CF=int(jesd.get("CF", 0)),
        )
        link = JesdLink(
            id=f"{_semantic_id(name)}.{direction_id}",
            direction=direction,
            converter=name,
            fpga=system.fpga.name,
            standard=jesd["jesd_class"].lower(),
            sample_rate_hz=_integer_hz(jesd["sample_clock"], "sample_rate_hz"),
            lane_rate_hz=_integer_hz(jesd["bit_clock"], "lane_rate_hz"),
            parameters=parameters,
            fpga_config=deepcopy(fpga_config),
        )

        lmfc_hz = jesd.get("multiframe_clock")
        found = [
            _clock_requirement(
                clock_name,
                clock,
                name,
                system.fpga.name,
                system.clock.name,
                lmfc_hz,
            )
            for clock_name, clock in solution["clock"]["output_clocks"].items()
        ]
        # A clock from outside takes no part to describe, only its rate
        for source in getattr(system, "plls", ()):
            if source.is_a_part:
                continue
            made = solution[f"clock_ext_pll_{source.name}"]["output_clocks"]
            found += [
                _clock_requirement(
                    clock_name.removesuffix("_from_ext_pll"),
                    clock,
                    name,
                    system.fpga.name,
                    source.name,
                    lmfc_hz,
                )
                for clock_name, clock in made.items()
            ]
        clocks = tuple(clock for clock, _ in found)
        rounded = {
            clock.id: exact for clock, exact in found if exact is not None
        }
        metadata = {"solver": system.solver, **_board_metadata(system)}
        if rounded:
            metadata["exact_rate_hz"] = rounded
            _warn_of_rounded_rates(clocks, rounded, lmfc_hz)
        import adijif

        return cls(
            producer=Producer(version=adijif.__version__),
            jesd_links=(link,),
            clock_requirements=clocks,
            metadata=metadata,
        )


def _check_board_topology(system: Any) -> None:
    """Refuse a board preset that contract 1.0 cannot describe.

    A system that was not built from a board preset is not looked at.

    Args:
        system: Solved system.

    Raises:
        ValueError: The preset has several converters, a converter that
            holds several links, or a PLL that makes a converter clock.
            The message names them.
    """
    context = getattr(system, "board", None)
    if context is None:
        return
    preset = context.preset
    slots = preset.converters
    made_by = [
        node
        for node in preset.plls
        if COMPONENT_REGISTRY["pll"][node.part.lower()].is_a_part
    ]
    listing = ", ".join(f"{slot.slot} ({slot.part})" for slot in slots)
    count = sum(slot.instances for slot in slots)
    nested = getattr(system.converter, "_nested", None)
    one = "the contract holds one non-nested converter"
    if count > 1:
        why = f"{one} and the board has {count}: {listing}"
    elif nested:
        why = f"{one} and {listing} holds several links: {', '.join(nested)}"
    elif made_by:
        plls = ", ".join(f"{node.name} ({node.part})" for node in made_by)
        why = (
            "the contract holds the outputs of the clock chip only and the"
            f" board has a PLL that makes a clock of the converter: {plls}"
        )
    else:
        return
    raise ValueError(
        f"{preset.name} cannot be exported with {CONTRACT_NAME}"
        f" {CONTRACT_VERSION}: {why}"
    )


def _board_metadata(system: Any) -> dict[str, Any]:
    """Name the board preset a system was built from.

    The keys go in ``metadata``, the open mapping of the contract, so they
    are an optional addition within version 1.0.

    Args:
        system: Solved system.

    Returns:
        Board, carrier, variant, HDL project, pin level, and the release
        and boot directory (``None`` when the preset is not an entry of a
        release). Empty for a system without a board preset.
    """
    context = getattr(system, "board", None)
    if context is None:
        return {}
    preset = context.preset
    entry = preset.entry
    return {
        "board": preset.board.name,
        "carrier": preset.carrier,
        "variant": preset.variant,
        "release": entry.release if entry else None,
        "boot_dir": entry.boot_dir if entry else None,
        "hdl_project": preset.board.hdl_project,
        "pin": context.pin,
    }


def _warn_of_rounded_rates(
    clocks: tuple[ClockRequirement, ...],
    rounded: dict[str, float],
    lmfc_hz: float | None,
) -> None:
    """Say which rates of a contract are not the solved ones.

    Args:
        clocks: The clocks of the contract.
        rounded: Solved rate of each clock with a rounded one, by its ID.
        lmfc_hz: LMFC or LEMC of the link.
    """
    listing = ", ".join(
        f"{clock.id} is {rounded[clock.id]!r} Hz and exported as"
        f" {clock.rate_hz}"
        for clock in clocks
        if clock.id in rounded
    )
    whole = lmfc_hz is not None and lmfc_hz == int(lmfc_hz)
    warnings.warn(
        f"{CONTRACT_NAME} {CONTRACT_VERSION} has whole rates only: {listing}."
        " metadata.exact_rate_hz has the solved rate."
        + (
            f" The LMFC of {lmfc_hz} Hz is whole, so SYSREF can be: ask for"
            " such a rate with clocks.constrain"
            if whole
            else ""
        ),
        # The caller of system.export_config
        stacklevel=4,
    )


def _clock_requirement(
    clock_name: str,
    config: dict[str, Any],
    converter_name: str,
    fpga_name: str,
    source_name: str,
    lmfc_hz: float | None = None,
) -> tuple[ClockRequirement, float | None]:
    """Translate one semantic requested clock from a solved clock configuration.

    The contract has whole rates. A SYSREF divides the LMFC or LEMC, which is
    often not a whole number of hertz, and then no SYSREF of the link is. If a
    channel divider makes it, the rate is rounded: the divider is exact, so
    with the rate it divides, which is not in the contract, it still says the
    solved one. Any other clock has to be whole.

    Args:
        clock_name: Name of the clock in the solution.
        config: Its rate, its divider and its source.
        converter_name: Name of the converter.
        fpga_name: Name of the FPGA.
        source_name: Name of the chip that makes the clock.
        lmfc_hz: LMFC or LEMC of the link.

    Returns:
        tuple[ClockRequirement, float | None]: The requirement, and the
        solved rate when the one of the requirement is rounded.

    Raises:
        ValueError: The rate is not a whole number of hertz, and nothing
            else in the contract says it.
    """
    lower = clock_name.lower()
    converter_id = _semantic_id(converter_name)
    if lower == f"{fpga_name.lower()}_sysref":
        # Contract 1.0 has no role of its own for it
        role = "other"
        sink = fpga_name
        requirement_id = f"{converter_id}.fpga-sysref"
    elif lower.endswith("_sysref"):
        role = "converter-sysref"
        sink = converter_name
        requirement_id = f"{converter_id}.sysref"
    elif lower.startswith(fpga_name.lower()) and lower.endswith("_ref_clk"):
        role = "fpga-ref"
        sink = fpga_name
        requirement_id = f"{converter_id}.fpga-ref"
    elif lower.startswith(fpga_name.lower()) and lower.endswith("_device_clk"):
        role = "fpga-link"
        sink = fpga_name
        requirement_id = f"{converter_id}.fpga-link"
    elif lower.endswith("_ref_clk"):
        role = "converter-device"
        sink = converter_name
        requirement_id = f"{converter_id}.device-clock"
    else:
        role = "other"
        sink = clock_name
        requirement_id = _semantic_id(clock_name)

    rate = config["rate"]
    if config.get("source") == "sysref_generator" and rate != int(rate):
        raise ValueError(
            f"{clock_name}.rate_hz must be a positive integral Hz value, and"
            f" the SYSREF generator of the {source_name} makes {rate} Hz. "
            + (
                f"No divider of the LMFC of {lmfc_hz} Hz gives a whole rate."
                " Let"
                if lmfc_hz is not None and lmfc_hz != int(lmfc_hz)
                else "Ask for another rate with clock.sysref, or let"
            )
            + " the channel dividers make it with clock.sysref_from ="
            " 'channel_divider'"
        )
    divider = config.get("divider")
    exact = None
    if (
        requirement_id.endswith("sysref")
        and divider is not None
        and rate != int(rate)
    ):
        exact, rate = float(rate), round(rate)
    requirement = ClockRequirement(
        id=requirement_id,
        role=role,
        sink=sink,
        rate_hz=_integer_hz(rate, f"{clock_name}.rate_hz"),
        source=source_name,
        divider=int(divider) if divider is not None else None,
    )
    return requirement, exact
