"""Building, pinning, overriding and checking presets."""

import dataclasses
import warnings

import pytest

import adijif
from adijif import boards
from adijif.boards import registry, roles
from adijif.boards.types import (
    BoardSpec,
    ClockNode,
    ConverterSlot,
    Deviation,
    KuiperEntry,
    LinkSetup,
    Reference,
    RefLink,
    RefOut,
    Val,
    Variant,
)

from ..common import skip_solver

SOLVER = "CPLEX"


@pytest.fixture(autouse=True)
def _solver():
    skip_solver(SOLVER)


def _daq2_with(carrier="zcu102", design=None, reference=None):
    """daq2 with a changed design or reference, outside the registry."""
    preset = boards.get_preset("daq2", carrier)
    spec, entry = preset.board, preset.entry
    if design is not None:
        variant = dataclasses.replace(preset.design, **design)
        spec = dataclasses.replace(spec, carriers={carrier: (variant,)})
    if reference is not None:
        changed = dataclasses.replace(entry.reference, **reference)
        entry = dataclasses.replace(entry, reference=changed)
    return registry.make_preset(spec, carrier, "default", entry, "daq")


# --- what build() returns ---------------------------------------------


def test_build_returns_a_plain_system():
    system = boards.build("daq2", "zcu102")
    assert type(system) is adijif.system
    board = system.board
    assert board.preset == boards.get_preset("daq2", "zcu102")
    assert board.pin == "reference"
    assert list(board.links) == ["rx", "tx"]
    assert board.links["rx"].link is system.converter[0]
    assert board.links["tx"].link is system.converter[1]
    assert board.links["rx"].prefix == "AD9680"
    assert "AD9680_sysref" in board.clocks
    # A system as any other: it solves with the public method
    config = system.solve()
    assert config["clock"]["output_clocks"]["AD9680_sysref"]["divider"] == 128


def test_build_applies_the_design():
    system = boards.build("daq2", "zcu102", pin="topology")
    adc, dac = system.converter
    assert (adc.M, adc.L, adc.F, adc.S, adc.Np) == (2, 4, 1, 1, 16)
    assert (adc.K, adc.N, adc.CS, adc.HD) == (32, 14, 2, 1)
    assert (dac.M, dac.L, dac.F, dac.S, dac.Np) == (2, 4, 1, 1, 16)
    assert (dac.K, dac.N, dac.HD) == (32, 16, 1)
    assert adc.sample_clock == 1e9 and dac.sample_clock == 1e9
    assert system.vcxo == 125e6
    assert type(system.clock).__name__ == "ad9523_1"
    assert system.fpga.transceiver_type == "GTHE4"


def test_pin_levels_differ_in_what_is_fixed():
    pinned = boards.build("daq2", "zcu102", pin="reference")
    free = boards.build("daq2", "zcu102", pin="topology")
    assert pinned.fpga.ref_clock_constraint == "Unconstrained"
    assert free.fpga.ref_clock_constraint != "Unconstrained"
    assert pinned.fpga.qpll_clkout_rate == 2
    assert pinned.clock.m1 == 3 and pinned.clock.n2 == 24
    assert free.clock.n2 != 24
    assert pinned.fpga.out_clk_select and not isinstance(
        free.fpga.out_clk_select, dict
    )


def test_unknown_pin_lists_the_choices():
    with pytest.raises(ValueError, match="Choices: reference, topology"):
        boards.build("daq2", "zcu102", pin="strict")


def test_solve_returns_the_solution_with_its_report():
    solution = boards.solve("daq2", "zc706")
    assert type(solution.system) is adijif.system
    assert solution.config["fpga_AD9680"]["type"] == "qpll"
    assert solution.upstream == {}
    row = solution.report.row("outputs.ADC_SYSREF.rx.sysref.rate_hz")
    assert (row.expected, row.actual, row.source, row.verdict) == (
        7812500.0,
        7812500.0,
        "dt",
        "match",
    )
    assert solution.report.row("clock.vco").verdict == "reported"
    again = boards.check(solution.system, solution.config)
    assert again == solution.report


def test_check_needs_a_built_system():
    system = adijif.system("ad9680", "ad9523_1", "xilinx", 125e6)
    with pytest.raises(ValueError, match="adijif.boards.build"):
        boards.check(system, {})


# --- the reference is enforced ------------------------------------------


