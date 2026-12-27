"""Several identical chips on one FPGA link: ``converter.instances``.

The FPGA has one link per direction over all chips of a part, with the
converters (M) and the lanes (L) of all of them. Everything else is that of
one chip: F, S, K, the lane rate, the LMFC and every clock.

Most numbers are those of the AD-FMCOMMS8-EBZ, two ADRV9009 at 245.76 MSPS
with 16-bit samples in 8B10B:

- RX, M 4 L 2 per chip: 245.76 MSPS * 4 * 16 * 10/8 / 2 = 9830.4 Mbps, and
  the transport layer has 32 bits of each lane per clock, which are
  2 * 32 / (4 * 16) = 1 sample per clock: 245.76 MHz;
- TX, M 4 L 4 per chip: 4915.2 Mbps, 2 samples per clock, 122.88 MHz.
"""

import json

import pytest

import adijif
from adijif.agent_api import solve_system
from adijif.converters.ad9371 import ad9371
from adijif.draw import Layout
from adijif.sys.verification import SolutionVerificationError
from adijif.utils import find_extreme_rate, get_max_sample_rates

from .common import skip_solver

RATE = 245.76e6
RX_MODE, TX_MODE = "17", "7"


def build(part="adrv9009", clock="hmc7044", vcxo=122.88e6, carrier="zcu102"):
    """System whose transceiver reference is not tied to the link clock."""
    skip_solver("CPLEX")
    system = adijif.system(part, clock, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(carrier)
    system.fpga.ref_clock_constraint = "Unconstrained"
    return system


def adrv9009(instances=1, part="adrv9009", carrier="zcu102"):
    """ADRV9009 chips with the links of the FMCOMMS8."""
    system = build(part, carrier=carrier)
    for _, link in system._named_links():
        is_adc = link.converter_type.lower() == "adc"
        mode = RX_MODE if is_adc else TX_MODE
        link.set_quick_configuration_mode(mode, "jesd204b")
        link.sample_clock = RATE
    system.converter.instances = instances
    return system


# -- the setting ------------------------------------------------------------


def test_a_converter_is_one_chip_by_default():
    assert adijif.ad9680().instances == 1
    part = adijif.adrv9009()
    assert [part.instances, part.adc.instances, part.dac.instances] == [1] * 3


@pytest.mark.parametrize("value", [0, -1, 1.5, 2.0, "2", None, True, [2]])
def test_only_a_whole_number_of_chips_is_taken(value):
    part = adijif.ad9680()
    part.instances = 3
    with pytest.raises(ValueError, match="whole number of 1 or more") as info:
        part.instances = value
    assert repr(value) in str(info.value)
    assert part.instances == 3


@pytest.mark.parametrize(
    "part, links",
    [
        ("adrv9009", ["adc", "dac"]),
        ("ad9081", ["adc", "dac"]),
        ("ad9084", ["adc", "dac"]),
        ("ad9371", ["adc", "obs", "dac"]),
        # Also the links that are switched off
        (
            "adrv9042",
            ["framer0", "framer1", "framer2", "deframer0", "deframer1"],
        ),
    ],
)
def test_the_links_of_a_part_have_its_number(part, links):
    part = getattr(adijif, part)()
    part.instances = 2
    assert [getattr(part, link).instances for link in links] == [2] * len(links)


def test_a_number_on_one_link_is_refused():
    # No board of the HDL repository has a number per direction
    system = adrv9009(2)
    system.converter.adc.instances = 4
    with pytest.raises(ValueError) as info:
        system.solve()
    text = str(info.value)
    assert "adc.instances is 4 and that of the ADRV9009 is 2" in text
    system.converter.instances = 2
    assert system.solve()["fpga_adc"]["jesd"]["L"] == 4
    # Also when the model is there already
    system.converter.dac.instances = 1
    with pytest.raises(ValueError, match="dac.instances is 1"):
        system.solve()


# -- what the solution says -------------------------------------------------


def test_the_fpga_link_has_the_converters_and_lanes_of_both_chips():
    # projects/fmcomms8/zcu102/system_project.tcl at HDL 4840c81f2:
    # RX M 8 L 4, TX M 8 L 8
    config = adrv9009(2).solve()
    assert config["fpga_adc"]["jesd"] == {"instances": 2, "M": 8, "L": 4}
    assert config["fpga_dac"]["jesd"] == {"instances": 2, "M": 8, "L": 8}
    # The converter part is that of one chip
    rx, tx = config["jesd_adc"], config["jesd_dac"]
    assert (rx["M"], rx["L"], rx["F"], rx["S"], rx["K"]) == (4, 2, 4, 1, 32)
    assert (tx["M"], tx["L"], tx["F"], tx["S"], tx["K"]) == (4, 4, 2, 1, 32)
    assert (rx["bit_clock"], tx["bit_clock"]) == (9830.4e6, 4915.2e6)
    # 245.76 MHz / 32
    assert rx["multiframe_clock"] == tx["multiframe_clock"] == 7.68e6
    assert config["fpga_adc"]["transport_samples_per_clock"] == 1
    assert config["fpga_dac"]["transport_samples_per_clock"] == 2
    outputs = config["clock"]["output_clocks"]
    assert outputs["zcu102_adc_device_clk"]["rate"] == 245.76e6
    assert outputs["zcu102_dac_device_clk"]["rate"] == 122.88e6


def test_the_clocks_are_those_of_one_chip():
    one, two = adrv9009(1).solve(), adrv9009(2).solve()
    assert one["clock"] == two["clock"]
    assert one["converter"] == two["converter"]
    for link in ("adc", "dac"):
        assert "jesd" not in one[f"fpga_{link}"]
        assert one[f"jesd_{link}"] == two[f"jesd_{link}"]
        both = dict(two[f"fpga_{link}"])
        del both["jesd"]
        assert one[f"fpga_{link}"] == both


def test_a_gearbox_follows_from_the_ratios():
    # M 4 L 1 F 8: the frame is wider than the 4 octets of a lane per
    # clock. 122.88 MSPS * 4 * 16 * 10/8 = 9830.4 Mbps, a link clock of
    # 245.76 MHz, and with 8 octets a device clock of 122.88 MHz.
    found = []
    for instances in (1, 3):
        system = build("adrv9009_rx")
        system.converter.set_quick_configuration_mode("16", "jesd204b")
        system.converter.sample_clock = 122.88e6
        system.converter.instances = instances
        config = system.solve()
        fpga = config["fpga_ADRV9009_RX"]
        assert fpga["use_gearbox"]
        assert fpga["transport_samples_per_clock"] == 1
        found.append(config["clock"])
    assert fpga["jesd"] == {"instances": 3, "M": 12, "L": 3}
    assert found[0] == found[1]
    device_clock = found[0]["output_clocks"]["zcu102_ADRV9009_RX_device_clk"]
    assert device_clock["rate"] == 122.88e6


def test_an_mxfe_in_64b66b():
    # The two sides of an AD9084 on a VCK190, M 4 L 4 each: 1.25 GSPS * 4 *
    # 16 * 66/64 / 4 = 20.625 Gbps, and 4 * 64 / (4 * 16) = 4 samples per
    # clock (projects/ad9084_ebz/vck190/system_project.tcl: 2 links)
    system = build("ad9084", vcxo=125e6, carrier="vck190")
    system.converter.clocking_option = "direct"
    system.add_pll_inline("adf4382", 125e6, system.converter)
    for _, link in system._named_links():
        link.sample_clock = 1.25e9
        link.set_quick_configuration_mode("26", "jesd204c")
    adc, dac = system.converter.adc, system.converter.dac
    adc.datapath.cddc_decimations = [4] * 4
    adc.datapath.fddc_decimations = [4] * 8
    adc.datapath.fddc_enabled = [True] * 8
    dac.datapath.cduc_interpolation = 4
    dac.datapath.fduc_interpolation = 4
    dac.datapath.fduc_enabled = [True] * 8
    system.converter.instances = 2
    config = system.solve()
    for link in ("adc", "dac"):
        assert config[f"jesd_{link}"]["bit_clock"] == 20.625e9
        fpga = config[f"fpga_{link}"]
        assert fpga["jesd"] == {"instances": 2, "M": 8, "L": 8}
        assert fpga["transport_samples_per_clock"] == 4


# -- the lanes of the FPGA --------------------------------------------------


def test_every_chip_needs_its_own_lanes():
    # 8 lanes per direction on a ZCU102. TX has 4 per chip.
    system = adrv9009(3)
    with pytest.raises(Exception, match="Max SERDES lanes") as info:
        system.solve()
    assert str(info.value) == (
        "Max SERDES lanes exceeded. 8 only available, and the ADC links need"
        " 6 and the DAC links 12 (instances x L: 3 x 2 for ADRV9009_RX,"
        " 3 x 4 for ADRV9009_TX)"
    )
    # The system can be used again
    system.converter.instances = 2
    assert system.solve()["fpga_dac"]["jesd"]["L"] == 8


def test_four_chips_on_a_carrier_with_the_lanes():
    # projects/adrv9009zu11eg/adrv2crr_fmcomms8/system_project.tcl
    config = adrv9009(4, carrier="vcu118").solve()
    assert config["fpga_adc"]["jesd"] == {"instances": 4, "M": 16, "L": 8}
    assert config["fpga_dac"]["jesd"] == {"instances": 4, "M": 16, "L": 16}


def test_the_lanes_of_several_converters_add_up():
    # Two receive chips with 2 lanes each next to an AD9680 with 4
    system = build(["adrv9009_rx", "ad9680"])
    chips, adc = system.converter
    chips.set_quick_configuration_mode(RX_MODE, "jesd204b")
    chips.sample_clock = adc.sample_clock = RATE
    chips.instances = 3
    with pytest.raises(Exception, match="ADC links need 10"):
        system.solve()


# -- a change after a solve -------------------------------------------------


def test_a_changed_number_builds_the_model_again():
    system = adrv9009(1)
    system.solve({"adc_sysref": 1.92e6})
    model = system.model
    system.converter.instances = 1
    system.solve()
    assert system.model is model

    system.converter.instances = 2
    config = system.solve()
    assert system.model is not model
    assert config["fpga_adc"]["jesd"]["L"] == 4
    # The clock constraints move to the new model
    assert config["clock"]["output_clocks"]["adc_sysref"]["rate"] == 1.92e6


def test_do_solve_refuses_a_model_built_for_another_number():
    system = adrv9009(1)
    system.initialize()
    system.converter.instances = 2
    with pytest.raises(
        RuntimeError, match=r"Converter setting changed.*: ADRV9009.instances\."
    ):
        system.do_solve()
    system.initialize()
    assert system.do_solve()["fpga_dac"]["jesd"]["M"] == 8


# -- the check after a solve ------------------------------------------------


def test_a_solution_of_another_number_is_refused():
    system = adrv9009(2)
    config = system.solve()
    system.verify_solution(config)
    system.converter.instances = 4
    with pytest.raises(SolutionVerificationError) as info:
        system.verify_solution(config)
    found = {
        (v.clock, v.unit): (v.expected, v.actual) for v in info.value.violations
    }
    assert found == {
        ("FPGA link of adc", "converters"): (16, 8),
        ("FPGA link of adc", "lanes"): (8, 4),
        ("FPGA link of dac", "converters"): (16, 8),
        ("FPGA link of dac", "lanes"): (16, 8),
    }
    assert "expected == 8 lanes, got 4 lanes (ADRV9009.instances: 4" in str(
        info.value
    )


def test_a_solution_without_the_totals_is_refused():
    system = adrv9009(2)
    config = system.solve()
    del config["fpga_adc"]["jesd"]
    with pytest.raises(SolutionVerificationError, match="got 2 lanes"):
        system.verify_solution(config)


# -- what reads a solution --------------------------------------------------


def test_the_transceiver_wizard_gets_the_lanes_of_the_fpga():
    wizard = adrv9009(2).export_config(format="adi.xgt-wizard")
    assert (wizard.rx.num_lanes, wizard.tx.num_lanes) == (4, 8)
    assert (wizard.rx.lane_rate_gbps, wizard.tx.lane_rate_gbps) == (
        9.8304,
        4.9152,
    )
    tcl = wizard.to_tcl()
    assert "RX_NUM_OF_LANES 4" in tcl
    assert "TX_NUM_OF_LANES 8" in tcl


def test_the_device_tree_contract_refuses_several_chips():
    system = adrv9009(2, part="adrv9009_rx")
    with pytest.raises(ValueError, match="2 chips on one FPGA link"):
        system.export_config(format="adi.jif-dt")
    system.converter.instances = 1
    contract = system.export_config(format="adi.jif-dt")
    assert contract.jesd_links[0].parameters.L == 2


@pytest.mark.parametrize(
    "part, chip_lanes", [("adrv9009_rx", 2), ("adrv9009_tx", 4)]
)
def test_a_diagram_shows_the_lanes_of_every_chip(part, chip_lanes, monkeypatch):
    drawn = []
    monkeypatch.setattr(Layout, "draw", lambda self: drawn.append(self))
    system = adrv9009(2, part=part)
    system.draw(system.solve())
    # Every part draws into the layout of the system
    layout = drawn[-1]
    name = part.upper()
    lanes = {}
    for connection in layout.connections:
        ends = [connection["from"], connection["to"]]
        parents = [end.parent.name if end.parent else "" for end in ends]
        for chip in (name, f"{name} chip 2"):
            other = [p for p in parents if p != chip]
            if chip in parents and other == ["JESD204-PHY-IP"]:
                lanes[chip] = lanes.get(chip, 0) + 1
        if set(parents) == {"JESD204-PHY-IP", "JESD204-Link-IP"}:
            lanes["fpga"] = lanes.get("fpga", 0) + 1
    assert lanes == {
        name: chip_lanes,
        f"{name} chip 2": chip_lanes,
        "fpga": 2 * chip_lanes,
    }


@pytest.mark.drawing
def test_a_diagram_with_several_chips_is_drawn():
    system = adrv9009(2, part="adrv9009_rx")
    assert system.draw(system.solve())


def test_the_agent_api_takes_the_number():
    # An AD9680 has M 2 L 4 by default
    skip_solver("CPLEX")
    found = solve_system(
        json.dumps(
            {
                "conv": "ad9680",
                "clk": "hmc7044",
                "fpga": "xilinx",
                "vcxo": {"type": "fixed", "value": 125000000},
                "converter_properties": {
                    "sample_clock": 1e9,
                    "decimation": 1,
                    "instances": 2,
                },
                "fpga_properties": {
                    "transceiver_type": "GTHE4",
                    "fpga_family": "Zynq",
                    "fpga_package": "FF",
                    "speed_grade": -2,
                    "ref_clock_min": 60000000,
                    "ref_clock_max": 820000000,
                    "max_serdes_lanes": 8,
                },
            }
        )
    )
    assert "error" not in found, found
    assert '{"instances": 2, "M": 4, "L": 8}' in json.dumps(found)


# -- rate searches ----------------------------------------------------------


def test_rate_searches_leave_room_for_every_chip():
    # An AD9144 has modes of 8, 4, 2 and 1 lanes. Two of them fit on the 8
    # lanes of the board with 4 each. M and L stay those of one chip.
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zcu102")
    dac = adijif.ad9144()
    alone = {row["L"] for row in get_max_sample_rates(dac, fpga)}
    assert max(alone) == 8
    dac.instances = 2
    assert max(row["L"] for row in get_max_sample_rates(dac, fpga)) == 4
    best = find_extreme_rate(dac, fpga=fpga, target="sample")
    assert best["L"] <= 4
    with pytest.raises(Exception, match="No feasible JESD configuration"):
        dac.instances = 9
        find_extreme_rate(dac, fpga=fpga, target="sample")


@pytest.mark.parametrize(
    "instances, lanes, rate, total",
    [
        # M 1 L 4 reaches the highest rate the AD9680 samples at
        (1, 4, 1.25e9, None),
        # Three chips on 8 lanes have 2 each. The QPLL of a ZC706 stops at
        # 10.3125 Gbps: 10.3125 Gbps * 2 * 8/10 / 16 = 1.03125 GSPS
        (3, 2, 1.03125e9, {"instances": 3, "M": 3, "L": 6}),
    ],
)
def test_a_rate_search_with_a_clock_chip_leaves_room_for_every_chip(
    instances, lanes, rate, total
):
    skip_solver("CPLEX")
    fpga = adijif.xilinx()
    fpga.setup_by_dev_kit_name("zc706")
    adc = adijif.ad9680()
    adc.instances = instances
    best = find_extreme_rate(
        adc, fpga=fpga, clock=adijif.hmc7044(), vcxo=125e6, target="sample"
    )
    assert (best["M"], best["L"], best["sample_clock"]) == (1, lanes, rate)
    assert best["fpga_config"]["fpga_AD9680"].get("jesd") == total


def test_parts_check_their_lanes_per_chip():
    # RX and observation RX share the 4 serializer lanes of one AD9371
    part = ad9371()
    problems = part.link_problems()
    part.instances = 4
    assert part.link_problems() == problems
