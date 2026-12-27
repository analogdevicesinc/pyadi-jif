"""The dividers the Linux driver finds for the on-chip PLL of an AD9172.

Port of ``ad9172_setup`` (drivers/iio/frequency/ad9172.c:274-286 at Linux
4b2e305bc496) and ``ad917x_set_dac_clk``
(drivers/iio/frequency/ad917x/ad917x_api.c:519-606): a DAC clock that is a
whole multiple of the reference, then whole megahertz with integer divisions
that cut, and one try for each divider. The driver does not check that the
rounded feedback divider makes the DAC clock. adijif has no such rule. The
board data states what the driver finds, and the static tests hold it against
this.
"""

RANGE_BOUNDARY = (2910, 4140, 4370, 6210, 8740, 12420)


def _round_closest(value, divisor):
    """DIV_ROUND_CLOSEST of two positive integers."""
    return (value + divisor // 2) // divisor


def dividers(ref_hz, dac_hz):
    """Dividers the driver programs, by the names of a solution.

    None where it gives up.
    """
    dac_rate_khz = dac_hz // 1000  # adi,dac-rate-khz
    dac_hz = ref_hz * _round_closest(dac_rate_khz, ref_hz // 1000)
    if not 2_900_000_000 <= dac_hz <= 12_000_000_000:
        return None
    dac_mhz, ref_mhz = dac_hz // 1_000_000, ref_hz // 1_000_000
    if not 30 <= ref_mhz <= 2000:
        return None
    low3, high3, low2, high2, low1, high1 = RANGE_BOUNDARY
    if low3 < dac_mhz < high3:
        vco_div = 3
    elif low2 < dac_mhz < high2:
        vco_div = 2
    elif low1 < dac_mhz < high1:
        vco_div = 1
    else:
        return None
    vco_mhz = dac_mhz * vco_div

    target_pfd = 220 if 9960 <= vco_mhz <= 10870 else 500
    m_div = ref_mhz // target_pfd
    if ref_mhz % target_pfd:
        m_div += 1
    if not 25 <= ref_mhz // m_div <= 770:
        return None

    n_div = vco_mhz * m_div & 0xFFFF  # uint16_t
    n_div = _round_closest(n_div * 1000, ref_hz // 1000) & 0xFFFF
    n_div = _round_closest(n_div, 8) & 0xFF  # uint8_t
    # ad917x_set_dac_pll_config() refuses any other
    if m_div > 4 or not 2 <= n_div <= 50:
        return None
    return {"m_div": m_div, "n_div": n_div, "vco_div": vco_div}
