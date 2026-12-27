"""Transport-neutral operations for MCP and local agent clients."""

import dataclasses
import inspect
import json
from collections import Counter
from typing import Any, Callable, Dict, List, Mapping, Optional

import numpy as np

import adijif.types
from adijif import boards as _boards
from adijif.boards.registry import normalize as _normalize
from adijif.boards.types import to_jsonable
from adijif.jif_dt import CONTRACT_NAME
from adijif.registry import COMPONENT_REGISTRY, get_component_class
from adijif.system import system as _system
from adijif.utils import get_jesd_mode_from_params

AgentResult = Dict[str, Any]
AgentOperation = Callable[..., AgentResult]
_COMPONENT_KINDS = ("converter", "clock", "fpga", "pll")


def _parse_vcxo(vcxo_config: Optional[Dict[str, Any]]) -> Any:
    """Parse a JSON VCXO description into a pyadi-jif source."""
    if vcxo_config is None:
        return None
    vcxo_type = vcxo_config.get("type")
    value = vcxo_config.get("value")

    if vcxo_type == "range":
        start = vcxo_config.get("start")
        stop = vcxo_config.get("stop")
        step = vcxo_config.get("step")
        if start is None or stop is None or step is None:
            raise ValueError(
                "vcxo of type 'range' requires 'start', 'stop', and 'step'."
            )
        return adijif.types.range(start, stop, step, "vcxo")
    if vcxo_type == "arb_source":
        frequency = vcxo_config.get("frequency")
        count = vcxo_config.get("count")
        if frequency is None or count is None:
            raise ValueError(
                "vcxo of type 'arb_source' requires 'frequency' and 'count'."
            )
        return adijif.types.arb_source(str(frequency), count)
    return value


def _apply_config_recursively(obj: Any, config: Dict[str, Any]) -> None:
    """Apply nested configuration dictionaries to a component."""
    for key, value in config.items():
        if not isinstance(key, str) or key.startswith("_"):
            raise ValueError(f"Invalid configuration attribute: {key!r}")
        if not hasattr(obj, key):
            raise ValueError(
                f"Unknown configuration attribute '{key}' for "
                f"{type(obj).__name__}"
            )
        current = getattr(obj, key)
        if key in getattr(obj, "_mapping_settings", ()):
            # The value itself is the mapping
            setattr(obj, key, value)
        elif isinstance(value, dict):
            if current is None or isinstance(
                current, (str, bytes, int, float, bool, list, tuple, dict)
            ):
                raise ValueError(
                    f"Configuration attribute '{key}' does not accept nested values"
                )
            _apply_config_recursively(getattr(obj, key), value)
        else:
            setattr(obj, key, value)


def _registry_for(component_type: str) -> Dict[str, type]:
    """Return one validated component registry."""
    if not isinstance(component_type, str):
        raise ValueError("component_type must be a string")
    normalized = component_type.lower()
    if normalized not in COMPONENT_REGISTRY:
        raise ValueError(
            f"Invalid component_type '{component_type}'. Must be one of "
            f"{', '.join(_COMPONENT_KINDS)}."
        )
    return COMPONENT_REGISTRY[normalized]  # type: ignore[return-value]


def list_components(component_type: str) -> AgentResult:
    """List supported component names for one component kind.

    ``sources`` has the names that are no part and stand in for a clock
    from outside the board, whose rate is given. Only the clock and PLL
    kinds have any.
    """
    try:
        registry = _registry_for(component_type)
    except ValueError as exc:
        return {"error": str(exc)}
    found: AgentResult = {
        "components": sorted(
            name.upper() for name, cls in registry.items() if cls.is_a_part
        )
    }
    sources = sorted(
        name.upper() for name, cls in registry.items() if not cls.is_a_part
    )
    if sources:
        found["sources"] = sources
    return found


