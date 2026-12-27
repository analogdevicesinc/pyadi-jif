"""AD9084 MxFE Utility Functions."""

import functools
import json
import math
import os
import warnings
from typing import Dict, List, Union

import pandas as pd

from ..utils import get_jesd_mode_from_params
from .converter import converter


def _convert_to_config(
    mode: str,
    L: Union[int, float],
    M: Union[int, float],
    F: Union[int, float],
    S: Union[int, float],
    HD: Union[int, float],
    K: Union[int, float],
    N: Union[int, float],
    Np: Union[int, float],
    CS: Union[int, float],
    E: Union[int, float],
    global_index: Union[int, float],
    jesd_class: str,
) -> Dict:
    return {
        "L": L,
        "M": M,
        "F": F,
        "S": S,
        # "HD": 1 if F == 1 else 0,
        "Np": Np,
        "K": K,
        "HD": HD,
        "CS": CS,
        "E": E,
        "jesd_class": jesd_class,
        "global_index": global_index,
    }


def jesd_defaults(F: int, Np: int, jesd_class: str) -> Dict[str, int]:
    """Work out the link parameters the mode table has no column for.

    The spreadsheet has M, L, S, F and Np of each mode. The rest follows from
    them:

    - ``K`` of a JESD204C link: K frames of F octets fill an extended
      multiblock of E multiblocks, of 256 octets of a lane each, so
      K * F = 256 * E. E is the smallest whole number that makes K one,
      F / gcd(F, 256). LEMC is then the lane rate / (66 * 32 * E), as the
      Linux driver has it (drivers/jesd204/jesd204-core.c:415-419 at
      4b2e305bc496). The device profiles at hand agree: seven of the
      release, for F of 1, 2, 3 and 8, and two of version 9, for F of 1 and
      4.
    - ``K`` of a JESD204B link: 32, the most the standard has. It meets
      17 <= F * K <= 1024 for each F of the table, 1 to 32, where a smaller
      one does not for F = 1. A larger LMFC period is the safe choice for
      deterministic latency. UNCONFIRMED for the part: its data sheet leaves
      the modes to UG-2300, which was not at hand, and no profile at hand is
      JESD204B.
    - ``N``: Np, no tail bits. All profiles have it so.
    - ``HD``: 1 when the octets of a frame on a lane do not hold whole
      samples, so that a sample is split over lanes. This is the definition
      of the standard. The profiles agree: 1 for F = 1 and 0 for F of 2, 4
      and 8 with Np = 16, 0 for F = 3 with Np = 12. UNCONFIRMED against
      UG-2300 for the modes without a profile, above all where it is not
      the same as F = 1: 16, 18, 36, 56, 72 and 74 (F > 1, split) and the
      modes with F = 1 and Np = 8 (whole samples).

    Args:
        F (int): Octets per frame and lane.
        Np (int): Bits per sample on the link.
        jesd_class (str): ``"jesd204b"`` or ``"jesd204c"``.

    Returns:
        Dict[str, int]: ``K``, ``N`` and ``HD``.
    """
    K = 256 // math.gcd(F, 256) if jesd_class == "jesd204c" else 32
    return {"K": K, "N": Np, "HD": 1 if 8 * F % Np else 0}


def _load_rx_config_modes(part: str) -> Dict:
    """Load RX JESD configuration tables from file.

    Args:
        part (str): Part name, either "AD9084" or "AD9088".

    Returns:
        Dict: Dictionary of JESD configuration modes.

    Raises:
        AssertionError: If the part is not supported.
    """
    assert part in ["AD9084", "AD9088"], f"Unsupported part: {part}"
    return _read_table_xlsx(
        "AD9084_JTX_JRX.xlsx", part, sheet_name="JTX_RxPath"
    )


def _load_tx_config_modes(part: str) -> Dict:
    """Load TX JESD configuration tables from file.

    Args:
        part (str): Part name, either "AD9084" or "AD9088".

    Returns:
        Dict: Dictionary of JESD configuration modes.

    Raises:
        AssertionError: If the part is not supported.
    """
    assert part in ["AD9084", "AD9088"], f"Unsupported part: {part}"
    return _read_table_xlsx(
        "AD9084_JTX_JRX.xlsx", part, sheet_name="JRX_TxPath"
    )


@functools.lru_cache(maxsize=None)
def _read_sheet(filename: str, sheet_name: str) -> pd.DataFrame:
    """Read a worksheet once: the AD9084 and the AD9088 share them.

    The frame is the one in the cache. A caller must not change it.

    Args:
        filename (str): Excel filename inside the resources directory.
        sheet_name (str): Worksheet name.

    Returns:
        pd.DataFrame: The worksheet.
    """
    loc = os.path.dirname(__file__)
    with open(os.path.join(loc, "resources", filename), "rb") as f:
        return pd.read_excel(f, sheet_name=sheet_name)


