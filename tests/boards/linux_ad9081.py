"""The dividers the Linux driver finds for the on-chip PLL of an MxFE.

Port of ``adi_ad9081_device_clk_pll_startup``
(drivers/iio/adc/ad9081/adi_ad9081_device.c:410-462 at Linux 4b2e305bc496):
hertz, integer divisions that cut, a feedback of 8 bits, and the first hit of
the loops. adijif has no such rule. The board data states what the driver finds, and the static
tests hold it against this.
"""


def dividers(ref_hz, dac_hz):
    """First set of the driver, by the names of a solution.

    ``m_vco`` is ``n_div`` of the driver and ``n_vco`` is its ``m_div``.
    None when it finds none.
    """
    for ref_div in (1, 2, 3, 4):
        pfd = ref_hz // ref_div
        if pfd > 750_000_000:
            continue
        for pll_div in (1, 2, 3, 4):
            vco = dac_hz * pll_div
            if not 5_800_000_000 <= vco <= 12_000_000_000:
                continue
            total_feedback = vco // pfd & 0xFF  # uint8_t
            for n_div in (5, 7, 8, 11):
                m_div = total_feedback // n_div
                if 2 <= m_div <= 50 and pfd * n_div * m_div == vco:
                    return {
                        "r": ref_div,
                        "d": pll_div,
                        "m_vco": n_div,
                        "n_vco": m_div,
                    }
    return None
