"""Test data of the adc_misc family against Kuiper 2026_R1.

No entry of the family is entered yet.
"""

from adijif import boards

SPOT_CHECKS = {}


def check_fmcomms11_waits_for_three_models():
    preset = boards.from_kuiper("zynq-zc706-adv7511-fmcomms11")
    assert preset.status == "blocked"
    for part in ("ad9625", "ad9162", "fixed_clock"):
        assert any(repr(part) in text for text in preset.blockers), part
