"""An entry is ready only when what it states was compared.

``gaps`` finds, without a solver, what a reference leaves out or states
without a counterpart. A preset with one is ``partial``, and the static
test of the references wants each declared in ``not_modelled``. The cases
here are entries that were ``ready`` and passed every test while the model
solved another board.
"""

import dataclasses

import pytest

from adijif import boards
from adijif.boards import registry
from adijif.boards.reference import gaps, stale
from adijif.boards.types import ClockNode, RefOut, Val

from ..common import skip_solver
from . import synthetic
from . import test_reference_static as static

SOLVER = "CPLEX"
DAQ2 = "zynqmp-zcu102-rev10-fmcdaq2"
REASON = "adijif makes this clock on another chip"


def dt(value):
    return Val(value, "dt", cite="synthetic.dts:1")


def daq2(design=None, **reference):
    """daq2 on zcu102 with fields of its reference or design replaced."""
    preset = boards.from_kuiper(DAQ2)
    spec = preset.board
    if design:
        variant = dataclasses.replace(preset.design, **design)
        spec = dataclasses.replace(spec, carriers={"zcu102": (variant,)})
    changed = dataclasses.replace(preset.reference, **reference)
    entry = dataclasses.replace(preset.entry, reference=changed)
    return registry.make_preset(spec, "zcu102", "default", entry, "daq")


def outputs(reference, **changes):
    """Outputs of a reference with some replaced, by label."""
    return tuple(
        dataclasses.replace(output, **changes.get(output.label, {}))
        for output in reference.outputs
    )


def links(reference, **changes):
    """Links of a reference, each with the same fields replaced."""
    return tuple(
        dataclasses.replace(link, **changes) for link in reference.links
    )


REF = boards.from_kuiper(DAQ2).reference
TRX = synthetic.BENCH_TRX_REFERENCE
MXFE = synthetic.BENCH_MXFE_REFERENCE


def without(link, key):
    """A link of a reference that does not state one JESD parameter."""
    jesd = {name: value for name, value in link.jesd.items() if name != key}
    return dataclasses.replace(link, jesd=jesd)


def derived(value):
    return Val(value.value, "derived")


@pytest.mark.parametrize("name", ["bench_mxfe", "bench_pll", "bench_trx", DAQ2])
def test_a_whole_reference_has_no_gap(name):
    preset = synthetic.PRESETS.get(name) or boards.from_kuiper(name)
    assert gaps(preset) == {}
    assert preset.status == "ready"


def test_a_preset_without_a_reference_has_no_gap():
    preset = synthetic.bench_mxfe()
    assert gaps(preset) == {}
    assert preset.status == "ready"


def hollow():
    """Only the framing is stated, and none of it asserted."""
    found = tuple(
        dataclasses.replace(
            link,
            jesd={key: derived(value) for key, value in link.jesd.items()},
            sample_rate_hz=derived(link.sample_rate_hz),
            lane_rate_hz=derived(link.lane_rate_hz),
            xcvr_pll=None,
            out_clk=None,
            fpga={},
        )
        for link in REF.links
    )
    everything = (
        "adc.device-clock",
        "dac.device-clock",
        *(f"{n}.{k}" for n in ("rx", "tx") for k in KINDS),
    )
    return daq2(
        design={"sysref": None},
        links=found,
        clock={},
        outputs=(),
        model_only=everything,
        board_only=(),
        conflicts=(),
    )


def without_outputs_of_the_fpga(preset):
    """The preset with a reference that states no output of the FPGA."""
    reference = dataclasses.replace(
        preset.reference,
        outputs=tuple(
            output
            for output in preset.reference.outputs
            if output.chip != "fpga"
        ),
    )
    entry = dataclasses.replace(preset.entry, reference=reference)
    return registry.make_preset(
        preset.board, preset.carrier, preset.variant, entry
    )


KINDS = ("sysref", "fpga-ref", "fpga-link")

