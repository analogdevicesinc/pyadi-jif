"""AD9371 profile parsing and JESD-mode helpers."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

SYSREF_MAX_HZ = 78_125
"""Highest SYSREF of the AD9371 and AD9375, from the minimum delay between two
SYSREF pulses (UG-992). The shipped device trees state it as
``adi,jesd204-max-sysref-frequency-hz``, and the driver of the AD9528 halves
the rate the links have in common until it is within."""

_PROFILE_RE = re.compile(
    r"<profile\s+(?P<device>\S+)\s+version=(?P<version>\S+)\s+name=(?P<name>.*?)>",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(
    r"<(?P<name>clocks|rx|obs|tx)\b[^>]*>(?P<body>.*?)</(?P=name)>",
    re.DOTALL | re.IGNORECASE,
)
_SCALAR_RE = re.compile(r"^<([A-Za-z0-9_]+)\s*=\s*([^>]+)>$")

_REQUIRED = {
    "clocks": {
        "deviceClock_kHz",
        "clkPllVcoFreq_kHz",
        "clkPllVcoDiv",
        "clkPllHsDiv",
    },
    "rx": {
        "adcDiv",
        "rxFirDecimation",
        "rxDec5Decimation",
        "enHighRejDec5",
        "rhb1Decimation",
        "iqRate_kHz",
    },
    "obs": {
        "adcDiv",
        "rxFirDecimation",
        "rxDec5Decimation",
        "enHighRejDec5",
        "rhb1Decimation",
        "iqRate_kHz",
    },
    "tx": {
        "dacDiv",
        "txFirInterpolation",
        "thb1Interpolation",
        "thb2Interpolation",
        "txInputHbInterpolation",
        "iqRate_kHz",
    },
}


def _number(value: str) -> int | float | str:
    value = value.strip()
    try:
        number = float(value) if "." in value else int(value)
    except ValueError:
        return value
    return (
        int(number)
        if isinstance(number, float) and number.is_integer()
        else number
    )


def _parse_scalars(body: str, section: str) -> dict[str, int | float | str]:
    values: dict[str, int | float | str] = {}
    for raw_line in body.splitlines():
        match = _SCALAR_RE.match(raw_line.strip())
        if not match:
            continue
        key, value = match.groups()
        if key in values:
            raise ValueError(f"AD9371 profile has duplicate {section}.{key}")
        values[key] = _number(value)
    return values


def ad9371_jesd_mode(*, M: int, L: int) -> dict[str, int]:
    """Build one valid Mykonos JESD204B mode."""
    if M not in (2, 4) or L not in (1, 2, 4) or (2 * M) % L:
        raise ValueError(f"Unsupported AD9371 JESD mode M={M}, L={L}")
    return {
        "L": L,
        "M": M,
        "F": 2 * M // L,
        "S": 1,
        "HD": 0,
        "Np": 16,
        "N": 14,
        "CS": 2,
        "CF": 0,
        "K": 32,
    }


AD9371_RX_MODES = {
    "8": ad9371_jesd_mode(M=2, L=1),
    "10": ad9371_jesd_mode(M=2, L=2),
    "13": ad9371_jesd_mode(M=2, L=4),
    "16": ad9371_jesd_mode(M=4, L=2),  # Standard primary-RX default.
    "17": ad9371_jesd_mode(M=4, L=1),
    "19": ad9371_jesd_mode(M=4, L=4),
}
# The observation framer carries one complex channel (M=2) on one or two of
# the four serializer lanes: MYKONOS_setupJesd204bObsRxFramer refuses M=4 and
# four lanes.
AD9371_OBS_MODES = {
    "8": ad9371_jesd_mode(M=2, L=1),
    "10": ad9371_jesd_mode(M=2, L=2),
    "16": ad9371_jesd_mode(M=2, L=2),  # Standard observation-RX default.
}
AD9371_TX_MODES = {
    "2": ad9371_jesd_mode(M=2, L=1),
    "3": ad9371_jesd_mode(M=2, L=2),
    "4": ad9371_jesd_mode(M=2, L=4),
    "5": ad9371_jesd_mode(M=4, L=1),
    "6": ad9371_jesd_mode(M=4, L=4),  # Standard TX default.
    "7": ad9371_jesd_mode(M=4, L=2),
}

AD9371_LANE_RATE_MIN = 614_400_000
AD9371_LANE_RATE_MAX = 6_144_000_000
# RX and observation RX framers share the device's four serializer lanes.
AD9371_SERIALIZER_LANES = 4
_HS_CLOCK_SERIALIZER_DIVIDERS = (1, 2, 4, 8)


def ad9371_lane_rate(sample_rate: int | float, *, M: int, L: int) -> float:
    """Lane rate in bits/s of a link: 16 bits per converter sample, 8b10b."""
    return sample_rate * 20 * M / L


def ad9371_hs_clock(clocks: dict[str, Any]) -> float:
    """High-speed clock in Hz of a parsed profile's clocks section.

    The serializers and deserializers divide this clock (clock PLL VCO over
    the VCO divider) down to their lane rates.
    """
    return clocks["clkPllVcoFreq_kHz"] * 1000 / float(clocks["clkPllVcoDiv"])


def _whole_multiple(numerator: float, denominator: float) -> bool:
    ratio = numerator / denominator
    return abs(ratio - round(ratio)) < 1e-9 and round(ratio) >= 1


def ad9371_link_problems(
    *,
    rx: dict[str, int] | None,
    obs: dict[str, int] | None,
    tx: dict[str, int] | None,
    rx_sample_rate: int | float | None = None,
    obs_sample_rate: int | float | None = None,
    tx_sample_rate: int | float | None = None,
    hs_clock: int | float | None = None,
) -> list[str]:
    """Why three link modes cannot run together on one AD9371.

    Each link's mode is valid alone (see AD9371_RX_MODES, AD9371_OBS_MODES and
    AD9371_TX_MODES); this applies the rules the device has across links
    (MYKONOS_setupSerializers and MYKONOS_setupDeserializers). ``None`` for a
    link means it is not used. The rate rules are applied only for the links
    whose sample rate is given, the high-speed clock rules only when
    ``hs_clock`` is given too.

    Args:
        rx: Primary receive framer mode (at least M and L), or None.
        obs: Observation receive framer mode, or None.
        tx: Transmit deframer mode, or None.
        rx_sample_rate: Receive IQ rate in samples/s.
        obs_sample_rate: Observation receive IQ rate in samples/s.
        tx_sample_rate: Transmit IQ rate in samples/s.
        hs_clock: High-speed clock in Hz (see ad9371_hs_clock).

    Returns:
        One sentence per broken rule; empty when the modes fit together.
    """
    problems = []
    if rx and obs and rx["L"] + obs["L"] > AD9371_SERIALIZER_LANES:
        problems.append(
            f"RX ({rx['L']} lanes) and observation RX ({obs['L']} lanes) share "
            f"{AD9371_SERIALIZER_LANES} serializer lanes"
        )

    rates = {}
    for name, mode, sample_rate in (
        ("RX", rx, rx_sample_rate),
        ("observation RX", obs, obs_sample_rate),
        ("TX", tx, tx_sample_rate),
    ):
        if mode is None or sample_rate is None:
            continue
        rate = ad9371_lane_rate(sample_rate, M=mode["M"], L=mode["L"])
        rates[name] = rate
        if not AD9371_LANE_RATE_MIN <= rate <= AD9371_LANE_RATE_MAX:
            problems.append(
                f"{name} lane rate {rate / 1e6:g} Mbps is outside "
                f"{AD9371_LANE_RATE_MIN / 1e6:g} to "
                f"{AD9371_LANE_RATE_MAX / 1e6:g} Mbps"
            )

    framer_rates = [rates[n] for n in ("RX", "observation RX") if n in rates]
    if len(framer_rates) == 2 and not _whole_multiple(
        max(framer_rates), min(framer_rates)
    ):
        problems.append(
            f"RX ({rates['RX'] / 1e6:g} Mbps) and observation RX "
            f"({rates['observation RX'] / 1e6:g} Mbps) lane rates are not "
            "whole multiples of one another"
        )

    if hs_clock is not None:
        if framer_rates:
            fastest = max(framer_rates)
            ratio = hs_clock / fastest
            if not any(
                abs(ratio - d) < 1e-9 for d in _HS_CLOCK_SERIALIZER_DIVIDERS
            ):
                problems.append(
                    f"high-speed clock {hs_clock / 1e6:g} MHz is not 1, 2, 4 "
                    f"or 8 times the fastest framer lane rate "
                    f"{fastest / 1e6:g} Mbps"
                )
        if "TX" in rates and not _whole_multiple(hs_clock, rates["TX"]):
            problems.append(
                f"high-speed clock {hs_clock / 1e6:g} MHz is not a whole "
                f"multiple of the TX lane rate {rates['TX'] / 1e6:g} Mbps"
            )
    return problems


def ad9371_jesd_mode_combinations(
    *,
    rx_sample_rate: int | float | None = None,
    obs_sample_rate: int | float | None = None,
    tx_sample_rate: int | float | None = None,
    hs_clock: int | float | None = None,
    obs_optional: bool = False,
) -> list[dict[str, dict[str, int] | None]]:
    """Every RX, observation RX and TX mode combination one AD9371 runs.

    Without rates this is what the framers and the deframer can be set to
    together; with rates (and the high-speed clock) it is what a profile can
    run. See ad9371_link_problems for the rules.

    Args:
        rx_sample_rate: Receive IQ rate in samples/s.
        obs_sample_rate: Observation receive IQ rate in samples/s.
        tx_sample_rate: Transmit IQ rate in samples/s.
        hs_clock: High-speed clock in Hz (see ad9371_hs_clock).
        obs_optional: Also list the combinations with the observation framer
            off (``"obs": None``), which frees its lanes for RX.

    Returns:
        ``{"rx": mode, "obs": mode or None, "tx": mode}`` for each
        combination, each mode a full JESD204B parameter set.
    """

    def distinct(modes: dict[str, dict[str, int]]) -> list[dict[str, int]]:
        seen = {(m["M"], m["L"]): m for m in modes.values()}
        return [seen[key] for key in sorted(seen, reverse=True)]

    obs_modes: list[dict[str, int] | None] = [*distinct(AD9371_OBS_MODES)]
    if obs_optional:
        obs_modes.append(None)
    combinations = []
    for rx in distinct(AD9371_RX_MODES):
        for obs in obs_modes:
            for tx in distinct(AD9371_TX_MODES):
                if not ad9371_link_problems(
                    rx=rx,
                    obs=obs,
                    tx=tx,
                    rx_sample_rate=rx_sample_rate,
                    obs_sample_rate=obs_sample_rate,
                    tx_sample_rate=tx_sample_rate,
                    hs_clock=hs_clock,
                ):
                    combinations.append(
                        {
                            "rx": dict(rx),
                            "obs": dict(obs) if obs else None,
                            "tx": dict(tx),
                        }
                    )
    return combinations


def parse_ad9371_profile(profile_path: str | Path) -> dict[str, Any]:
    """Parse and strictly validate an AD9371 profile-wizard text file."""
    path = Path(profile_path)
    if not path.is_file():
        raise FileNotFoundError(f"Profile file not found: {path}")
    content = path.read_text(encoding="utf-8")
    header = _PROFILE_RE.search(content)
    if not header or header.group("device").upper() != "AD9371":
        raise ValueError(f"Not an AD9371 profile: {path}")
    version = _number(header.group("version"))
    if version != 0:
        raise ValueError(f"Unsupported AD9371 profile version: {version}")

    sections: dict[str, dict[str, int | float | str]] = {}
    for match in _SECTION_RE.finditer(content):
        name = match.group("name").lower()
        if name in sections:
            raise ValueError(f"AD9371 profile has duplicate {name} section")
        sections[name] = _parse_scalars(match.group("body"), name)

    missing_sections = [name for name in _REQUIRED if name not in sections]
    if missing_sections:
        raise ValueError(
            f"AD9371 profile {path} is missing required section(s): "
            f"{', '.join(missing_sections)}"
        )
    for name, required in _REQUIRED.items():
        missing = sorted(required - set(sections[name]))
        if missing:
            raise ValueError(
                f"AD9371 profile {path} is missing required {name} field(s): "
                f"{', '.join(missing)}"
            )

    return {
        "profile": {
            "device": header.group("device"),
            "version": version,
            "name": header.group("name").strip(),
        },
        **sections,
    }