def _read_table_xlsx(filename: str, part: str, sheet_name: str) -> Dict:
    """Parse JESD configuration table from an Excel file.

    Args:
        filename (str): Excel filename inside the resources directory.
        part (str): Part name, either "AD9084" or "AD9088".
        sheet_name (str): Worksheet name to read ("JTX_RxPath" or "JRX_TxPath").

    Returns:
        Dict: Nested dict keyed by jesd class then mode number string. It
        belongs to the caller: every call builds new ones.
    """
    # Normalize TX-specific column names if reading the TX sheet
    table = _read_sheet(filename, sheet_name).rename(
        columns={
            "Parameter\n/Mode": "Mode",
            "M ": "M",
            "N\u2019": "Np",
        }
    )

    field = "8T8R" if part == "AD9088" else "4T4R"
    ratio_cols = [
        c
        for c in table.columns
        if "x" in c and c not in ["Rev Changes", "8T8R", "4T4R"]
    ]

    modes_204b = {}
    modes_204c = {}
    for _, row in table.iterrows():
        if pd.notna(row[field]) and str(row[field]).strip() == "Not Supported":
            continue

        ratio_vals = [str(row[c]) for c in ratio_cols if pd.notna(row[c])]
        has_204b = any("B" in v for v in ratio_vals)
        has_204c = any("C" in v for v in ratio_vals)

        mode_str = str(int(row["Mode"]))
        cfg = {
            "L": int(row["L"]),
            "M": int(row["M"]),
            "F": int(row["F"]),
            "S": int(row["S"]),
            "Np": int(row["Np"]),
        }

        for listed, jesd_class, modes in (
            (has_204b, "jesd204b", modes_204b),
            (has_204c, "jesd204c", modes_204c),
        ):
            if listed:
                modes[mode_str] = {
                    **cfg,
                    **jesd_defaults(cfg["F"], cfg["Np"], jesd_class),
                    "jesd_class": jesd_class,
                }

    return {"jesd204b": modes_204b, "jesd204c": modes_204c}


# CDDC decimation by drc_ratio of a profile, by the major version of the
# profile. Version 10 has no code 5: enum adi_apollo_cddc_ratio in
# drivers/iio/trx-rf/ad9088/public/inc/apollo_cpu_device_profile_types.h:547-555
# at Linux 4b2e305bc496.
_CDDC_DECIMATION = {
    9: {0: 1, 1: 2, 2: 3, 3: 4, 4: 6, 5: 12},
    10: {0: 1, 1: 2, 2: 3, 3: 4, 4: 6, 6: 12},
}

# Parameters of a link, and by how much the profile states each of them less
_LINK_KEYS = {
    "L": ("l_minus1", 1),
    "F": ("f_minus1", 1),
    "M": ("m_minus1", 1),
    "S": ("s_minus1", 1),
    "HD": ("high_dens", 0),
    "K": ("k_minus1", 1),
    "N": ("n_minus1", 1),
    "Np": ("np_minus1", 1),
    "E": ("e_minus1", 1),
    "CS": ("cs", 0),
}


def _check_profile_version(profile_json: str, profile_data: Dict) -> None:
    """Refuse a profile whose version the importer was not checked with.

    Args:
        profile_json (str): Path of the profile, for the messages.
        profile_data (Dict): Contents of the profile.

    Raises:
        KeyError: The profile has no version or another one.
    """
    version = profile_data.get("profile_cfg", {}).get("profile_version")
    if version is None:
        raise KeyError(
            f"ERROR {profile_json} because 'profile_cfg' "
            + f"key is missing in {profile_json}"
        )
    found = (version["major"], version["minor"], version["patch"])
    # The driver looks at major and minor only (ad9088_dt.c:251-252 at Linux
    # 4b2e305bc496)
    if found != (9, 1, 0) and found[:2] != (10, 1):
        raise KeyError(
            f"ERROR {profile_json} because 'profile_version' is not "
            + f"supported: {version}. Supported are 9.1.0 and 10.1.x"
        )


