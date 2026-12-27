"""UltraScale / UltraScale+ QPLL: true VCO and the output rate (HALF/FULL).

The reference for every expected value is the equation set of the Xilinx
user guides and its two users:

- UG576 v1.7.1 (GTH), Figure 2-13, Equations 2-3 to 2-5, Table 2-13 and
  UG578 v1.4 (GTY), same numbers:

      f_VCO       = f_REFCLK * N / M
      f_PLLClkout = f_VCO / QPLL_CLKOUTRATE     1 (Full), 2 (Half)
      f_LineRate  = f_PLLClkout * 2 / D

  GTH: QPLL_CLKOUTRATE is "2 (Half). This value should not be changed".
  GTY: both, so lane = VCO / D at HALF and 2 * VCO / D at FULL.
- Linux ``xilinx_xcvr_calc_qpll_config`` (drivers/iio/jesd204/
  xilinx_transceiver.c at 4b2e305bc496), ported below.
- ADI HDL ``util_adxcvr_xcm.v`` at 4840c81f2: QPLL0CLKOUT_RATE and
  QPLL1CLKOUT_RATE are "HALF" for GTHE4 and GTYE4.
"""

import contextlib
import io
from types import SimpleNamespace

import pytest

import adijif
from adijif.fpgas.xilinx import ultrascaleplus as us

from .common import skip_solver

HALF = 2
FULL = 1

# VCO bands in Hz: UG576 / UG578 Table 2-12, the same numbers as
# xilinx_xcvr_get_qpll_vco_ranges
VCO_BAND = {"qpll": (9.8e9, 16.375e9), "qpll1": (8.0e9, 13.0e9)}


def _driver_qpll(xcvr_type, refclk_hz, lane_rate_hz, qpll1=False):
    """Port of xilinx_xcvr_calc_qpll_config for GTH3/GTH4/GTY4.

    Linux 4b2e305bc496, drivers/iio/jesd204/xilinx_transceiver.c. Works in
    kHz with C integer division, in the driver's search order.

    Returns:
        dict with m, n, d, full_rate and vco (Hz), or None when the driver
        finds no setting.
    """
    n_list = {
        "GTHE3": [16, 20, 32, 40, 64, 66, 75, 80, 100, 112, 120, 125, 150, 160],
        "GTHE4": [16, 20, 32, 40, 64, 66, 75, 80, 100, 112, 120, 125, 150, 160],
        "GTYE4": [
            *(16, 20, 32, 33, 40, 64, 66, 75, 80, 99),
            *(100, 112, 120, 125, 132, 150, 160),
        ],
    }[xcvr_type]
    vco_min, vco_max = (8000000, 13000000) if qpll1 else (9800000, 16375000)
    refclk_khz = round(refclk_hz / 1000)
    lane_rate_khz = round(lane_rate_hz / 1000)

    for m in range(1, 5):
        for d in (1, 2, 4, 8, 16):
            for n in n_list:
                vco_freq = refclk_khz * n // m
                if not vco_min <= vco_freq <= vco_max:
                    continue
                found = None
                # LineRate = Vco_Freq / d
                if refclk_khz // m // d == lane_rate_khz // n:
                    found = 0
                # "For GTY4: LineRate = (2 * Vco_Freq) / d. Try Full-rate"
                elif (
                    xcvr_type == "GTYE4"
                    and refclk_khz // m // d == lane_rate_khz // 2 // n
                ):
                    found = 1
                if found is not None:
                    return {
                        "m": m,
                        "n": n,
                        "d": d,
                        "full_rate": found,
                        "vco": refclk_hz * n / m,
                    }
    return None


def _converter_at(lane_rate):
    """AD9680 with its sample clock set for the wanted lane rate."""
    cnv = adijif.ad9680()
    cnv.sample_clock = (
        lane_rate * cnv.L / (cnv.Np * cnv.M * (cnv.encoding_d / cnv.encoding_n))
    )
    assert cnv.bit_clock == lane_rate
    return cnv