def query_jesd_modes(
    component_name: str, jesd_params_json: str = "{}"
) -> AgentResult:
    """Find converter JESD modes matching JSON parameters."""
    if not isinstance(component_name, str):
        return {"error": "component_name must be a string"}
    if not isinstance(jesd_params_json, str):
        return {"error": "jesd_params_json must be a string"}
    try:
        jesd_params = json.loads(jesd_params_json)
    except json.JSONDecodeError as exc:
        return {
            "error": f"Invalid JSON string for jesd_params_json: {exc}",
            "jesd_params_json": jesd_params_json,
        }

    try:
        converter_class = get_component_class("converter", component_name)
    except (TypeError, ValueError):
        available = list_components("converter")["components"]
        return {
            "error": f"Component '{component_name}' not found in registry. "
            f"Available components: {available}"
        }

    try:
        converter_instance = converter_class(model=None, solver="CPLEX")
        found_modes = get_jesd_mode_from_params(
            converter_instance, **jesd_params
        )
        return {
            "component": component_name,
            "jesd_modes": found_modes,
            "query_params": jesd_params,
        }
    except Exception as exc:
        return {
            "error": f"Failed to query JESD modes for '{component_name}': {exc}",
            "component": component_name,
            "query_params": jesd_params,
        }


def get_component_info(component_type: str, component_name: str) -> AgentResult:
    """Describe a component's constructor and public API."""
    try:
        registry = _registry_for(component_type)
    except ValueError as exc:
        return {"error": str(exc)}

    if not isinstance(component_name, str):
        return {"error": "component_name must be a string"}
    normalized_name = component_name.lower()
    if normalized_name not in registry:
        available = sorted(name.upper() for name in registry)
        return {
            "error": f"Component '{component_name}' of type '{component_type}' "
            f"not found. Available {component_type}s: {available}"
        }

    component_class = registry[normalized_name]
    info: AgentResult = {
        "name": component_class.__name__,
        "docstring": inspect.getdoc(component_class),
        "constructor_signature": str(
            inspect.signature(component_class.__init__)
        ),
        "properties": {},
    }
    properties = info["properties"]
    for name in dir(component_class):
        if name.startswith("_"):
            continue
        member = getattr(component_class, name)
        if isinstance(member, property):
            annotations = getattr(member.fget, "__annotations__", {})
            properties[name] = {
                "type": str(annotations.get("return", "Any")),
                "docstring": inspect.getdoc(member),
            }
        elif (
            inspect.isfunction(member)
            and not name.startswith("set_")
            and inspect.getmodule(member) == inspect.getmodule(component_class)
        ):
            properties[name] = {
                "type": "method",
                "signature": str(inspect.signature(member)),
                "docstring": inspect.getdoc(member),
            }
    return info


def _parse_system_config(system_config_json: str) -> Dict[str, Any]:
    """Parse and validate the JSON system configuration payload.

    Args:
        system_config_json: JSON object string describing the system.

    Returns:
        Parsed configuration dictionary.

    Raises:
        ValueError: If the payload is not a string, valid JSON, or an
            object.
    """
    if not isinstance(system_config_json, str):
        raise ValueError("system_config_json must be a string")
    try:
        system_config = json.loads(system_config_json)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON string for system_config_json: {exc}"
        ) from exc
    if not isinstance(system_config, dict):
        raise ValueError(
            "Configuration error: system configuration must be an object"
        )
    return system_config


