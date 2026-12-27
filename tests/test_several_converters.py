"""Several converters in one system: names of variables, clocks and links.

The solver has one namespace for the variables of every part. The clocks and
the results of a converter are kept under its name, those of a part with
several links under the attribute of each link.
"""

import pytest

import adijif

from .common import skip_solver


def build(parts, clock="hmc7044", vcxo=122.88e6, carrier="zcu102"):
    """System whose transceiver references are not tied to the link clocks."""
    skip_solver("CPLEX")
    system = adijif.system(parts, clock, "xilinx", vcxo, solver="CPLEX")
    system.fpga.setup_by_dev_kit_name(carrier)
    system.fpga.ref_clock_constraint = "Unconstrained"
    return system


def two(part, **kwargs):
    """Two converters of one model with names of their own."""
    system = build([part, part], **kwargs)
    for name, converter in zip(
        ("first", "second"), system.converter, strict=True
    ):
        converter.name = name
    return system


def two_receivers():
    """ADRV9009 receivers in mode M 4 L 2 F 4, at 245.76 and 122.88 MSPS.

    Lane rates of 245.76 MSPS * 4 * 16 * 10/8 / 2 = 9830.4 Mbps and half of
    that, and multiframe clocks (K 32) of 7.68 and 3.84 MHz.
    """
    system = two("adrv9009_rx")
    for converter, rate in zip(
        system.converter, (245.76e6, 122.88e6), strict=True
    ):
        converter.set_quick_configuration_mode("17", "jesd204b")
        converter.sample_clock = rate
    return system


def variable_names(system):
    """Names of the solver variables of a system, without the FPGA."""
    names = [v.get_name() for v in system.model.get_all_variables()]
    return [n for n in names if n and "zcu102" not in n]


def test_two_receivers_of_one_model_solve_with_their_own_numbers():
    system = two_receivers()
    # A SYSREF at LMFC / n^2: n is 1 for the first and 2 for the second
    config = system.solve({"first_sysref": 7.68e6, "second_sysref": 0.96e6})
    first, second = config["jesd_first"], config["jesd_second"]
    assert (first["bit_clock"], second["bit_clock"]) == (9830.4e6, 4915.2e6)
    assert first["multiframe_clock"] == 7.68e6
    assert second["multiframe_clock"] == 3.84e6
    outputs = config["clock"]["output_clocks"]
    assert set(outputs) == {
        f"{prefix}{name}_{clock}"
        for name in ("first", "second")
        for prefix, clock in (
            ("", "ref_clk"),
            ("", "sysref"),
            ("zcu102_", "ref_clk"),
            ("zcu102_", "device_clk"),
        )
    }
    assert outputs["first_sysref"]["rate"] == 7.68e6
    assert outputs["second_sysref"]["rate"] == 0.96e6
    # Lane rate / 40 on the FPGA: 245.76 and 122.88 MHz
    assert outputs["zcu102_first_device_clk"]["rate"] == 245.76e6
    assert outputs["zcu102_second_device_clk"]["rate"] == 122.88e6
    divisors = [
        converter._get_val(converter.config["lmfc_divisor_sysref"])
        for converter in system.converter
    ]
    assert divisors == [1, 2]
    for name, rate in (("first", 9830.4e6), ("second", 4915.2e6)):
        fpga = config[f"fpga_{name}"]
        assert fpga["vco"] / fpga["d"] == rate / (
            2 if fpga["type"] == "cpll" else 1
        )


def test_the_receiver_and_the_transmitter_of_one_part():
    # Two models of a single link, with the names they come with
    config = build(["adrv9009_rx", "adrv9009_tx"]).solve()
    assert {"jesd_ADRV9009_RX", "jesd_ADRV9009_TX"} < set(config)
    assert {"ADRV9009_RX_sysref", "ADRV9009_TX_sysref"} < set(
        config["clock"]["output_clocks"]
    )


@pytest.mark.parametrize(
    "part, vcxo",
    [
        ("ad9680", 125e6),
        ("ad9695", 125e6),
        ("ad9144", 125e6),
        ("ad9152", 125e6),
        ("ad9154", 125e6),
        ("ad9172", 122.88e6),
        ("ad9081_rx", 100e6),
        ("ad9081_tx", 100e6),
        ("ad9082_rx", 100e6),
        ("ad9209_rx", 100e6),
        ("ad9084_rx", 125e6),
        ("ad9084_tx", 125e6),
        ("adrv9009_rx", 122.88e6),
        ("adrv9009_tx", 122.88e6),
        ("adrv9371_rx", 122.88e6),
        ("adrv9371_tx", 122.88e6),
        ("ad9371_rx", 122.88e6),
        ("ad9371_tx", 122.88e6),
        ("ad9371_obs", 122.88e6),
    ],
)
def test_two_of_every_single_converter_have_distinct_variables(part, vcxo):
    system = two(part, vcxo=vcxo, carrier="vcu118")
    if part == "ad9084_tx":
        # Its default rate needs a lane rate no JESD204 class has
        for converter in system.converter:
            converter.datapath.cduc_interpolation = 8
            converter.datapath.fduc_enabled = [True] * 8
            converter.datapath.fduc_interpolation = 8
            converter.sample_clock = 125e6
    system.initialize()
    names = variable_names(system)
    assert len(names) == len(set(names))
    for converter in system.converter:
        # Dividers of a list have a variable, a rate or a single value none
        own = [n for n in names if n.startswith(converter.name + ".")]
        assert own, names