def _parse_link(profile_json: str, profile_data: Dict, rtx: str) -> Dict:
    """Read the first JESD204 link of a direction.

    Args:
        profile_json (str): Path of the profile, for the messages.
        profile_data (Dict): Contents of the profile.
        rtx (str): ``"jtx"`` for the ADC, ``"jrx"`` for the DAC.

    Returns:
        Dict: ``framing``, the parameters a converter model has too as
        numbers, and ``link`` with what else the profile says about the link:
        ``E``, ``subclass``, ``link_in_use`` and ``quick_mode_id``.

    Raises:
        KeyError: The profile leaves out a parameter.
        ValueError: The link is JESD204B, or K and F do not make E
            multiblocks.
    """
    common = profile_data[rtx][0]["common_link_cfg"]
    cfg = {"jtx": "tx_link_cfg", "jrx": "rx_link_cfg"}[rtx]
    link = profile_data[rtx][0][cfg][0]
    in_use = bool(link.get("link_in_use", True))
    # The settings of a link that is off are zeros
    if in_use and common["ver"] == 0:
        raise ValueError(
            f"Skipping {profile_json} because it is a JESD204B profile"
        )
    settings = {}
    for setting, (key, offset) in _LINK_KEYS.items():
        if key not in link:
            raise KeyError(
                f"Skipping {profile_json} because {key} "
                + f"key is missing in {rtx} {cfg}"
            )
        settings[setting] = int(link[key]) + offset
    K, F, E = settings["K"], settings["F"], settings["E"]
    if in_use and K * F != 256 * E:
        raise ValueError(
            f"{profile_json}: K={K} and F={F} of {rtx} {cfg} do not fill"
            f" E={E} multiblocks of 256 octets"
        )
    if link.get("quick_mode_id") is None:
        raise KeyError(
            f"Skipping {profile_json} because 'quick_mode_id' "
            + f"key is missing in {rtx} {cfg}"
        )
    del settings["E"]
    return {
        "framing": settings,
        "link": {
            "E": E,
            "subclass": common.get("subclass"),
            "link_in_use": in_use,
            "quick_mode_id": link["quick_mode_id"],
        },
    }


def _fduc_sources(profile_json: str, tx: Dict) -> List[int]:
    """Read which coarse path each fine transmit path of a side adds to.

    ``fduc_cduc_summer`` has a mask for each coarse path, with bit n for fine
    path n (adi_apollo_tx.c:507-518, ad9088.c:783-790 and
    adi_apollo_fduc_types.h:31-34 in drivers/iio/trx-rf/ad9088 at Linux
    4b2e305bc496). A side has 4 fine and 2 coarse paths.

    Args:
        profile_json (str): Path of the profile, for the messages.
        tx (Dict): Transmit path of one side.

    Returns:
        List[int]: The coarse path of each of the 8 fine paths of the model,
        from 1, and 0 for one that is off. The last 4 are side B, and are
        off.
    """
    masks = tx.get("tx_mux_summer_xbar", {}).get("fduc_cduc_summer", [])[:2]
    sources = [0] * 8
    for fine in range(4):
        fed = [i for i, mask in enumerate(masks, 1) if mask >> fine & 1]
        if not fed:
            continue
        # The model has one coarse path for each. The driver takes the first
        # as well where it needs one
        sources[fine] = fed[0]
        if len(fed) > 1:
            warnings.warn(
                f"{profile_json} feeds CDUCs {fed} from FDUC {fine}, counted"
                f" from 1 and from 0. The model has CDUC {fed[0]} only",
                stacklevel=2,
            )
    return sources


def _parse_datapath(profile_json: str, profile_data: Dict) -> Dict:
    """Read the rate changes and the fine transmit crossbar of side A.

    Args:
        profile_json (str): Path of the profile, for the messages.
        profile_data (Dict): Contents of the profile.

    Returns:
        Dict: Decimation and interpolation of the first path of each stage,
        and ``fduc_source`` as the converter model has it, when the profile
        has the crossbar and connects a path.

    Raises:
        ValueError: The decimation code is none of version 10.
    """
    rx, tx = profile_data["rx_path"][0], profile_data["tx_path"][0]
    code = rx["rx_cddc"][0]["drc_ratio"]
    version = profile_data.get("profile_cfg", {}).get("profile_version", {})
    if version.get("major", 9) >= 10:
        if code not in _CDDC_DECIMATION[10]:
            raise ValueError(
                f"{profile_json}: {code} is no CDDC drc_ratio of a version"
                f" 10 profile, which has {list(_CDDC_DECIMATION[10])}"
            )
        cddc_decimation = _CDDC_DECIMATION[10][code]
    else:
        cddc_decimation = _CDDC_DECIMATION[9].get(code, code)
    sources = _fduc_sources(profile_json, tx)
    return {
        **({"fduc_source": sources} if any(sources) else {}),
        "cddc_decimation": cddc_decimation,
        # The only stage that has the exponent
        "fddc_decimation": 2 ** int(rx["rx_fddc"][0]["drc_ratio"]),
        "cduc_interpolation": int(tx["tx_cduc"][0]["drc_ratio"]),
        "fduc_interpolation": int(tx["tx_fduc"][0]["drc_ratio"]),
    }


