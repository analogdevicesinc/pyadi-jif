"""A system whose initialize() raised can be corrected and solved again.

initialize() wires the clock chip, the converters and the FPGA into the
solver model. An error on the way used to leave the model half wired with
``_initialized`` unset, so the next solve of the same object wired it again
and failed with "Variable r2 already exists in model".
"""

import pytest

import adijif

from .common import skip_solver

# Reference each clock chip can lock the 1 GSPS AD9680 clocks from
CLOCK_CHIPS = [
    ("hmc7044", 125e6),
    ("ad9523_1", 125e6),
    ("ad9528", 125e6),
    ("ltc6952", 125e6),
    ("ltc6953", 2e9),
    ("ad9516", 2e9),
]


def _ad9680(clock_chip="hmc7044", vcxo=125e6, kit="zcu102"):
    """AD9680 (M=2, L=4, 204B) at 10 Gbps."""
    system = adijif.system("ad9680", clock_chip, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    system.converter.sample_clock = 1e9
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    system.converter.K = 32
    return system


def _fpga(cfg):
    return cfg["fpga_AD9680"]


def _rates(cfg):
    return {k: v["rate"] for k, v in cfg["clock"]["output_clocks"].items()}


@pytest.mark.parametrize("clock_chip, vcxo", CLOCK_CHIPS)
def test_pin_error_then_corrected_pin_solves_on_the_same_system(
    clock_chip, vcxo
):
    # FULL rate does not exist on the GTHE4 of the zcu102
    skip_solver("CPLEX")
    system = _ad9680(clock_chip, vcxo)
    system.fpga.qpll_clkout_rate = 1

    with pytest.raises(ValueError, match="qpll_clkout_rate 1.*GTHE4"):
        system.solve()

    system.fpga.qpll_clkout_rate = None
    cfg = system.solve()

    assert cfg == _ad9680(clock_chip, vcxo).solve()


@pytest.mark.parametrize("clock_chip, vcxo", CLOCK_CHIPS)
def test_contradicting_pins_then_corrected_pin_solves_on_the_same_system(
    clock_chip, vcxo
):
    skip_solver("CPLEX")
    system = _ad9680(clock_chip, vcxo)
    system.fpga.sys_clk_select = "XCVR_QPLL1"
    system.fpga.disable_qpll1 = True

    with pytest.raises(ValueError, match="sys_clk_select.*disable_qpll1"):
        system.solve()

    system.fpga.disable_qpll1 = False
    cfg = system.solve()

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_QPLL1"
    fresh = _ad9680(clock_chip, vcxo)
    fresh.fpga.sys_clk_select = "XCVR_QPLL1"
    assert cfg == fresh.solve()


def test_failed_initialize_leaves_an_unwired_model():
    system = _ad9680()
    system.fpga.qpll_clkout_rate = 1
    model = system.model

    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        system.initialize()

    assert system._initialized is False
    assert system._last_clocks is None
    assert system.model is not model
    assert not system.model.get_all_variables()
    assert not system.model.get_all_expressions()
    for component in (system.clock, system.fpga, system.converter):
        assert component.model is system.model


def test_link_key_error_is_raised_before_the_model_is_written(monkeypatch):
    system = _ad9680()
    system.fpga.force_cpll = {adijif.ad9680(): True}
    wired = []
    setup_constraints = system.clock.setup_constraints
    monkeypatch.setattr(
        system.clock,
        "setup_constraints",
        lambda *args: wired.append(args) or setup_constraints(*args),
    )

    with pytest.raises(ValueError, match="force_cpll.*another converter"):
        system.initialize()

    assert wired == []
    assert not system.model.get_all_variables()


def test_link_key_error_then_corrected_key_solves_on_the_same_system():
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.force_cpll = {adijif.ad9680(): True}

    with pytest.raises(ValueError, match="force_cpll.*another converter"):
        system.solve()

    system.fpga.force_cpll = {system.converter: True}
    cfg = system.solve()

    assert _fpga(cfg)["sys_clk_select"] == "XCVR_CPLL"


def test_error_that_is_no_pin_error_also_leaves_the_system_usable():
    # An out_clk_select dict has to name every link
    skip_solver("CPLEX")
    system = _ad9680()
    system.fpga.out_clk_select = {adijif.ad9680(): "XCVR_REFCLK"}

    with pytest.raises(Exception, match="out_clk_select invalid"):
        system.solve()

    system.fpga.out_clk_select = {system.converter: "XCVR_REFCLK"}
    cfg = system.solve()

    assert _fpga(cfg)["out_clk_select"] == "XCVR_REFCLK"


def test_pin_error_on_a_solved_system_after_a_topology_change():
    # add_pll_sysref resets the model, so the next solve wires it again
    skip_solver("CPLEX")
    system = _ad9680()
    system.solve()
    system.add_pll_sysref("adf4030", 100e6, system.converter, system.fpga)
    system.fpga.qpll_clkout_rate = 1

    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        system.solve()

    system.fpga.qpll_clkout_rate = None
    cfg = system.solve()

    assert "clock_ext_pll_sysref_adf4030" in cfg


def test_persistent_constraint_survives_a_failed_initialize():
    skip_solver("CPLEX")
    system = _ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6, persistent=True)
    clocks.constrain("AD9680_ref_clk", min=1e9)
    assert _rates(system.do_solve())["AD9680_sysref"] == 7.8125e6

    system._model_reset()
    system.fpga.qpll_clkout_rate = 1
    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        system.solve()

    # Kept as for any reset: the persistent one stays, the other is gone
    assert [
        (record.name, record.kind, record.persistent)
        for record in system._clock_constraints
    ] == [("AD9680_sysref", "equal_to", True)]

    system.fpga.qpll_clkout_rate = None
    assert _rates(system.solve())["AD9680_sysref"] == 7.8125e6
    assert len(system._clock_constraints) == 1


def test_persisted_constraint_on_a_clock_that_is_gone_still_resets():
    # The one failure of initialize() that was already cleaned up
    system = _ad9680()
    clocks = system.initialize()
    clocks.constrain("AD9680_sysref", equal_to=7.8125e6, persistent=True)
    system._model_reset()
    system.converter.name = "RENAMED"

    with pytest.raises(KeyError):
        system.initialize()

    assert system._initialized is False
    assert not system.model.get_all_variables()