HOLLOW = {
    "clock.vco",
    "clock.vcxo",
    "clock.n2",
    "clock.r2",
    "roles.adc.device-clock",
    "roles.dac.device-clock",
    *(f"roles.{n}.{k}" for n in ("rx", "tx") for k in KINDS[:2]),
    *(
        f"{n}.{k}"
        for n in ("rx", "tx")
        for k in ("sample_rate_hz", "lane_rate_hz", "xcvr_pll", "out_clk")
    ),
    *(
        f"{n}.jesd.{k}"
        for n in ("rx", "tx")
        for k in "M L F S K Np N jesd_class subclass".split()
    ),
    *(f"rx.fpga.{k}" for k in ("m", "n1", "n2")),
    *(f"tx.fpga.{k}" for k in ("m", "n")),
}

ON_CHIP = tuple(f"pll_config.{key}" for key in ("r", "d", "m_vco", "n_vco"))


def _mxfe_with_converter(values):
    """The MxFE bench whose reference states these values of the part."""
    return synthetic.preset(
        synthetic.BENCH_MXFE,
        "zcu102",
        reference=dataclasses.replace(MXFE, converters={"mxfe": values}),
    )


WITHOUT_PLL = {
    "links": tuple(
        dataclasses.replace(link, xcvr_pll=None, xcvr_pll_dividers=None)
        for link in boards.from_kuiper(DAQ2).design.links
    )
}