def parse_json_config(
    profile_json: str, bypass_version_check: bool = False
) -> Dict:
    """Parse Apollo profiles and extract desired part information.

    Profiles of version 9.1.0 and 10.1.x are read. The first link and the
    first paths of side A are taken.

    Args:
        profile_json (str): Path to the profile JSON file.
        bypass_version_check (bool): If True, bypasses the version check for
            the profile. The CDDC decimation is read as version 10 has it if
            the profile says it is of version 10 or later, else as version 9.

    Returns:
        Dict: A dictionary containing parsed configuration data.
        ``jesd_settings`` has the framing of the ``jtx`` (ADC) and ``jrx``
        (DAC) link under the names of the converter model: L, F, M, S, HD,
        K, N, Np and CS. ``jesd_links`` has ``E``, ``subclass``,
        ``link_in_use`` and ``quick_mode_id`` of both.

    Raises:
        FileNotFoundError: If the profile JSON file does not exist.
        KeyError: If required keys are missing in the JSON data.
        ValueError: If a value of the profile is not possible, or if it is a
            JESD204B profile.
        Exception: If the profile is not supported.
    """
    if not os.path.exists(profile_json):
        raise FileNotFoundError(
            f"Profile JSON file does not exist: {profile_json}"
        )
    with open(profile_json, "r") as f:
        profile_data = json.load(f)

    if not bypass_version_check:
        _check_profile_version(profile_json, profile_data)

    if profile_data["profile_cfg"]["is_8t8r"]:
        raise Exception("AD9088 is not supported")

    # Version 10 has the device clock in Hz and version 9 in kHz
    clk_cfg = profile_data["clk_cfg"]
    device_clock_Hz = clk_cfg.get("dev_clk_freq_Hz")
    if device_clock_Hz is None and clk_cfg.get("dev_clk_freq_kHz") is not None:
        device_clock_Hz = clk_cfg["dev_clk_freq_kHz"] * 1000
    if device_clock_Hz is None:
        raise KeyError(
            f"Skipping {profile_json} because neither 'dev_clk_freq_Hz' nor"
            " 'dev_clk_freq_kHz' is in its clk_cfg"
        )

    links = {
        rtx: _parse_link(profile_json, profile_data, rtx)
        for rtx in ("jtx", "jrx")
    }
    name = os.path.basename(profile_json).replace(".json", "")
    return {
        "id": name,
        "profile_name": name,
        "device_clock_Hz": device_clock_Hz,
        "core_clock_Hz": None,
        "common_lane_rate_Hz": profile_data["jtx"][0]["common_link_cfg"][
            "lane_rate_kHz"
        ]
        * 1000,
        "rx_jesd_mode": links["jtx"]["link"]["quick_mode_id"],
        "tx_jesd_mode": links["jrx"]["link"]["quick_mode_id"],
        "is_8t8r": False,
        "jesd_settings": {k: link["framing"] for k, link in links.items()},
        "jesd_links": {k: link["link"] for k, link in links.items()},
        "datapath": _parse_datapath(profile_json, profile_data),
    }


def _link_in_use(profile_settings: Dict, rtx: str) -> bool:
    """Whether a profile uses the JESD204 link of a direction.

    Args:
        profile_settings (Dict): The profile settings dictionary.
        rtx (str): ``"jtx"`` for the ADC, ``"jrx"`` for the DAC.

    Returns:
        bool: True also for settings that do not say.
    """
    links = profile_settings.get("jesd_links", {})
    return links.get(rtx, {}).get("link_in_use", True)


