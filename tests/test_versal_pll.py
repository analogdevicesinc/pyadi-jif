# flake8: noqa
import math
from pprint import pprint
from types import SimpleNamespace

import pytest

import adijif as jif
import adijif.fpgas.xilinx.versal as versal
from adijif.fpgas.xilinx.ultrascaleplus import UltraScalePlus
from adijif.sys.verification import (
    check_fpga_pll_dividers,
    check_fpga_pll_rates,
)


@pytest.mark.parametrize(
    "out_clock",
    [
        0.5e9,  # Low lane rate - RPLL range
        5e9,  # Mid lane rate - RPLL/LCPLL overlap
        10e9,  # Mid-high lane rate - LCPLL range
        24e9,  # High lane rate - LCPLL range
    ],
)
def test_versal_pll(out_clock):
    """Test Versal PLL configurations for various lane rates."""
    versal_plls = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    # Force integer mode for consistent testing
    versal_plls.plls["RPLL"].force_integer_mode = True
    versal_plls.plls["LCPLL"].force_integer_mode = True

    in_clock = int(100e6)
    out_clock = int(out_clock)
    cnv = jif.ad9680()

    # Change sample rate to get to the desired bit clock
    # sample_rate * cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n) / cnv.L = bit_clock
    sample_rate = (
        out_clock * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    cnv.sample_clock = sample_rate

    assert cnv.bit_clock == out_clock

    cfg = {}
    config = versal_plls.add_constraints(cfg, in_clock, cnv)

    versal_plls.solve()

    cfg = versal_plls.get_config(config, cnv, in_clock)
    pprint(cfg)

    # Verify one of the 2 PLLs was selected (rpll or lcpll)
    assert cfg["type"] in ["rpll", "lcpll"]

    # Verify lane rate calculation
    if cfg["type"] == "rpll":
        # RPLL: f_VCO = f_REFCLK × (N / M)
        #       f_PLLCLKOUT = f_VCO (no CLKOUTRATE divider)
        #       f_Linerate = (f_PLLCLKOUT × 2) / D
        pll_out = in_clock * cfg["n"] / cfg["m"]
        lane_rate = pll_out * 2 / cfg["d"]
    else:  # lcpll
        # LCPLL: f_VCO = f_REFCLK × (N / M)
        #        f_PLLCLKOUT = f_VCO / LCPLL_CLKOUTRATE
        #        f_Linerate = (f_PLLCLKOUT × 2) / D
        pll_out = in_clock * cfg["n"] / (cfg["m"] * cfg["clkout_rate"])
        lane_rate = pll_out * 2 / cfg["d"]

    assert lane_rate == cnv.bit_clock


@pytest.mark.parametrize(
    "force_pll",
    [
        "rpll",
        "lcpll",
    ],
)
def test_versal_force_pll(force_pll):
    """Test force_rpll and force_lcpll flags work correctly."""
    versal_plls = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    versal_plls.plls["RPLL"].force_integer_mode = True
    versal_plls.plls["LCPLL"].force_integer_mode = True

    # Set force flag for the desired PLL
    if force_pll == "rpll":
        versal_plls.force_rpll = True
        out_clock = int(2e9)  # Lane rate suitable for RPLL (4.0-8.0 GHz VCO)
    else:  # lcpll
        versal_plls.force_lcpll = True
        out_clock = int(
            12e9
        )  # Lane rate suitable for LCPLL (8.0-16.375 GHz VCO)

    in_clock = int(100e6)
    cnv = jif.ad9680()

    sample_rate = (
        out_clock * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    cnv.sample_clock = sample_rate

    assert cnv.bit_clock == out_clock

    cfg = {}
    config = versal_plls.add_constraints(cfg, in_clock, cnv)

    versal_plls.solve()

    cfg = versal_plls.get_config(config, cnv, in_clock)
    pprint(cfg)

    assert cfg["type"] == force_pll


def test_versal_gtyp_transceiver():
    """Test Versal GTYP transceiver type."""
    versal_plls = versal.Versal(transceiver_type="GTYP", solver="CPLEX")
    versal_plls.plls["RPLL"].force_integer_mode = True
    versal_plls.plls["LCPLL"].force_integer_mode = True

    in_clock = int(100e6)
    out_clock = int(15e9)
    cnv = jif.ad9680()

    sample_rate = (
        out_clock * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    cnv.sample_clock = sample_rate

    assert cnv.bit_clock == out_clock

    cfg = {}
    config = versal_plls.add_constraints(cfg, in_clock, cnv)

    versal_plls.solve()

    cfg = versal_plls.get_config(config, cnv, in_clock)
    pprint(cfg)

    # Just verify it solves successfully with GTYP
    assert cfg["type"] in ["rpll", "lcpll"]


@pytest.mark.parametrize(
    "out_clock",
    [
        10e9,
        20e9,
    ],
)
def test_versal_lcpll_fractional_mode(out_clock):
    """Test LCPLL fractional-N mode for various lane rates."""
    versal_plls = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    versal_plls.force_lcpll = True
    versal_plls.plls["LCPLL"].force_integer_mode = False

    in_clock = int(100e6)
    out_clock = int(out_clock)
    cnv = jif.ad9680()

    sample_rate = (
        out_clock * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    cnv.sample_clock = sample_rate

    assert cnv.bit_clock == out_clock

    cfg = {}
    config = versal_plls.add_constraints(cfg, in_clock, cnv)

    versal_plls.solve()

    cfg = versal_plls.get_config(config, cnv, in_clock)
    pprint(cfg)

    assert cfg["type"] == "lcpll"

    # Check VCO range
    assert cfg["vco"] >= 8e9
    assert cfg["vco"] <= 16.375e9

    # Verify lane rate calculation
    pll_out = in_clock * cfg["n"] / (cfg["m"] * cfg["clkout_rate"])
    lane_rate = pll_out * 2 / cfg["d"]
    assert (
        abs(lane_rate - cnv.bit_clock) < 1e3
    )  # Allow small floating point error


def test_versal_rpll_fractional_mode():
    """Test RPLL fractional-N mode."""
    versal_plls = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    versal_plls.force_rpll = True
    versal_plls.plls["RPLL"].force_integer_mode = False

    in_clock = int(100e6)
    out_clock = int(4e9)  # 4 Gb/s lane rate
    cnv = jif.ad9680()

    sample_rate = (
        out_clock * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    cnv.sample_clock = sample_rate

    assert cnv.bit_clock == out_clock

    cfg = {}
    config = versal_plls.add_constraints(cfg, in_clock, cnv)

    versal_plls.solve()

    cfg = versal_plls.get_config(config, cnv, in_clock)
    pprint(cfg)

    assert cfg["type"] == "rpll"

    # Check VCO range
    assert cfg["vco"] >= 4e9
    assert cfg["vco"] <= 8e9

    # Verify lane rate calculation
    # RPLL has no CLKOUTRATE divider
    pll_out = in_clock * cfg["n"] / cfg["m"]
    lane_rate = pll_out * 2 / cfg["d"]
    assert (
        abs(lane_rate - cnv.bit_clock) < 1e3
    )  # Allow small floating point error


# -- the VCO at full rate --------------------------------------------------


@pytest.mark.parametrize(
    "transceiver_type, speed_grade, highest",
    [
        # DS957, "LCPLL line rate range" of a GTY: at CLKOUT_RATE 1 the lanes
        # end at 28.21, 14.105 and 7.0525 Gbps for D = 1, 2 and 4, and those
        # of a -1 at 26.5625, 13.28125 and 6.640625 Gbps
        ("GTYE5", "-2", 14.105e9),
        ("GTYE5", "-1", 13.28125e9),
        # DS959 has 16.375 Gbps for D = 2 of a GTYP
        ("GTYP", "-2", 16.375e9),
        ("GTYP", "-1", 16.375e9),
    ],
)
def test_the_vco_of_an_lcpll_at_full_rate(
    transceiver_type, speed_grade, highest
):
    model = versal.Versal(
        transceiver_type=transceiver_type,
        speed_grade=speed_grade,
        solver="CPLEX",
    )
    lcpll = model.plls["LCPLL"]
    assert lcpll.vco_max_at(1) == highest
    assert lcpll.vco_max_at(2) == 16.375e9
    # 7.5 Gbps is a VCO of 15 GHz with D * CLKOUT_RATE = 4
    sets = [found[1:] for found in lcpll.vcos(7.5e9)]
    assert sets == ([(2, 2), (4, 1)] if highest > 15e9 else [(2, 2)])


@pytest.mark.parametrize("forced", [False, True])
def test_the_solver_keeps_the_vco_at_full_rate(forced):
    # 187.5 MHz * 80 = 15 GHz, with D = 4 and CLKOUT_RATE = 1 7.5 Gbps
    def model(transceiver_type):
        part = _versal(transceiver_type)
        part.force_lcpll = forced
        part.plls["RPLL"].N = 5
        lcpll = part.plls["LCPLL"]
        lcpll.D, lcpll.LCPLL_CLKOUTRATE = 4, 1
        return part

    def solve(part):
        link = SimpleNamespace(name="link", bit_clock=7.5e9)
        config = part.add_constraints({}, 187.5e6, link)
        part.solve()
        return part.get_config(config, link, 187.5e6)

    assert solve(model("GTYP"))["vco"] == 15e9
    with pytest.raises(Exception, match="Solution Not Found"):
        solve(model("GTYE5"))
    half = model("GTYE5")
    half.plls["LCPLL"].D, half.plls["LCPLL"].LCPLL_CLKOUTRATE = 2, 2
    assert solve(half)["vco"] == 15e9


# -- the fraction of the feedback divider ----------------------------------


def _solve_pll(model, pll, bit_clock, reference, width=None):
    """Solve one link on one PLL that may have a fraction."""
    part = model.plls[pll]
    part.force_integer_mode = False
    if width:
        part.SDMWIDTH = width
    setattr(model, f"force_{pll.lower()}", True)
    cnv = jif.ad9680()
    cnv.sample_clock = (
        bit_clock * cnv.L / (cnv.Np * cnv.M * cnv.encoding_d / cnv.encoding_n)
    )
    assert cnv.bit_clock == bit_clock
    config = model.add_constraints({}, reference, cnv)
    model.solve()
    return model.get_config(config, cnv, reference)


def _versal(transceiver_type="GTYE5"):
    return versal.Versal(transceiver_type=transceiver_type, solver="CPLEX")


def _gth():
    return UltraScalePlus(transceiver_type="GTHE4", solver="CPLEX")


@pytest.mark.parametrize("width", [16, 20, 24, None])
@pytest.mark.parametrize(
    "make,pll,bit_clock,reference,n",
    [
        # VCO = 24.75 / 2 = 12.375 GHz = 375 MHz * 33, a prime: any other
        # whole set is M times 33 over M
        (_versal, "LCPLL", 24.75e9, 375e6, 33),
        # VCO = 11.88 GHz at D * CLKOUT_RATE = 2: 360 MHz * 33
        (_versal, "LCPLL", 11.88e9, 360e6, 33),
        # VCO = 4 Gbps * D / 2 is 4 GHz (D = 2) or 8 GHz (D = 4), and from
        # 400 MHz these are N / M = 10 and 20
        (_versal, "RPLL", 4e9, 400e6, 10),
        # HALF rate: VCO = 12.375 GHz = 375 MHz * 33
        (_gth, "QPLL", 12.375e9, 375e6, 33),
    ],
)
def test_a_whole_divider_wins_over_a_fraction(
    make, pll, bit_clock, reference, n, width
):
    """A fraction of 2**width / 2**width once stood in for the next N."""
    link = _solve_pll(make(), pll, bit_clock, reference, width)

    assert link["n"] % n == 0
    assert link["n_dot_frac"] == link["n"]
    assert isinstance(link["n"], int)
    assert not {"frac", "sdm_data", "sdm_width"} & set(link)
    assert reference * link["n"] / link["m"] == link["vco"]


@pytest.mark.parametrize("width", [16, 20, 24])
@pytest.mark.parametrize(
    "make,pll,bit_clock",
    [(_versal, "LCPLL", 24.75e9), (_gth, "QPLL", 12.375e9)],
)
def test_a_fraction_has_its_own_numbers(make, pll, bit_clock, width):
    """12.375 GHz from 300 MHz is 41.25, and no N / M with M up to 4."""
    model = make()
    model.plls[pll].M = [1]
    link = _solve_pll(model, pll, bit_clock, 300e6, width)

    assert (link["m"], link["n"]) == (1, 41)
    assert (link["sdm_data"], link["sdm_width"]) == (2 ** (width - 2), width)
    assert (link["frac"], link["n_dot_frac"]) == (0.25, 41.25)
    assert link["vco"] == 12.375e9


def test_a_whole_n_over_m_wins_over_a_fraction():
    """12.75 GHz from 300 MHz is 42.5 = 85 / 2, or 42 and a half."""
    link = _solve_pll(_versal(), "LCPLL", 25.5e9, 300e6)
    assert (link["m"], link["n"]) == (2, 85)
    assert "sdm_data" not in link


def test_the_fraction_is_as_close_as_the_vco_has_to_be():
    """13 / 2 GHz from 327 MHz has no fraction of 2**24 parts.

    The next one is up to half of 327 MHz / 2**24 = 19.5 Hz off. That is
    within the tolerance of the solver and was returned as a solution.
    """
    with pytest.raises(Exception, match="Solution Not Found"):
        _solve_pll(_versal(), "LCPLL", 13e9, 327e6)


@pytest.mark.parametrize(
    "bit_clock,reference,whole",
    [
        # AM002, LCPLL with a fraction: N 16 to 160 up to 25.78125 Gbps
        (24.75e9, 100e6, 123),
        # 16 to 80 up to 30.5 Gbps
        (30e9, 160e6, 93),
        (30e9, 240e6, 62),
        # No fraction above that
        (31e9, 240e6, 64),
    ],
)
def test_the_whole_part_next_to_a_fraction_is_limited(
    bit_clock, reference, whole
):
    # A GTYE5 ends at 28.21 Gbps
    model = _versal("GTYP")
    lcpll = model.plls["LCPLL"]
    lcpll.M = [1]
    allowed = whole <= 80 and bit_clock <= 30.5e9 or bit_clock <= 25.78125e9
    # VCO / reference = whole + a fraction
    assert int(bit_clock / 2 / reference) == whole
    assert bit_clock / 2 % reference
    if allowed:
        link = _solve_pll(model, "LCPLL", bit_clock, reference)
        assert link["n"] == whole and link["sdm_data"]
    else:
        with pytest.raises(Exception, match="Solution Not Found"):
            _solve_pll(model, "LCPLL", bit_clock, reference)


def test_a_transceiver_pll_has_a_whole_divider_by_default():
    model = _versal()
    assert model.plls["LCPLL"].force_integer_mode is True
    assert model.plls["RPLL"].force_integer_mode is True


# -- the setting of the FPGA -----------------------------------------------


def _daq2(kit="vck190", reference=256e6, sample_clock=1e9):
    """AD9680 at 10 times the sample rate, on a board whose clocks are given.

    With the default sample rate the VCO of the LCPLL is 10 GHz, and
    10 GHz / 256 MHz = 39.0625. With M up to 4 no N / M is that. An RPLL
    makes 5 GHz, which is 19.53125.
    """
    sys = jif.system("ad9680", "fixed_clock", "xilinx", None, solver="CPLEX")
    sys.fpga.setup_by_dev_kit_name(kit)
    sys.fpga.ref_clock_constraint = "Unconstrained"
    sys.converter.sample_clock = sample_clock
    sys.converter.decimation = 1
    sys.converter.set_quick_configuration_mode("136")
    sys.clock.rates = {
        "AD9680_ref_clk": sample_clock,
        "AD9680_sysref": sample_clock / 128,
        f"{kit}_AD9680_ref_clk": reference,
        f"{kit}_AD9680_device_clk": sample_clock / 4,
    }
    return sys


@pytest.mark.parametrize("per_link", [False, True])
def test_the_fpga_allows_a_fraction_per_link(per_link):
    sys = _daq2()
    sys.fpga.xcvr_pll_fractional_n = {sys.converter: True} if per_link else True
    sys.fpga.xcvr_pll_dividers = {sys.converter: {"m": 1}}

    link = sys.solve()["fpga_AD9680"]

    assert link["type"] == "lcpll"
    assert (link["m"], link["n"], link["frac"]) == (1, 39, 0.0625)
    assert link["n_dot_frac"] == 39.0625
    assert link["sdm_data"] * 16 == 2 ** link["sdm_width"]
    assert link["vco"] == 10e9


@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize("pll", [None, "XCVR_LCPLL", "XCVR_RPLL"])
def test_a_failed_solve_says_that_no_fraction_helps(allowed, pll):
    """10 GHz from 100.3 MHz is 99.7008973..., and 1003 is no power of 2.

    So no number of 2**24 steps makes it, for any M.
    """
    sys = _daq2(reference=100.3e6)
    sys.fpga.xcvr_pll_fractional_n = allowed
    sys.fpga.sys_clk_select = pll
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    text = str(error.value)
    assert "AD9680 (10 Gbps from 100.3 MHz)" in text
    assert "whole or with a fraction" in text and "2**24" in text
    assert "xcvr_pll_fractional_n" not in text


@pytest.mark.parametrize(
    "reference, settings, names, solves",
    [
        # 10 GHz / 100 MHz is 100 on the LCPLL, and the RPLL ends at 80
        (100e6, {"force_rpll": True}, ["force_rpll"], (1, 100)),
        # 10 GHz * 3 / 375 MHz is 80
        (
            375e6,
            {"xcvr_pll_dividers": {"m": 1}},
            ["xcvr_pll_dividers"],
            (3, 80),
        ),
        # Without the pin a whole one does, and a fraction with it is 26.67
        (
            375e6,
            {"xcvr_pll_dividers": {"m": 1}, "xcvr_pll_fractional_n": True},
            ["xcvr_pll_dividers"],
            (3, 80),
        ),
        (
            100e6,
            {"sys_clk_select": "XCVR_RPLL", "xcvr_pll_dividers": {"m": 1}},
            ["sys_clk_select", "xcvr_pll_dividers"],
            (1, 100),
        ),
        # 39.0625, which the LCPLL makes and which has to be allowed as well
        (
            256e6,
            {"sys_clk_select": "XCVR_RPLL"},
            ["sys_clk_select", "xcvr_pll_fractional_n"],
            None,
        ),
        (
            256e6,
            {"force_rpll": True, "xcvr_pll_fractional_n": True},
            ["force_rpll"],
            None,
        ),
    ],
)
def test_a_failed_solve_names_the_settings_that_exclude_a_divider(
    reference, settings, names, solves
):
    sys = _daq2(reference=reference)
    for name, value in settings.items():
        if name == "xcvr_pll_dividers":
            value = {sys.converter: value}
        setattr(sys.fpga, name, value)
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    text = str(error.value)
    assert f"from {reference / 1e6:g} MHz" in text
    assert "Another transceiver reference is needed" not in text
    every = (
        "force_rpll",
        "force_lcpll",
        "sys_clk_select",
        "xcvr_pll_dividers",
        "xcvr_pll_fractional_n",
    )
    assert [name for name in every if f"fpga.{name}" in text] == names

    # The same reference without what the message names
    sys = _daq2(reference=reference)
    sys.fpga.xcvr_pll_fractional_n = solves is None
    link = sys.solve()["fpga_AD9680"]
    if solves:
        assert reference * link["n"] / link["m"] == link["vco"]
        assert sys.fpga._missing_divider(sys.converter, reference) == ""
    else:
        assert link["n_dot_frac"] / link["m"] == 39.0625


@pytest.mark.parametrize("reference", [303030303, 101010101])
@pytest.mark.parametrize("force_rpll", [False, True])
def test_a_rounded_reference_is_the_reason_and_not_a_setting(
    reference, force_rpll
):
    """10 GHz / 33 and / 99 in whole hertz fit no PLL, whatever is set."""
    sys = _daq2(reference=reference)
    sys.fpga.force_rpll = force_rpll
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    assert "Another transceiver reference is needed" in str(error.value)
    assert "fpga.force_rpll" not in str(error.value)


@pytest.mark.parametrize("transceiver_type", ["GTYE5", "GTYP"])
@pytest.mark.parametrize("pll", ["rpll", "lcpll"])
@pytest.mark.parametrize(
    "bit_clock, reference",
    [
        (1e10, 1e10 / 33),
        # One float step above the lane rate over 24, which is the same rate
        (1e9 / 3 * 10, 1e10 / 72),
        (3.7e9 / 3 * 10, 3.7e10 / 90),
        # A reference typed to a millionth of a hertz
        (1e10, 303030303.030303),
    ],
)
def test_the_last_bit_of_a_reference_does_not_matter(
    transceiver_type, pll, bit_clock, reference
):
    model = versal.Versal(transceiver_type=transceiver_type, solver="CPLEX")
    setattr(model, f"force_{pll}", True)
    link = SimpleNamespace(name="link", bit_clock=bit_clock)
    makes = model.plls[pll.upper()].makes(bit_clock, reference)
    model.add_constraints({}, reference, link)
    solution = model.model.solve(LogVerbosity="Quiet")
    # An RPLL makes some of them only, and the message has to know which
    assert solution.is_solution() == makes
    assert makes or pll == "rpll"


def test_a_system_with_a_rate_in_thirds_of_a_hertz_solves():
    sys = _daq2(reference=1e10 / 72, sample_clock=1e9 / 3)
    link = sys.solve()["fpga_AD9680"]
    assert link["n"] / link["m"] == 96


def test_a_fraction_that_the_message_proposes_solves():
    # 5 GHz * 2 * 3 / 65.25, typed to a millionth of a hertz
    for allowed in (False, True):
        sys = _daq2(reference=459770114.942529, sample_clock=5e8)
        sys.fpga.xcvr_pll_dividers = {sys.converter: {"m": 3}}
        sys.fpga.xcvr_pll_fractional_n = allowed
        if allowed:
            assert sys.solve()["fpga_AD9680"]["frac"] == 0.25
        else:
            with pytest.raises(Exception, match="xcvr_pll_fractional_n"):
                sys.solve()


@pytest.mark.parametrize("transceiver_type", ["GTYE5", "GTYP"])
@pytest.mark.parametrize("reference", [108.03e6, 109.71e6])
def test_a_fraction_that_is_close_makes_no_lane_rate(
    transceiver_type, reference
):
    """A step of the modulator comes within 0.0006 Hz of 10 Gbps here."""
    model = versal.Versal(transceiver_type=transceiver_type, solver="CPLEX")
    model.force_lcpll = True
    model.plls["LCPLL"].force_integer_mode = False
    link = SimpleNamespace(name="link", bit_clock=1e10)
    assert not model.plls["LCPLL"].makes(1e10, reference, fraction=True)
    model.add_constraints({}, reference, link)
    assert not model.model.solve(LogVerbosity="Quiet").is_solution()


@pytest.mark.parametrize(
    "sample_clock, reference",
    [
        (1e9 / 3, 256e6),
        # The same rate, typed to a millionth of a hertz
        (333333333.333333, 256e6),
        (333333333.333333, 256e6 / 3),
    ],
)
@pytest.mark.parametrize("kit", ["vck190", "vpk180"])
def test_a_typed_lane_rate_keeps_its_fraction(kit, sample_clock, reference):
    sys = _daq2(kit, reference=reference, sample_clock=sample_clock)
    sys.fpga.xcvr_pll_fractional_n = True
    link = sys.solve()["fpga_AD9680"]
    made = reference * link["n_dot_frac"] / link["m"]
    assert made == pytest.approx(link["vco"], abs=1e-3)
    assert sys.fpga._missing_divider(sys.converter, reference) == ""


@pytest.mark.parametrize("kit", ["vck190", "vpk180"])
def test_the_check_after_a_solve_has_room_at_the_bound(kit):
    # 3 GHz / 11, cut and not rounded, is 1.0e-4 Hz off with M = 3
    sys = _daq2(kit, reference=272727272.727272, sample_clock=1.25e9)
    sys.fpga.xcvr_pll_fractional_n = True
    link = sys.solve()["fpga_AD9680"]
    assert link["n_dot_frac"] / link["m"] == pytest.approx(137.5 / 3)


def test_a_fraction_beside_the_lane_rate_is_found_after_a_solve():
    """The solver holds a bound within a tolerance of its own."""
    sys = _daq2(reference=256e6)
    sys.fpga.xcvr_pll_fractional_n = True
    cfg = sys.solve()
    assert cfg["fpga_AD9680"]["n_dot_frac"] / cfg["fpga_AD9680"]["m"] == 39.0625
    assert check_fpga_pll_rates(sys, cfg) == []

    # What e.g. a reference of 108.03 MHz comes to, 6e-4 Hz off
    n, data = 92, 9510661
    cfg["clock"]["output_clocks"]["vck190_AD9680_ref_clk"]["rate"] = 108.03e6
    cfg["fpga_AD9680"].update(
        {
            "m": 1,
            "d": 2,
            "clkout_rate": 1,
            "n": n,
            "sdm_data": data,
            "sdm_width": 24,
            "n_dot_frac": n + data / 2**24,
        }
    )
    (item,) = check_fpga_pll_rates(sys, cfg)
    assert item.clock == "VCO times M of the transceiver PLL of AD9680"
    assert "-6.0e-04 Hz off" in item.rule


@pytest.mark.parametrize(
    "pll, bit_clock, reference",
    [
        # Lowest VCO of an RPLL, 4 GHz, from a rounded 4 GHz / 18 and / 21
        ("rpll", 8e9, 222222222.222222),
        ("rpll", 8e9, 190476190.47619),
        # Highest VCO of the LCPLL of a GTYE5 at full rate, 14.105 GHz
        ("lcpll", 28.21e9, 14.105e9 / 87),
        # Lowest VCO of an LCPLL, 8 GHz
        ("lcpll", 8e9, round(8e9 / 27, 6)),
    ],
)
def test_the_last_bit_of_a_vco_at_its_limit_does_not_matter(
    pll, bit_clock, reference
):
    model = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    setattr(model, f"force_{pll}", True)
    link = SimpleNamespace(name="link", bit_clock=bit_clock)
    assert model.plls[pll.upper()].makes(bit_clock, reference)
    model.add_constraints({}, reference, link)
    assert model.model.solve(LogVerbosity="Quiet").is_solution()


def test_a_pinned_m_can_need_a_fraction():
    # 10 GHz / 160 MHz is 62.5, and 125 with M = 2
    sys = _daq2(reference=160e6)
    sys.fpga.xcvr_pll_dividers = {sys.converter: {"m": 1}}
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    assert "No whole feedback divider that the link may have" in str(
        error.value
    )
    assert "xcvr_pll_fractional_n" in str(error.value)
    sys.fpga.xcvr_pll_dividers = None
    assert sys.solve()["fpga_AD9680"]["n"] == 125


@pytest.mark.parametrize(
    "bit_clock, reference, settings, made",
    [
        # 10 GHz / 256 MHz is 39.0625: 1 of 16 steps
        (10e9, 256e6, {}, True),
        # 10 GHz / 100.3 MHz has no end in base 2
        (10e9, 100.3e6, {}, False),
        # 9.8304 GHz / 491.52 MHz = 20 and / 491.4 MHz = 20.0049
        (9.8304e9, 491.4e6, {}, False),
        # 12.375 GHz / 300 MHz is 41.25: a quarter of every width, 2**14 of
        # the narrowest and 2**22 of the widest. With M = 2 it is a half
        (24.75e9, 300e6, {"M": 1, "SDMDATA_max": 2**14}, True),
        (24.75e9, 300e6, {"M": 1, "SDMDATA_max": 2**14 - 1}, False),
        (24.75e9, 300e6, {"M": 1, "SDMDATA_min": 2**22}, True),
        (24.75e9, 300e6, {"M": 1, "SDMDATA_min": 2**22 + 1}, False),
        # An N that is set is the whole part
        (24.75e9, 300e6, {"M": 1, "N": 41}, True),
        (24.75e9, 300e6, {"M": 1, "N": 42}, False),
        # 10 GHz / (312.5 MHz - 312.5 MHz / 2**19) and the next float up
        (20e9, 10e9 / (32 + 2**-20), {"M": 1}, True),
        (20e9, 10e9 / (32 + 2**-20) + 1e-3, {"M": 1}, False),
    ],
)
def test_the_model_and_the_message_agree_on_a_fraction(
    bit_clock, reference, settings, made
):
    model = _versal()
    lcpll = model.plls["LCPLL"]
    for name, value in settings.items():
        setattr(lcpll, name, value)
    assert lcpll.makes(bit_clock, reference, fraction=True) is made
    if made:
        assert _solve_pll(model, "LCPLL", bit_clock, reference)["sdm_data"]
    else:
        with pytest.raises(Exception, match="Solution Not Found"):
            _solve_pll(model, "LCPLL", bit_clock, reference)


def test_a_failed_solve_names_the_setting():
    sys = _daq2()
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    assert "AD9680 (10 Gbps from 256 MHz)" in str(error.value)
    assert "xcvr_pll_fractional_n" in str(error.value)

    # The setting is read when the model is built, and solve() sees a change
    sys.fpga.xcvr_pll_fractional_n = True
    assert sys.solve()["fpga_AD9680"]["n_dot_frac"] % 1


def test_the_setting_is_not_named_where_it_does_not_help():
    sys = _daq2()
    sys.fpga.xcvr_pll_dividers = {sys.converter: {"n": 39}}
    with pytest.raises(Exception, match="No solution found") as error:
        sys.solve()
    assert "xcvr_pll_fractional_n" not in str(error.value)

    sys = _daq2(reference=250e6)
    sys.solve()
    # 250 MHz * 40 is the VCO. The kit takes no reference of 1.1 GHz
    assert sys.fpga._missing_divider(sys.converter, 250e6) == ""
    assert sys.fpga._missing_divider(sys.converter, 256e6) == "fraction"
    assert sys.fpga._missing_divider(sys.converter, 100.3e6) == "any"
    assert sys.fpga._missing_divider(sys.converter, 1.1e9) == ""


def test_a_given_n_stays_whole():
    sys = _daq2(reference=250e6)
    sys.fpga.xcvr_pll_fractional_n = True
    sys.fpga.xcvr_pll_dividers = {sys.converter: {"n": 40}}
    link = sys.solve()["fpga_AD9680"]
    assert (link["m"], link["n"], link["n_dot_frac"]) == (1, 40, 40)
    assert "sdm_data" not in link


def test_the_setting_is_refused_where_no_pll_has_it():
    sys = _daq2("zcu102", 250e6)
    sys.fpga.xcvr_pll_fractional_n = True
    with pytest.raises(ValueError, match="Versal") as error:
        sys.solve()
    assert "xcvr_pll_fractional_n" in str(error.value)
    assert "GTHE4" in str(error.value)


def test_the_check_after_a_solve_finds_a_fraction_nobody_allowed():
    sys = _daq2(reference=250e6)
    cfg = sys.solve()
    assert check_fpga_pll_dividers(sys, cfg) == []
    cfg["fpga_AD9680"].update(sdm_data=4096, sdm_width=16)
    found = check_fpga_pll_dividers(sys, cfg)
    assert [item.clock for item in found] == [
        "sdm_data of the transceiver PLL of AD9680"
    ]
    sys.fpga.xcvr_pll_fractional_n = {sys.converter: True}
    assert check_fpga_pll_dividers(sys, cfg) == []


@pytest.mark.parametrize(
    "edit, found",
    [
        # 250 MHz * 40 / 1 = 10 GHz, * 2 / (1 * 2) = 10 Gbps
        ({}, []),
        # The same rates with another set
        ({"m": 2, "n": 80, "n_dot_frac": 80}, []),
        ({"d": 2, "clkout_rate": 1}, []),
        ({"n": 80}, [("feedback divider", 80, 40)]),
        ({"n": 80, "n_dot_frac": 80}, [("VCO", 20e9, 10e9)]),
        ({"m": 2}, [("VCO", 5e9, 10e9)]),
        ({"d": 2}, [("lane rate", 10e9, 5e9)]),
        ({"clkout_rate": 1}, [("lane rate", 10e9, 20e9)]),
        (
            {"sdm_data": 2**22, "sdm_width": 24},
            [("feedback divider", 40.25, 40)],
        ),
        # A VCO that is off and dividers that agree with it
        (
            {"n": 41, "n_dot_frac": 41, "vco": 10.25e9},
            [("lane rate", 10e9, 10.25e9)],
        ),
    ],
)
def test_the_check_after_a_solve_works_the_pll_rates_out(edit, found):
    sys = _daq2(reference=250e6)
    sys.fpga.xcvr_pll_dividers = {sys.converter: {"m": 1, "n": 40}}
    cfg = sys.solve()
    # The solver takes this one or D = 2 at full rate
    cfg["fpga_AD9680"].update({"d": 1, "clkout_rate": 2, **edit})

    assert check_fpga_pll_rates in sys.solution_checks
    violations = check_fpga_pll_rates(sys, cfg)

    assert [
        (item.clock, item.expected, item.actual) for item in violations
    ] == [
        (f"{what} of the transceiver PLL of AD9680", expected, actual)
        for what, expected, actual in found
    ]


@pytest.mark.parametrize("kit", ["zc706", "zcu102", "vcu118"])
@pytest.mark.parametrize("flag", ["force_cpll", "force_qpll"])
def test_the_pll_rates_of_the_other_families_are_checked(kit, flag):
    # 5 Gbps, which every one of these PLLs makes
    sys = _daq2(kit, reference=250e6)
    sys.converter.sample_clock = 500e6
    sys.clock.rates["AD9680_ref_clk"] = 500e6
    sys.clock.rates["AD9680_sysref"] = 500e6 / 128
    sys.clock.rates[f"{kit}_AD9680_device_clk"] = 125e6
    setattr(sys.fpga, flag, True)
    cfg = sys.solve()
    assert check_fpga_pll_rates(sys, cfg) == []

    cfg["fpga_AD9680"]["d"] *= 2
    (item,) = check_fpga_pll_rates(sys, cfg)
    assert (item.expected, item.actual) == (5e9, 2.5e9)


def test_the_rpll_limit_holds_for_a_lane_rate_the_solver_chooses():
    # 312.5 MHz * 25 is a VCO of 7.8125 GHz, for 15.625 Gbps at D = 1. DS957
    # stops at 12.5 Gbps, which N = 20 makes
    model = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    model.force_rpll = True
    lane_rate = model.model.integer_var(
        domain=(10_000_000_000, 12_500_000_000, 15_625_000_000), name="rate"
    )
    link = SimpleNamespace(name="link", bit_clock=lane_rate)
    config = model.add_constraints({}, 312_500_000, link)
    model.model.maximize(lane_rate)

    solution = model.solve()

    assert solution[lane_rate] == 12_500_000_000
    link.bit_clock = solution[lane_rate]
    assert model.get_config(config, link, 312_500_000)["vco"] == 6.25e9


def test_a_lane_rate_at_a_limit_is_not_above_it_by_a_float_step():
    model = versal.Versal(transceiver_type="GTYE5", solver="CPLEX")
    rpll, lcpll = model.plls["RPLL"], model.plls["LCPLL"]
    step = math.nextafter(12.5e9, 13e9)
    assert step > 12.5e9
    assert [d for _, d, _ in rpll.vcos(step)] == [1]
    assert rpll.makes(step, 312.5e6)
    assert rpll.vcos(12.501e9) == []
    # The VCO of the LCPLL starts at 8 GHz, and 1 Gbps * D * clkout_rate / 2
    # is that with 8 * 2 and 16 * 1. A slower lane needs 16 * 2
    at_the_start = lcpll.vcos(math.nextafter(1e9, 0))
    assert [found[1:] for found in at_the_start] == [(8, 2), (16, 1), (16, 2)]
    assert [found[1:] for found in lcpll.vcos(0.999e9)] == [(16, 2)]
    # Up to 25.78125 Gbps a whole part of 160 can have a fraction, then 80
    lcpll.force_integer_mode = False
    for rate, highest in (
        (math.nextafter(25.78125e9, 26e9), 160),
        (25.79e9, 80),
        (math.nextafter(30.5e9, 31e9), 80),
    ):
        link = SimpleNamespace(name="link", bit_clock=rate)
        assert max(lcpll._fractional_n(link)) == highest
    assert lcpll._fractional_n(SimpleNamespace(bit_clock=30.51e9)) == []
