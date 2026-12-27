"""The output of the clock chip that makes a clock is compared, by number.

A solution of an AD9516 names the output of every clock, and a reference has
its channel. The board has the 2 GHz of the DAC on OUT1, its SYSREF on OUT6
and the transceiver reference on OUT9.
"""

import dataclasses

import pytest

from adijif import boards
from adijif.agent_api import solve_board
from adijif.boards.reference import known_paths, stale

BOOT_DIR = "zynqmp-zcu102-rev10-ad9144-fmc-ebz"
WIRED = {
    "AD9144_ref_clk": "OUT1",
    "AD9144_sysref": "OUT6",
    "zcu102_AD9144_ref_clk": "OUT9",
}
MOVED = {
    "AD9144_ref_clk": "OUT4",
    "AD9144_sysref": "OUT7",
    "zcu102_AD9144_ref_clk": "OUT8",
}


def _with(outputs=WIRED, **channels):
    """The preset, with the wiring of the design and channels by label."""
    preset = boards.from_kuiper(BOOT_DIR)
    clock = dataclasses.replace(preset.board.clock, attrs={"outputs": outputs})
    listed = [
        dataclasses.replace(out, channel=channels.get(out.label, out.channel))
        for out in preset.reference.outputs
    ]
    reference = dataclasses.replace(preset.reference, outputs=tuple(listed))
    return dataclasses.replace(
        preset,
        board=dataclasses.replace(preset.board, clock=clock),
        entry=dataclasses.replace(preset.entry, reference=reference),
    )


def _channels(report):
    return {
        row.path: (row.verdict, row.expected, row.actual)
        for row in report.rows
        if row.path.endswith(".channel")
    }


@pytest.mark.parametrize("pin", ["reference", "topology"])
def test_the_wiring_of_the_design_is_compared(pin):
    preset = _with()
    report = boards.solve_preset(preset, pin=pin).report
    # The design gives the outputs, at both pin levels
    assert _channels(report) == {
        "outputs.out1.dac.device-clock.channel": ("design", 1, 1),
        "outputs.out6.tx.sysref.channel": ("design", 6, 6),
        "outputs.out9.tx.fpga-ref.channel": ("design", 9, 9),
    }
    assert set(_channels(report)) <= known_paths(preset.reference)
    assert not stale(report, preset.reference)


def test_an_output_that_the_solver_finds_is_a_match_or_not():
    # 2 GHz is on both outputs of divider 0. The other two are given
    given = {
        name: out for name, out in WIRED.items() if name != "AD9144_ref_clk"
    }
    preset = _with(given)
    system = boards.build_preset(preset)
    report = boards.check(system, system.solve())
    found = _channels(report)
    verdict, expected, actual = found["outputs.out1.dac.device-clock.channel"]
    assert (expected, actual in (0, 1)) == (1, True)
    assert verdict == ("match" if actual == 1 else "mismatch")
    assert found["outputs.out6.tx.sysref.channel"] == ("design", 6, 6)


@pytest.mark.parametrize(
    "changed, paths",
    [
        # The two outputs of divider 3 have one rate, so no other row differs
        ({"out6": 7, "out7": 6}, {"outputs.out6.tx.sysref.channel"}),
        (
            {"outputs": {**WIRED, "AD9144_sysref": "OUT7"}},
            {"outputs.out6.tx.sysref.channel"},
        ),
        ({"out1": 5}, {"outputs.out1.dac.device-clock.channel"}),
        # One that the chip doesn't have
        ({"out1": 77}, {"outputs.out1.dac.device-clock.channel"}),
    ],
)
def test_a_wrong_wiring_does_not_reproduce_the_release(changed, paths):
    with pytest.raises(boards.ReferenceMismatch) as info:
        boards.solve_preset(_with(**changed))
    assert {row.path for row in info.value.rows} == paths


def test_the_wiring_is_not_overridden_under_the_pins():
    overrides = {"clock.outputs": MOVED}
    with pytest.raises(ValueError, match="contradicts the pin clock.outputs"):
        boards.build_preset(_with(), overrides=overrides)
    assert (
        "contradicts"
        in solve_board(
            BOOT_DIR,
            overrides_json='{"clock.outputs": {"AD9144_ref_clk": "OUT4"}}',
        )["error"]
    )
    # To restate it is not to change it
    boards.build_preset(_with(), overrides={"clock.outputs": WIRED})


@pytest.mark.parametrize("overrides", [None, {"clock.outputs": WIRED}])
def test_the_wiring_is_one_of_the_pins(overrides):
    line = (
        "clock.outputs = {'AD9144_ref_clk': 'OUT1',"
        " 'AD9144_sysref': 'OUT6', 'zcu102_AD9144_ref_clk': 'OUT9'}"
    )
    pins = boards.build_preset(_with(), overrides=overrides).board.pins
    assert pins.count(line) == 1
    assert solve_board(BOOT_DIR)["pins"].count(line) == 1
    # A free build has no pins
    assert boards.build_preset(_with(), pin="topology").board.pins == ()
    # The error has the line of the list
    with pytest.raises(ValueError) as error:
        boards.build_preset(_with(), overrides={"clock.outputs": MOVED})
    assert f"contradicts the pin {line.replace(' = ', '=')} of" in str(
        error.value
    )


def test_a_setting_of_the_board_and_the_variant_is_one_pin():
    # The variant replaces the value of the board
    preset = boards.get_preset("daq2", "zcu102")
    clock = dataclasses.replace(preset.board.clock, attrs={"n2": 12})
    board = dataclasses.replace(preset.board, clock=clock)
    pins = boards.build_preset(
        dataclasses.replace(preset, board=board)
    ).board.pins
    assert [pin for pin in pins if pin.startswith("clock.n2")] == [
        "clock.n2 = 24"
    ]


def test_a_free_solve_shows_an_overridden_wiring_as_a_difference():
    overrides = {"clock.outputs": MOVED}
    solved = boards.solve_preset(_with(), pin="topology", overrides=overrides)
    assert _channels(solved.report) == {
        "outputs.out1.dac.device-clock.channel": ("differs", 1, 4),
        "outputs.out6.tx.sysref.channel": ("differs", 6, 7),
        "outputs.out9.tx.fpga-ref.channel": ("differs", 9, 8),
    }


def test_a_chip_whose_solution_names_no_output_has_no_such_row():
    assert not _channels(boards.solve("daq2", "zcu102").report)