def _apply_link(
    conv: converter, profile_settings: Dict, rtx: str, jesd_class: str
) -> None:
    """Set the framing of a converter to the one of a profile.

    K, N, CS and HD are not part of the mode, so they are set after it. The
    subclass is not applied: the driver takes it from the device tree and
    writes it over the one of the profile (ad9088_dt.c:237-262 at Linux
    4b2e305bc496). ``sysref_source`` of the converter says whether the link
    has a SYSREF.

    Args:
        conv (converter): One direction of the part.
        profile_settings (Dict): The profile settings dictionary. K, N, CS
            and HD of a link may be left out.
        rtx (str): ``"jtx"`` for the ADC, ``"jrx"`` for the DAC.
        jesd_class (str): JESD class to use.

    Raises:
        ValueError: The profile does not use the link.
    """
    if not _link_in_use(profile_settings, rtx):
        raise ValueError(
            f"The profile does not use the JESD204 link of {conv.name}"
        )
    link = profile_settings["jesd_settings"][rtx]
    framing = {key: link[key] for key in ("M", "L", "S", "Np")}
    mode = get_jesd_mode_from_params(conv, **framing, jesd_class=jesd_class)
    assert mode, f"Could not find {jesd_class} mode for {framing}"
    conv.set_quick_configuration_mode(mode[0]["mode"], jesd_class)
    for key in ("K", "N", "CS", "HD"):
        if key in link:
            setattr(conv, key, link[key])


def _apply_rx_settings(
    conv: converter, profile_settings: Dict, jesd_class: str
) -> None:
    """Apply RX (ADC) path settings from a profile to a converter.

    Args:
        conv (converter): The AD9084 RX converter object.
        profile_settings (Dict): The profile settings dictionary.
        jesd_class (str): JESD class to use.
    """
    cddc_dec = int(profile_settings["datapath"]["cddc_decimation"])
    fddc_dec = int(profile_settings["datapath"]["fddc_decimation"])
    converter_rate = int(profile_settings["device_clock_Hz"])

    conv.sample_clock = converter_rate / (cddc_dec * fddc_dec)
    conv.datapath.cddc_decimations = [cddc_dec] * 4
    conv.datapath.fddc_decimations = [fddc_dec] * 8
    conv.datapath.fddc_enabled = [True] * 8

    # jtx = JESD Transmitter path = ADC output
    _apply_link(conv, profile_settings, "jtx", jesd_class)


def _apply_tx_settings(
    conv: converter, profile_settings: Dict, jesd_class: str
) -> None:
    """Apply TX (DAC) path settings from a profile to a converter.

    Args:
        conv (converter): The AD9084 TX converter object.
        profile_settings (Dict): The profile settings dictionary.
        jesd_class (str): JESD class to use.
    """
    cduc_interp = int(profile_settings["datapath"]["cduc_interpolation"])
    fduc_interp = int(profile_settings["datapath"]["fduc_interpolation"])
    converter_rate = int(profile_settings["device_clock_Hz"])

    conv.sample_clock = converter_rate / (cduc_interp * fduc_interp)
    conv.datapath.cduc_interpolation = cduc_interp
    conv.datapath.fduc_interpolation = fduc_interp
    # The crossbar of the model where the profile has none, also after another
    # profile
    sources = profile_settings["datapath"].get(
        "fduc_source", type(conv.datapath).fduc_source
    )
    conv.datapath.fduc_source = list(sources)
    conv.datapath.fduc_enabled = [source > 0 for source in sources]

    # jrx = JESD Receiver path = DAC input
    _apply_link(conv, profile_settings, "jrx", jesd_class)


def apply_settings(conv: converter, profile_settings: Dict) -> None:
    """Apply settings to the AD9084 converter.

    Handles ADC-only, DAC-only, and combined (adc_dac) converters.

    Args:
        conv (converter): The AD9084 converter object.
        profile_settings (Dict): The profile settings dictionary
            containing configuration data.

    Raises:
        ValueError: If the TX and RX JESD204C modes do not match (ADC path).
    """
    jesd_class = "jesd204c"  # only JESD204C is supported for AD9084 right now

    ctype = getattr(conv, "converter_type", "adc").lower()

    if ctype == "adc_dac":
        # Combined model: apply RX settings to adc sub-converter and TX to dac
        _apply_rx_settings(conv.adc, profile_settings, jesd_class)
        _apply_tx_settings(conv.dac, profile_settings, jesd_class)
        return

    if ctype == "dac":
        _apply_tx_settings(conv, profile_settings, jesd_class)
        return

    # ADC path: verify TX/RX mode consistency first (preserves original
    # ordering). A profile without a DAC link has no TX mode to compare.
    links = profile_settings["jesd_settings"]
    rx, tx = (
        {key: links[rtx][key] for key in ("M", "L", "S", "Np")}
        for rtx in ("jtx", "jrx")
    )
    if _link_in_use(profile_settings, "jrx") and rx != tx:
        raise ValueError(
            f"TX and RX JESD204C modes do not match: TX {tx}, RX {rx}"
        )

    _apply_rx_settings(conv, profile_settings, jesd_class)


if __name__ == "__main__":
    data = _load_rx_config_modes(part="AD9084")
    # _load_tx_config_modes()