def _solve_pll(xcvr_type, ref, lane_rate, pll="QPLL", rate=None, d=None):
    """Solve one transceiver PLL on its own for a reference and lane rate."""
    plls = us.UltraScalePlus(transceiver_type=xcvr_type, solver="CPLEX")
    setattr(plls, "force_" + pll.lower(), True)
    if rate is not None:
        plls.plls[pll].QPLL_CLKOUTRATE = rate
    if d is not None:
        plls.plls[pll].D = d
    cnv = _converter_at(lane_rate)
    config = plls.add_constraints({}, int(ref), cnv)
    with contextlib.redirect_stdout(io.StringIO()):
        plls.solve()
    return plls.get_config(config, cnv, int(ref))


def _check_against_equations(cfg, ref, lane_rate):
    """The reported dividers, rate and VCO obey UG576/UG578 as written."""
    vco = ref * cfg["n"] / cfg["m"]
    assert cfg["vco"] == vco, "'vco' is the VCO itself: ref * N / M"
    low, high = VCO_BAND[cfg["type"]]
    assert low <= vco <= high
    pll_out = vco / cfg["clkout_rate"]
    assert pll_out * 2 / cfg["d"] == lane_rate


# --------------------------------------------------------------------------
# Rates each transceiver has
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "xcvr_type, expected",
    [
        ("GTHE3", [HALF]),
        ("GTHE4", [HALF]),
        ("GTYE3", [FULL, HALF]),
        ("GTYE4", [FULL, HALF]),
    ],
)
@pytest.mark.parametrize("pll_type", [us.QPLL, us.QPLL1])
def test_qpll_output_rates_per_transceiver_type(pll_type, xcvr_type, expected):
    # Was [1, 2] for GTHE4 and [1] for the others: GTH got a FULL rate it
    # does not have, GTY could not be set to HALF.
    qpll = pll_type(SimpleNamespace(transceiver_type=xcvr_type))

    assert qpll.QPLL_CLKOUTRATE_available == expected
    assert qpll.QPLL_CLKOUTRATE == expected


def test_gth_qpll_refuses_full_rate():
    qpll = us.QPLL(SimpleNamespace(transceiver_type="GTHE4"))

    with pytest.raises(Exception, match="QPLL_CLKOUTRATE"):
        qpll.QPLL_CLKOUTRATE = FULL


@pytest.mark.parametrize("rate", [HALF, FULL, [FULL, HALF]])
def test_gty_qpll_takes_either_rate(rate):
    qpll = us.QPLL(SimpleNamespace(transceiver_type="GTYE4"))

    qpll.QPLL_CLKOUTRATE = rate

    assert qpll.QPLL_CLKOUTRATE == rate


# --------------------------------------------------------------------------
# One PLL against the driver
# --------------------------------------------------------------------------

GTH_CASES = [
    # ref, lane rate, pll, N/M, VCO, D
    # zcu102 HDL default (LANE_RATE 10, REF_CLK 250): QPLL_FBDIV 40,
    # TX_OUT_DIV 1. Was n=80, d=2, clkout_rate=2 with 'vco' 10 GHz, a real
    # VCO of 20 GHz.
    pytest.param(250e6, 10e9, "QPLL", 40, 10e9, 1, id="250M-10G"),
    # Was d=4
    pytest.param(245.76e6, 4915.2e6, "QPLL", 40, 9830.4e6, 2, id="245M76-4G9"),
    pytest.param(122.88e6, 4915.2e6, "QPLL", 80, 9830.4e6, 2, id="122M88-4G9"),
    pytest.param(500e6, 10e9, "QPLL", 20, 10e9, 1, id="500M-10G"),
    pytest.param(325e6, 13e9, "QPLL", 40, 13e9, 1, id="325M-13G"),
    pytest.param(250e6, 10e9, "QPLL1", 40, 10e9, 1, id="qpll1-250M-10G"),
    pytest.param(250e6, 2.5e9, "QPLL1", 40, 10e9, 4, id="qpll1-250M-2G5"),
]