def _solve_from_config(system_config: Dict[str, Any]) -> tuple:
    """Build and solve a system from a parsed configuration.

    Args:
        system_config: Parsed system configuration dictionary.

    Returns:
        Tuple of the solved system instance and its solution dictionary.

    Raises:
        ValueError: On unknown components or invalid configuration values.
    """
    conv_name = system_config.get("conv")
    clk_name = system_config.get("clk")
    fpga_name = system_config.get("fpga")
    if not conv_name or not clk_name or not fpga_name:
        raise ValueError(
            "System configuration must specify 'conv', 'clk', and 'fpga'."
        )

    try:
        get_component_class("converter", conv_name)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"Converter '{conv_name}' not found in registry."
        ) from exc
    try:
        clock_class = get_component_class("clock", clk_name)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Clock '{clk_name}' not found in registry.") from exc
    try:
        get_component_class("fpga", fpga_name)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"FPGA '{fpga_name}' not found in registry.") from exc

    # A board without a clock chip has a VCXO only if the caller says so
    vcxo_config = system_config.get(
        "vcxo",
        {"type": "fixed", "value": 100_000_000}
        if clock_class.is_a_part
        else None,
    )
    solver = system_config.get("solver", "CPLEX")
    sys_instance = _system(
        conv=conv_name,
        clk=clk_name,
        fpga=fpga_name,
        vcxo=_parse_vcxo(vcxo_config),
        solver=solver,
    )

    _apply_config_recursively(
        sys_instance.converter, system_config.get("converter_properties", {})
    )
    _apply_config_recursively(
        sys_instance.clock, system_config.get("clock_properties", {})
    )
    _apply_config_recursively(
        sys_instance.fpga, system_config.get("fpga_properties", {})
    )

    for pll_config in system_config.get("pll_configurations", []):
        if not isinstance(pll_config, dict):
            raise ValueError("Each PLL configuration must be an object")
        pll_type = pll_config.get("type")
        pll_name = pll_config.get("name")
        pll_properties = pll_config.get("pll_properties", {})
        if not isinstance(pll_name, str):
            raise ValueError("PLL configuration requires a string 'name'")
        if not isinstance(pll_properties, dict):
            raise ValueError("PLL 'pll_properties' must be an object")

        if pll_type == "inline":
            target = pll_config.get("target_component", "converter")
            if target != "converter":
                raise ValueError(
                    f"Invalid target_component for inline PLL: {target}"
                )
            try:
                pll_class = get_component_class("pll", pll_name)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"PLL '{pll_name}' not found in clock registry."
                ) from exc
            if "vcxo" in pll_config:
                raise ValueError(
                    "Per-PLL 'vcxo' is not supported; PLL references are "
                    "wired from the system clock"
                )
            # A clock from outside has a rate where a PLL has a reference
            if pll_class.is_a_part and "rate" in pll_config:
                raise ValueError(
                    f"'rate' is for a clock from outside, not for {pll_name}"
                )
            if not pll_class.is_a_part and "rate" not in pll_config:
                raise ValueError(
                    f"{pll_name} requires a 'rate' in hertz: nothing "
                    "solves for it"
                )
            sys_instance.add_pll_inline(
                pll_name,
                pll_config.get("rate", sys_instance.clock),
                sys_instance.converter,
            )
            _apply_config_recursively(sys_instance.plls[-1], pll_properties)
        elif pll_type == "sysref":
            try:
                get_component_class("pll", pll_name)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"PLL '{pll_name}' not found in clock registry for sysref."
                ) from exc
            if "vcxo" in pll_config:
                raise ValueError(
                    "Per-PLL 'vcxo' is not supported; PLL references are "
                    "wired from the system clock"
                )
            sys_instance.add_pll_sysref(
                pll_name,
                sys_instance.clock,
                sys_instance.converter,
                sys_instance.fpga,
            )
            _apply_config_recursively(
                sys_instance._plls_sysref[-1], pll_properties
            )
        else:
            raise ValueError(f"Unsupported PLL configuration type: {pll_type}")

    solution = sys_instance.solve(
        out_clock_constraints=system_config.get("constraints", {})
    )
    return sys_instance, solution


def solve_system(system_config_json: str) -> AgentResult:
    """Solve a system from the MCP-compatible JSON configuration."""
    try:
        system_config = _parse_system_config(system_config_json)
    except ValueError as exc:
        return {
            "error": str(exc),
            "system_config_json": system_config_json,
        }

    try:
        sys_instance, solution = _solve_from_config(system_config)
        result: AgentResult = {
            "config": system_config,
            "solution": solution,
            "status": "solved",
        }
        contract_format = system_config.get("export_format")
        if contract_format:
            result["contract"] = sys_instance.export_config(
                format=contract_format, solution=solution
            ).to_dict()
        return result
    except (TypeError, ValueError) as exc:
        return {
            "error": f"Configuration error: {exc}",
            "system_config_json": system_config_json,
        }
    except Exception as exc:
        return {
            "error": f"An unexpected error occurred during system solving: {exc}",
            "system_config_json": system_config_json,
        }


