"""Drawing features for Xilinx FPGA designs."""

from typing import Dict, List, Optional

from adijif.converters.converter import converter as Converter
from adijif.draw import Layout, Node
from adijif.fpgas.fpga import fpga_link_size


class xilinx_draw:
    """Xilinx drawing features."""

    def _init_diagram(self) -> None:
        """Initialize the diagram for a Xilinx FPGA alone."""
        self.ic_diagram_node = None

        self.ic_diagram_node = Node(self.name)

        # Add generic transceiver since we don't know what is used until later
        transceiver = Node("Transceiver", ntype="transceiver")
        self.ic_diagram_node.add_child(transceiver)

        # Add Link layer JESD204 core
        jesd204_link = Node("JESD204-Link-IP", ntype="ip")
        self.ic_diagram_node.add_child(jesd204_link)

        # Add Transport Layer JESD204 core
        jesd204_transport = Node("JESD204-Transport-IP", ntype="ip")
        self.ic_diagram_node.add_child(jesd204_transport)

        # Add Application layer JESD204 core
        jesd204_application = Node("JESD204-Application-IP", ntype="ip")
        self.ic_diagram_node.add_child(jesd204_application)

        # Add connections
        self.ic_diagram_node.add_connection(
            {"from": transceiver, "to": jesd204_link}
        )
        self.ic_diagram_node.add_connection(
            {"from": jesd204_link, "to": jesd204_transport}
        )
        self.ic_diagram_node.add_connection(
            {
                "from": jesd204_transport,
                "to": jesd204_application,
                "type": "data",
            }
        )

    @staticmethod
    def _lane_rate_of(pll: Dict) -> float:
        """Work the lane rate out from the PLL of a transceiver.

        A lane sends a bit on both edges of the clock, so it runs at twice
        the VCO, less the dividers behind it. A QPLL of UltraScale and
        UltraScale+ and the LCPLL of Versal report the one at their output as
        ``clkout_rate``. The QPLL of a 7 series part always halves the VCO.
        A CPLL and the RPLL of Versal have no divider there.

        Args:
            pll (Dict): FPGA section of a solution, with ``type``, ``vco``
                and ``d``.

        Returns:
            float: Lane rate in bits per second.
        """
        behind_the_vco = 1 if pll["type"] in ("cpll", "rpll") else 2
        rate = pll.get("clkout_rate") or behind_the_vco
        return pll["vco"] * 2 / (rate * pll["d"])

    def _draw_phy(self, config: Dict, converter: Converter = None) -> tuple:
        """Draw the PHY layer for the Xilinx FPGA.

        Args:
            config (Dict): Configuration dictionary
            converter (Converter): Converter object (optional)

        Returns:
            tuple: Tuple of in_c, out_c, connect_to_input

        Raises:
            Exception: If unknown out_clk_select
        """
        # cfg = {
        #     "clocks": {"FPGA_REF": 500000000.0, "LINK_OUT_REF": 125000000.0},
        #     "fpga": {
        #         "type": "cpll",
        #         "m": 2,
        #         "d": 1,
        #         "n1": 5,
        #         "n2": 4,
        #         "vco": 5000000000.0,
        #         "sys_clk_select": "XCVR_CPLL",
        #         "progdiv": 40.0,
        #         "out_clk_select": "XCVR_PROGDIV_CLK",
        #         "separate_device_clock_required": 1,
        #         "transport_samples_per_clock": 8,
        #     },
        # }

        if converter:
            name = f"{self.name}_{converter.name.upper()}_ref_clk"
            ref_in_rate = config["clocks"][name]
        else:
            ref_in_rate = config["clocks"]["FPGA_REF"]

        phy = Node("JESD204-PHY-IP", ntype="phy")
        self.ic_diagram_node.add_child(phy)

        # PLL
        if config["fpga"]["type"] == "cpll":
            cpll = Node("CPLL", ntype="cpll")
            phy.add_child(cpll)

            # Put stuff in CPLL
            m = Node("M", ntype="divider")
            cpll.add_child(m)
            m.value = config["fpga"]["m"]

            pfd = Node("PFD", ntype="phase-frequency-detector")
            cpll.add_child(pfd)
            cpll.add_connection({"from": m, "to": pfd, "rate": ref_in_rate})

            cp = Node("CP", ntype="charge-pump")
            cpll.add_child(cp)
            cpll.add_connection({"from": pfd, "to": cp})

            lpf = Node("LPF", ntype="loop-filter")
            cpll.add_child(lpf)
            cpll.add_connection({"from": cp, "to": lpf})

            vco = Node("VCO", ntype="vco")
            cpll.add_child(vco)
            cpll.add_connection({"from": lpf, "to": vco})

            d = Node("D", ntype="divider")
            cpll.add_child(d)
            d.value = config["fpga"]["d"]
            cpll.add_connection(
                {"from": vco, "to": d, "rate": config["fpga"]["vco"]}
            )

            n1 = Node("N1", ntype="divider")
            cpll.add_child(n1)
            n1.value = config["fpga"]["n1"]
            cpll.add_connection({"from": vco, "to": n1})

            n2 = Node("N2", ntype="divider")
            cpll.add_child(n2)
            n2.value = config["fpga"]["n2"]
            cpll.add_connection({"from": n1, "to": n2})
            cpll.add_connection({"from": n2, "to": pfd})

            transceiver = Node("Transceiver", ntype="transceiver")
            phy.add_child(transceiver)
            phy.add_connection({"from": d, "to": transceiver})

            # Define common in/out
            in_c = m
            xcvr_out = d

        else:
            # A QPLL, or the RPLL or LCPLL of a Versal part
            pll_name = config["fpga"]["type"]
            qpll = Node(pll_name.upper(), ntype=pll_name)
            phy.add_child(qpll)

            # Put stuff in QPLL
            m = Node("M", ntype="divider")
            m.value = config["fpga"]["m"]
            qpll.add_child(m)

            pfd = Node("PFD", ntype="phase-frequency-detector")
            qpll.add_child(pfd)

            cp = Node("CP", ntype="charge-pump")
            qpll.add_child(cp)

            lpf = Node("LPF", ntype="loop-filter")
            qpll.add_child(lpf)

            vco = Node("VCO", ntype="vco")
            qpll.add_child(vco)

            n = Node("N", ntype="divider")
            n.value = config["fpga"].get("n_dot_frac", config["fpga"]["n"])
            qpll.add_child(n)

            # d2 = Node("/2", ntype="divider")
            # qpll.add_child(d2)

            d = Node("D", ntype="divider")
            d.value = config["fpga"]["d"]
            qpll.add_child(d)

            # Connect
            phy.add_connection({"from": m, "to": pfd})
            phy.add_connection({"from": pfd, "to": cp})
            phy.add_connection({"from": cp, "to": lpf})
            phy.add_connection({"from": lpf, "to": vco})
            phy.add_connection({"from": vco, "to": n})
            # TRX is DDR devices so it uses both clock edges
            #   (skipping /2 and *2 dividers)
            # phy.add_connection({"from": vco, "to": d2,
            #   "rate": config['fpga']['vco']})
            # phy.add_connection({"from": d2, "to": d,
            #   "rate": config['fpga']['vco'] / 2})
            phy.add_connection(
                {"from": vco, "to": d, "rate": config["fpga"]["vco"]}
            )
            phy.add_connection({"from": n, "to": pfd})

            xcvr_out = d
            in_c = m

        # The transceiver output is the lane rate
        xcvr_out_rate = self._lane_rate_of(config["fpga"])

        # Divider complex
        trx_dividers = Node("Transceiver Dividers", ntype="trx-dividers")
        phy.add_child(trx_dividers)

        if config["fpga"]["out_clk_select"] == "XCVR_OUTCLK_PCS":
            raise Exception("Only XCVR_PROGDIV_CLK supported for now")
        elif config["fpga"]["out_clk_select"] == "XCVR_OUTCLK_PMA":
            raise Exception("Only XCVR_PROGDIV_CLK supported for now")
        elif config["fpga"]["out_clk_select"] == "XCVR_REFCLK":
            rmux = Node("REFCLKSEL-Mux", ntype="mux")
            trx_dividers.add_child(rmux)
            connect_to_input = [rmux]

            smux = Node("SYSCLKSEL-Mux", ntype="mux")
            trx_dividers.add_child(smux)
            trx_dividers.add_connection(
                {"from": rmux, "to": smux, "rate": ref_in_rate}
            )

            out_rate = ref_in_rate
            out = smux

        elif config["fpga"]["out_clk_select"] == "XCVR_REFCLK_DIV2":
            rmux = Node("REFCLKSEL-Mux", ntype="mux")
            trx_dividers.add_child(rmux)
            # trx_dividers.add_connection(
            #     {"from": in_c, "to": rmux, "rate": ref_in_rate}
            # )
            connect_to_input = [rmux]

            smux = Node("SYSCLKSEL-Mux", ntype="mux")
            trx_dividers.add_child(smux)
            trx_dividers.add_connection(
                {"from": rmux, "to": smux, "rate": ref_in_rate}
            )

            div2 = Node("DIV2", ntype="divider")
            trx_dividers.add_child(div2)
            div2.value = 2
            trx_dividers.add_connection(
                {"from": smux, "to": div2, "rate": ref_in_rate}
            )

            out_rate = ref_in_rate / 2
            out = div2

        elif config["fpga"]["out_clk_select"] == "XCVR_PROGDIV_CLK":
            mux = Node("PLLCLKSEL-Mux", ntype="mux")
            mux.value = config["fpga"]["type"]
            trx_dividers.add_child(mux)
            phy.add_connection(
                {"from": xcvr_out, "to": mux, "rate": xcvr_out_rate}
            )

            cdr = Node("CDR", ntype="cdr")
            trx_dividers.add_child(cdr)
            trx_dividers.add_connection({"from": mux, "to": cdr})

            progdiv = Node("ProgDiv", ntype="divider")
            trx_dividers.add_child(progdiv)
            trx_dividers.add_connection({"from": cdr, "to": progdiv})

            out_rate = None
            if "progdiv" in config["fpga"]:
                progdiv.value = int(config["fpga"]["progdiv"])
                out_rate = xcvr_out_rate / config["fpga"]["progdiv"]
            # Else nothing runs from this clock, and no divider was chosen
            out = progdiv
            connect_to_input = []
        else:
            raise Exception(
                f"Unknown out_clk_select: {config['fpga']['out_clk_select']}"
            )

        out_mux = Node("OUTCLKSEL-Mux", ntype="mux")
        trx_dividers.add_child(out_mux)
        connection = {"from": out, "to": out_mux}
        if out_rate is not None:
            connection["rate"] = out_rate
        trx_dividers.add_connection(connection)

        return in_c, out_mux, connect_to_input, xcvr_out

    @staticmethod
    def _link_clock_rate(converter: Optional[Converter]) -> Optional[float]:
        """Rate of the link clock: lane rate / 40 or lane rate / 66.

        Args:
            converter (Converter): Converter of the link, or None for a
                diagram of the FPGA alone.

        Returns:
            Optional[float]: Rate in hertz, None without a converter.
        """
        if converter is None:
            return None
        div = 40 if converter.encoding == "8b10b" else 66
        return converter.bit_clock / div

    @staticmethod
    def _draw_other_chips(
        lo: Layout, converter: Converter, chips: int, jesd: Node
    ) -> List[Node]:
        """Add the other chips on the link of a converter to a diagram.

        Only their framer or deframer is drawn: the clock chip outputs that
        feed them are not modelled.

        Args:
            lo (Layout): Layout object that has the first chip.
            converter (Converter): Converter that stands for all chips.
            chips (int): Number of chips, the first included.
            jesd (Node): Framer or deframer of the first chip.

        Returns:
            List[Node]: Framer or deframer of each chip added.
        """
        found = []
        for number in range(2, chips + 1):
            chip = Node(
                f"{converter.name.upper()} chip {number}",
                ntype="jif-container-converter",
            )
            found.append(Node(jesd.name, ntype=jesd.ntype))
            chip.add_child(found[-1])
            lo.add_node(chip)
        return found

    def draw(
        self,
        config: Dict,
        lo: Layout = None,
        converters: List[Converter] = None,
    ) -> str:
        """Draw diagram in d2 language for IC alone with reference clock.

        Args:
            config (Dict): Clock settings
            lo (Layout): Layout object to draw on (optional)
            converters (List): List of converters to draw (optional)

        Returns:
            str: SVG data

        Raises:
            Exception: If no solution is saved
            Exception: If no converter is found
        """
        if not self._last_config:
            raise Exception("No solution to draw. Must call solve first.")

        system_draw = lo is not None

        if not system_draw:
            lo = Layout(f"{self.name} Example", theme=self.diagram_theme)
            converters = []
        else:
            # Verify lo is a Layout object
            assert isinstance(lo, Layout), "lo must be a Layout object"
            assert len(converters) == 1, "Only one converter supported"

        lo.add_node(self.ic_diagram_node)

        clocks = config["clocks"]
        device_clock_source = config["fpga"]["device_clock_source"]

        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
        else:
            for converter in converters:
                to_node = lo.get_node(
                    f"{self.name}_{converter.name.upper()}_ref_clk"
                )
                # Locate node connected to this one
                from_node = lo.get_connection(to=to_node.name)
                assert from_node, "No connection found"
                assert isinstance(from_node, list), "Connection must be a list"
                ref_in = from_node[0]["from"]
                lo.remove_node(to_node.name)

        # TO DO, ADD PHY PER CONVERTER
        if not converters:
            converters_first = None
        else:
            converters_first = converters[0]
        in_c, out_c, connect_to_input, xcvr_out = self._draw_phy(
            config, converters_first
        )

        if not system_draw:
            self.ic_diagram_node.add_connection(
                {"from": ref_in, "to": in_c, "rate": clocks["FPGA_REF"]}
            )

        else:
            for converter in converters:
                rcn = f"{self.name}_{converter.name.upper()}_ref_clk"
                assert rcn in clocks, f"Missing clock {rcn}"
                self.ic_diagram_node.add_connection(
                    {"from": ref_in, "to": in_c, "rate": clocks[rcn]}
                )
                if connect_to_input:
                    for c in connect_to_input:
                        self.ic_diagram_node.add_connection(
                            {"from": ref_in, "to": c, "rate": clocks[rcn]}
                        )

        # Delete Transceiver node
        self.ic_diagram_node.remove_child("Transceiver")

        # The device clock of a link that does not take it from the clock
        # chip has no clock there. Its rate is in the FPGA configuration.
        if system_draw:
            device_clock_name = (
                f"{self.name}_{converters_first.name.upper()}_device_clk"
            )
        else:
            device_clock_name = "LINK_OUT_REF"
        device_clock_rate = clocks.get(device_clock_name)
        if device_clock_source != "external" or device_clock_rate is None:
            device_clock_rate = config["fpga"].get(
                "device_clock_rate", device_clock_rate
            )

        # Connect device clock to JESD204-Link-IP and JESD204-Transport-IP
        from_clock_chip = None
        if system_draw and device_clock_name in clocks:
            # Locate node connected to the output of the clock chip
            from_node = lo.get_connection(to=device_clock_name)
            assert from_node, "No connection found"
            assert isinstance(from_node, list), "Connection must be a list"
            from_clock_chip = from_node[0]["from"]
            lo.remove_node(device_clock_name)

        link_clock = out_c
        if converters_first is not None:
            ratio = self._get_out_clk_ratio(converters_first.jesd_class)
            if ratio != 1:
                link_clock = Node("OUTCLK-Divider", ntype="divider")
                link_clock.value = ratio
                self.ic_diagram_node.add_child(link_clock)
                self.ic_diagram_node.add_connection(
                    {
                        "from": out_c,
                        "to": link_clock,
                        "rate": ratio * self._link_clock_rate(converters_first),
                    }
                )

        if device_clock_source == "external":
            device_clock = from_clock_chip
            if not system_draw:
                device_clock = Node("Device Clock", ntype="input")
                lo.add_node(device_clock)
        elif device_clock_source == "link_clock":
            device_clock = link_clock
        elif device_clock_source == "ref_clock":
            device_clock = ref_in
        elif device_clock_source == "fabric":
            # What it runs from is not modelled, so it has no input
            device_clock = Node("Clock-Generator", ntype="ip")
            self.ic_diagram_node.add_child(device_clock)
        else:
            raise Exception(
                f"Unknown device clock source: {device_clock_source}"
            )
        assert device_clock is not None, f"Missing clock {device_clock_name}"

        # Connect the link clock to JESD204-Link-IP. Nothing runs from the
        # output clock of the transceiver when it comes from the device clock
        from_device_clock = (
            config["fpga"].get("link_clock_source") == "device_clock"
        )
        self.ic_diagram_node.add_connection(
            {
                "from": device_clock if from_device_clock else link_clock,
                "to": self.ic_diagram_node.get_child("JESD204-Link-IP"),
                "rate": self._link_clock_rate(converters_first)
                or device_clock_rate,
            }
        )
        for core in ("JESD204-Link-IP", "JESD204-Transport-IP"):
            self.ic_diagram_node.add_connection(
                {
                    "from": device_clock,
                    "to": self.ic_diagram_node.get_child(core),
                    "rate": device_clock_rate,
                }
            )

        # Each converter draw places a "remote" node at the top of the
        # layout that stands in for the FPGA-side end of the JESD link.
        # ADCs place a top-level "JESD204 Deframer" (the FPGA receives
        # framed data) and put a "JESD204 Framer" child on the converter
        # IC. DACs are reversed: a top-level "JESD204 Framer" stands in
        # for the FPGA-side framer, and the converter IC has a
        # "JESD204 Deframer" child. The FPGA draw replaces those
        # placeholders with SERDES + link + transport children inside
        # this IC's diagram.
        is_dac = bool(converters) and (
            converters[0].converter_type.upper() == "DAC"
        )
        converter_jesd_child = (
            "JESD204 Deframer" if is_dac else "JESD204 Framer"
        )
        remote_node_name = "JESD204 Framer" if is_dac else "JESD204 Deframer"

        # Connect SYSREF to JESD204-Link-IP. A subclass 0 link has none, and
        # what its converter is connected to is something else.
        sysref = None
        if config["fpga"].get("sysref_source") == "fabric":
            # A counter on the device clock, for both ends of the link
            sysref = Node("SYSREF-Generator", ntype="ip")
            self.ic_diagram_node.add_child(sysref)
            self.ic_diagram_node.add_connection(
                {
                    "from": device_clock,
                    "to": sysref,
                    "rate": device_clock_rate,
                }
            )
            for converter in converters:
                parent = lo.get_node(converter.name.upper())
                lo.add_connection(
                    {
                        "from": sysref,
                        "to": parent.get_child(converter_jesd_child),
                        "rate": config["fpga"]["sysref_rate"],
                    }
                )
        elif not system_draw:
            sysref = Node("SYSREF", ntype="input")
            lo.add_node(sysref)
        else:
            for converter in converters:
                if not converter._takes_sysref:
                    continue
                parent = lo.get_node(converter.name.upper())
                to_node = parent.get_child(converter_jesd_child)
                # Locate node connected to this one
                from_node = lo.get_connection(to=to_node.name)
                assert from_node, "No connection found"
                assert isinstance(from_node, list), "Connection must be a list"
                sysref = from_node[0]["from"]
                # lo.remove_node(to_node.name)

        # An output with SYSREF for the FPGA alone, which any part can make
        fpga_sysref = f"{self.name}_sysref"
        if system_draw and fpga_sysref in clocks:
            from_node = lo.get_connection(to=fpga_sysref)
            assert from_node, "No connection found"
            sysref = from_node[0]["from"]
            lo.remove_node(fpga_sysref)

        if sysref is not None:
            connection = {
                "from": sysref,
                "to": self.ic_diagram_node.get_child("JESD204-Link-IP"),
                "type": "sysref",
            }
            if system_draw and fpga_sysref in clocks:
                connection["rate"] = clocks[fpga_sysref]
            self.ic_diagram_node.add_connection(connection)

        # Update with config settings

        # Datapath

        # Replace the converter-side remote placeholder with a SERDES
        # node owned by JESD204-PHY-IP, then chain through link + transport.
        new_serdes = None
        lanes = 0
        if system_draw:
            size = fpga_link_size(
                config["fpga"], {"M": converter.M, "L": converter.L}
            )
            lanes = size["L"]
            remote_node = lo.get_node(remote_node_name)
            assert remote_node, f"No {remote_node_name} found in layout"
            parent = lo.get_node(converter.name.upper())
            converter_jesd = parent.get_child(converter_jesd_child)
            assert converter_jesd, (
                f"No {converter_jesd_child} found on {converter.name}"
            )

            lo.remove_node(remote_node_name)
            phy_parent = self.ic_diagram_node.get_child("JESD204-PHY-IP")
            new_serdes_label = "SERIALIZER" if is_dac else "DESERIALIZER"
            new_serdes = Node(new_serdes_label, ntype="serdes")
            phy_parent.add_child(new_serdes)
            lo.add_connection(
                {
                    "from": xcvr_out,
                    "to": new_serdes,
                    "rate": converter.bit_clock,
                }
            )
            # Each lane traverses the cable. For ADCs the converter
            # framer drives the FPGA deserializer; for DACs the FPGA
            # serializer drives the converter deframer.
            # Every chip on the link brings its own lanes.
            others = self._draw_other_chips(
                lo, converter, size["instances"], converter_jesd
            )
            for chip_jesd in (converter_jesd, *others):
                for _ in range(lanes // size["instances"]):
                    lane_rate = converter.bit_clock
                    src, dst = (
                        (new_serdes, chip_jesd)
                        if is_dac
                        else (chip_jesd, new_serdes)
                    )
                    lo.add_connection(
                        {
                            "from": src,
                            "to": dst,
                            "rate": lane_rate,
                            "type": "data",
                        }
                    )

        if system_draw:
            # Add the link-layer counterpart to the SERDES.
            link_layer = self.ic_diagram_node.get_child("JESD204-Link-IP")
            assert link_layer, "No JESD204-Link-IP found in layout"
            link_child_label = (
                "Link Layer Encoder" if is_dac else "Link Layer Decoder"
            )
            link_child_ntype = "encoder" if is_dac else "decoder"
            link_child = Node(link_child_label, ntype=link_child_ntype)
            link_layer.add_child(link_child)
            div = 40 if converter.encoding == "8b10b" else 66
            for _ in range(lanes):
                src, dst = (
                    (link_child, new_serdes)
                    if is_dac
                    else (new_serdes, link_child)
                )
                lo.add_connection(
                    {
                        "from": src,
                        "to": dst,
                        "rate": converter.bit_clock / div,
                        "type": "data",
                    }
                )

        if system_draw:
            # Add the transport-layer counterpart.
            transport_layer = self.ic_diagram_node.get_child(
                "JESD204-Transport-IP"
            )
            assert transport_layer, "No JESD204-Transport-IP found in layout"
            transport_label = "JESD204 Framer" if is_dac else "JESD204 Deframer"
            transport_ntype = "framer" if is_dac else "deframer"
            transport_child = Node(transport_label, ntype=transport_ntype)
            transport_layer.add_child(transport_child)
            src, dst = (
                (transport_child, link_child)
                if is_dac
                else (link_child, transport_child)
            )
            lo.add_connection(
                {
                    "from": src,
                    "to": dst,
                    "rate": converter.bit_clock / div,
                    "type": "data",
                }
            )
            # Remove the default link↔transport connection added by
            # `_init_diagram` — the chain now flows through the
            # encoder/decoder children we just attached.
            self.ic_diagram_node.remove_connection(
                from_s=link_layer.name, to=transport_layer.name
            )

        if not system_draw:
            return lo.draw()