CASES = {
    "nothing asserted": (hollow, HOLLOW),
    "a device clock listed as board_only": (
        lambda: daq2(
            outputs=outputs(
                REF, ADC_CLK={"roles": (), "rate_hz": 500e6, "divider": 2}
            ),
            board_only=(*REF.board_only, "ADC_CLK"),
            model_only=(*REF.model_only, "adc.device-clock"),
        ),
        {"roles.adc.device-clock"},
    ),
    "a SYSREF listed as board_only": (
        lambda: synthetic.preset(
            synthetic.BENCH_TRX,
            "zc706",
            reference=dataclasses.replace(
                TRX,
                outputs=outputs(TRX, DEV_SYSREF={"roles": ()}),
                board_only=(*TRX.board_only, "DEV_SYSREF"),
                model_only=(*TRX.model_only, "rx.sysref", "tx.sysref"),
            ),
        ),
        {
            "roles.rx.sysref",
            "roles.tx.sysref",
            "outputs.DEV_SYSREF.rate_hz",
            "outputs.DEV_SYSREF.divider",
        },
    ),
    "a role that is on no output and in no list": (
        lambda: daq2(outputs=outputs(REF, DAC_CLK={"roles": ()})),
        {"roles.dac.device-clock"},
    ),
    "a device clock the FPGA makes": (
        # The model makes one of 122.88 MHz whatever the board has
        lambda: without_outputs_of_the_fpga(
            synthetic.PRESETS["bench_trx_clkgen"]
        ),
        {"roles.rx.fpga-link", "roles.tx.fpga-link"},
    ),
    "the output clock of the transceivers as device clock": (
        lambda: without_outputs_of_the_fpga(
            synthetic.PRESETS["bench_trx_inside"]
        ),
        {"roles.rx.fpga-link"},
    ),
    "no VCO and no M1 rate": (
        lambda: daq2(
            clock={
                key: value
                for key, value in REF.clock.items()
                if key != "m1_out"
            }
        ),
        {
            "clock.vco",
            # Compared with the solved M1 output, which is not stated
            *(
                f"outputs.CLKD_{name}_SYSREF.{value}"
                for name in ("ADC", "DAC")
                for value in ("rate_hz", "divider")
            ),
        },
    ),
    "HD left out in silence": (
        lambda: daq2(links=(REF.links[0], without(REF.links[1], "HD"))),
        {"tx.jesd.HD"},
    ),
    "a CS the mode table has": (
        lambda: daq2(links=(REF.links[0], without(REF.links[1], "CS"))),
        {"tx.jesd.CS"},
    ),
    "PLL settings that make the same VCO rate": (
        lambda: synthetic.preset(
            synthetic.BENCH_MXFE,
            "zcu102",
            reference=dataclasses.replace(
                MXFE, clock={key: MXFE.clock[key] for key in ("vcxo", "vco")}
            ),
        ),
        {"clock.vcxo_doubler", "clock.n2", "clock.r2"},
    ),
    "the on-chip PLL of a converter": (
        # R 3 and D 2 make the same clocks as R 1 and D 1 for other factors
        lambda: _mxfe_with_converter({}),
        {f"converters.mxfe.{key}" for key in ("clocking_option", *ON_CHIP)},
    ),
    "a divider of an on-chip PLL that is only derived": (
        lambda: _mxfe_with_converter(
            {
                **MXFE.converters["mxfe"],
                "pll_config.d": Val(1, "derived"),
            }
        ),
        {"converters.mxfe.pll_config.d"},
    ),
    "the reference divider of an AD9528": (
        lambda: synthetic.preset(
            synthetic.BENCH_TRX,
            "zc706",
            reference=dataclasses.replace(
                TRX, clock={k: v for k, v in TRX.clock.items() if k != "r1"}
            ),
        ),
        {"clock.r1"},
    ),
    "a transceiver choice the design pins and the reference lacks": (
        lambda: daq2(links=links(REF, xcvr_pll=None), conflicts=()),
        {"rx.xcvr_pll", "tx.xcvr_pll"},
    ),
    "transceiver dividers the design pins and the reference lacks": (
        lambda: daq2(links=links(REF, fpga={})),
        {f"rx.fpga.{k}" for k in ("m", "n1", "n2")}
        | {f"tx.fpga.{k}" for k in ("m", "n")},
    ),
    "a transceiver PLL without dividers in the design or the reference": (
        # Several sets make the VCO. The solver returns any of them, and
        # nothing says which one the board has
        lambda: daq2(
            design={
                "links": tuple(
                    dataclasses.replace(link, xcvr_pll_dividers=None)
                    for link in boards.from_kuiper(DAQ2).design.links
                )
            },
            links=links(REF, fpga={}),
        ),
        {f"rx.fpga.{k}" for k in ("m", "n1", "n2")}
        | {f"tx.fpga.{k}" for k in ("m", "n")},
    ),
    "no transceiver PLL in the design or the reference": (
        # The solver chooses both the PLL and its dividers
        lambda: daq2(
            design=WITHOUT_PLL,
            links=links(REF, xcvr_pll=None, fpga={}),
            conflicts=(),
        ),
        {"rx.xcvr_pll", "tx.xcvr_pll"},
    ),
    "a transceiver PLL without dividers in the reference alone": (
        lambda: daq2(design=WITHOUT_PLL, links=links(REF, fpga={})),
        {f"rx.fpga.{k}" for k in ("m", "n1", "n2")}
        | {f"tx.fpga.{k}" for k in ("m", "n")},
    ),
    "one of the dividers left out": (
        lambda: daq2(
            links=(
                REF.links[0],
                dataclasses.replace(
                    REF.links[1], fpga={"n": REF.links[1].fpga["n"]}
                ),
            ),
            design={
                "links": (
                    boards.from_kuiper(DAQ2).design.links[0],
                    dataclasses.replace(
                        boards.from_kuiper(DAQ2).design.links[1],
                        xcvr_pll_dividers={"n": 20},
                    ),
                )
            },
        ),
        {"tx.fpga.m"},
    ),
    "a device clock that is only derived": (
        lambda: daq2(
            outputs=outputs(
                REF, ADC_CLK={"rate_hz": Val(1e9, "derived"), "divider": None}
            )
        ),
        {"outputs.ADC_CLK.rate_hz", "outputs.ADC_CLK.divider"},
    ),
    "a channel divider hidden behind a stated parent": (
        lambda: daq2(
            outputs=outputs(REF, ADC_CLK_FMC={"parent": Val(1e9, "derived")})
        ),
        {"outputs.ADC_CLK_FMC.divider"},
    ),
    "a spare output without a divider": (
        lambda: daq2(
            outputs=(*REF.outputs, RefOut("SPARE", 2, (), dt(100e6))),
            board_only=(*REF.board_only, "SPARE"),
        ),
        {"outputs.SPARE.rate_hz"},
    ),
}


