"""Cross part connector methods for system models."""

from typing import Any, Dict, List, Tuple, Union

import numpy as np

from adijif.clocks.clock import clock as clockc
from adijif.converters.converter import converter as convc
from adijif.fpgas.fpga import fpga as fpgac
from adijif.gekko_trans import RATE_TOLERANCE, _is_known
from adijif.plls.pll import pll as pllc
from adijif.registry import get_component_class

_MISSING_DIVIDERS = {
    "fraction": (
        ". No whole feedback divider that the link may have makes the lane "
        "rate of {links}. The LCPLL can add a fraction to the divider: set "
        "fpga.xcvr_pll_fractional_n to allow it"
    ),
    "settings": (
        ". No feedback divider makes the lane rate of {links}. Without these "
        "settings another PLL or reference divider M of the transceiver does"
    ),
    "settings and fraction": (
        ". No feedback divider makes the lane rate of {links}. Without these "
        "settings the LCPLL does, with a fraction: set "
        "fpga.xcvr_pll_fractional_n as well to allow it"
    ),
    "any": (
        ". No feedback divider of a transceiver PLL, whole or with a "
        "fraction, makes the lane rate of {links}. It has to be exact, and a "
        "fraction has up to 2**24 steps. Another transceiver reference is "
        "needed"
    ),
}
"""What to say of the links that lack a divider, by what
``xilinx._missing_divider`` finds."""


