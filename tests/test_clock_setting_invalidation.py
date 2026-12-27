"""A clock chip setting changed after a solve rebuilds the model.

The settings of a clock chip are read while the solver model is built. The
AD9528 lists them, so the system sees the change, builds the model again and
keeps the clock constraints, as it does for an FPGA setting (see
``test_fpga_setting_invalidation.py``).
"""

import pytest

import adijif
from adijif.registry import get_component_class

from .common import skip_solver

AD9680 = {"L": 4, "M": 2, "N": 14, "Np": 16, "K": 32, "F": 1, "HD": 1}


def ad9680_system():
    """AD9680 at 500 MSPS (LMFC 15.625 MHz) with an AD9528 at 125 MHz."""
    system = adijif.system("ad9680", "ad9528", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zc706")
    system.converter.sample_clock = 500e6
    system.converter.decimation = 1
    for name, value in AD9680.items():
        setattr(system.converter, name, value)
    return system


def test_a_divider_set_after_a_solve_is_applied():
    # 125 MHz * M1 * N2 has to be a VCO of 3450 to 4025 MHz and M1 output a
    # multiple of 500 MHz: M1 = 4 with N2 = 8 is VCO 4000 MHz, and so is
    # R1 = 2 with N2 = 16
    skip_solver("CPLEX")
    system = ad9680_system()
    first = system.solve()["clock"]
    assert (first["r1"], first["n2"], first["m1"]) == (1, 8, 4)

    system.clock.r1 = 2

    second = system.solve()["clock"]
    assert (second["r1"], second["n2"], second["m1"]) == (2, 16, 4)


def test_the_clock_constraints_move_to_the_new_model():
    # LMFC / 4: the AD9680 model offers the squares, and picks 1 by itself
    skip_solver("CPLEX")
    system = ad9680_system()
    system.solve({"AD9680_sysref": 3.90625e6})

    system.clock.r1 = 2

    clocks = system.solve()["clock"]["output_clocks"]
    assert clocks["AD9680_sysref"]["rate"] == 3.90625e6


def test_an_unchanged_clock_chip_keeps_the_model():
    skip_solver("CPLEX")
    system = ad9680_system()
    system.clock.n2 = [16, 8]
    system.solve()
    model = system.model

    # The same choice in another order, and one the solver has sorted
    system.clock.n2 = [8, 16]
    system.solve()

    assert system.model is model


def test_do_solve_refuses_a_model_built_from_other_clock_settings():
    skip_solver("CPLEX")
    system = ad9680_system()
    system.initialize()
    system.clock.r1 = 2
    with pytest.raises(RuntimeError, match="Clock chip setting changed.*: r1"):
        system.do_solve()
    system.initialize()
    assert system.do_solve()["clock"]["r1"] == 2


def test_a_change_of_both_names_both():
    skip_solver("CPLEX")
    system = ad9680_system()
    system.initialize()
    system.clock.r1 = 2
    system.fpga.force_qpll = True
    with pytest.raises(
        RuntimeError, match="FPGA and Clock chip.*force_qpll, r1"
    ):
        system.do_solve()


def test_every_setting_of_the_ad9528_is_listed():
    # A setting the build reads and the signature does not is ignored after
    # the first solve
    cls = get_component_class("clock", "ad9528")
    listed = {name.lstrip("_") for name in cls._model_settings}
    settings = {
        name
        for name, value in vars(cls).items()
        if not name.startswith("_")
        and not name.endswith(("_available", "_availble"))
        and not callable(value)
    }
    # vcxo is handed in by the system, vco is a result
    assert settings - listed == {"name", "vcxo", "vco"}