def test_mismatch_on_an_asserted_value_raises():
    reference = boards.reference("daq2", "zcu102")
    clock = dict(reference.clock)
    clock["n2"] = dataclasses.replace(clock["n2"], value=25)
    preset = _daq2_with(reference={"clock": clock})
    with pytest.raises(boards.ReferenceMismatch) as info:
        boards.solve_preset(preset)
    error = info.value
    assert error.name == "daq2/zcu102/default"
    assert [row.path for row in error.rows] == ["clock.n2"]
    row = error.rows[0]
    assert (row.expected, row.actual, row.source) == (25, 24, "runtime")
    for text in ("clock.n2", "25", "24", "runtime"):
        assert text in str(error)
    assert error.report.row("clock.m1").verdict == "match"


def test_mismatch_on_a_derived_value_is_only_reported():
    reference = boards.reference("daq2", "zcu102")
    clock = dict(reference.clock)
    clock["vco"] = Val(2.95e9, "derived")
    preset = _daq2_with(reference={"clock": clock})
    solution = boards.solve_preset(preset)
    row = solution.report.row("clock.vco")
    assert (row.verdict, row.actual) == ("reported", 3e9)


def test_a_wrong_framing_value_raises_at_either_pin():
    reference = boards.reference("daq2", "zcu102")
    links = list(reference.links)
    jesd = dict(links[1].jesd)
    jesd["K"] = dataclasses.replace(jesd["K"], value=16)
    links[1] = dataclasses.replace(links[1], jesd=jesd)
    preset = _daq2_with(reference={"links": tuple(links)})
    for pin in ("reference", "topology"):
        with pytest.raises(boards.ReferenceMismatch) as info:
            boards.solve_preset(preset, pin=pin)
        assert [row.path for row in info.value.rows] == ["tx.jesd.K"]


def test_a_free_solve_may_choose_another_clock_tree():
    solution = boards.solve("daq2", "zcu102", pin="topology")
    verdicts = {row.path: row.verdict for row in solution.report.rows}
    assert solution.report.ok
    assert "differs" in verdicts.values()
    assert verdicts["rx.lane_rate_hz"] == "match"
    assert verdicts["rx.jesd.K"] == "match"


def test_reference_pins_the_asserted_output_rates():
    # 31.25 MHz, the LMFC itself, is a legal SYSREF too. When the reference
    # says so, the pinned solve has to come out there.
    reference = boards.reference("daq2", "zcu102")
    outputs = []
    for output in reference.outputs:
        if output.label in ("ADC_SYSREF", "DAC_SYSREF"):
            output = dataclasses.replace(
                output,
                rate_hz=Val(31250000.0, "dt", cite="test"),
                divider=Val(32, "dt", cite="test"),
            )
        outputs.append(output)
    preset = _daq2_with(reference={"outputs": tuple(outputs)})
    solution = boards.solve_preset(preset)
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["AD9680_sysref"] == {"rate": 31250000.0, "divider": 32}
    assert clocks["AD9144_sysref"] == {"rate": 31250000.0, "divider": 32}


# --- overrides ------------------------------------------------------------


def test_override_keys_are_a_closed_set():
    for key in ("vcxo_hz", "rx.rate", "orx.sample_rate", "clock", "pll.x.n"):
        with pytest.raises(ValueError) as info:
            boards.build("daq2", "zcu102", pin="topology", overrides={key: 1})
        assert key in str(info.value)
    with pytest.raises(ValueError, match="Forms: vcxo, <link>.sample_rate"):
        boards.build("daq2", "zcu102", overrides={"nope": 1})
    with pytest.raises(ValueError, match="unknown name 'Q'"):
        boards.build("daq2", "zcu102", overrides={"rx.jesd": {"Q": 1}})
    assert "<link>.xcvr_pll" in boards.OVERRIDE_KEYS


@pytest.mark.parametrize(
    "overrides",
    [
        {"vcxo": 100e6},
        {"rx.sample_rate": 500e6},
        {"rx.jesd": {"L": 2}},
        {"tx.xcvr_pll": "XCVR_CPLL"},
        {"rx.out_clk": "XCVR_REFCLK"},
        {"clock.m1": 4},
        {"fpga.qpll_clkout_rate": 1},
    ],
)
def test_override_that_contradicts_a_pin_raises(overrides):
    with pytest.raises(ValueError, match="contradicts the pin") as info:
        boards.build("daq2", "zcu102", pin="reference", overrides=overrides)
    assert "pin='topology'" in str(info.value)


def test_override_that_repeats_a_pin_is_accepted():
    overrides = {
        "vcxo": 125e6,
        "rx.sample_rate": 1e9,
        "rx.jesd": {"L": 4, "M": 2},
        "tx.xcvr_pll": "XCVR_QPLL0",
        "clock.m1": 3,
    }
    system = boards.build("daq2", "zcu102", overrides=overrides)
    assert system.board.overrides == overrides
    assert boards.check(system, system.solve()).ok


