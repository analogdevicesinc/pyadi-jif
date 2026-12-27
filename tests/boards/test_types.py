"""The board data types: frozen, not hashable, exact."""

import dataclasses
import json
from fractions import Fraction

import pytest

from adijif import boards
from adijif.boards import registry
from adijif.boards.types import (
    BoardNotBuildable,
    BoardSpec,
    ClockNode,
    Conflict,
    ConverterSlot,
    Deviation,
    KuiperEntry,
    LinkSetup,
    PllNode,
    Reference,
    ReferenceMismatch,
    ReferenceReport,
    RefLink,
    RefOut,
    ReportRow,
    SysrefPolicy,
    Val,
    Variant,
    as_val,
    to_jsonable,
)

LINK = {
    "slot": "adc",
    "path": "",
    "jesd_class": "jesd204b",
    "M": 2,
    "L": 4,
    "F": 1,
    "S": 1,
    "Np": 16,
    "K": 32,
    "sample_rate_hz": 1e9,
}


def _instances():
    link = LinkSetup("rx", datapath={"decimation": 1}, **LINK)
    variant = Variant("default", links=[link], clock_attrs={"m1": 3})
    reference = Reference(
        links=[
            RefLink(
                "rx",
                jesd={"M": Val(2, "dt", cite="a.dts:1")},
                sample_rate_hz=Val(1e9, "dt", cite="a.dts:2"),
                lane_rate_hz=Val(10e9, "hdl", cite="a.tcl:3"),
            )
        ],
        clock={"vcxo": Val(125e6, "dt", cite="a.dts:4")},
        outputs=[RefOut("CLK", 1, ["adc.device-clock"], Val(1e9, "derived"))],
    )
    spec = BoardSpec(
        name="bench",
        title="bench",
        converters=[ConverterSlot("adc", "ad9680", attrs={"a": [1, 2]})],
        clock=ClockNode("clk", "ad9523_1", vcxo_hz=125e6),
        plls=[PllNode("pll", "adf4382", "inline", "vcxo", drives=["adc"])],
        carriers={"zcu102": [variant]},
    )
    entry = KuiperEntry(
        "kuiper_2026_r1", "zynqmp", "bench", "zcu102", "bench", "bench",
        "zcu102", "default", reference,
    )  # fmt: skip
    preset = registry.make_preset(spec, "zcu102", "default", entry)
    return [
        link,
        variant,
        reference,
        reference.links[0],
        reference.outputs[0],
        spec,
        spec.converters[0],
        spec.clock,
        spec.plls[0],
        entry,
        preset,
        Val(1),
        SysrefPolicy("dt_divider", {"parent_hz": 1e9, "divider": 128}),
        ReportRow("a", 1, 1, "dt", "match"),
        ReferenceReport(),
    ]


@pytest.mark.parametrize("obj", _instances(), ids=lambda o: type(o).__name__)
def test_frozen_and_not_hashable(obj):
    assert dataclasses.is_dataclass(obj)
    name = dataclasses.fields(obj)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(obj, name, "changed")
    with pytest.raises(TypeError, match="unhashable"):
        hash(obj)
    assert obj == dataclasses.replace(obj)


def test_mappings_and_sequences_are_read_only():
    link, variant, reference, *_ = _instances()
    with pytest.raises(TypeError):
        link.datapath["decimation"] = 2
    with pytest.raises(TypeError):
        variant.clock_attrs["m1"] = 4
    with pytest.raises(TypeError):
        reference.clock["vcxo"] = Val(1)
    assert isinstance(variant.links, tuple)
    assert isinstance(reference.outputs[0].roles, tuple)
    spec = _instances()[5]
    assert isinstance(spec.carriers["zcu102"], tuple)
    assert spec.converters[0].attrs["a"] == (1, 2)
    with pytest.raises(TypeError):
        spec.carriers["zc706"] = ()


def test_a_literal_is_not_shared_with_the_data():
    attrs = {"m1": 3}
    variant = Variant("default", links=(), clock_attrs=attrs)
    attrs["m1"] = 5
    assert variant.clock_attrs["m1"] == 3


def test_registered_data_is_read_only():
    spec = boards.get_board("daq2")
    with pytest.raises(TypeError):
        spec.carriers["zcu102"][0].clock_attrs["m1"] = 5
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.carriers["zcu102"][0].links[0].M = 4
    reference = boards.reference("daq2", "zcu102")
    with pytest.raises(dataclasses.FrozenInstanceError):
        reference.clock["m1"].value = 5


def test_val():
    assert Val(1).source == "dt" and Val(1).asserted
    assert not Val(1, "derived").asserted
    assert as_val(5) == Val(5)
    assert as_val(Val(5, "hdl")) == Val(5, "hdl")
    with pytest.raises(ValueError, match="Choices"):
        Val(1, "guess")