@pytest.mark.parametrize("ref, lane_rate, pll, n_over_m, vco, d", GTH_CASES)
def test_gth_qpll_matches_driver(ref, lane_rate, pll, n_over_m, vco, d):
    skip_solver("CPLEX")
    driver = _driver_qpll("GTHE4", ref, lane_rate, qpll1=pll == "QPLL1")
    assert driver["n"] / driver["m"] == n_over_m
    assert (driver["vco"], driver["d"], driver["full_rate"]) == (vco, d, 0)

    cfg = _solve_pll("GTHE4", ref, lane_rate, pll)

    assert cfg["type"] == pll.lower()
    assert cfg["n"] / cfg["m"] == n_over_m
    assert cfg["vco"] == vco
    assert cfg["d"] == d
    assert cfg["clkout_rate"] == HALF
    _check_against_equations(cfg, ref, lane_rate)


@pytest.mark.parametrize("pll", ["QPLL", "QPLL1"])
def test_gth_qpll_rejects_a_vco_above_the_band(pll):
    # 640 MHz * 125 / 4 = 20 GHz is the only VCO that makes 10 Gbps from
    # this reference (N / (M * D) = 125 / 8). The old model checked the
    # band on VCO / 2 and returned n=125, m=4, d=2, clkout_rate=2 with
    # 'vco' 10 GHz.
    skip_solver("CPLEX")
    assert _driver_qpll("GTHE4", 640e6, 10e9, qpll1=pll == "QPLL1") is None

    with pytest.raises(Exception, match="Solution Not Found"):
        _solve_pll("GTHE4", 640e6, 10e9, pll)


def test_gty_qpll_rejects_a_vco_above_the_band_at_half_rate():
    # 24.75 Gbps from 375 MHz. The old model returned n=66, d=1,
    # clkout_rate=2 with 'vco' 12.375 GHz: a real VCO of 24.75 GHz.
    skip_solver("CPLEX")

    with pytest.raises(Exception, match="Solution Not Found"):
        _solve_pll("GTYE4", 375e6, 24.75e9, "QPLL", rate=HALF)


GTY_CASES = [
    # ref, lane rate, pll, pinned rate, N/M, VCO, D
    pytest.param(250e6, 10e9, "QPLL", HALF, 40, 10e9, 1, id="half-250M-10G"),
    # The same VCO through the other branch: twice the output clock and
    # twice the divider
    pytest.param(250e6, 10e9, "QPLL", FULL, 40, 10e9, 2, id="full-250M-10G"),
    pytest.param(
        245.76e6, 4915.2e6, "QPLL", HALF, 40, 9830.4e6, 2, id="half-245M76-4G9"
    ),
    # Above 16.375 Gbps only FULL reaches the lane rate (UG578 Table 2-15)
    pytest.param(
        375e6, 24.75e9, "QPLL", FULL, 33, 12.375e9, 1, id="full-375M-24G75"
    ),
    pytest.param(
        375e6, 24.75e9, "QPLL", None, 33, 12.375e9, 1, id="free-375M-24G75"
    ),
    pytest.param(
        375e6, 24.75e9, "QPLL1", None, 33, 12.375e9, 1, id="qpll1-375M-24G75"
    ),
]


@pytest.mark.parametrize(
    "ref, lane_rate, pll, rate, n_over_m, vco, d", GTY_CASES
)
def test_gty_qpll_half_and_full_rate(
    ref, lane_rate, pll, rate, n_over_m, vco, d
):
    skip_solver("CPLEX")
    expected_rate = FULL if lane_rate > 16.375e9 else rate

    cfg = _solve_pll("GTYE4", ref, lane_rate, pll, rate)

    assert cfg["type"] == pll.lower()
    assert cfg["n"] / cfg["m"] == n_over_m
    assert cfg["vco"] == vco
    assert cfg["d"] == d
    assert cfg["clkout_rate"] == expected_rate
    _check_against_equations(cfg, ref, lane_rate)


GTY_UNPINNED_CASES = [
    # ref, lane rate, pll, rate, N/M, VCO, D
    pytest.param(250e6, 10e9, "QPLL", HALF, 40, 10e9, 1, id="250M-10G"),
    pytest.param(
        245.76e6, 4915.2e6, "QPLL", HALF, 40, 9830.4e6, 2, id="245M76-4G9"
    ),
    # Came back as FULL with D = 4
    pytest.param(250e6, 5e9, "QPLL1", HALF, 40, 10e9, 2, id="qpll1-250M-5G"),
    pytest.param(250e6, 2.5e9, "QPLL1", HALF, 40, 10e9, 4, id="qpll1-250M-2G5"),
    # Only FULL reaches these: QPLL0 above its VCO maximum of 16.375 GHz,
    # QPLL1 above its 13 GHz
    pytest.param(
        375e6, 24.75e9, "QPLL", FULL, 33, 12.375e9, 1, id="375M-24G75"
    ),
    pytest.param(250e6, 16e9, "QPLL1", FULL, 32, 8e9, 1, id="qpll1-250M-16G"),
]