def test_override_applies_under_topology():
    overrides = {"tx.xcvr_pll": "XCVR_CPLL", "clock.m1": 3}
    solution = boards.solve(
        "daq2", "zcu102", pin="topology", overrides=overrides
    )
    assert solution.config["fpga_AD9144"]["type"] == "cpll"
    assert solution.config["clock"]["m1"] == 3
    assert solution.report.row("tx.xcvr_pll").verdict == "differs"


def test_override_of_rate_and_framing_under_topology():
    overrides = {
        "rx.sample_rate": 500e6,
        "rx.jesd": {"L": 2, "M": 2, "F": 2, "HD": 0},
    }
    system = boards.build("daq2", "zcu102", pin="topology", overrides=overrides)
    adc = system.converter[0]
    assert adc.sample_clock == 500e6
    assert (adc.L, adc.F) == (2, 2)


def test_override_of_an_attribute_the_model_lacks():
    with pytest.raises(ValueError, match="no public attribute 'm9'"):
        boards.build(
            "daq2", "zcu102", pin="topology", overrides={"clock.m9": 1}
        )
    with pytest.raises(ValueError, match="no public attribute '_m1'"):
        boards.build(
            "daq2", "zcu102", pin="topology", overrides={"clock._m1": 1}
        )


def test_out_clk_for_one_link_only_is_refused():
    with pytest.raises(ValueError, match="for every link or for none"):
        boards.build(
            "daq2",
            "zcu102",
            pin="topology",
            overrides={"rx.out_clk": "XCVR_REFCLK"},
        )


# --- design features ------------------------------------------------------


def test_blocked_preset_is_not_built():
    with pytest.raises(boards.BoardNotBuildable) as info:
        boards.build("daq2", "zcu102", "m4_l4")
    assert info.value.name == "daq2/zcu102/m4_l4"
    assert any("250 MSPS" in text for text in info.value.blockers)
    with pytest.raises(NotImplementedError):
        boards.solve("daq3", "zcu102")


def test_configure_hook_and_deviations():
    calls = []

    def configure(system, preset):
        calls.append((type(system).__name__, preset.name))
        system.converter[0].K = 24

    deviation = Deviation("clock.m1", 5, "test")
    preset = _daq2_with(
        design={"configure": configure, "deviations": (deviation,)}
    )
    system = boards.build_preset(preset, pin="topology")
    assert calls == [("system", "daq2/zcu102/default")]
    assert system.converter[0].K == 24
    assert system.clock.m1 == 5
    bad = _daq2_with(design={"deviations": (Deviation("vcxo", 1, "no"),)})
    with pytest.raises(ValueError, match="not clock.<attr>"):
        boards.build_preset(bad, pin="topology")


def test_capability_a_design_requires():
    preset = _daq2_with(
        design={"requires": ("adijif.system:system.no_such_method",)}
    )
    assert preset.status == "blocked"
    assert any("no_such_method" in text for text in preset.blockers)
    preset = _daq2_with(design={"requires": ("adijif.system:system.solve",)})
    assert preset.status == "ready"


def test_subclass_0_is_refused_until_the_model_has_it():
    design = boards.get_preset("daq2", "zcu102").design
    links = (dataclasses.replace(design.links[0], subclass=0), design.links[1])
    preset = _daq2_with(design={"links": links})
    with pytest.raises(boards.BoardNotBuildable, match="subclass 0"):
        boards.build_preset(preset, pin="topology")


def test_provisional_carrier_warns():
    preset = dataclasses.replace(
        boards.get_preset("daq2", "zcu102"), provisional=True
    )
    with pytest.warns(UserWarning, match="provisional"):
        boards.build_preset(preset)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        boards.build("daq2", "zcu102")


# --- roles ----------------------------------------------------------------


