"""The dividers the Linux driver finds for a transceiver PLL.

Port of ``xilinx_xcvr_calc_cpll_config`` and ``xilinx_xcvr_calc_qpll_config``
(drivers/iio/jesd204/xilinx_transceiver.c:375-428,480-598 at Linux
4b2e305bc496): kilohertz, integer divisions that cut, and the first hit of
the loops. adijif has no such rule. The board data states what the driver
finds, and the static tests hold it against this.
"""

# :344-373, in kHz. The limits of a core above version 0x10 are lower for a
# GTH below 850 mV and for -1 parts (:311-325). A ZCU102 is a -2 at 850 mV.
CPLL_VCO = {"GTXE2": (1_600_000, 3_300_000), "GTHE4": (2_000_000, 6_250_000)}

# :438-460. A GTX -2 ends at 10.3125 GHz (:339-340)
QPLL_BANDS = {
    "GTXE2": [(5_930_000, 8_000_000), (9_800_000, 10_312_500)],
    "GTHE4": [(9_800_000, 16_375_000)],
}
# :447-449, with GTH34_SYSCLK_QPLL1 (:290-304). A GTX has no second QPLL
QPLL1_BANDS = {"GTHE4": [(8_000_000, 13_000_000)]}

# :497-502
QPLL_N = {
    "GTXE2": (16, 20, 32, 40, 64, 66, 80, 100),
    "GTHE4": (
        *(16, 20, 32, 40, 64, 66, 75, 80),
        *(100, 112, 120, 125, 150, 160),
    ),
}


def cpll(kind, ref_khz, lane_khz):
    """First CPLL set of the driver, None without one."""
    low, high = CPLL_VCO[kind]
    for m in (1, 2):
        for d in (1, 2, 4, 8):
            for n1 in (5, 4):
                for n2 in (5, 4, 3, 2, 1):
                    if not low <= ref_khz * n1 * n2 // m <= high:
                        continue
                    if ref_khz // m // d == lane_khz // (2 * n1 * n2):
                        return {"m": m, "d": d, "n1": n1, "n2": n2}
    return None


def qpll(kind, ref_khz, lane_khz, vco1_max_khz=None, second=False):
    """First QPLL set of the driver, None without one.

    ``vco1_max_khz`` is ``adi,vco1-max-khz`` of the device tree, the end of
    the upper band. ``second`` is for QPLL1.
    """
    bands = list((QPLL1_BANDS if second else QPLL_BANDS)[kind])
    if vco1_max_khz is not None:
        bands[-1] = (bands[-1][0], vco1_max_khz)
    for m in (1, 2, 3, 4):
        for d in (1, 2, 4, 8, 16):
            for n in QPLL_N[kind]:
                vco = ref_khz * n // m
                if not any(low <= vco <= high for low, high in bands):
                    continue
                if ref_khz // m // d == lane_khz // n:
                    return {"m": m, "d": d, "n": n}
    return None
