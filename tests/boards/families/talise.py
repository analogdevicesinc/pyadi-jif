"""Test data of the talise family against Kuiper 2026_R1.

No entry of the family is entered yet.
"""

from adijif import boards

SPOT_CHECKS = {}


def check_the_arria10_entry_waits_for_its_carrier():
    preset = boards.from_kuiper("socfpga_arria10_socdk_fmcomms8")
    assert preset.entry.arch == "arria10"
    assert preset.entry.kuiper_carrier == "socdk"
    assert preset.carrier == "a10soc"
    assert preset.status == "blocked"
    assert any("a10soc" in text for text in preset.blockers)
