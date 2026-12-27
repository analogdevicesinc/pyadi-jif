"""AD-FMCDAQ3-EBZ as a system put together by hand.

The board has an AD9680 and an AD9152 behind an AD9528 with a 100 MHz VCXO.
``adijif.boards`` has it as a preset, whose values tests/boards compares with
the release. Here the transceivers are left to the solver.
"""

import pytest

import adijif
from adijif import boards

# 100 MHz * 37 is the 3.7 GHz of the VCO, which M1 divides by 3
RATE = 3.7e9 / 3


def fmcdaq3(carrier):
    vcxo = boards.get_preset("daq3", "zcu102").board.clock.vcxo_hz
    system = adijif.system(
        ["ad9680", "ad9152"], "ad9528", "xilinx", vcxo, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name(carrier)
    if carrier == "zc706":
        # The HDL project is for a -3 part: the QPLL of a -2 part ends at
        # 10.3125 GHz
        system.fpga.speed_grade = -3
    adc, dac = system.converter
    adc.sample_clock = dac.sample_clock = RATE
    adc.decimation = 1
    dac.interpolation = 1
    # M 2, L 4, F 1, S 1 for both
    adc.set_quick_configuration_mode(str(0x88))
    dac.set_quick_configuration_mode("4")
    return system


def test_the_system_has_the_parts_of_the_preset():
    for carrier in ("zcu102", "zc706"):
        board = boards.get_preset("daq3", carrier).board
        assert (board.clock.part, board.clock.vcxo_hz) == ("ad9528", 100e6)
        assert [slot.part for slot in board.converters] == ["ad9680", "ad9152"]


@pytest.mark.parametrize("carrier", ["zcu102", "zc706", "vcu118"])
def test_fmcdaq3_system_smoke(carrier):
    config = fmcdaq3(carrier).solve()

    assert config["converter"] == []
    clock = config["clock"]
    assert clock["vcxo"] == 100e6
    assert clock["vco"] == 3.7e9
    assert (clock["m1"], clock["n2"] / clock["r1"]) == (3, 37 / 3)
    for part in ("AD9680", "AD9152"):
        assert f"converter_{part}" in config
        jesd = config[f"jesd_{part}"]
        # 10 bits on each of 4 lanes per sample
        assert jesd["bit_clock"] == pytest.approx(37e9 / 3, rel=1e-9)
        assert jesd["multiframe_clock"] == pytest.approx(RATE / 32, rel=1e-9)
        outputs = clock["output_clocks"]
        assert outputs[f"{part}_ref_clk"]["rate"] == pytest.approx(
            RATE, rel=1e-9
        )
        assert config[f"fpga_{part}"]["type"] in ["cpll", "qpll", "qpll1"]