def test_lane_rate_is_exact():
    link = LinkSetup("rx", **LINK)
    assert link.lane_rate_hz == Fraction(10_000_000_000)
    assert link.encoding == Fraction(10, 8)
    assert link.jesd == {"M": 2, "L": 4, "F": 1, "S": 1, "Np": 16, "K": 32}
    third = dict(LINK, jesd_class="jesd204c", Np=12, F=3, L=2, M=4)
    third["sample_rate_hz"] = Fraction(2_900_000_000, 48)
    link = LinkSetup("rx", **third)
    assert link.encoding == Fraction(66, 64)
    assert link.lane_rate_hz == Fraction(2_900_000_000, 48) * 24 * 66 / 64


def test_validation():
    link = LinkSetup("rx", **LINK)
    with pytest.raises(ValueError, match="repeats a link name"):
        Variant("default", links=(link, link))
    with pytest.raises(ValueError):
        BoardSpec(
            name="bench",
            title="bench",
            carriers={"zcu102": (Variant("a", ()), Variant("a", ()))},
        )
    with pytest.raises(ValueError):
        PllNode("pll", "adf4382", "outline", "vcxo")


def test_to_jsonable():
    data = to_jsonable(
        {
            "rate": Fraction(1, 3),
            "whole": Fraction(6, 3),
            "val": Val(1, "hdl", {"dt": 2}, "a:1"),
            "seq": (1, "a", None, True),
            "fn": test_val,
        }
    )
    assert data["rate"] == pytest.approx(1 / 3)
    assert data["whole"] == 2 and isinstance(data["whole"], int)
    assert data["val"] == {
        "value": 1,
        "source": "hdl",
        "alt": {"dt": 2},
        "cite": "a:1",
    }
    assert data["seq"] == [1, "a", None, True]
    assert data["fn"].endswith("test_val")
    json.dumps(data, allow_nan=False)


def test_exceptions():
    error = BoardNotBuildable("a/b/c", ("first reason", "second reason"))
    assert isinstance(error, NotImplementedError)
    assert error.name == "a/b/c"
    assert error.blockers == ("first reason", "second reason")
    assert "first reason" in str(error) and "second reason" in str(error)

    rows = (
        ReportRow("clock.n2", 24, 25, "runtime", "mismatch"),
        ReportRow("clock.m1", 3, 3, "runtime", "match"),
    )
    report = ReferenceReport(rows)
    assert not report.ok
    assert report.row("clock.m1").verdict == "match"
    with pytest.raises(KeyError):
        report.row("clock.r2")
    error = ReferenceMismatch("a/b/c", report)
    assert isinstance(error, AssertionError)
    assert error.rows == (rows[0],)
    text = str(error)
    assert "clock.n2" in text and "24" in text and "25" in text
    assert "runtime" in text and "clock.m1" not in text
    assert "mismatch" in str(report)


def test_a_report_says_what_a_matching_row_does_not_show():
    row = ReportRow("outputs.REF.rate_hz", 360e6, 360e6, "dt", "match")
    report = ReferenceReport(
        (row,),
        (
            Conflict(
                "outputs.REF.rate_hz",
                "dt",
                {"dt": 360e6, "hdl": 180e6},
                {"dt": "a.dts:1", "hdl": "b.txt"},
                "The two do not run together.",
            ),
        ),
        (Deviation("rx.bit_clock_min", 5.9e9, "below the data sheet"),),
    )
    # Neither is a failure of the solve
    assert report.ok
    assert str(report).splitlines()[1:] == [
        "conflict     outputs.REF.rate_hz: dt 360000000.0, hdl 180000000.0."
        " Used: dt. The two do not run together.",
        "deviation    rx.bit_clock_min = 5900000000.0: below the data sheet",
    ]


def _reference(**fields):
    return Reference(links=(), **fields)


def test_declared_gaps_are_mappings_of_path_to_reason():
    reason = "no converter model has E"
    reference = _reference(not_modelled={"rx.jesd.E": reason})
    assert dict(reference.not_modelled) == {"rx.jesd.E": reason}
    assert _reference().not_modelled == {}
    with pytest.raises(TypeError):
        reference.not_modelled["rx.jesd.N"] = reason
    # A sequence has no room for the reason, and a string would become a
    # tuple of characters
    for name in ("not_modelled", "waived"):
        for value in (("rx.jesd.E",), ["rx.jesd.E"], "rx.jesd.E"):
            with pytest.raises(TypeError, match=f"{name} takes a mapping"):
                _reference(**{name: value})


@pytest.mark.parametrize("name", ["model_only", "board_only", "evidence"])
def test_a_string_is_not_taken_for_a_sequence(name):
    with pytest.raises(TypeError, match=f"{name} takes a sequence"):
        _reference(**{name: "rx.sysref"})
