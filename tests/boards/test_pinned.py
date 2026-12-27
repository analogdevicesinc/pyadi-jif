"""The pinned solve of the invented boards, and what a pinned solve needs.

The Kuiper entries go through the same checks in
``test_kuiper_2026_r1.py``.
"""

import dataclasses

import pytest

from adijif import boards
from adijif.boards import registry, roles

from ..common import skip_solver
from . import manifest, pinned, synthetic

SOLVER = "CPLEX"
BUILDABLE = [
    name
    for name, preset in synthetic.PRESETS.items()
    if preset.status != "blocked"
]
DAQ2 = "zynqmp-zcu102-rev10-fmcdaq2"


def test_every_buildable_bench_has_spot_checks():
    assert set(synthetic.SPOT_CHECKS) == set(BUILDABLE)
    assert {synthetic.PRESETS[name].status for name in BUILDABLE} == {
        "ready",
        "partial",
    }


@pytest.mark.parametrize("name", BUILDABLE)
def test_pinned_solve_reproduces_the_bench(name):
    skip_solver(SOLVER)
    pinned.check_pinned(
        synthetic.PRESETS[name], synthetic.SPOT_CHECKS[name], SOLVER
    )


@pytest.mark.parametrize("name", [*BUILDABLE, DAQ2])
def test_spot_checks_cover_the_clocks_every_board_has(name):
    # Taken away one at a time, each is asked for
    skip_solver(SOLVER)
    if name == DAQ2:
        preset, spots = boards.from_kuiper(name), manifest.spot_checks()[name]
    else:
        preset = synthetic.PRESETS[name]
        spots = synthetic.SPOT_CHECKS[name]
    system = boards.build_preset(preset, solver=SOLVER)
    required = pinned.required_spot_checks(preset, system)
    assert pinned.missing_spot_checks(preset, system, spots) == []
    assert len(pinned.missing_spot_checks(preset, system, {})) == len(required)
    for paths in required.values():
        less = {path: spots[path] for path in spots if path not in paths}
        (missing, *_) = pinned.missing_spot_checks(preset, system, less)
        assert paths[0] in missing
    waived = name == "bench_trx_channels"
    for link in preset.design.links:
        assert f"{link.name}.fpga-ref" in required
        # A link of subclass 0 has none
        asked = link.subclass == 1 and not waived
        assert (f"{link.name}.sysref" in required) == asked
    for slot in preset.converters:
        assert f"{slot.slot}.device-clock" in required
    # A fixed source has no settings to state
    fixed = roles.is_a_fixed_source(preset.board.clock)
    assert ("clock chip" in required) == (not fixed)


@pytest.mark.parametrize(
    "expected, actual, same",
    [
        # A count or a divider is exact, a float is a rate within a hertz
        (15, 15, True),
        (15, 14, False),
        (15, 15.4, False),
        (1e9, 1e9 + 0.5, True),
        (1e9, 1000000002, False),
        (1e9, "1e9", False),
        ("qpll", "qpll", True),
        ("qpll", "cpll", False),
        ([4, 4], [4, 4], True),
        ([4, 4], [4, 5], False),
        ([4, 4], [4], False),
        ([4, 4], 4, False),
        ([[1], [2], []], [[1], [2], []], True),
        ([[1], [2], []], [[1], [1], []], False),
    ],
)
def test_a_spot_check_compares_counts_exactly(expected, actual, same):
    assert pinned.same_value(expected, actual) == same


def test_a_reference_of_another_board_fails_its_spot_checks():
    # Half the transceiver reference with twice the divider: consistent
    # with itself, solvable, ready, and not what the release ships
    skip_solver(SOLVER)
    preset = boards.from_kuiper(DAQ2)
    reference = preset.reference
    outputs = tuple(
        dataclasses.replace(
            output,
            rate_hz=dataclasses.replace(output.rate_hz, value=250e6),
            divider=dataclasses.replace(output.divider, value=4),
        )
        if output.label == "ADC_CLK_FMC"
        else output
        for output in reference.outputs
    )
    # The first set of the driver at that reference: 250 MHz * 5 * 4 / 1
    dividers = {"m": 1, "n1": 5, "n2": 4}
    rx, tx = reference.links
    fpga = {
        name: dataclasses.replace(rx.fpga[name], value=value)
        for name, value in dividers.items()
    }
    links = (dataclasses.replace(rx, fpga=fpga), tx)
    entry = dataclasses.replace(
        preset.entry,
        reference=dataclasses.replace(reference, outputs=outputs, links=links),
    )
    rx, tx = preset.design.links
    design = dataclasses.replace(
        preset.design,
        links=(dataclasses.replace(rx, xcvr_pll_dividers=dividers), tx),
    )
    spec = dataclasses.replace(preset.board, carriers={"zcu102": (design,)})
    preset = registry.make_preset(spec, "zcu102", "default", entry)
    assert preset.status == "ready"
    boards.solve_preset(preset, solver=SOLVER)
    with pytest.raises(AssertionError, match="zcu102_AD9680_ref_clk"):
        pinned.check_pinned(preset, manifest.spot_checks()[DAQ2], SOLVER)