def export_xgt_wizard(
    system_config_json: str, hdl_project: str = ""
) -> AgentResult:
    """Solve a system and export HDL repo xgt_wizard build parameters.

    Args:
        system_config_json: Same JSON configuration as ``solve_system``.
        hdl_project: Optional HDL project path relative to ``projects/``
            (e.g. ``"ad9081_fmca_ebz/zcu102"``). When given, the result
            also contains a full ``make_command``.

    Returns:
        Dictionary with the xgt_wizard ``config``, ``make_args``, ``tcl``,
        optional ``make_command``, and ``status`` — or an ``error`` entry.
    """
    from adijif.fpgas.xilinx.xgt_wizard import XgtWizardConfig

    try:
        system_config = _parse_system_config(system_config_json)
    except ValueError as exc:
        return {
            "error": str(exc),
            "system_config_json": system_config_json,
        }

    try:
        sys_instance, solution = _solve_from_config(system_config)
        wizard = XgtWizardConfig.from_system_solution(sys_instance, solution)
        result: AgentResult = {
            "config": wizard.to_dict(),
            "make_args": wizard.to_make_args(),
            "tcl": wizard.to_tcl(),
            "status": "ok",
        }
        if hdl_project:
            result["make_command"] = wizard.to_make_command(hdl_project)
        return result
    except (TypeError, ValueError) as exc:
        return {
            "error": f"Configuration error: {exc}",
            "system_config_json": system_config_json,
        }
    except Exception as exc:
        return {
            "error": f"An unexpected error occurred during system solving: {exc}",
            "system_config_json": system_config_json,
        }


def _json_safe(value: Any) -> Any:
    """Convert solver results and board data to plain JSON values.

    Args:
        value: Scalar, container or dataclass, possibly with numpy scalars
            in it.

    Returns:
        Value made of dictionaries, lists, strings, numbers, booleans and
        ``None`` only.
    """
    if isinstance(value, np.generic):
        return value.item()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: _json_safe(getattr(value, item.name))
            for item in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return to_jsonable(value)


def _check_strings(arguments: Dict[str, Any]) -> None:
    """Refuse operation arguments that are not strings.

    Args:
        arguments: Argument values by name.

    Raises:
        ValueError: An argument has another type.
    """
    for name, value in arguments.items():
        if not isinstance(value, str):
            raise ValueError(f"{name} must be a string")


def _from_boot_dir(name: str) -> Optional[_boards.Preset]:
    """Find the preset of a Kuiper boot directory.

    Some boot directories are below another directory. The name of the
    inner directory is enough when it names the platform
    (``versal_apollo/versal-vck190-reva-ad9084``). One that names a
    variant only (``m8_l4``) is not taken for a board.

    Args:
        name: Directory below ``/boot``, with or without the ``/boot/``.

    Returns:
        The preset, or ``None`` when no boot directory has the name.

    Raises:
        ValueError: The name fits several boot directories and is the whole
            path of none. The message lists them.
    """
    path = name.strip().strip("/")
    if path.startswith("boot/"):
        path = path[len("boot/") :]
    wanted = [_normalize(part) for part in path.split("/")]
    found = []
    for entry in _boards.kuiper_entries():
        parts = [_normalize(part) for part in entry.boot_dir.split("/")]
        if parts == wanted:
            return _boards.from_kuiper(entry.boot_dir)
        inner = parts[-len(wanted) :] == wanted and entry.arch in wanted[0]
        if inner or parts[: len(wanted)] == wanted:
            found.append(entry.boot_dir)
    if len(found) > 1:
        raise ValueError(
            f"Boot directory {name!r} is ambiguous. Choices: {', '.join(found)}"
        )
    return _boards.from_kuiper(found[0]) if found else None