@pytest.mark.parametrize(
    "ref, lane_rate, pll, rate, n_over_m, vco, d", GTY_UNPINNED_CASES
)
@pytest.mark.parametrize("given", [None, [FULL, HALF]], ids=["default", "list"])
def test_gty_qpll_unpinned_matches_driver(
    given, ref, lane_rate, pll, rate, n_over_m, vco, d
):
    # FULL rate with output divider D is the same N, M and VCO as HALF
    # rate with D / 2. With both rates to choose from the solver returned
    # either spelling. The driver tries HALF before FULL at each divider
    # and so lands on FULL only with D = 1, where HALF cannot make the lane
    # rate; the HDL is built with HALF. The model now gives that answer.
    skip_solver("CPLEX")
    driver = _driver_qpll("GTYE4", ref, lane_rate, qpll1=pll == "QPLL1")
    assert driver["n"] / driver["m"] == n_over_m
    assert (driver["vco"], driver["d"]) == (vco, d)
    assert driver["full_rate"] == (rate == FULL)

    cfg = _solve_pll("GTYE4", ref, lane_rate, pll, given)

    assert cfg["type"] == pll.lower()
    assert cfg["n"] / cfg["m"] == n_over_m
    assert cfg["vco"] == vco
    assert (cfg["clkout_rate"], cfg["d"]) == (rate, d)
    _check_against_equations(cfg, ref, lane_rate)


def test_gty_qpll_unpinned_where_the_driver_rounds_to_khz():
    # 322.265625 MHz is 322266 kHz to the driver, which misses HALF with
    # D = 1 through its integer divisions and returns FULL with D = 2.
    # In Hz the two are one setting, and the model reports it at HALF.
    skip_solver("CPLEX")
    driver = _driver_qpll("GTYE4", 322.265625e6, 10.3125e9)
    assert (driver["full_rate"], driver["d"]) == (1, 2)

    cfg = _solve_pll("GTYE4", 322.265625e6, 10.3125e9)

    assert cfg["vco"] == driver["vco"] == 10.3125e9
    assert (cfg["clkout_rate"], cfg["d"]) == (HALF, 1)


def test_gty_qpll_unpinned_full_rate_keeps_dividers_half_rate_lacks():
    # With the output divider held at 2, HALF rate with D = 1 is not there
    # to stand in for FULL rate with D = 2, so FULL has to stay: 10 Gbps
    # from 250 MHz is a 10 GHz VCO at FULL / 2 and a 20 GHz one at HALF / 2.
    skip_solver("CPLEX")

    for dividers in (2, [2, 4]):
        cfg = _solve_pll("GTYE4", 250e6, 10e9, d=dividers)

        assert cfg["vco"] == 10e9
        assert (cfg["clkout_rate"], cfg["d"]) == (FULL, 2)


def _exact_qpll_settings(ref, lane_rate, pll):
    """Every (rate, D, VCO) of UG578 that makes the lane rate, in integers."""
    low, high = VCO_BAND[pll.lower()]
    found = set()
    for m in (1, 2, 3, 4):
        for n in range(16, 161):
            if not low * m <= ref * n <= high * m:
                continue
            for d in (1, 2, 4, 8, 16):
                for rate in (FULL, HALF):
                    # f_LineRate = f_VCO / QPLL_CLKOUTRATE * 2 / D
                    if lane_rate * d * rate * m == 2 * ref * n:
                        found.add((rate, d, ref * n / m))
    return found