@pytest.mark.parametrize("case", list(CASES))
def test_a_gap_makes_the_preset_partial_and_has_to_be_declared(case):
    make, expected = CASES[case]
    preset = make()
    assert set(gaps(preset)) == expected
    assert (preset.status, preset.blockers) == ("partial", ())
    with pytest.raises(AssertionError) as info:
        static.test_what_is_not_compared_is_declared(preset)
    for path in expected:
        assert path in str(info.value)
    # Declared, the gap is visible in the entry
    declared = dataclasses.replace(
        preset.reference, not_modelled=dict.fromkeys(expected, REASON)
    )
    entry = dataclasses.replace(preset.entry, reference=declared)
    preset = registry.make_preset(
        preset.board, preset.carrier, preset.variant, entry
    )
    assert preset.status == "partial"
    static.test_what_is_not_compared_is_declared(preset)
    static.test_waivers_have_a_reason(preset)


def _mxfe_slot(part, **attrs):
    """Required values of an MxFE with these attributes."""
    from adijif.boards.reference import _on_chip_dividers

    slot = boards.ConverterSlot("mxfe", part, attrs=attrs)
    return _on_chip_dividers(slot)


def test_the_on_chip_pll_is_stated_where_it_runs():
    both = ["clocking_option", *ON_CHIP]
    assert _mxfe_slot("ad9081", clocking_option="integrated_pll") == both
    assert _mxfe_slot("AD9082", clocking_option="integrated_pll") == both
    # On its PLL unless a board says otherwise
    assert _mxfe_slot("ad9081") == both
    assert _mxfe_slot("ad9081", clocking_option="direct") == []
    # Without a DAC nothing else says how the ADC clock follows
    for part in ("ad9209", "ad9081_rx"):
        assert _mxfe_slot(part) == ["clocking_option", "l", *ON_CHIP]
    # A transmitter has no ADC clock, and its solution no L
    assert _mxfe_slot("ad9081_tx") == both
    # The PLL of an AD9172, by the names of its driver
    dac = ["clocking_option"]
    dac += [f"pll_config.{name}" for name in ("m_div", "n_div", "vco_div")]
    assert _mxfe_slot("ad9172") == dac
    assert _mxfe_slot("ad9172", clocking_option="direct") == []
    # The models of these have no dividers to state
    for part in ("ad9680", "adrv9009", "no_such_part"):
        assert _mxfe_slot(part) == []


def test_a_gap_has_a_row_in_the_report():
    skip_solver(SOLVER)
    make, _ = CASES["a device clock listed as board_only"]
    preset = make()
    report = boards.solve_preset(preset, solver=SOLVER).report
    row = report.row("roles.adc.device-clock")
    assert (row.actual, row.verdict) == (None, "not_compared")
    # The same clock, declared
    path = "roles.adc.device-clock"
    reference = dataclasses.replace(
        preset.reference, not_modelled={path: REASON}
    )
    preset = dataclasses.replace(
        preset, entry=dataclasses.replace(preset.entry, reference=reference)
    )
    report = boards.solve_preset(preset, solver=SOLVER).report
    assert report.row(path).verdict == "not_modelled"
    assert stale(report, reference) == ()


# --- a clock the board takes from a chip the model does not have