def _find_preset(board: str, carrier: str, variant: str) -> _boards.Preset:
    """Resolve the names an agent gave to a board preset.

    Args:
        board: Board name, alias or Kuiper boot directory.
        carrier: Carrier name, or ``""``.
        variant: Variant name, or ``""``.

    Returns:
        The preset.

    Raises:
        ValueError: Unknown or ambiguous name, or a carrier or variant that
            is not the one of the boot directory. The message lists the
            choices.
    """
    try:
        name = _boards.get_board(board).name
    except ValueError as exc:
        found = _from_boot_dir(board)
        if found is None:
            raise ValueError(
                f"{exc}. The name of a Kuiper boot directory is accepted too"
            ) from exc
    else:
        return _boards.get_preset(name, carrier or None, variant or None)
    asked = _boards.get_preset(
        found.board.name, carrier or found.carrier, variant or found.variant
    )
    if asked.name != found.name:
        raise ValueError(
            f"Boot directory {board!r} is {found.name}, not {asked.name}."
            " Leave out the carrier and the variant, or give the board name"
            f" {found.board.name!r}"
        )
    return found


def _entry_json(preset: _boards.Preset) -> Optional[Dict[str, str]]:
    """Describe the Kuiper release entry of a preset.

    Args:
        preset: The preset.

    Returns:
        Release, architecture, project name, carrier name and boot
        directory, or ``None`` when the preset is not a release entry.
    """
    entry = preset.entry
    if entry is None:
        return None
    return {
        "release": entry.release,
        "arch": entry.arch,
        "name": entry.kuiper_name,
        "carrier": entry.kuiper_carrier,
        "boot_dir": entry.boot_dir,
    }


def _identity_json(preset: _boards.Preset) -> AgentResult:
    """Name a preset and say what state it is in.

    Args:
        preset: The preset.

    Returns:
        Names, status and release entry.
    """
    return {
        "name": preset.name,
        "board": preset.board.name,
        "carrier": preset.carrier,
        "variant": preset.variant,
        "status": preset.status,
        "provisional": preset.provisional,
        "kuiper": _entry_json(preset),
    }


def list_boards(
    carrier: str = "", converter: str = "", status: str = ""
) -> AgentResult:
    """List the board presets, optionally filtered.

    Args:
        carrier: Only presets on this carrier. Ex: ``zcu102``.
        converter: Only presets with this converter part. Ex: ``ad9680``.
        status: Only presets of this status: ``ready``, ``partial`` or
            ``blocked``.

    Returns:
        Dictionary with a ``boards`` list. Each board has its names, parts
        and the ``presets`` that match, or an ``error`` entry.
    """
    try:
        _check_strings(
            {"carrier": carrier, "converter": converter, "status": status}
        )
        names = _boards.list_boards(
            carrier=carrier or None,
            converter=converter or None,
            status=status or None,
        )
        found = []
        for name in names:
            presets = [
                preset
                for preset in _boards.list_presets(
                    name, carrier=carrier or None
                )
                if (not status or preset.status == status)
                and (
                    not converter
                    or _normalize(converter)
                    in {_normalize(slot.part) for slot in preset.converters}
                )
            ]
            if not presets:
                continue
            spec = presets[0].board
            found.append(
                {
                    "name": spec.name,
                    "title": spec.title,
                    "aliases": list(spec.aliases),
                    "hdl_project": spec.hdl_project,
                    "converters": list(
                        dict.fromkeys(
                            slot.part
                            for preset in presets
                            for slot in preset.converters
                        )
                    ),
                    "clock": spec.clock.part if spec.clock else None,
                    "presets": [_identity_json(preset) for preset in presets],
                }
            )
        return {"boards": found}
    except ValueError as exc:
        return {"error": str(exc)}