def test_the_only_converter_of_a_system_keeps_the_short_names():
    system = build("adrv9009")
    system.initialize()
    names = variable_names(system)
    assert {"adc_lmfc_divisor_sysref", "dac_lmfc_divisor_sysref"} < set(names)
    # Also a list of one, and a part that was in a larger system before
    system = two_receivers()
    system.initialize()
    assert "first.lmfc_divisor_sysref" in variable_names(system)
    del system.converter[1]
    system._model_reset()
    system.initialize()
    assert "lmfc_divisor_sysref" in variable_names(system)


@pytest.mark.parametrize("renamed", [False, True])
@pytest.mark.parametrize(
    "parts",
    [("adrv9009", "adrv9009"), ("adrv9009", "ad9371"), ("ad9081", "ad9081")],
)
def test_two_parts_with_the_same_links_are_refused(parts, renamed):
    system = build(list(parts))
    for index, converter in enumerate(system.converter):
        converter.name = f"chip{index}"
        for name in converter.nested_links if renamed else ():
            getattr(converter, name).name = f"{name}{index}"
        for _, link in system._links_of(converter):
            link.L = 1
    with pytest.raises(ValueError) as info:
        system._check_converter_names()
    text = str(info.value)
    assert "chip0 and chip1 both have the links adc, dac." in text
    assert "instances" in text


@pytest.mark.parametrize("sysref_source", ["clock", "none"])
def test_the_refusal_comes_before_the_model_is_built(sysref_source):
    # With renamed links no name is there twice in the solver, and the
    # outputs of the second part would be missing in the result
    system = build(["adrv9009", "adrv9009"])
    for index, converter in enumerate(system.converter):
        converter.name = f"chip{index}"
        for name in converter.nested_links:
            getattr(converter, name).name = f"{name}{index}"
            getattr(converter, name).sysref_source = sysref_source
    with pytest.raises(ValueError, match="both have the links adc, dac"):
        system.solve()
    assert not system.model.get_all_variables()


def test_two_converters_of_one_name_are_refused_behind_a_pll():
    system = build(["ad9680", "ad9680"], vcxo=125e6)
    for converter in system.converter:
        converter.sample_clock = 1e9
    for converter in system.converter:
        system.add_pll_inline("external_clock", 1e9, converter)
    with pytest.raises(ValueError, match="Duplicate converter names found"):
        system.solve()


def test_a_link_with_the_name_of_another_converter_is_refused():
    # adrv9009.adc has the name of adrv9009_rx
    system = build(["adrv9009", "adrv9009_rx"], carrier="zcu102")
    with pytest.raises(
        ValueError, match="names found: ADRV9009_RX.*converter.adc"
    ):
        system.solve()
    system.converter[1].name = "observation"
    config = system.solve()
    assert {"fpga_adc", "fpga_dac", "fpga_observation"} < set(config)


def test_two_parts_with_other_links_have_a_section_each():
    # Two ADRV9042, one on its first links and one on its second ones
    system = build(["adrv9042", "adrv9042"], carrier="vcu118")
    for index, converter in enumerate(system.converter):
        converter.name = f"chip{index}"
        converter.reference_clock = 122.88e6 * (index + 1)
        for name in ("framer0", "framer1", "deframer0", "deframer1"):
            getattr(converter, name).enabled = name.endswith(str(index))
        for link in converter._get_converters():
            link.set_quick_configuration_mode("M4L2Np16S1", "jesd204b")
            link.sample_clock = 122.88e6
            link.name = f"{converter.name}_{link.name}"
    config = system.solve()
    assert config["converter"] == []
    assert config["converter_chip0"]["reference_clock"] == 122.88e6
    assert config["converter_chip1"]["reference_clock"] == 245.76e6
    assert list(config["converter_chip0"]["links"]) == ["framer0", "deframer0"]
    assert list(config["converter_chip1"]["links"]) == ["framer1", "deframer1"]
