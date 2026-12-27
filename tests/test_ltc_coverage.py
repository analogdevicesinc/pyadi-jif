"""Additional tests for LTC clock chips to improve coverage."""

import pytest

import adijif

from .common import skip_solver


def test_ltc6953_m_setter_range():
    """Verify m setter with a list of values."""
    clk = adijif.ltc6953()
    clk.m = [1, 2, 4, 8]
    # In ltc6953.py, setter sets self._d
    assert clk._d == [1, 2, 4, 8]


def test_ltc6953_m_setter_invalid_should_raise():
    """Verify m setter raises on out-of-range value."""
    clk = adijif.ltc6953()
    with pytest.raises(Exception, match="invalid for d"):
        clk.m = 9999


def test_ltc6953_set_requested_clocks_size_mismatch_should_raise():
    """Verify set_requested_clocks raises on list size mismatch."""
    clk = adijif.ltc6953()
    with pytest.raises(Exception, match="not the same size"):
        clk.set_requested_clocks(1e9, [500e6], ["CLK1", "CLK2"])


def test_ltc6953_rejects_restricted_m_in_gekko_system_mode():
    """Verify the GEKKO system path requires the full divider domain."""
    clk = adijif.ltc6953(solver="gekko")
    clk.m = [1, 2]
    clk.setup_constraints(1_000_000_000)

    with pytest.raises(Exception, match="m is not configurable for LTC6953"):
        clk.request_clock_constraint("out")


def test_ltc6953_solve_range_input():
    """Verify solving with range input reference."""
    clk = adijif.ltc6953(solver="CPLEX")
    # adijif.types.range requires ints
    vcxo = adijif.types.range(int(100e6), int(200e6), int(1e6), "vcxo")
    clk.set_requested_clocks(vcxo, [50e6], ["CLK1"])

    clk.solve()
    config = clk.get_config()
    assert "input_ref" in config
    assert config["output_clocks"]["CLK1"]["divider"] in [2, 3, 4]


def test_ltc6953_solve_arb_source_input():
    """Verify solving with arb_source input reference."""
    clk = adijif.ltc6953(solver="CPLEX")
    vcxo = adijif.types.arb_source("vcxo", 1)
    clk.set_requested_clocks(vcxo, [100e6], ["CLK1"])

    # Manually add constraint for arb_source since it's free
    clk._add_equation(vcxo(clk.model) == 500e6)

    clk.solve()
    config = clk.get_config()
    assert config["input_ref"] == 500e6
    assert config["output_clocks"]["CLK1"]["divider"] == 5


def test_ltc6953_request_clock_constraint_records_names():
    """System mode records each requested clock name, in request order."""
    clk = adijif.ltc6953(solver="CPLEX")
    clk.setup_constraints(2_000_000_000)
    clk.request_clock_constraint("a")
    clk.request_clock_constraint("b")
    assert clk._clk_names == ["a", "b"]

    # A new setup starts a new list; names must not pile up across solves
    # or leak into other instances through the class attribute.
    clk.setup_constraints(2_000_000_000)
    assert clk._clk_names == []
    assert adijif.ltc6953._clk_names == []


def test_ltc6953_as_system_clock_chip():
    """LTC6953 as the system clock chip solves and reports its dividers."""
    skip_solver("CPLEX")
    vcxo = 2e9
    sys = adijif.system("ad9144", "ltc6953", "xilinx", vcxo, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zcu102")

    cfg = sys.solve()

    clk = cfg["clock"]
    assert clk["input_ref"] == vcxo
    names = list(clk["output_clocks"])
    assert len(names) == len(clk["out_dividers"]) >= 3
    assert "AD9144_sysref" in names
    # 1 GSPS DAC clock from the 2 GHz input
    assert clk["output_clocks"]["AD9144_ref_clk"] == {
        "rate": 1e9,
        "divider": 2,
    }
    for name, div in zip(names, clk["out_dividers"]):  # noqa: B905
        assert div in sys.clock.m_available
        assert clk["output_clocks"][name] == {
            "rate": vcxo / div,
            "divider": div,
        }

    # Solving again rebuilds the name list instead of appending to it
    again = sys.solve()["clock"]
    assert sorted(again["output_clocks"]) == sorted(names)
    assert len(again["out_dividers"]) == len(names)


@pytest.mark.drawing
def test_ltc6953_as_system_clock_chip_draws():
    """A system clocked by the LTC6953 draws, with the chip fed by REF_IN."""
    skip_solver("CPLEX")
    sys = adijif.system("ad9144", "ltc6953", "xilinx", 2e9, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name("zcu102")
    cfg = sys.solve()

    diagram = sys.draw(cfg)

    assert "LTC6953" in diagram
    assert "REF_IN" in diagram
    assert "AD9144" in diagram

    # The standalone drawing still works on the same solved model
    assert "LTC6953" in sys.clock.draw()


def test_ltc6952_m_setter():
    """Verify LTC6952 m setter."""
    clk = adijif.ltc6952()
    clk.m = 2
    assert clk.m == 2


def test_ltc6952_solve_smoke():
    """Verify LTC6952 solve."""
    clk = adijif.ltc6952(solver="CPLEX")
    clk.set_requested_clocks(125e6, [125e6, 62.5e6], ["C1", "C2"])

    # Set some properties to exercise them
    clk.vco_min = 1e9
    clk.vco_max = 4e9
    clk.n2 = [*range(8, 4000)]
    clk.r2 = 1

    clk.solve()
    config = clk.get_config()
    assert config is not None
    assert "vco" in config
    assert config["vco"] >= 1e9