class SystemPLL:
    """PLL helper methods for System models."""

    _plls_sysref = []

    @property
    def plls_sysref(self) -> List[pllc]:
        """External PLLs used as SYSREF sources for converters and FPGA.

        Returns:
            List: List of PLL objects
        """
        return self._plls_sysref

    def get_sysref_pll_by_name(self, name: str) -> Union[pllc, None]:
        """Get PLL object by name.

        Args:
            name (str): Name of PLL

        Returns:
            PLL object if found, else None

        Raises:
            ValueError: If PLL with name is not found in system PLLs
        """
        for pll in self._plls_sysref:
            if pll.name == name:
                return pll
        raise ValueError(f"PLL with name {name} not found in system PLLs.")

    def add_pll_sysref(
        self,
        pll_name: str,
        clk: Union[clockc, int, float],
        cnv: convc = None,
        fpga: fpgac = None,
        bsync_reference: Union[clockc, int, float] = None,
    ) -> None:
        """Add External PLL to system between clock chip, converter and FPGA.

        Args:
            pll_name (str): Name of PLL class
            clk (Union[clockc, int, float]): Clock chip reference or frequency in hertz
            cnv (convc): Converter of the system to be driven by PLL. A part
                with several links as a whole
            fpga (fpgac): FPGA to be driven by PLL. With a converter as
                well, the solution has an output for the FPGA only if
                ``fpga.request_sysref`` is set. Without one the PLL makes
                SYSREF for the FPGA alone, at the rate the links have, and
                the clock chip makes that of the converters
            bsync_reference (Union[clockc, int, float]): Optional clock to be used as BSYNC reference for PLL. If not provided, BSYNC will not be synchronized to any reference.

        Raises:
            ValueError: The part makes no SYSREF, or ``cnv`` is no converter
                of this system.
        """
        assert cnv or fpga, "Converter or FPGA must be connected to PLL"
        pll_class = get_component_class("pll", pll_name)
        if not pll_class.makes_sysref:
            raise ValueError(
                f"{pll_class.name} makes no SYSREF. Use it with "
                "add_pll_inline, for the device clock of a converter"
            )
        if cnv:
            self._check_converter_of_the_system(cnv)
        self._prepare_topology_change()
        pll = pll_class(self.model, solver=self.solver)
        self._plls_sysref.append(pll)
        pll._connected_to_output = []
        pll._ref = clk
        pll._feeds_converter = cnv is not None
        pll._feeds_fpga = fpga is not None
        if cnv:
            pll._converter_name = cnv.name
            if hasattr(cnv, "_nested") and cnv._nested:
                # If the converter has nested references (like MxFE)
                # we need to ensure all nested names are connected
                names = cnv._nested
                for name in names:
                    pll._connected_to_output.append(name)
            else:
                pll._connected_to_output.append(cnv.name)
        if fpga:
            pll._connected_to_output.append(fpga.name)
        if bsync_reference:
            pll._prepare_bsync_reference(bsync_reference)

    def _get_ref_clock(
        self, conv: convc, config: dict, clock_names: List[str]
    ) -> Tuple[dict, List[str]]:
        config[f"{conv.name}_ref_clk"] = self.clock.request_clock_constraint(
            f"{conv.name}_ref_clk"
        )
        clock_names.append(f"{conv.name}_ref_clk")
        return config, clock_names

    def _get_ref_clock_bsync(
        self, pll: pllc, config: dict, clock_names: List[str]
    ) -> Tuple[dict, List[str]]:
        """Get BSYNC reference clock from clock chip for given SYSREF PLL.

        This is needed to ensure BSYNC is synchronized to the same reference as
        the PLL output that is used as SYSREF for the converter and FPGA.

        Args:
            pll (pllc): PLL object for which to get BSYNC reference clock
            config (dict): Current configuration dictionary to add clock constraint to
            clock_names (List[str]): List of clock names to add new clock name to

        Returns:
            Tuple of updated config dictionary and clock names list
        """
        config[f"{pll.name}_bsync_reference"] = (
            self.clock.request_clock_constraint(f"{pll.name}_bsync_reference")
        )
        clock_names.append(f"{pll.name}_bsync_reference")
        return config, clock_names

    def _get_ref_clock_fpga(
        self,
        conv: convc,
        config: dict,
        clock_names: List[str],
    ) -> Tuple[dict, List[str]]:
        """Ask the clock chip for the FPGA clocks of a converter.

        Every link gets a transceiver reference. The device clock is only
        asked for where the FPGA can take it from the clock chip.
        """
        for name, link in self._links_of(conv):
            kinds = ["ref_clk"]
            if self.fpga._takes_device_clock(link):
                kinds.append("device_clk")
            for kind in kinds:
                key = f"{name}_fpga_{kind}"
                output = f"{self.fpga.name}_{name}_{kind}"
                config[key] = self.clock.request_clock_constraint(output)
                clock_names.append(key)
                self._clock_solution_names[key] = output

        return config, clock_names

    def _get_ext_sysref_clock(
        self, name: str, config: dict, clock_names: List[str]
    ) -> Tuple[bool, dict, List[str]]:
        found = False
        if self._plls_sysref:
            for pll in self._plls_sysref:
                if name in pll._connected_to_output:
                    config[f"{name}_sysref"] = pll.request_clock_constraint(
                        f"{name}_sysref"
                    )
                    clock_names.append(f"{name}_sysref")
                    found = True
                    break
        return found, config, clock_names

    def _links_with_sysref_of_the_clock_chip(self) -> List[str]:
        """Name the links that ask the clock chip for their SYSREF.

        Returns:
            List[str]: Names of the links that take SYSREF and are attached
            to no SYSREF PLL.
        """
        of_a_pll = {
            name
            for pll in self._plls_sysref
            for name in pll._connected_to_output
        }
        return [
            name
            for name, link in self._named_links()
            if link._takes_sysref and name not in of_a_pll
        ]

    def _prepare_sysref(self) -> None:
        """Tell the clock chip and the links who makes which SYSREF."""
        names = self._links_with_sysref_of_the_clock_chip()
        of_the_chip = list(names)
        if self._fpga_gets_sysref and not self._sysref_plls_of_the_fpga():
            of_the_chip.append(self.fpga.name)
        self.clock._check_sysref_use(of_the_chip)
        limits = [
            link._sysref_max_hz
            for name, link in self._named_links()
            if name in names and link._sysref_max_hz is not None
        ]
        limit = None
        if self.clock._generates_sysref and limits:
            limit = min(limits)
        self.clock._sysref_limit = limit
        for name, link in self._named_links():
            link._sysref_from_generator = (
                self.clock._generates_sysref and name in names
            )
            link._generator_sysref_max = limit
            if name in names:
                self.clock._check_sysref_of(name, link)

    def _require_sysref_of_the_chip(
        self,
        name: str,
        link: convc,
        output: Any,  # noqa: ANN401
        required: Any,  # noqa: ANN401
    ) -> None:
        """Tie the SYSREF the clock chip makes to the one a link needs.

        Args:
            name (str): Name of the link.
            link (convc): The link.
            output (Any): SYSREF of the clock chip.
            required (Any): SYSREF the converter model asks for.
        """
        self.clock._require_sysref(output, required, f"{name}_sysref")
        limit = self.clock._sysref_limit
        if limit is not None and not _is_known(link.multiframe_clock):
            # A rate search. Else the divisors of the link keep the limit
            self.clock._add_equation([output <= limit])

    def _describe_sysref_limit(self) -> str:
        """Say what limits SYSREF, for a failed solve that can be due to it.

        Returns:
            str: A sentence to append, empty without a limit in the model or
            when nothing in the settings asks for a faster SYSREF.
        """
        limit = self.clock._sysref_limit
        if limit is None or not self._can_ask_for_more_than(limit):
            return ""
        links = [
            name
            for name, link in self._named_links()
            if link._sysref_from_generator and link._sysref_max_hz is not None
        ]
        return (
            f". The reason can be that SYSREF is held to {limit} Hz at most, "
            f"which is what {', '.join(links)} can take"
        )

    def _describe_missing_dividers(self) -> str:
        """Say which links lack a divider, for a solve that found nothing.

        Returns:
            str: Sentences to append, empty unless the reference of a link
            is given and no feedback divider the link may have makes its
            lane rate.
        """
        missing_divider = getattr(self.fpga, "_missing_divider", None)
        if missing_divider is None:
            return ""
        rates = dict(self._given_rates())
        for record in self._clock_constraints:
            if record.kind == "equal_to" and record.is_numeric:
                rates[record.name] = record.value
        found: Dict[str, List[str]] = {}
        for name, link in self._named_links():
            reference = rates.get(
                f"{name}_fpga_ref_clk",
                rates.get(f"{self.fpga.name}_{name}_ref_clk"),
            )
            missing = reference and missing_divider(link, reference)
            if missing:
                item = (
                    f"{name} ({link.bit_clock / 1e9:.10g} Gbps from "
                    f"{reference / 1e6:.10g} MHz)"
                )
                if missing.startswith("settings"):
                    settings = self.fpga._pll_settings(link)
                    item += " with " + " and ".join(
                        f"fpga.{setting}" for setting in settings
                    )
                found.setdefault(missing, []).append(item)
        return "".join(
            _MISSING_DIVIDERS[missing].format(links=", ".join(links))
            for missing, links in found.items()
        )

    def _can_ask_for_more_than(self, limit: Union[int, float]) -> bool:
        """Say whether a setting can ask the generator for a faster SYSREF.

        Without one the limit takes no solution away: the generator and the
        links go down to a lower rate that fits just as well. This can say
        yes where the reason is another one, and the message is worded for
        that. A constraint written to the solver model directly is not seen.

        Args:
            limit (int, float): Highest SYSREF of the model in hertz.

        Returns:
            bool: True for a K divider that is not free, a rate above the
            limit that is given or that a clock constraint asks for, a
            constraint to another clock, and a lower bound above half the
            limit: there may be no whole fraction of the multiframe clocks
            between the two.
        """
        if self.clock._sysref_divider_is_set:
            return True
        names = {
            f"{name}_sysref"
            for name, link in self._named_links()
            if link._sysref_from_generator
        }
        if not self._sysref_plls_of_the_fpga():
            names.add("fpga_sysref")
        given = self.clock._given_rates()
        if any(given.get(name, 0) > limit for name in names):
            return True
        return any(
            not record.is_numeric
            or np.max(record.value)
            > (limit / 2 if record.kind == "min" else limit)
            for record in self._clock_constraints
            if record.name in names and record.kind != "max"
        )

    def _sysref_plls_of_the_fpga(self) -> List[pllc]:
        """List the SYSREF PLLs the FPGA was attached to.

        Returns:
            List[pllc]: One at most in a system that solves with a SYSREF
            for the FPGA.
        """
        return [pll for pll in self._plls_sysref if pll._feeds_fpga]

    @property
    def _fpga_gets_sysref(self) -> bool:
        """Whether the solution has an output with SYSREF for the FPGA.

        ``fpga.request_sysref`` asks for it, and so does a SYSREF PLL that
        feeds nothing else.
        """
        return bool(self.fpga.request_sysref) or any(
            not pll._feeds_converter for pll in self._sysref_plls_of_the_fpga()
        )

    def _check_sysref_for_the_fpga(self) -> None:
        """Refuse a SYSREF for the FPGA that has no source or no rate.

        Raises:
            ValueError: The FPGA is left out of the solve, two PLLs make
                SYSREF for it, or no link takes a SYSREF whose rate it
                could have.
        """
        if not self._fpga_gets_sysref:
            return
        plls = self._sysref_plls_of_the_fpga()
        asks = (
            "fpga.request_sysref asks for"
            if self.fpga.request_sysref
            else "The SYSREF PLL "
            + ", ".join(p.name for p in plls if not p._feeds_converter)
            + " makes only"
        )
        asks += f" a SYSREF for the {self.fpga.name}"
        if not self.enable_fpga_clocks:
            raise ValueError(f"{asks}, and enable_fpga_clocks is off")
        if len(plls) > 1:
            raise ValueError(
                f"{asks}, and it is attached to several SYSREF PLLs: "
                f"{', '.join(pll.name for pll in plls)}. Give the FPGA to one "
                "add_pll_sysref"
            )
        links = self._named_links()
        if any(link._takes_sysref for _, link in links):
            return
        raise ValueError(
            f"{asks}. It has the rate the SYSREF of the links has, and none "
            "takes one: sysref_source is "
            + ", ".join(f"{link.sysref_source!r} for {n}" for n, link in links)
        )

    def _get_sysref_clock_fpga(self, config: dict, requests: dict) -> dict:
        """Get the SYSREF of the FPGA, at the rate every link has.

        Args:
            config (dict): Clocks of the system by name.
            requests (dict): SYSREF the converter model asks for, by the
                name of every link that takes one.

        Returns:
            dict: ``config`` with ``fpga_sysref``.
        """
        output = f"{self.fpga.name}_sysref"
        plls = self._sysref_plls_of_the_fpga()
        sysref = (
            plls[0].request_clock_constraint(output)
            if plls
            else self.clock.request_sysref_constraint(output)
        )
        config["fpga_sysref"] = sysref
        self._clock_solution_names["fpga_sysref"] = output
        for name, required in requests.items():
            if _is_known(sysref) and _is_known(config[f"{name}_sysref"]):
                # Two given rates, which say more than a failed solve
                required = config[f"{name}_sysref"]
            self._hold_rates_together(sysref, required, output)
        return config

    def _hold_rates_together(
        self,
        sysref: Any,  # noqa: ANN401
        required: Any,  # noqa: ANN401
        output: str,
    ) -> None:
        """Tie one SYSREF to the rate of one more link.

        They are held together within :data:`RATE_TOLERANCE`, not with one
        equality per link: the SYSREF is one float expression, and CP
        Optimizer can break one of two equalities on it.

        Args:
            sysref (Any): SYSREF of the output.
            required (Any): SYSREF the converter model asks for.
            output (str): Name of the output, for an error message.
        """
        if self.solver == "gekko" or _is_known(sysref):
            self.clock._connect_rates(sysref, required, output)
            return
        above = 1 + RATE_TOLERANCE
        self.clock._add_equation(
            [sysref <= required * above, required <= sysref * above]
        )

    def _get_sysref_clock(
        self, conv: convc, config: dict, clock_names: List[str]
    ) -> Tuple[dict, List[str]]:
        if conv._nested:  # MxFE, Transceivers
            assert isinstance(conv._nested, list)
            names = conv._nested
            for name in names:
                if not getattr(conv, name)._takes_sysref:
                    continue
                # Check if we want to use external PLL for SYSREF
                found, config, clock_names = self._get_ext_sysref_clock(
                    name, config, clock_names
                )
                if not found:
                    # Use clock chip for SYSREF
                    config[f"{name}_sysref"] = (
                        self.clock.request_sysref_constraint(f"{name}_sysref")
                    )
                    clock_names.append(f"{name}_sysref")
        elif conv._takes_sysref:
            found, config, clock_names = self._get_ext_sysref_clock(
                conv.name, config, clock_names
            )
            if not found:
                # Use clock chip for SYSREF
                config[f"{conv.name}_sysref"] = (
                    self.clock.request_sysref_constraint(f"{conv.name}_sysref")
                )
                clock_names.append(f"{conv.name}_sysref")
        return config, clock_names

    def __apply_ext_sysref_constraint(
        self, name: str, request: str, config: dict, sys_refs: List[str]
    ) -> Tuple[bool, List[str]]:
        found = False
        if self._plls_sysref:
            for pll in self._plls_sysref:
                if name in pll._connected_to_output:
                    self.clock._add_equation(
                        config[f"{name}_sysref"] == request
                    )
                    sys_refs.append(config[f"{name}_sysref"])
                    found = True
                    break
        return found, sys_refs

    def _apply_sysref_constraint(
        self,
        device: convc,
        clks: List[str],
        config: str,
        sys_refs: List[str],
    ) -> List[str]:
        if device._nested:
            names = device._nested
            # A SYSREF PLL has one rate for every output: the one the first
            # link that takes SYSREF asks for. It has to suit the other
            # links as well where their multiframe clock or the ratios set
            # for them are others
            requests = [
                (
                    clks[i + 1],
                    getattr(device, name).multiframe_clock,
                    getattr(device, name)._set_sysref_ratios,
                )
                for i, name in enumerate(names)
                if getattr(device, name)._takes_sysref
            ]
            for i, name in enumerate(names):
                if not getattr(device, name)._takes_sysref:
                    continue
                found, sys_refs = self.__apply_ext_sysref_constraint(
                    name, requests[0][0], config, sys_refs
                )
                link = getattr(device, name)
                both = (link.multiframe_clock, requests[0][1])
                same = (
                    all(map(_is_known, both))
                    and both[0] == both[1]
                    and link._set_sysref_ratios == requests[0][2]
                )
                if found and clks[i + 1] is not requests[0][0] and not same:
                    self._hold_rates_together(
                        config[f"{name}_sysref"], clks[i + 1], f"{name}_sysref"
                    )
                if not found:
                    self._require_sysref_of_the_chip(
                        name,
                        getattr(device, name),
                        config[f"{name}_sysref"],
                        clks[i + 1],
                    )
                    sys_refs.append(config[f"{name}_sysref"])
        elif device._takes_sysref:
            found, sys_refs = self.__apply_ext_sysref_constraint(
                device.name, clks[1], config, sys_refs
            )
            if not found:
                self._require_sysref_of_the_chip(
                    device.name,
                    device,
                    config[f"{device.name}_sysref"],
                    clks[1],
                )
                sys_refs.append(config[f"{device.name}_sysref"])

        return sys_refs
