"""Drawing features for AD9172."""

from typing import Dict, Optional

from adijif.draw import Layout, Node  # type: ignore # isort: skip  # noqa: I202


class ad9172_draw:
    """AD9172 drawing features."""

    _system_draw = False
    show_rates = True

    def _init_diagram(self) -> None:
        """Initialize diagram for AD9172.

        The two DACs are one node, and so are the channel datapaths in use:
        the modulator switch decides which of them a DAC gets.
        """
        self._diagram_output_dividers = []
        self.ic_diagram_node = Node(self.name)

        nodes = [
            Node("JESD204 Deframer", ntype="jesd204deframer"),
            Node("Channel Interpolation", ntype="duc"),
            Node("Main Interpolation", ntype="duc"),
            Node("DACs", ntype="dac"),
        ]
        nodes[-1].shape = "parallelogram"
        for node in nodes:
            self.ic_diagram_node.add_child(node)
        for source, sink in zip(nodes, nodes[1:], strict=False):
            self.ic_diagram_node.add_connection({"from": source, "to": sink})

    def _draw_on_chip_pll(self, ref_clock: float) -> Node:
        """Add the on-chip PLL between the device clock and the DACs.

        Args:
            ref_clock (float): Rate of the device clock in hertz.

        Returns:
            Node: Where the device clock goes in.

        Raises:
            Exception: If the dividers are not solved yet
        """
        if "ad9172_ref_clk" not in self.config:
            raise Exception("No solution to draw. Must call solve first.")
        pll = self.get_config()["pll_config"]
        chip, dacs = (
            self.ic_diagram_node,
            self.ic_diagram_node.get_child("DACs"),
        )
        m_div = Node("M", ntype="divider")
        m_div.value = str(pll["m_div"])
        pfd = Node("PFD", ntype="phase-frequency-detector")
        vco = Node("VCO", ntype="voltage-controlled-oscillator")
        n_div = Node("N", ntype="divider")
        n_div.value = f"8 x {pll['n_div']}"
        vco_div = Node("VCO Divider", ntype="divider")
        vco_div.value = str(pll["vco_div"])
        for node in (m_div, pfd, vco, n_div, vco_div):
            chip.add_child(node)

        pfd_rate = ref_clock / pll["m_div"]
        vco_rate = self.converter_clock * pll["vco_div"]
        for source, sink, rate in (
            (m_div, pfd, pfd_rate),
            (pfd, vco, None),
            (vco, n_div, vco_rate),
            (n_div, pfd, pfd_rate),
            (vco, vco_div, vco_rate),
            (vco_div, dacs, self.converter_clock),
        ):
            connection = {"from": source, "to": sink}
            if rate is not None:
                connection["rate"] = rate
            chip.add_connection(connection)
        return m_div

    def draw(
        self,
        clocks: Dict,
        lo: Optional[Layout] = None,
        clock_chip_node: Optional[Node] = None,
    ) -> str:
        """Draw diagram in d2 language for AD9172.

        Args:
            clocks (Dict): Dictionary of clocks
            lo (Layout): Layout object to add to. Defaults to None.
            clock_chip_node (Node): Node to connect to. Defaults to None.

        Returns:
            str: Diagram in d2 language

        Raises:
            Exception: If the on-chip PLL has no solution yet
        """
        system_draw = lo is not None

        if not system_draw:
            lo = Layout(f"{self.name} Example", theme=self.diagram_theme)
            lo.show_rates = self.show_rates
        else:
            assert isinstance(lo, Layout), "lo must be a Layout object"
        # The name and the clocking option can differ from the last drawing
        self._init_diagram()
        lo.add_node(self.ic_diagram_node)

        # Match exactly: an `endswith` check would also match the FPGA's
        # `{fpga.name}_{conv.name}_ref_clk` and the converter would later
        # `lo.remove_node` it, breaking the FPGA draw.
        ref_clk_key = next(key for key in clocks if self._is_ref_clk(key))
        ref_clock = clocks[ref_clk_key]
        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
        else:
            to_node = lo.get_node(ref_clk_key)
            from_node = lo.get_connection(to=to_node.name)
            assert from_node, "No connection found"
            assert isinstance(from_node, list), "Connection must be a list"
            assert len(from_node) == 1, "Only one connection allowed"
            ref_in = from_node[0]["from"]
            # Remove to_node since it is not needed
            lo.remove_node(to_node.name)

        if self.clocking_option == "integrated_pll":
            clock_in = self._draw_on_chip_pll(ref_clock)
        else:
            clock_in = self.ic_diagram_node.get_child("DACs")
        lo.add_connection({"from": ref_in, "to": clock_in, "rate": ref_clock})

        # The data goes through both interpolation stages
        rate = self.sample_clock
        source = "JESD204 Deframer"
        for name, factor in (
            ("Channel Interpolation", self.channel_interpolation),
            ("Main Interpolation", self.main_interpolation),
        ):
            self.ic_diagram_node.get_child(name).value = str(factor)
            self.ic_diagram_node.update_connection(source, name, rate)
            source, rate = name, rate * factor
        self.ic_diagram_node.update_connection(source, "DACs", rate)

        deframer = self.ic_diagram_node.get_child("JESD204 Deframer")
        self._draw_sysref(
            clocks, f"{self.name}_sysref", lo, deframer, system_draw
        )

        # Connect Remote Framer
        remote_framer = Node("JESD204 Framer", ntype="framer")
        lo.add_node(remote_framer)
        for _ in range(self.L):
            lo.add_connection(
                {"from": remote_framer, "to": deframer, "rate": self.bit_clock}
            )

        if not system_draw:
            return lo.draw()