@pytest.mark.parametrize("pll", ["QPLL", "QPLL1"])
def test_gty_qpll_unpinned_loses_no_lane_rate(pll):
    # Keeping one spelling of each setting must not cost a lane rate: the
    # model has a solution exactly where the equations have one, and it is
    # the HALF one unless only FULL with D = 1 exists.
    skip_solver("CPLEX")
    refs = [int(ref) for ref in (100e6, 122.88e6, 156.25e6, 250e6, 375e6)]
    lane_rates = [
        int(rate)
        for rate in (
            *(1e9, 2.5e9, 3.125e9, 4.9152e9, 5e9, 6.25e9, 9.8304e9, 10e9),
            *(12.5e9, 16e9, 16.25e9, 18.75e9, 20e9, 24.75e9, 25e9, 30e9),
        )
    ]

    solved = 0
    for ref in refs:
        for lane_rate in lane_rates:
            exact = _exact_qpll_settings(ref, lane_rate, pll)
            if not exact:
                with pytest.raises(Exception, match="Solution Not Found"):
                    _solve_pll("GTYE4", ref, lane_rate, pll)
                continue
            half = {setting for setting in exact if setting[0] == HALF}
            expected = half or {setting for setting in exact if setting[1] == 1}
            assert len(expected) == 1, (ref, lane_rate, exact)

            cfg = _solve_pll("GTYE4", ref, lane_rate, pll)

            assert (cfg["clkout_rate"], cfg["d"], cfg["vco"]) in expected, (
                ref,
                lane_rate,
            )
            solved += 1
    assert solved >= 20


# --------------------------------------------------------------------------
# Whole systems
# --------------------------------------------------------------------------