def get_board(board: str, carrier: str = "", variant: str = "") -> AgentResult:
    """Describe one board preset and the values its release ships.

    Args:
        board: Board name, alias or Kuiper boot directory.
        carrier: Carrier name. May be left out when the board has one, and
            with a boot directory.
        variant: Variant name. The default variant when left out.

    Returns:
        Dictionary with the ``preset`` (parts and solver inputs), its
        ``status``, its ``blockers`` and the ``reference`` (values with
        their sources, or ``None`` when none is entered), or an ``error``
        entry. A blocked preset is described like any other.
    """
    request = {"board": board, "carrier": carrier, "variant": variant}
    try:
        _check_strings(request)
        preset = _find_preset(board, carrier, variant)
    except ValueError as exc:
        return {"error": str(exc), **request}
    spec = preset.board
    details = {
        **_identity_json(preset),
        "title": spec.title,
        "aliases": list(spec.aliases),
        "hdl_project": spec.hdl_project,
        "notes": spec.notes,
        "converters": _json_safe(preset.converters),
        "clock": _json_safe(spec.clock),
        "plls": _json_safe(preset.plls),
        "upstream": _json_safe(spec.upstream),
        "design": _json_safe(preset.design),
    }
    return {
        "preset": details,
        "status": preset.status,
        "blockers": list(preset.blockers),
        "reference": _json_safe(preset.reference),
    }


def _report_json(report: _boards.ReferenceReport) -> AgentResult:
    """Convert the comparison with the reference.

    Args:
        report: Report of a solved preset.

    Returns:
        ``ok``, the number of rows per verdict, the rows, and what a
        matching row does not show: ``conflicts`` between the sources and
        ``deviations`` from the rules of the models.
    """
    rows: List[AgentResult] = [_json_safe(row) for row in report.rows]
    return {
        "ok": report.ok,
        "verdicts": dict(Counter(row["verdict"] for row in rows)),
        "rows": rows,
        "conflicts": _json_safe(report.conflicts),
        "deviations": _json_safe(report.deviations),
    }


def _parse_overrides(overrides_json: str) -> Dict[str, Any]:
    """Parse the overrides of ``solve_board``.

    Args:
        overrides_json: JSON object string of override values by key.

    Returns:
        Parsed overrides.

    Raises:
        ValueError: The payload is not valid JSON or not an object.
    """
    try:
        overrides = json.loads(overrides_json)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Invalid JSON string for overrides_json: {exc}"
        ) from exc
    if not isinstance(overrides, dict):
        raise ValueError(
            "overrides_json must be a JSON object of values by override key."
            f" Forms: {', '.join(_boards.OVERRIDE_KEYS)}"
        )
    return overrides


