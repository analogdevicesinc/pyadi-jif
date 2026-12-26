"""Test data of the dac_fmc family against Kuiper 2026_R1.

No entry of the family is entered yet.
"""

from adijif import boards

SPOT_CHECKS = {}


def check_ad9144_fmc_ebz_waits_for_the_ad9516():
    preset = boards.from_kuiper("zynqmp-zcu102-rev10-ad9144-fmc-ebz")
    assert preset.status == "blocked"
    assert any("'ad9516'" in text for text in preset.blockers)