def _ad9680(kit):
    """AD9680 (M=2, L=4, 204B): 10 Gbps, 250 MHz reference (lane rate/40)."""
    system = adijif.system("ad9680", "hmc7044", "xilinx", 125e6, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.sys_clk_select = "XCVR_QPLL0"
    system.converter.sample_clock = 1e9
    system.converter.decimation = 1
    system.converter.set_quick_configuration_mode(str(0x88))
    return system


def _adrv9009(kit):
    """ADRV9009: adc at 9.8304 Gbps and dac at 4.9152 Gbps, ref = lane/20."""
    system = adijif.system(
        "adrv9009", "hmc7044", "xilinx", 122.88e6, solver="CPLEX"
    )
    system.fpga.setup_by_dev_kit_name(kit)
    system.fpga.ref_clock_constraint = "Unconstrained"
    system.fpga.out_clk_select = "XCVR_REFCLK_DIV2"
    system.fpga.sys_clk_select = "XCVR_QPLL0"
    for path, lanes in ((system.converter.adc, 2), (system.converter.dac, 4)):
        mode = adijif.utils.get_jesd_mode_from_params(
            path, M=4, L=lanes, S=1, Np=16
        )
        path.set_quick_configuration_mode(
            mode[0]["mode"], mode[0]["jesd_class"]
        )
        path.sample_clock = 245.76e6
    system.converter.adc.decimation = 8
    system.converter.dac.interpolation = 8
    return system


def _ref_clk(cfg, system, link):
    return cfg["clock"]["output_clocks"][f"{system.fpga.name}_{link}_ref_clk"][
        "rate"
    ]


def test_zcu102_250mhz_ref_10gbps():
    # The dac_fmc_ebz / daq2 zcu102 design point: QPLL_FBDIV 40,
    # QPLL_REFCLK_DIV 1, TX_OUT_DIV 1. Was d=2, clkout_rate=1.
    skip_solver("CPLEX")
    system = _ad9680("zcu102")

    cfg = system.solve()

    fpga = cfg["fpga_AD9680"]
    assert _ref_clk(cfg, system, "AD9680") == 250e6
    assert fpga["sys_clk_select"] == "XCVR_QPLL0"
    assert fpga["n"] / fpga["m"] == 40
    assert fpga["vco"] == 10e9
    assert fpga["d"] == 1
    assert fpga["clkout_rate"] == HALF
    driver = _driver_qpll("GTHE4", 250e6, 10e9)
    assert (driver["n"], driver["m"], driver["d"]) == (40, 1, 1)


def test_zcu102_245mhz76_ref_4915mbps():
    # ADRV9009 on zcu102. Was d=4 for the dac link and d=2 for the adc
    # link; the driver and the HDL have 2 and 1.
    skip_solver("CPLEX")
    system = _adrv9009("zcu102")

    cfg = system.solve()

    dac = cfg["fpga_dac"]
    assert system.converter.dac.bit_clock == 4915.2e6
    assert _ref_clk(cfg, system, "dac") == 245.76e6
    assert dac["n"] / dac["m"] == 40
    assert dac["vco"] == 9830.4e6
    assert dac["d"] == 2
    assert dac["clkout_rate"] == HALF
    assert _driver_qpll("GTHE4", 245.76e6, 4915.2e6)["d"] == 2

    adc = cfg["fpga_adc"]
    assert system.converter.adc.bit_clock == 9830.4e6
    assert _ref_clk(cfg, system, "adc") == 491.52e6
    assert adc["n"] / adc["m"] == 20
    assert adc["vco"] == 9830.4e6
    assert adc["d"] == 1
    assert adc["clkout_rate"] == HALF
    assert _driver_qpll("GTHE4", 491.52e6, 9830.4e6)["d"] == 1


@pytest.mark.parametrize(
    "rate, d", [(HALF, 1), (FULL, 2)], ids=["half", "full"]
)
def test_vcu118_qpll_clkout_rate_pin(rate, d):
    # The pin has to reach the transceiver model that the solve creates.
    skip_solver("CPLEX")
    system = _ad9680("vcu118")
    system.fpga.qpll_clkout_rate = rate

    cfg = system.solve()

    fpga = cfg["fpga_AD9680"]
    assert _ref_clk(cfg, system, "AD9680") == 250e6
    assert fpga["sys_clk_select"] == "XCVR_QPLL0"
    assert fpga["n"] / fpga["m"] == 40
    assert fpga["vco"] == 10e9
    assert fpga["d"] == d
    assert fpga["clkout_rate"] == rate


def test_vcu118_unpinned_is_the_half_rate_setting():
    # Was d=2, clkout_rate=1 (FULL): the same VCO, but not the divider of
    # an HDL design built with QPLL0CLKOUT_RATE "HALF" nor the driver's.
    skip_solver("CPLEX")
    system = _ad9680("vcu118")
    assert system.fpga.qpll_clkout_rate is None

    cfg = system.solve()

    fpga = cfg["fpga_AD9680"]
    assert fpga["sys_clk_select"] == "XCVR_QPLL0"
    assert fpga["n"] / fpga["m"] == 40
    assert (fpga["vco"], fpga["d"], fpga["clkout_rate"]) == (10e9, 1, HALF)
    driver = _driver_qpll("GTYE4", 250e6, 10e9)
    assert (driver["d"], driver["full_rate"]) == (1, 0)


@pytest.mark.parametrize("kit", ["vcu118", "adsy1100"])
def test_gty_kits_unpinned_two_links(kit):
    # Was adc d=2 and dac d=4 at FULL rate
    skip_solver("CPLEX")
    system = _adrv9009(kit)

    cfg = system.solve()

    adc, dac = cfg["fpga_adc"], cfg["fpga_dac"]
    assert (adc["vco"], adc["d"], adc["clkout_rate"]) == (9830.4e6, 1, HALF)
    assert (dac["vco"], dac["d"], dac["clkout_rate"]) == (9830.4e6, 2, HALF)


def test_vcu118_qpll_clkout_rate_pin_reaches_qpll1():
    skip_solver("CPLEX")
    system = _ad9680("vcu118")
    system.fpga.sys_clk_select = "XCVR_QPLL1"
    system.fpga.qpll_clkout_rate = FULL

    cfg = system.solve()

    fpga = cfg["fpga_AD9680"]
    assert fpga["sys_clk_select"] == "XCVR_QPLL1"
    assert (fpga["vco"], fpga["d"], fpga["clkout_rate"]) == (10e9, 2, FULL)


def test_qpll_clkout_rate_per_converter():
    skip_solver("CPLEX")
    system = _adrv9009("vcu118")
    adc, dac = system.converter.adc, system.converter.dac
    system.fpga.qpll_clkout_rate = {adc: FULL, dac: HALF}

    cfg = system.solve()

    assert cfg["fpga_adc"]["vco"] == 9830.4e6
    assert (cfg["fpga_adc"]["clkout_rate"], cfg["fpga_adc"]["d"]) == (FULL, 2)
    assert cfg["fpga_dac"]["vco"] == 9830.4e6
    assert (cfg["fpga_dac"]["clkout_rate"], cfg["fpga_dac"]["d"]) == (HALF, 2)


# --------------------------------------------------------------------------
# The pin itself
# --------------------------------------------------------------------------


def test_qpll_clkout_rate_default_leaves_the_choice_to_the_transceiver():
    fpga = adijif.xilinx()

    assert fpga.qpll_clkout_rate is None


@pytest.mark.parametrize("rate", [None, HALF, FULL, [FULL, HALF]])
def test_qpll_clkout_rate_accepts(rate):
    fpga = adijif.xilinx()

    fpga.qpll_clkout_rate = rate

    assert fpga.qpll_clkout_rate == rate


def test_qpll_clkout_rate_keeps_its_own_copy_of_a_list():
    fpga = adijif.xilinx()
    rates = [FULL, HALF]

    fpga.qpll_clkout_rate = rates
    rates.clear()

    assert fpga.qpll_clkout_rate == [FULL, HALF]


@pytest.mark.parametrize("rate", [0, 3, 4, "HALF", "FULL", [], [2, 3], 2.5])
def test_qpll_clkout_rate_rejects(rate):
    fpga = adijif.xilinx()

    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        fpga.qpll_clkout_rate = rate

    assert fpga.qpll_clkout_rate is None


def test_qpll_clkout_rate_dict_is_keyed_by_converter_objects():
    fpga = adijif.xilinx()

    with pytest.raises(ValueError, match="not a converter object"):
        fpga.qpll_clkout_rate = {"adc": HALF}
    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        fpga.qpll_clkout_rate = {adijif.ad9680(): 3}


def test_qpll_clkout_rate_is_per_instance():
    first, second = adijif.xilinx(), adijif.xilinx()

    first.qpll_clkout_rate = HALF

    assert second.qpll_clkout_rate is None


def test_gth_refuses_a_full_rate_pin():
    # GTH has no FULL rate; the model must not be built without it
    skip_solver("CPLEX")
    system = _ad9680("zcu102")
    system.fpga.qpll_clkout_rate = FULL

    with pytest.raises(ValueError, match="qpll_clkout_rate.*GTHE4"):
        system.solve()


def test_gth_takes_the_half_rate_pin():
    skip_solver("CPLEX")
    system = _ad9680("zcu102")
    system.fpga.qpll_clkout_rate = HALF

    cfg = system.solve()

    fpga = cfg["fpga_AD9680"]
    assert (fpga["vco"], fpga["d"], fpga["clkout_rate"]) == (10e9, 1, HALF)


@pytest.mark.parametrize("kit", ["zc706", "vck190", "vpk180"])
def test_qpll_clkout_rate_pin_needs_a_transceiver_with_the_setting(kit):
    # GTXE2 and Versal have no QPLL output rate to set
    skip_solver("CPLEX")
    system = _ad9680(kit)
    system.fpga.sys_clk_select = None
    system.fpga.qpll_clkout_rate = HALF

    with pytest.raises(ValueError, match="qpll_clkout_rate"):
        system.solve()


# --------------------------------------------------------------------------
# Highest lane rate the QPLL reaches
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kit, expected",
    [
        ("zc706", 10.3125e9),
        # GTH: HALF only, lane rate = VCO / D. Was 32.75e9.
        ("zcu102", 16.375e9),
        # GTY: FULL gives 2 * VCO / D
        ("vcu118", 32.75e9),
    ],
)
def test_fpga_max_lane_rate_from_the_qpll(kit, expected):
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name(kit)

    assert adijif.utils._fpga_max_lane_rate(fpga) == expected


@pytest.mark.parametrize("kit", ["vck190", "vpk180"])
def test_fpga_max_lane_rate_names_a_transceiver_without_a_qpll(kit):
    # A "GTYP" has no digit at its end, which was an IndexError
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name(kit)

    with pytest.raises(
        Exception, match=f"Unsupported.*{fpga.transceiver_type}"
    ):
        adijif.utils._fpga_max_lane_rate(fpga)