def solve_board(
    board: str,
    carrier: str = "",
    variant: str = "",
    pin: str = "reference",
    overrides_json: str = "{}",
    export_format: str = "",
) -> AgentResult:
    """Solve a board preset and compare it with the values its release ships.

    Args:
        board: Board name, alias or Kuiper boot directory.
        carrier: Carrier name. May be left out when the board has one, and
            with a boot directory.
        variant: Variant name. The default variant when left out.
        pin: ``reference`` fixes the settings and clock rates of the
            release. ``topology`` keeps the wiring of the board and lets
            the solver choose the rest.
        overrides_json: JSON object string of values that replace settings
            of the preset. Keys: ``vcxo``, ``<link>.sample_rate``,
            ``<link>.jesd``, ``<link>.datapath.<attr>``,
            ``<link>.xcvr_pll``, ``<link>.xcvr_pll_dividers``,
            ``<link>.out_clk``, ``clock.<attr>``, ``pll.<name>.<attr>``
            and ``fpga.<attr>``.
        export_format: ``adi.jif-dt`` adds the versioned contract. Only a
            preset with one non-nested converter and no PLL between the
            clock chip and the converter can be exported.

    Returns:
        Dictionary with ``status`` (``solved``), ``preset``, ``notes`` (what
        to know about the board, often empty), ``pin``, ``pins``, ``overrides``, ``solution``, ``upstream``, ``report``
        (``None`` without a reference) and optionally ``contract``, or an
        ``error`` entry.
    """
    request = {"board": board, "carrier": carrier, "variant": variant}
    try:
        _check_strings(
            {
                **request,
                "pin": pin,
                "overrides_json": overrides_json,
                "export_format": export_format,
            }
        )
        if export_format and export_format != CONTRACT_NAME:
            raise ValueError(
                f"unsupported export format: {export_format}."
                f" Choices: {CONTRACT_NAME}"
            )
        overrides = _parse_overrides(overrides_json)
        preset = _find_preset(board, carrier, variant)
    except ValueError as exc:
        return {"error": str(exc), **request}

    try:
        solved = _boards.solve_preset(preset, pin=pin, overrides=overrides)
        has_reference = preset.reference is not None
        result: AgentResult = {
            "status": "solved",
            "preset": _identity_json(preset),
            "notes": preset.board.notes,
            "pin": pin,
            "pins": list(solved.system.board.pins),
            "overrides": overrides,
            "solution": _json_safe(solved.config),
            "upstream": _json_safe(solved.upstream),
            "report": _report_json(solved.report) if has_reference else None,
        }
        if export_format:
            try:
                contract = solved.system.export_config(
                    format=export_format, solution=result["solution"]
                )
            except ValueError as exc:
                return {
                    "error": f"The preset is solved but not exported: {exc}",
                    **request,
                }
            result["contract"] = contract.to_dict()
        return result
    except _boards.BoardNotBuildable as exc:
        return {
            "error": str(exc),
            "blockers": list(exc.blockers),
            **request,
        }
    except _boards.PinnedSolveFailed as exc:
        return {"error": str(exc), "pins": list(exc.pins), **request}
    except _boards.ReferenceMismatch as exc:
        return {
            "error": str(exc),
            "report": _report_json(exc.report),
            **request,
        }
    except (TypeError, ValueError) as exc:
        return {"error": f"Configuration error: {exc}", **request}
    except Exception as exc:
        return {
            "error": f"An unexpected error occurred during board solving: {exc}",
            **request,
        }


AGENT_OPERATIONS: Dict[str, AgentOperation] = {
    "list_components": list_components,
    "query_jesd_modes": query_jesd_modes,
    "get_component_info": get_component_info,
    "solve_system": solve_system,
    "export_xgt_wizard": export_xgt_wizard,
    "list_boards": list_boards,
    "get_board": get_board,
    "solve_board": solve_board,
}


def call_operation(name: str, arguments: Dict[str, Any]) -> AgentResult:
    """Invoke a named operation using JSON-compatible keyword arguments."""
    if not isinstance(name, str):
        return {"error": "operation name must be a string"}
    if not isinstance(arguments, dict):
        return {"error": "operation arguments must be an object"}
    operation = AGENT_OPERATIONS.get(name)
    if operation is None:
        return {
            "error": f"Unknown operation '{name}'. Available operations: "
            f"{sorted(AGENT_OPERATIONS)}"
        }
    try:
        return operation(**arguments)
    except Exception as exc:
        return {"error": f"Invalid arguments for '{name}': {exc}"}


def describe_operations() -> AgentResult:
    """Return local discovery metadata for agent operations."""
    tools = []
    for name, operation in AGENT_OPERATIONS.items():
        signature = inspect.signature(operation)
        properties = {}
        required = []
        for parameter in signature.parameters.values():
            annotation = parameter.annotation
            json_type = {
                str: "string",
                int: "integer",
                float: "number",
                bool: "boolean",
                dict: "object",
            }.get(annotation, "string")
            property_schema = {"type": json_type}
            if parameter.default is inspect.Parameter.empty:
                required.append(parameter.name)
            else:
                property_schema["default"] = parameter.default
            properties[parameter.name] = property_schema
        tools.append(
            {
                "name": name,
                "description": inspect.getdoc(operation),
                "signature": str(signature),
                "input_schema": {
                    "type": "object",
                    "properties": properties,
                    "required": required,
                    "additionalProperties": False,
                },
            }
        )
    return {"tools": tools}