@pytest.mark.parametrize(
    "label, chip, role",
    [
        ("ADC_SYSREF", "fpga", "rx.sysref"),
        ("ADC_CLK", "adc", "adc.device-clock"),
    ],
)
def test_a_clock_of_a_chip_without_a_model_is_no_match(label, chip, role):
    changed = outputs(REF, **{label: {"chip": chip, "divider": None}})
    preset = daq2(outputs=changed)
    assert preset.status == "blocked"
    (blocker,) = preset.blockers
    assert f"output {label!r} ({role})" in blocker
    assert "not_modelled" in blocker

    # No way out for a converter that runs on the clock itself: without it
    # the clock chip is asked for a rate it cannot make
    slots = tuple(
        dataclasses.replace(slot, attrs={"clocking_option": "direct"})
        for slot in preset.converters
    )
    direct = registry.make_preset(
        dataclasses.replace(preset.board, converters=slots),
        "zcu102",
        "default",
        preset.entry,
    )
    (blocker,) = direct.blockers
    assert ("not_modelled" in blocker) == (label == "ADC_SYSREF")

    path = f"outputs.{label}"
    preset = daq2(outputs=changed, not_modelled={path: REASON})
    assert (preset.status, preset.blockers) == ("partial", ())
    static.test_what_is_not_compared_is_declared(preset)
    skip_solver(SOLVER)
    solution = boards.solve_preset(preset, solver=SOLVER)
    row = solution.report.row(f"{path}.{role}.rate_hz")
    assert (row.actual, row.verdict) == (None, "not_modelled")
    assert not any(
        pin.startswith(f"{path}:") for pin in solution.system.board.pins
    )
    assert stale(solution.report, preset.reference) == ()


