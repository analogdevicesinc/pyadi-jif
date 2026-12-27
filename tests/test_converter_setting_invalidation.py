"""A converter setting changed after a solve rebuilds the model.

The rates of a converter are read while the solver model is built. The AD9680
and the AD9144 list the settings the rates come from, and the AD9695, the
AD9152 and the AD9154 inherit the list, so a system sees the change, builds
the model again and keeps the clock constraints, as it does for an FPGA
setting (see ``test_fpga_setting_invalidation.py``).

Every system starts at 500 MSPS with four lanes for two converters of 16 bits:
2 * 16 * 10/8 / 4 = 10 bits on a lane per sample, 5 Gbps. The converter clock
is the sample rate times the decimation or the interpolation.
"""

import pytest

import adijif

from .common import skip_solver

FOUR_LANES = {
    "ad9680": str(0x88),
    "ad9695": "M2L4Np16S1",
    "ad9144": "4",
    "ad9152": "4",
    "ad9154": "4",
}
RATIO = {
    "ad9680": "decimation",
    "ad9695": "decimation",
    "ad9144": "interpolation",
    "ad9152": "interpolation",
    "ad9154": "interpolation",
}
PARTS = list(FOUR_LANES)


def solved(part):
    skip_solver("CPLEX")
    system = adijif.system(part, "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.converter.set_quick_configuration_mode(FOUR_LANES[part])
    system.converter.sample_clock = 500e6
    config = system.solve()
    assert clock(config, "ref_clk") == 500e6
    assert link(config)["bit_clock"] == 5e9
    return system


def clock(config, name):
    (rate,) = (
        output["rate"]
        for key, output in config["clock"]["output_clocks"].items()
        if key.endswith(name) and not key.startswith("zcu102")
    )
    return rate


def link(config):
    (jesd,) = (v for k, v in config.items() if k.startswith("jesd_"))
    return jesd


@pytest.mark.parametrize("part", PARTS)
def test_another_sample_rate(part):
    system = solved(part)
    system.converter.sample_clock = 1e9
    config = system.solve()
    assert clock(config, "ref_clk") == 1e9
    assert link(config)["bit_clock"] == 10e9
    (fpga,) = (v for k, v in config.items() if k.startswith("fpga_"))
    # The transceiver makes the rate it is asked for: vco / d, with two bits
    # per period of a CPLL and of a QPLL behind its divider by 2
    assert fpga["vco"] * (2 if fpga["type"] == "cpll" else 1) / fpga["d"] == (
        pytest.approx(10e9, rel=1e-9)
    )


@pytest.mark.parametrize("part", PARTS)
def test_another_decimation_or_interpolation(part):
    system = solved(part)
    setattr(system.converter, RATIO[part], 2)
    config = system.solve()
    assert clock(config, "ref_clk") == 1e9
    assert link(config)["bit_clock"] == 5e9


@pytest.mark.parametrize(
    "part, mode",
    [
        ("ad9680", str(0x49)),
        ("ad9695", "M2L2Np16S1"),
        ("ad9144", "6"),
        ("ad9152", "6"),
        ("ad9154", "6"),
    ],
)
def test_a_mode_with_half_the_lanes(part, mode):
    system = solved(part)
    system.converter.set_quick_configuration_mode(mode)
    config = system.solve()
    assert (link(config)["M"], link(config)["L"]) == (2, 2)
    assert link(config)["bit_clock"] == 10e9


@pytest.mark.parametrize("part", ["ad9680", "ad9695"])
def test_another_multiframe(part):
    # The LMFC is 500 MHz / 20, and SYSREF divides it
    system = solved(part)
    system.converter.sysref_ratios = 1
    assert clock(system.solve(), "sysref") == 500e6 / 32
    system.converter.K = 20
    assert clock(system.solve(), "sysref") == 25e6


@pytest.mark.parametrize("part", ["ad9144", "ad9152", "ad9154"])
def test_the_on_chip_pll(part):
    system = solved(part)
    system.converter.clocking_option = "integrated_pll"
    config = system.solve()
    (pll,) = (
        value["pll_config"] if "pll_config" in value else value
        for key, value in config.items()
        if key.startswith("converter_")
    )
    # DAC clock = reference / divider * 2 * BCount
    made = clock(config, "ref_clk") / pll["ref_div_factor"] * 2 * pll["BCount"]
    assert made == pytest.approx(500e6, rel=1e-9)


def test_the_clock_constraints_move_to_the_new_model():
    system = solved("ad9680")
    system.solve({"zcu102_AD9680_ref_clk": 250e6})
    system.converter.sample_clock = 1e9
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["AD9680_ref_clk"]["rate"] == 1e9
    assert outputs["zcu102_AD9680_ref_clk"]["rate"] == 250e6


@pytest.mark.parametrize("part", PARTS)
def test_the_same_settings_keep_the_model(part):
    system = solved(part)
    model = system.model
    system.converter.set_quick_configuration_mode(FOUR_LANES[part])
    system.converter.sample_clock = 500_000_000
    system.solve()
    assert system.model is model


@pytest.mark.parametrize("part", PARTS)
def test_do_solve_refuses_a_model_of_other_settings(part):
    system = solved(part)
    system.converter.sample_clock = 1e9
    name = f"{part.upper()}.sample_clock"
    with pytest.raises(RuntimeError, match=f"Converter setting .*{name}"):
        system.do_solve()
    system.initialize()
    assert clock(system.do_solve(), "ref_clk") == 1e9
