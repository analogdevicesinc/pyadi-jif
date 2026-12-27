"""Links that ask for no SYSREF, and links that ask a PLL for it.

``sysref_source`` of a link is ``"clock"``, SYSREF of the clock chip or of
the SYSREF PLL that is attached, or ``"none"``, a JESD204 subclass 0 link.
``"fabric"``, SYSREF made in the FPGA, is in test_sysref_from_the_fpga.py.
SYSREF has to divide the LMFC, which is sample rate / (S * K).
"""

import pytest

import adijif
from adijif.converters.converter import converter
from adijif.draw import Layout, Node
from adijif.jif_dt import JifDtContract
from adijif.solvers import CpoModel
from adijif.sys.verification import SolutionVerificationError

from .common import skip_solver


def build(part, clock="ad9528", vcxo=122.88e6, **sources):
    """System on a ZCU102 with the SYSREF source given per link."""
    skip_solver("CPLEX")
    system = adijif.system(part, clock, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name("zcu102")
    system.fpga.ref_clock_constraint = "Unconstrained"
    for link, source in sources.items():
        getattr(system.converter, link).sysref_source = source
    return system


def ad9680(source, clock="hmc7044", vcxo=125e6):
    """AD9680 at 1 GSPS, K 32: LMFC 31.25 MHz."""
    system = build("ad9680", clock, vcxo)
    system.converter.sample_clock = 1e9
    system.converter.sysref_source = source
    return system


def sysrefs(config):
    """Rate of every SYSREF output of the clock chip and the SYSREF PLLs."""
    return {
        name: output["rate"]
        for key, section in config.items()
        if key.startswith("clock")
        for name, output in section["output_clocks"].items()
        if "sysref" in name
    }


# -- the setting ------------------------------------------------------------


def test_a_link_takes_sysref_from_the_clock_chip_by_default():
    assert adijif.ad9680().sysref_source == "clock"
    assert adijif.ad9081().adc.sysref_source == "clock"
    assert converter.sysref_source_available == ("clock", "fabric", "none")


@pytest.mark.parametrize("value", ["fpga", "NONE", None, 0, True])
def test_an_unknown_source_is_refused_with_the_choices(value):
    part = adijif.ad9680()
    with pytest.raises(ValueError, match="'clock', 'fabric', 'none', got"):
        part.sysref_source = value
    assert part.sysref_source == "clock"


@pytest.mark.parametrize(
    "part, links",
    [
        ("ad9081", ["adc", "dac"]),
        ("ad9371", ["adc", "obs", "dac"]),
        (
            "adrv9042",
            ["framer0", "framer1", "framer2", "deframer0", "deframer1"],
        ),
    ],
)
def test_a_part_with_several_links_has_one_setting_per_link(part, links):
    # A value on the part itself would be read by no link
    part = getattr(adijif, part)()
    with pytest.raises(AttributeError) as error:
        part.sysref_source = "none"
    for link in links:
        assert f"{link}.sysref_source" in str(error.value)
    with pytest.raises(AttributeError):
        part.sysref_source  # noqa: B018
    getattr(part, links[0]).sysref_source = "none"
    assert [getattr(part, link).sysref_source for link in links] == ["none"] + [
        "clock"
    ] * (len(links) - 1)


# -- one link ---------------------------------------------------------------


def test_a_subclass_0_link_has_no_sysref_clock():
    system = ad9680("none")
    config = system.solve()
    assert set(config["clock"]["output_clocks"]) == {
        "AD9680_ref_clk",
        "zcu102_AD9680_ref_clk",
        "zcu102_AD9680_device_clk",
    }
    assert config["clock"]["output_clocks"]["AD9680_ref_clk"]["rate"] == 1e9
    assert config["jesd_AD9680"]["bit_clock"] == 10e9
    # Not even the variables of the rule are in the model
    assert system.converter.config == {}


@pytest.mark.parametrize("name", ["ad9144", "ad9152", "ad9154"])
def test_a_dac_without_sysref(name):
    system = build(name, "hmc7044", 125e6)
    system.converter.sysref_source = "none"
    config = system.solve()
    assert sysrefs(config) == {}
    assert (
        f"{system.converter.name}_ref_clk" in config["clock"]["output_clocks"]
    )


def test_a_link_that_takes_sysref_is_as_it_was():
    config = ad9680("clock").solve()
    ((name, rate),) = sysrefs(config).items()
    assert name == "AD9680_sysref"
    assert (31.25e6 / rate) % 1 == 0


# -- parts with several links -----------------------------------------------


@pytest.mark.parametrize("part", ["adrv9009", "adrv9371"])
@pytest.mark.parametrize("none, other", [("adc", "dac"), ("dac", "adc")])
def test_one_link_of_a_transceiver_can_go_without(part, none, other):
    system = build(part, **{none: "none"})
    config = system.solve()
    assert list(sysrefs(config)) == [f"{other}_sysref"]
    lmfc = getattr(system.converter, other).multiframe_clock
    assert (lmfc / sysrefs(config)[f"{other}_sysref"]) % 1 == 0
    assert f"{none}_lmfc_divisor_sysref" not in system.converter.config
    assert {"jesd_adc", "jesd_dac", "fpga_adc", "fpga_dac"} <= set(config)


def mxfe(part="ad9081", **sources):
    """MxFE on a HMC7044 and a VCXO of 100 MHz.

    LMFC 1.888 MHz: 2.9 GHz / 24 / 64 on the receive link and
    5.8 GHz / 24 / 128 on the transmit link.
    """
    system = build(part, "hmc7044", 100e6, **sources)
    system.fpga.sys_clk_select = "XCVR_QPLL0"
    system.fpga.out_clk_select = "XCVR_PROGDIV_CLK"
    adc, dac = system.converter.adc, system.converter.dac
    adc.sample_clock = 2.9e9 / 24
    dac.sample_clock = 5.8e9 / 24
    adc.datapath.cddc_decimations = [6] * 4
    adc.datapath.fddc_decimations = [4] * 8
    adc.datapath.fddc_enabled = [True] * 8
    dac.datapath.cduc_interpolation = 6
    dac.datapath.fduc_interpolation = 4
    dac.datapath.fduc_enabled = [True] * 8
    dac.set_quick_configuration_mode("4", "jesd204c")
    adc.set_quick_configuration_mode("1.0", "jesd204c")
    return system


@pytest.mark.parametrize("part", ["ad9081", "ad9082"])
@pytest.mark.parametrize("none, other", [("adc", "dac"), ("dac", "adc")])
def test_one_link_of_an_mxfe_can_go_without(part, none, other):
    system = mxfe(part, **{none: "none"})
    config = system.solve()
    assert list(sysrefs(config)) == [f"{other}_sysref"]
    lmfc = getattr(system.converter, other).multiframe_clock
    ratio = lmfc / sysrefs(config)[f"{other}_sysref"]
    assert ratio == pytest.approx(round(ratio))


def test_an_mxfe_without_any_sysref():
    config = mxfe(adc="none", dac="none").solve()
    assert sysrefs(config) == {}
    assert {"jesd_adc", "jesd_dac"} <= set(config)


@pytest.mark.parametrize("option", ["direct", "external"])
def test_an_ad9084_link_keeps_the_place_of_sysref(option):
    # The system reads the clocks of a part by position
    part = adijif.ad9084_rx()
    part._clocking_option = option
    part.sysref_source = "none"
    clocks = part.get_required_clocks()
    assert len(clocks) == 2
    assert clocks[1] is None
    assert part.config == {}


@pytest.mark.parametrize("none", [("adc",), ("dac",), ("adc", "dac")])
def test_the_ad9084_with_both_links_keeps_the_places(none):
    part = adijif.ad9084(model=CpoModel())
    part.clocking_option = "direct"
    for link in none:
        getattr(part, link).sysref_source = "none"
    adc, dac = part.get_required_clocks()[1:]
    assert (adc is None) == ("adc" in none)
    assert (dac is None) == ("dac" in none)


# -- the AD9371, whose links share one SYSREF -------------------------------


@pytest.mark.parametrize(
    "none", [("obs",), ("adc", "dac"), ("adc", "obs", "dac")]
)
def test_the_shared_sysref_goes_to_the_links_that_take_it(none):
    config = build("ad9371", **dict.fromkeys(none, "none")).solve()
    left = [x for x in ("adc", "obs", "dac") if x not in none]
    assert list(sysrefs(config)) == [f"{link}_sysref" for link in left]
    assert len(set(sysrefs(config).values())) == (1 if left else 0)
    assert {"jesd_adc", "jesd_obs", "jesd_dac"} <= set(config)
    # Without a SYSREF to make, the generator of the AD9528 is not in use
    assert ("k" in config["clock"]) == bool(left)


def common_sysrefs(monkeypatch, observation=5.12e6, **sources):
    """SYSREF rates the AD9371 offers.

    The LMFC is 3.84 MHz, except on the observation link.
    """
    offered = []
    part = adijif.ad9371(model=CpoModel())
    for link in (part.adc, part.obs, part.dac):
        monkeypatch.setattr(type(link), "multiframe_clock", 3.84e6)
    monkeypatch.setattr(type(part.obs), "multiframe_clock", observation)
    for link, source in sources.items():
        getattr(part, link).sysref_source = source
    convert = part._convert_input

    def spy(values, name=None, **kwargs):
        if name == "shared_sysref":
            offered.append(list(values))
        return convert(values, name=name, **kwargs)

    monkeypatch.setattr(part, "_convert_input", spy)
    part.get_required_clocks()
    return offered[0] if offered else None


def test_the_lmfc_of_a_link_without_sysref_does_not_limit_the_others(
    monkeypatch,
):
    # gcd(3.84 MHz, 5.12 MHz) = 1.28 MHz, a third of the lower one
    assert common_sysrefs(monkeypatch)[:2] == [1_280_000, 640_000]
    assert common_sysrefs(monkeypatch, obs="none")[:2] == [3_840_000, 1_920_000]
    only = common_sysrefs(monkeypatch, adc="none", dac="none")
    assert only[:2] == [5_120_000, 2_560_000]
    assert (
        common_sysrefs(monkeypatch, adc="none", obs="none", dac="none") is None
    )


def test_a_link_no_common_sysref_fits_can_go_without(monkeypatch):
    # gcd(3.84 MHz, 5 MHz) = 40 kHz is 3.84 MHz / 96, past the 64 tried
    with pytest.raises(ValueError, match="No common AD9371 SYSREF"):
        common_sysrefs(monkeypatch, observation=5e6)
    assert common_sysrefs(monkeypatch, observation=5e6, obs="none")


# -- the ADRV9042 -----------------------------------------------------------


def adrv9042(**sources):
    """ADRV9042 with a receive and a transmit link, LMFC 1.92 MHz each."""
    system = build("adrv9042", "hmc7044", 122_880_000)
    system.converter.reference_clock = 245_760_000
    for link, source in sources.items():
        getattr(system.converter, link).sysref_source = source
    return system


def test_the_adrv9042_with_one_link_and_with_none():
    config = adrv9042(deframer0="none").solve()
    ((name, rate),) = sysrefs(config).items()
    assert name == "framer0_sysref"
    assert config["converter"]["sysref"] == rate

    system = adrv9042(framer0="none", deframer0="none")
    config = system.solve()
    assert sysrefs(config) == {}
    assert "sysref" not in config["converter"]
    assert set(config["converter"]["links"]) == {"framer0", "deframer0"}
    assert system.converter.sysref_candidates() == []


def test_the_adrv9042_has_one_sysref():
    # The clock chip cannot follow a counter in the FPGA
    system = adrv9042(framer0="fabric")
    with pytest.raises(
        ValueError,
        match="ADRV9042 has one SYSREF.*'fabric' for framer0 and 'clock' for "
        "deframer0",
    ):
        system.solve()
    for link in ("framer0", "deframer0"):
        getattr(system.converter, link).sysref_source = "fabric"
    config = system.solve()
    rates = {
        config[f"fpga_{link}"]["sysref_rate"]
        for link in ("framer0", "deframer0")
    }
    assert len(rates) == 1


def test_a_single_adrv9042_link_without_sysref():
    system = build("adrv9042_rx", "hmc7044", 122_880_000)
    system.converter.reference_clock = 245_760_000
    system.converter.sysref_source = "none"
    config = system.solve()
    assert sysrefs(config) == {}
    assert "sysref" not in config["converter_ADRV9042_RX"]


def test_the_adrv9042_still_checks_its_reference():
    part = adijif.adrv9042_rx()
    part.sysref_source = "none"
    with pytest.raises(ValueError, match="reference_clock"):
        part.get_required_clocks()


# -- the clock chip and the SYSREF PLL --------------------------------------


def test_the_sysref_generator_rests_unless_its_rate_is_set():
    system = build("adrv9009", adc="none", dac="none")
    clock = system.solve()["clock"]
    assert "k" not in clock and "sysref" not in clock
    # 122.88 MHz / 2 / 128 = 480 kHz, for an output only the board has
    system.clock.sysref = 480e3
    config = system.solve()
    assert (config["clock"]["k"], config["clock"]["sysref"]) == (128, 480e3)
    assert sysrefs(config) == {}


@pytest.mark.parametrize("none, other", [("adc", "dac"), ("dac", "adc")])
def test_a_sysref_pll_serves_the_link_that_is_left(none, other):
    system = mxfe(**{none: "none"})
    system.add_pll_sysref("adf4030", 100e6, system.converter, system.fpga)
    config = system.solve()
    pll = config["clock_ext_pll_sysref_adf4030"]
    assert list(pll["output_clocks"]) == [f"{other}_sysref"]
    lmfc = getattr(system.converter, other).multiframe_clock
    # The equation is on this link; the other one has no request to follow
    ratio = lmfc / pll["output_clocks"][f"{other}_sysref"]["rate"]
    assert ratio == pytest.approx(round(ratio), rel=1e-6)


def test_a_sysref_pll_without_a_link_to_serve_is_refused():
    system = ad9680("none")
    system.add_pll_sysref("adf4030", 125e6, system.converter, system.fpga)
    with pytest.raises(ValueError, match="'none' for AD9680") as error:
        system.solve()
    assert "adf4030 has no clock to make" in str(error.value)
    system.converter.sysref_source = "clock"
    assert list(sysrefs(system.solve())) == ["AD9680_sysref"]


# -- a change after a solve -------------------------------------------------


def test_a_changed_source_builds_the_model_again():
    system = build("adrv9009")
    assert list(sysrefs(system.solve())) == ["adc_sysref", "dac_sysref"]
    model = system.model
    system.converter.adc.sysref_source = "none"
    assert list(sysrefs(system.solve())) == ["dac_sysref"]
    assert system.model is not model
    system.converter.adc.sysref_source = "clock"
    assert list(sysrefs(system.solve())) == ["adc_sysref", "dac_sysref"]
    model = system.model
    system.converter.adc.sysref_source = "clock"
    system.solve()
    assert system.model is model


def test_the_clock_constraints_move_to_the_new_model():
    system = ad9680("clock")
    system.solve({"AD9680_fpga_ref_clk": 250e6})
    system.converter.sysref_source = "none"
    outputs = system.solve()["clock"]["output_clocks"]
    assert outputs["zcu102_AD9680_ref_clk"]["rate"] == 250e6


def test_a_constraint_on_the_sysref_that_is_gone_is_reported():
    system = ad9680("clock")
    system.solve({"AD9680_sysref": 31.25e6})
    system.converter.sysref_source = "none"
    with pytest.raises(KeyError, match="'AD9680_sysref', which this system no"):
        system.solve()
    system.clear_clock_constraints()
    assert sysrefs(system.solve()) == {}


def test_do_solve_refuses_the_old_model():
    system = build("adrv9009")
    system.initialize()
    system.converter.dac.sysref_source = "none"
    with pytest.raises(
        RuntimeError, match=r"Link setting .* dac\.sysref_source"
    ):
        system.do_solve()
    system.initialize()
    assert list(sysrefs(system.do_solve())) == ["adc_sysref"]


# -- GEKKO ------------------------------------------------------------------


@pytest.mark.parametrize(
    "part",
    [
        "ad9680",
        "ad9695",
        "ad9144",
        "ad9154",
        "ad9172",
        "ad9084_rx",
        "adrv9009_rx",
        "adrv9371_rx",
        "ad9371_rx",
    ],
)
def test_no_sysref_variable_is_in_a_gekko_model(part):
    # Creating a variable or an SOS1 puts it into a GEKKO model, used or not
    skip_solver("gekko")

    def required(source):
        link = getattr(adijif, part)(solver="gekko")
        link._clocking_option = "direct"
        link.sysref_source = source
        clocks = link.get_required_clocks()
        size = len(link.model._variables) + len(link.model._intermediates)
        return clocks, size, link

    with_sysref, more, _ = required("clock")
    without, less, link = required("none")
    assert with_sysref[1] is not None
    assert without[1] is None
    assert less < more
    assert not [x for x in link.config if "sysref" in x]
    assert not [x for x in link._objectives if "sysref" in str(x.name)]


def test_gekko_solves_the_clocks_of_a_subclass_0_link():
    # A system with a Xilinx FPGA has no GEKKO model; chip and link have
    skip_solver("gekko")
    link = adijif.ad9680(solver="gekko")
    link.sample_clock = 1e9
    link.sysref_source = "none"
    clock = adijif.hmc7044(solver="gekko", model=link.model)
    clocks = [rate for rate in link.get_required_clocks() if rate is not None]
    assert clocks == [1e9]
    clock.set_requested_clocks(125e6, clocks, ["ADC"])
    clock.solve()
    assert clock.get_config()["output_clocks"]["ADC"]["rate"] == 1e9


# -- what reads the solution ------------------------------------------------


def test_the_search_without_a_solver_takes_no_sysref():
    system = adijif.system("ad9680", "ad9523_1", "xilinx", 125e6)
    part = system.converter
    part.sample_clock = 1e9
    part.decimation = 1
    system.sysref_max_div = 8  # only a quarter of the LMFC is looked for
    with pytest.raises(Exception, match="No possible sysref"):
        system._determine_sysref([1e9])
    part.sysref_source = "none"
    assert system._determine_sysref([1e9]) is None


@pytest.fixture
def connections(monkeypatch):
    """Every connection drawn, as (from, to, kind)."""
    seen = []

    def spy_on(kind):
        add = kind.add_connection

        def spy(self, connection):
            ends = connection["from"].name, connection["to"].name
            seen.append((*ends, connection.get("type")))
            return add(self, connection)

        monkeypatch.setattr(kind, "add_connection", spy)

    spy_on(Node)
    spy_on(Layout)
    return seen


@pytest.mark.parametrize(
    "part, vcxo, jesd",
    [
        ("ad9680", 125e6, "JESD204 Framer"),
        ("ad9144", 125e6, "JESD204 Deframer"),
        ("adrv9009_rx", 122.88e6, "JESD204 Framer"),
        ("adrv9009_tx", 122.88e6, "JESD204 Deframer"),
    ],
)
def test_a_system_without_sysref_is_drawn_without_it(
    connections, part, vcxo, jesd
):
    system = build(part, "hmc7044", vcxo)
    assert system.draw(system.solve())
    assert any("SYSREF" in str(x).upper() for x in connections)
    connections.clear()
    system.converter.sysref_source = "none"
    assert system.draw(system.solve())
    assert connections
    assert not [x for x in connections if "SYSREF" in str(x).upper()]
    assert any(jesd in connection for connection in connections)


@pytest.mark.parametrize(
    "part",
    [
        "ad9081_rx",
        "ad9081_tx",
        "ad9209_rx",
        "ad9084_rx",
        "ad9144",
        "ad9154",
        "ad9172",
        "ad9680",
        "ad9695",
        "adrv9009_rx",
        "adrv9009_tx",
        "adrv9042_rx",
        "adrv9042_tx",
    ],
)
def test_a_converter_without_sysref_is_drawn_alone(connections, part):
    device = getattr(adijif, part)()
    device.sysref_source = "none"
    device._last_config = {"clocking_option": "direct"}  # as after a solve
    if part == "ad9172":
        # Draws the setting, and an on-chip PLL with its dividers only
        device.clocking_option = "direct"
    name = device.name
    clocks = {f"{name}_ref_clk": 1e9, f"{name.lower()}_ref_clk": 1e9}
    clocks["AD9084_ref_clk"] = 1e9  # the AD9084 parts look for this one
    assert device.draw(clocks)
    assert connections
    assert not [x for x in connections if "SYSREF" in str(x).upper()]


def test_the_export_has_no_sysref_requirement():
    system = ad9680("none")
    contract = JifDtContract.from_system_solution(system, system.solve())
    roles = [x["role"] for x in contract.to_dict()["clock_requirements"]]
    assert roles
    assert not [role for role in roles if "sysref" in role]


def test_the_checks_after_a_solve_pass_a_link_without_sysref():
    system = build("adrv9009", adc="none")
    config = system.solve()
    system.verify_solution(config)
    # They still see the SYSREF of the other link, LMFC 3.84 MHz
    config["clock"]["output_clocks"]["dac_sysref"]["rate"] = 3.7e6
    with pytest.raises(SolutionVerificationError, match="dac_sysref"):
        system.verify_solution(config)