def test_a_clock_made_by_another_chip_of_the_model_is_a_mismatch():
    # The converter clock of the bench comes from a PLL. An output of the
    # clock chip that claims it has nothing to match.
    skip_solver(SOLVER)
    preset = synthetic.bench_pll()
    solution = boards.solve_preset(preset, solver=SOLVER)
    wrong = dataclasses.replace(
        preset.reference,
        outputs=outputs(
            preset.reference, ADC_CLK={"chip": "", "divider": None}
        ),
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    (row,) = report.mismatches
    assert row.path == "outputs.ADC_CLK.adc.device-clock.rate_hz"
    assert row.actual is None


def named_chip(**reference):
    """The AD9081 bench with a chip that has only a name."""
    base = synthetic.BENCH_MXFE_REFERENCE
    spec = synthetic.BENCH_MXFE
    spec = dataclasses.replace(
        spec, upstream=(*spec.upstream, ClockNode("sync", "ad9545"))
    )
    expected = dataclasses.replace(
        base,
        upstream={**base.upstream, "sync": {"vcxo": dt(49.152e6)}},
        outputs=(
            *base.outputs,
            RefOut("SYNC_OUT", 0, (), dt(30.72e6), chip="sync"),
        ),
        board_only=("SYNC_OUT",),
        **reference,
    )
    return synthetic.preset(spec, "zcu102", reference=expected)


def test_values_of_a_chip_that_is_only_named():
    preset = named_chip()
    assert preset.status == "partial"
    paths = {"upstream.sync.vcxo", "outputs.SYNC_OUT.rate_hz"}
    assert set(gaps(preset)) == paths
    skip_solver(SOLVER)
    report = boards.solve_preset(preset, solver=SOLVER).report
    for path in paths:
        assert report.row(path).verdict == "not_compared"
    preset = named_chip(
        not_modelled={
            "upstream.sync": "the AD9545 is not solved",
            "outputs.SYNC_OUT": "the AD9545 is not solved",
        }
    )
    static.test_what_is_not_compared_is_declared(preset)
    report = boards.solve_preset(preset, solver=SOLVER).report
    assert stale(report, preset.reference) == ()


# --- what the solver has no value for and a rule has


def test_outputs_the_model_has_no_clock_for_follow_from_their_parent():
    skip_solver(SOLVER)
    solution = boards.solve("daq2", "zcu102", solver=SOLVER)
    report = solution.report
    row = report.row("outputs.CLKD_ADC_SYSREF.rate_hz")
    assert (row.actual, row.verdict) == (7812500.0, "rule")
    row = report.row("outputs.CLKD_ADC_SYSREF.divider")
    assert (row.actual, row.verdict) == (128, "rule")
    # Held against the solved parent, so a wrong one shows
    wrong = dataclasses.replace(
        REF, outputs=outputs(REF, CLKD_DAC_SYSREF={"divider": dt(64)})
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert {row.path for row in report.mismatches} == {
        "outputs.CLKD_DAC_SYSREF.rate_hz",
        "outputs.CLKD_DAC_SYSREF.divider",
    }


def test_k_of_the_ad9528_is_the_one_the_solver_found():
    skip_solver(SOLVER)
    preset = synthetic.PRESETS["bench_trx"]
    solution = boards.solve_preset(preset, solver=SOLVER)
    report = solution.report
    for path, verdict in (
        ("outputs.DEV_SYSREF.rx.sysref.divider", "match"),
        ("outputs.DEV_SYSREF.tx.sysref.divider", "match"),
        # The model has no clock for this one. It shares the generator.
        ("outputs.FMC_SYSREF.divider", "rule"),
    ):
        row = report.row(path)
        assert (row.expected, row.actual, row.verdict) == (8, 8, verdict)
    assert report.row("outputs.FMC_SYSREF.rate_hz").verdict == "rule"
    row = report.row("outputs.DEV_SYSREF.parent")
    assert (row.actual, row.verdict) == (61_440_000, "reported")
    wrong = dataclasses.replace(
        TRX, outputs=outputs(TRX, DEV_SYSREF={"divider": dt(16)})
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert {(row.value_path, row.actual) for row in report.mismatches} == {
        ("outputs.DEV_SYSREF.divider", 8)
    }


def test_e_follows_from_the_multiframe():
    # 256 octets are one multiblock: F * K = 256 * E
    skip_solver(SOLVER)
    preset = synthetic.bench_pll()
    solution = boards.solve_preset(preset, solver=SOLVER)
    row = solution.report.row("rx.jesd.E")
    assert (row.expected, row.actual, row.verdict) == (1, 1, "rule")
    (link,) = preset.reference.links
    wrong = dataclasses.replace(
        preset.reference,
        links=(dataclasses.replace(link, jesd={**link.jesd, "E": dt(4)}),),
    )
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert [row.path for row in report.mismatches] == ["rx.jesd.E"]


def test_a_parameter_the_builder_only_hands_on_is_no_match():
    # The mode table of the AD9680 has no column for K, N and CS, and the
    # model takes SYSREF or not as it is told: the value that comes back is
    # the one of the design.
    skip_solver(SOLVER)
    solution = boards.solve("daq2", "zcu102", solver=SOLVER)
    report = solution.report
    for key, verdict in {
        "K": "design",
        "N": "design",
        "CS": "design",
        "subclass": "design",
        "HD": "reported",
        "M": "match",
        "L": "match",
        "F": "match",
        "S": "match",
        "Np": "match",
        "jesd_class": "match",
    }.items():
        assert report.row(f"rx.jesd.{key}").verdict == verdict, key
    # The table of the ADRV9009 has K and N
    preset = synthetic.PRESETS["bench_trx"]
    other = boards.solve_preset(preset, solver=SOLVER).report
    assert other.row("rx.jesd.K").verdict == "match"
    assert other.row("rx.jesd.N").verdict == "match"
    # A value the design does not have is still a mismatch
    rx, tx = REF.links
    rx = dataclasses.replace(rx, jesd={**rx.jesd, "N": dt(12)})
    wrong = dataclasses.replace(REF, links=(rx, tx))
    report = boards.check(solution.system, solution.config, reference=wrong)
    assert [row.path for row in report.mismatches] == ["rx.jesd.N"]