def test_roles_resolve_to_bundle_keys():
    system = boards.build("daq2", "zcu102")
    assert roles.clock_key("adc.device-clock", system) == "AD9680_ref_clk"
    assert roles.clock_key("rx.sysref", system) == "AD9680_sysref"
    assert roles.clock_key("tx.fpga-ref", system) == "AD9144_fpga_ref_clk"
    assert roles.clock_key("tx.fpga-link", system) == "AD9144_fpga_device_clk"
    assert set(roles.model_roles(system)) == {
        "adc.device-clock",
        "dac.device-clock",
        "rx.sysref",
        "rx.fpga-ref",
        "rx.fpga-link",
        "tx.sysref",
        "tx.fpga-ref",
        "tx.fpga-link",
    }
    with pytest.raises(roles.RoleNotModelled):
        roles.clock_key("rx.fpga-sysref", system)
    with pytest.raises(ValueError, match="Choices: rx, tx"):
        roles.clock_key("orx.sysref", system)
    with pytest.raises(ValueError, match="kind one of"):
        roles.clock_key("rx.clock", system)
    with pytest.raises(ValueError, match="names no PLL"):
        roles.clock_key("lo.ref", system)


def test_link_object_of_a_part():
    # The object that carries the JESD settings of a link, found through
    # the public list of a part's links
    mxfe = adijif.ad9081()
    assert mxfe.nested_links == ["adc", "dac"]
    assert adijif.ad9371().nested_links == ["adc", "obs", "dac"]
    assert adijif.ad9680().nested_links == []
    assert roles.link_object(mxfe, "dac") is mxfe.dac
    adc = adijif.ad9680()
    assert roles.link_object(adc, "") is adc
    with pytest.raises(ValueError, match="Set path to one of: adc, dac"):
        roles.link_object(mxfe, "")
    with pytest.raises(ValueError, match="Choices: adc, dac"):
        roles.link_object(mxfe, "orx")
    with pytest.raises(ValueError, match="Choices: none"):
        roles.link_object(adc, "adc")


def test_transceiver_pll_names():
    for name in ("XCVR_QPLL", "xcvr_qpll0", "QPLL", "qpll0"):
        assert roles.normalize_xcvr_pll(name) == "XCVR_QPLL0"
    assert roles.normalize_xcvr_pll("XCVR_CPLL") == "XCVR_CPLL"
    assert roles.normalize_xcvr_pll("qpll1") == "XCVR_QPLL1"
    with pytest.raises(ValueError, match="Choices"):
        roles.normalize_xcvr_pll("XCVR_LCPLL")


# --- a converter that holds its links in parts, shared outputs, and an
# --- upstream clock chip. Not a board of the release: no value here is a
# --- claim about hardware.

_FRAMING = {
    "jesd_class": "jesd204b", "M": 8, "L": 4, "F": 4, "S": 1, "Np": 16, "K": 32, "sample_rate_hz": 250e6
}  # fmt: skip

_BENCH = BoardSpec(
    name="bench_mxfe",
    title="Synthetic AD9081 bench",
    converters=(
        ConverterSlot(
            "mxfe", "ad9081", attrs={"clocking_option": "integrated_pll"}
        ),
    ),
    clock=ClockNode("hmc7044", "hmc7044", vcxo_hz=100e6),
    upstream=(
        ClockNode(
            "ext",
            "hmc7044",
            vcxo_hz=122.88e6,
            outputs={"som_ref": 122.88e6, "aux": 30.72e6},
        ),
    ),
    carriers={
        "zcu102": (
            Variant(
                "default",
                links=(
                    LinkSetup(
                        "rx",
                        "mxfe",
                        "adc",
                        datapath={
                            "cddc_decimations": [4, 4, 4, 4],
                            "fddc_decimations": [4] * 8,
                            "fddc_enabled": [True] * 8,
                        },
                        xcvr_pll="XCVR_QPLL",
                        out_clk="XCVR_REFCLK",
                        **_FRAMING,
                    ),
                    LinkSetup(
                        "tx",
                        "mxfe",
                        "dac",
                        datapath={
                            "cduc_interpolation": 8,
                            "fduc_interpolation": 6,
                            "fduc_enabled": [True] * 8,
                        },
                        xcvr_pll="XCVR_QPLL1",
                        out_clk="XCVR_REFCLK",
                        **_FRAMING,
                    ),
                ),
                shared=(
                    ("rx.sysref", "tx.sysref"),
                    ("rx.fpga-ref", "tx.fpga-ref"),
                ),
            ),
        )
    },
)


