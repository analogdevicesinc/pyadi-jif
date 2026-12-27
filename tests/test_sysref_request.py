"""Which clocks a system asks its clock chip for as SYSREF.

``clock.request_sysref_constraint`` is the one place a clock chip can answer
with something else than a channel divider, so every SYSREF of a converter
has to go through it, and nothing else.
"""

import pytest

import adijif


@pytest.fixture
def requests(monkeypatch):
    """Names asked for, by the method of the clock chip that was called."""
    seen = {"sysref": [], "clock": []}
    cls = adijif.hmc7044
    plain, sysref = cls.request_clock_constraint, cls.request_sysref_constraint

    def clock(self, name):
        seen["clock"].append(name)
        return plain(self, name)

    def for_sysref(self, name):
        seen["sysref"].append(name)
        return sysref(self, name)

    monkeypatch.setattr(cls, "request_clock_constraint", clock)
    monkeypatch.setattr(cls, "request_sysref_constraint", for_sysref)
    return seen


def test_one_sysref_per_link(requests):
    system = adijif.system(
        "adrv9009", "hmc7044", "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.initialize()
    assert requests["sysref"] == ["adc_sysref", "dac_sysref"]
    # The default answers with a channel divider
    assert set(requests["sysref"]) < set(requests["clock"])


def test_the_sysref_of_a_single_converter(requests):
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.initialize()
    assert requests["sysref"] == ["AD9680_sysref"]


def test_the_bsync_reference_of_a_pll_is_an_ordinary_clock(requests):
    # The PLL makes SYSREF; the clock chip only gives it a reference
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.add_pll_sysref(
        "adf4030",
        125e6,
        system.converter,
        system.fpga,
        bsync_reference=system.clock,
    )
    system.initialize()
    assert requests["sysref"] == []
    assert any(name.endswith("_bsync_reference") for name in requests["clock"])
