"""Tests for LTC6948 PLL/VCO model and system integration."""

import pytest

import adijif


def test_ltc6948_integer_mode():
    """Test LTC6948 standalone integer-N solve."""
    ref_in = int(100e6)
    rf_out = int(2.5e9)

    clk = adijif.ltc6948(solver="CPLEX")
    clk.mode = "integer"
    clk.set_requested_clocks(ref_in, rf_out, "CLK")
    clk.solve()
    cfg = clk.get_config()

    assert cfg["mode"] == "integer"
    assert cfg["rf_out_frequency"] == rf_out
    assert cfg["output_clocks"]["CLK"]["rate"] == rf_out
    assert clk.vco_freq_min <= cfg["vco"] <= clk.vco_freq_max


def test_ltc6948_fractional_mode():
    """Test LTC6948 standalone fractional-N solve with tolerance."""
    ref_in = int(100e6)
    rf_out = 1921.65e6

    clk = adijif.ltc6948(solver="CPLEX")
    clk.mode = "fractional"
    clk.r = 2
    clk.set_requested_clocks(ref_in, rf_out, "CLK", tolerance=1e-8)
    clk.solve()
    cfg = clk.get_config()

    rf_out_est = cfg["output_clocks"]["CLK"]["rate"]
    error = rf_out_est - rf_out
    assert cfg["mode"] == "fractional"
    assert abs(error + 3.5603840) < 1e-3


def test_ltc6948_variants():
    """Test LTC6948-1..4 variant VCO range selection and validation."""
    clk = adijif.ltc6948(solver="CPLEX")

    clk.variant = "LTC6948-1"
    assert clk.vco_freq_min == int(2.24e9)
    assert clk.vco_freq_max == int(3.74e9)

    clk.variant = 2
    assert clk.variant == "LTC6948-2"
    assert clk.vco_freq_min == int(3.08e9)
    assert clk.vco_freq_max == int(4.91e9)

    clk.variant = "3"
    assert clk.variant == "LTC6948-3"
    assert clk.vco_freq_min == int(3.84e9)
    assert clk.vco_freq_max == int(5.79e9)

    clk.variant = "LTC6948-4"
    assert clk.vco_freq_min == int(4.20e9)
    assert clk.vco_freq_max == int(6.39e9)

    clk.variant = None
    assert clk.vco_freq_min == int(2.24e9)
    assert clk.vco_freq_max == int(6.39e9)

    with pytest.raises(ValueError, match="Unknown LTC6948 variant"):
        clk.variant = "LTC6948-9"


def test_ltc6948_input_ref_limits():
    """Test LTC6948 enforces 10 MHz - 425 MHz reference input limits."""
    for bad_ref in (5e6, 500e6):
        clk = adijif.ltc6948(solver="CPLEX")
        with pytest.raises(AssertionError, match="Input frequency"):
            clk.set_requested_clocks(bad_ref, int(2.5e9), "CLK")

    clk = adijif.ltc6948(solver="CPLEX")
    ref_range = adijif.types.range(int(5e6), int(500e6), int(25e6), "ref")
    clk.set_requested_clocks(ref_range, int(2.5e9), "CLK")
    clk.solve()
    cfg = clk.get_config()
    assert clk.input_freq_min <= cfg["input_ref"] <= clk.input_freq_max


def test_ltc6948_inline_with_ltc6952():
    """Test LTC6948 driving LTC6952 external VCO in adijif.system."""
    vcxo = int(125e6)
    sys = adijif.system("ad9084_rx", "ltc6952", "xilinx", vcxo, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("adsy1100")
    sys.converter.sample_clock = int(20e9) / 8
    sys.converter.datapath.cddc_decimations = [4] * 4
    sys.converter.datapath.fddc_decimations = [2] * 8
    sys.converter.datapath.fddc_enabled = [True] * 8
    sys.converter.clocking_option = "direct"

    sys.add_pll_inline("adf4382", vcxo, sys.converter)
    vco_pll = sys.add_pll_inline("ltc6948", vcxo, sys.clock)
    vco_pll.variant = "LTC6948-1"

    sys.fpga.device_clock_and_ref_clock_relation = "ref_clock_2x_device_clock"
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.converter.set_quick_configuration_mode("47", "jesd204c")

    cfg = sys.solve()

    assert cfg["clock"]["vco_source"] == "external"
    assert cfg["clock"]["r2"] is None
    assert cfg["clock"]["n2"] is None
    assert "clock_ext_pll_ltc6948" in cfg
    assert cfg["clock_ext_pll_ltc6948"]["variant"] == "LTC6948-1"
    assert (
        cfg["clock"]["vco"]
        == cfg["clock_ext_pll_ltc6948"]["rf_out_frequency"]
    )
    assert int(2.24e9) <= cfg["clock_ext_pll_ltc6948"]["vco"] <= int(3.74e9)


def test_ltc6948_draw():
    """Test LTC6948 diagram generation."""
    clk = adijif.ltc6948(solver="CPLEX")
    clk.mode = "integer"
    clk.set_requested_clocks(int(100e6), int(2.5e9), "CLK")
    clk.solve()
    clk.get_config()
    diagram = clk.draw()
    assert "LTC6948" in diagram