def _bench_reference():
    def jesd():
        values = {"M": 8, "L": 4, "F": 4, "S": 1, "Np": 16, "K": 32}
        found = {key: Val(v, "dt", cite="test") for key, v in values.items()}
        found["subclass"] = Val(1, "dt", cite="test")
        found["jesd_class"] = Val("jesd204b", "hdl", cite="test")
        return found

    def link(name, pll):
        return RefLink(
            name,
            jesd=jesd(),
            sample_rate_hz=Val(250e6, "dt", cite="test"),
            lane_rate_hz=Val(10e9, "hdl", cite="test"),
            xcvr_pll=Val(pll, "dt", cite="test"),
            out_clk=Val("XCVR_REFCLK", "dt", cite="test"),
        )

    return Reference(
        links=(link("rx", "XCVR_QPLL"), link("tx", "XCVR_QPLL1")),
        outputs=(
            RefOut(
                "DEV_REFCLK",
                2,
                ("mxfe.device-clock",),
                Val(500e6, "dt", cite="test"),
            ),
            RefOut(
                "FPGA_REFCLK",
                8,
                ("rx.fpga-ref", "tx.fpga-ref"),
                Val(250e6, "dt", cite="test"),
            ),
            RefOut(
                "SYSREF",
                3,
                ("rx.sysref", "tx.sysref"),
                Val(1953125.0, "runtime", cite="test"),
            ),
        ),
        model_only=("rx.fpga-link", "tx.fpga-link"),
    )


def _bench(reference=False):
    entry = None
    if reference:
        entry = KuiperEntry(
            "test", "zynqmp", "bench", "zcu102", "bench", "bench_mxfe",
            "zcu102", "default", _bench_reference(),
        )  # fmt: skip
    return registry.make_preset(_BENCH, "zcu102", "default", entry)


def test_nested_converter_free_solve_with_shared_outputs():
    preset = _bench()
    assert preset.status == "ready"
    solution = boards.solve_preset(preset, pin="topology")
    system = solution.system
    assert system.board.links["rx"].link is system.converter.adc
    assert system.board.links["tx"].prefix == "dac"
    adc = system.converter.adc
    assert list(adc.datapath.cddc_decimations) == [4, 4, 4, 4]
    assert solution.config["jesd_adc"]["jesd_mode"] == "10.0"
    assert solution.config["jesd_dac"]["jesd_mode"] == "9"
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["adc_sysref"] == clocks["dac_sysref"]
    assert clocks["zcu102_adc_ref_clk"] == clocks["zcu102_dac_ref_clk"]
    # No reference: nothing to compare
    assert solution.report.rows == () and solution.report.ok


def test_nested_converter_pinned_to_a_reference():
    solution = boards.solve_preset(_bench(reference=True), pin="reference")
    report = solution.report
    assert report.ok
    assert {row.verdict for row in report.rows} == {"match"}
    clocks = solution.config["clock"]["output_clocks"]
    assert clocks["AD9081_ref_clk"]["rate"] == 500e6
    assert clocks["adc_sysref"]["rate"] == 1953125.0
    assert clocks["dac_sysref"]["rate"] == 1953125.0
    assert clocks["zcu102_adc_ref_clk"]["rate"] == 250e6
    assert solution.config["fpga_adc"]["sys_clk_select"] == "XCVR_QPLL0"
    assert solution.config["fpga_dac"]["sys_clk_select"] == "XCVR_QPLL1"
    assert solution.config["fpga_dac"]["out_clk_select"] == "XCVR_REFCLK"
    assert report.row("outputs.SYSREF.tx.sysref.rate_hz").actual == 1953125.0
    assert report.row("rx.jesd.M").actual == 8


def test_upstream_clock_chips_are_solved_on_their_own():
    solution = boards.solve_preset(_bench(), pin="topology")
    assert set(solution.upstream) == {"ext"}
    outputs = solution.upstream["ext"]["output_clocks"]
    assert outputs["som_ref"]["rate"] == 122.88e6
    assert outputs["aux"]["rate"] == 30.72e6
    bad = dataclasses.replace(
        _BENCH, upstream=(ClockNode("ext", "hmc7044", vcxo_hz=100e6),)
    )
    preset = registry.make_preset(bad, "zcu102", "default")
    with pytest.raises(ValueError, match="needs vcxo_hz and outputs"):
        boards.solve_preset(preset, pin="topology")


def test_link_errors_name_the_choices():
    variant = _BENCH.carriers["zcu102"][0]
    rx = variant.links[0]
    for change, text in (
        ({"path": ""}, "Set path to one of: adc, dac"),
        ({"path": "orx"}, "Choices: adc, dac"),
        ({"slot": "trx"}, "Choices: mxfe"),
    ):
        links = (dataclasses.replace(rx, **change), variant.links[1])
        spec = dataclasses.replace(
            _BENCH,
            carriers={"zcu102": (dataclasses.replace(variant, links=links),)},
        )
        preset = registry.make_preset(spec, "zcu102", "default")
        with pytest.raises(ValueError, match=text):
            boards.build_preset(preset, pin="topology")
