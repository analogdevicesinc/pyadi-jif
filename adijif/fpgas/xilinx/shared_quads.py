"""Links in one transceiver quad, which share the PLLs of the quad."""

import math
from itertools import combinations
from typing import Any, Dict, List, Optional, Sequence, Tuple

from docplex.cp.modeler import if_then, logical_and, logical_or

from ...converters.converter import converter as conv
from ...gekko_trans import RATE_TOLERANCE, _is_known


def _as_list(value: Any) -> List:
    """Read one item as a list of one.

    Args:
        value (Any): An item, or a list or tuple of them.

    Returns:
        List: The items.
    """
    return list(value) if isinstance(value, (list, tuple)) else [value]


class xilinx_shared_quads:
    """Settings and rules for links whose lanes are in one quad.

    A quad of a 7 series, UltraScale or UltraScale+ part has four channels
    and one COMMON block. The COMMON has the QPLLs and one set of attributes
    for each: the reference, the input divider M (QPLL_REFCLK_DIV), the
    feedback divider N (QPLL_FBDIV) and, on UltraScale and UltraScale+, the
    output rate (QPLL_CLKOUT_RATE) and the fractional part of N. The CPLL
    and the output dividers (RXOUT_DIV, TXOUT_DIV) are in the channel.

    In the ADI HDL (4840c81f2, library/xilinx/util_adxcvr) the receivers
    and transmitters of one util_adxcvr have a util_adxcvr_xcm, the COMMON,
    per four lanes. It has one reference for both QPLLs (qpll_ref_clk), and
    qpll_sel powers one of QPLL0 and QPLL1 down (util_adxcvr.v:2667-2690,
    util_adxcvr_xcm.v:468-504). Of the axi_adxcvr instances on it the one
    with QPLL_ENABLE programs the QPLL, and the driver has another one that
    selects the QPLL take the lane rate it makes ("Using QPLL without
    access", drivers/iio/jesd204/axi_adxcvr.c at Linux 4b2e305bc496).

    A Versal quad has an RPLL and an LCPLL per two channels. The ADI HDL
    (library/xilinx/scripts/versal_xcvr_subsystem.tcl) runs a receive and a
    transmit protocol of one quad from one reference and the same LCPLLs.
    """

    _shared_quads: Tuple[Tuple[conv, ...], ...] = ()

    @property
    def shared_quads(self) -> Tuple[Tuple[conv, ...], ...]:
        """Get the groups of links that share a transceiver quad.

        Links in one quad that run from the same QPLL have one setting for
        it: the reference, M, N with its fractional part, and the output
        rate where the part has it. The output divider ``d`` is that of
        each link, so their lane rates can differ by a power of two. By
        default nothing says that two links share a quad, and the solver
        can return a QPLL setting for each.

        - An empty tuple (default), also set by None: no link shares.
        - A list of groups, each a list of the converter objects of two or
          more links: ``[[sys.converter.adc, sys.converter.dac]]``. A link
          on several quads can be in several groups.

        The rules hold between the links of a group that use a QPLL. A CPLL
        belongs to a channel, so a link on it is free. The two QPLLs of an
        UltraScale or UltraScale+ quad exclude each other, as in the ADI
        HDL, which powers one of them down. On Versal the LCPLL is shared
        by the links that use it, and so is the RPLL.

        The system still asks the clock chip for one reference per link.
        For links that share a QPLL they have one rate.

        Returns:
            tuple: One tuple of converter objects per group.
        """
        return self._shared_quads

    @shared_quads.setter
    def shared_quads(self, value: Optional[Sequence[Sequence[conv]]]) -> None:
        """Set the groups of links that share a transceiver quad.

        See the getter for what can be given.

        Args:
            value (None, list): Groups of converter objects.

        Raises:
            ValueError: The value is no list of groups, or a group has less
                than two links, a link twice, or an entry that is not the
                converter object of a link.
        """
        how = (
            "give a list of groups of links, as "
            "[[sys.converter.adc, sys.converter.dac]]"
        )
        groups = () if value is None else value
        if not isinstance(groups, (list, tuple)) or not all(
            isinstance(group, (list, tuple)) for group in groups
        ):
            raise ValueError(f"Invalid shared_quads {value!r}: {how}")
        for group in groups:
            self._check_quad_links(group)
            if len(group) < 2 or len({id(link) for link in group}) < len(group):
                names = ", ".join(link.name for link in group) or "none"
                raise ValueError(
                    "A group of shared_quads has two or more different "
                    f"links, not {names}: {how}"
                )
        self._shared_quads = tuple(tuple(group) for group in groups)

    def _check_quad_links(
        self, group: Sequence[Any], links: Optional[List[conv]] = None
    ) -> None:
        """Check that a group holds the converter objects of links.

        Args:
            group (Sequence): Entries of the group.
            links (List[conv]): Links of the system, when they are known.

        Raises:
            ValueError: An entry is no converter object, a part with
                several links, or no link of the system.
        """
        for entry in group:
            if not isinstance(entry, conv):
                raise ValueError(
                    f"shared_quads has {entry!r}, which is not a converter "
                    "object. Give the converter itself: sys.converter, or "
                    "sys.converter.adc for one link of a part with several"
                )
            if entry._nested:
                raise ValueError(
                    f"shared_quads has {entry.name}, a part with several "
                    "links. Give the links of it that share a quad: "
                    + ", ".join(entry._nested)
                )
            if links is not None and not any(entry is link for link in links):
                raise ValueError(
                    f"shared_quads has {entry.name}, a converter object this "
                    "system has no link for. The links of this system are: "
                    + ", ".join(link.name for link in links)
                )

    def _check_shared_quads(self, links: List[conv]) -> None:
        """Check the groups against the links of a system.

        Args:
            links (List[conv]): Converter object of every link.

        Raises:
            ValueError: A group has another converter object.
        """
        for group in self._shared_quads:
            self._check_quad_links(group, links)

    def _freeze_shared_quads(self) -> frozenset:
        """Freeze the setting: which pairs of links share a quad.

        Returns:
            frozenset: One frozenset per pair. The order of the groups and
            of the links says nothing.
        """
        return frozenset(
            frozenset(pair)
            for group in self._shared_quads
            for pair in combinations(group, 2)
        )

    def _quad_mates(self, converter: conv) -> List[conv]:
        """List the links that share a quad with one.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            List[conv]: The other links of its groups, each once.
        """
        mates: List[conv] = []
        for group in self._shared_quads:
            if any(link is converter for link in group):
                for link in group:
                    if link is not converter and not any(
                        link is mate for mate in mates
                    ):
                        mates.append(link)
        return mates

    def _quad_chain(self, converter: conv) -> List[conv]:
        """List the links a QPLL setting can reach from one link.

        A link in two groups has one setting for the QPLLs of both quads,
        so it ties the links of the one to those of the other.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            List[conv]: The other links, each once.
        """
        chain = [converter]
        for link in chain:
            chain.extend(
                mate
                for mate in self._quad_mates(link)
                if not any(mate is known for known in chain)
            )
        return chain[1:]

    def _quad_config(self, converter: conv) -> Optional[Dict[str, Any]]:
        """Find what the current model has for a link.

        Args:
            converter (conv): Converter object of the link.

        Returns:
            Optional[Dict[str, Any]]: Its entry of ``configs``, None for a
            link that is not in the model yet.
        """
        key = f"{converter.name}_fpga_ref"
        return next((config for config in self.configs if key in config), None)

    def _share_quads(self, converter: conv) -> None:
        """Write the rules of the quads a link is in to the model.

        Called for every link once its own rules are there. The rules of a
        pair are added with the second link of it.

        Args:
            converter (conv): Converter object of the link.
        """
        mates = [
            mate
            for mate in self._quad_mates(converter)
            if self._quad_config(mate) is not None
        ]
        for mate in mates:
            self._share_quad(mate, converter)
        chain = [converter, *self._quad_chain(converter)]
        if len(chain) > 1 and all(map(self._quad_config, chain)):
            for link in chain:
                self._prefer_half_rate(
                    link, [other for other in chain if other is not link]
                )

    def _share_quad(self, first: conv, second: conv) -> None:
        """Tie the QPLLs of two links in one quad together.

        Args:
            first (conv): Converter object of a link.
            second (conv): Converter object of the other link.

        Raises:
            ValueError: Every choice of PLLs the two links have breaks a
                rule. The message says which.
        """
        conflicts = {
            (one, other): self._quad_conflict(first, one, second, other)
            for one in self._link_plls[first.name]
            for other in self._link_plls[second.name]
        }
        if conflicts and all(conflicts.values()):
            raise ValueError(
                f"{first.name} and {second.name} share a quad (shared_quads) "
                "and cannot: "
                + "; ".join(
                    f"{one.upper()} and {other.upper()}: {why}"
                    if one != other
                    else f"both on the {one.upper()}: {why}"
                    for (one, other), why in conflicts.items()
                )
            )
        a, b = self._quad_config(first), self._quad_config(second)
        for (one, other), why in conflicts.items():
            used = [
                a[f"{first.name}_use_{one}"],
                b[f"{second.name}_use_{other}"],
            ]
            if why:
                self._add_equation([sum(used) <= 1])
            elif one == other and self._shared_keys(first, one):
                self._add_equation(
                    [
                        self._if_used(used, rule)
                        for rule in self._one_pll(first, second, one)
                    ]
                )

    def _shared_keys(self, converter: conv, pll: str) -> Tuple[str, ...]:
        """Name what a quad has one of for a transceiver PLL.

        Args:
            converter (conv): Converter object of a link.
            pll (str): PLL as in a solution, such as ``"qpll"``.

        Returns:
            Tuple[str, ...]: Settings by the name they have in a solution,
            empty for a PLL of the channel.
        """
        plls = self._transceiver_models[converter.name].plls
        return plls[pll.upper()].shared_in_a_quad

    def _quad_conflict(
        self, first: conv, one: str, second: conv, other: str
    ) -> str:
        """Say why two links of one quad cannot run from two PLLs.

        Args:
            first (conv): Converter object of a link.
            one (str): PLL of that link.
            second (conv): Converter object of the other link.
            other (str): PLL of the other link.

        Returns:
            str: The reason, as far as it is known before a solve. Empty
            when nothing speaks against it.
        """
        shared = self._shared_keys(first, one)
        if not shared or not self._shared_keys(second, other):
            return ""
        if one != other:
            if self.fpga_generation() == "Versal":
                return ""
            return "the quad runs one of its two QPLLs"
        given = [
            self._get_for_converter("xcvr_pll_dividers", link) or {}
            for link in (first, second)
        ]
        for key in ("m", "n"):
            if all(key in dividers for dividers in given) and (
                given[0][key] != given[1][key]
            ):
                return (
                    f"xcvr_pll_dividers give {key} {given[0][key]} and "
                    f"{given[1][key]}"
                )
        if "clkout_rate" in shared:
            rates = [
                _as_list(self._pll_model(link, one).clkout_rates)
                for link in (first, second)
            ]
            if not set(rates[0]) & set(rates[1]):
                return f"the output rates are {rates[0]} and {rates[1]}"
        references = [
            self._quad_config(link)[f"{link.name}_fpga_ref"]
            for link in (first, second)
        ]
        if all(map(_is_known, references)) and not self._same_rate(*references):
            return "the references are {} Hz and {} Hz".format(*references)
        if not self._matching_dividers(first, second, one):
            return (
                f"no output dividers make {first.bit_clock} bps and "
                f"{second.bit_clock} bps from one VCO"
            )
        return ""

    def _pll_model(self, converter: conv, pll: str) -> Any:
        """Get the model of a transceiver PLL of a link.

        Args:
            converter (conv): Converter object of the link.
            pll (str): PLL as in a solution.

        Returns:
            Any: Its model.
        """
        return self._transceiver_models[converter.name].plls[pll.upper()]

    def _matching_dividers(
        self, first: conv, second: conv, pll: str
    ) -> Dict[int, int]:
        """Pair the output dividers that go with one VCO.

        The VCO is the lane rate times D times a factor of the PLL, which
        the two links share.

        Args:
            first (conv): Converter object of a link.
            second (conv): Converter object of the other link.
            pll (str): PLL both links use.

        Returns:
            Dict[int, int]: Divider of the second link by the one of the
            first.
        """
        lanes = first.bit_clock, second.bit_clock
        return {
            one: other
            for one in _as_list(self._pll_model(first, pll).D)
            for other in _as_list(self._pll_model(second, pll).D)
            if math.isclose(
                lanes[0] * one, lanes[1] * other, rel_tol=RATE_TOLERANCE
            )
        }

    def _one_pll(self, first: conv, second: conv, pll: str) -> List[Any]:
        """List the rules for two links that run from one PLL.

        The references are equal because of the output dividers: each lane
        rate is reference * N / (M * D) times one factor. That leaves the
        solver with whole numbers to compare and no second equality on a
        rate, which CP Optimizer can break.

        Args:
            first (conv): Converter object of a link.
            second (conv): Converter object of the other link.
            pll (str): PLL both links use.

        Returns:
            List[Any]: Expressions that have to be true.
        """
        a, b = self._quad_config(first), self._quad_config(second)
        rules = []
        for key in self._shared_keys(first, pll):
            one, other = (
                a[f"{first.name}_{key}_{pll}"],
                b[f"{second.name}_{key}_{pll}"],
            )
            rules.append(one == other)
        for key in ("sdm_data", "sdm_width"):
            one, other = (
                a.get(f"{first.name}_{key}_{pll}"),
                b.get(f"{second.name}_{key}_{pll}"),
            )
            if one is not None and other is not None:
                rules.append(one == other)
            elif key == "sdm_data" and (one is not None or other is not None):
                # N of the other link is a whole number
                rules.append((other if one is None else one) == 0)
        dividers = self._matching_dividers(first, second, pll)
        one, other = a[f"{first.name}_d_{pll}"], b[f"{second.name}_d_{pll}"]
        return [
            *rules,
            logical_or(
                [
                    logical_and(one == value, other == match)
                    for value, match in dividers.items()
                ]
            ),
        ]

    @staticmethod
    def _if_used(used: List[Any], rule: Any) -> Any:
        """Make a rule hold only while links use their PLL.

        Args:
            used (List[Any]): 0 or 1 per link, a plain 1 for a PLL that is
                forced.
            rule (Any): Expression that has to be true then.

        Returns:
            Any: The expression with the condition.
        """
        open_ones = [use == 1 for use in used if not _is_known(use)]
        if not open_ones:
            return rule
        return if_then(logical_and(open_ones), rule)

    def _prefer_half_rate(self, converter: conv, mates: List[conv]) -> None:
        """Keep FULL rate for the dividers that HALF rate cannot replace.

        FULL rate with output divider D is HALF rate with D / 2, and a link
        alone has the second spelling, see the QPLL model. In a shared quad
        the rate is that of all links on the PLL, so a link can have the
        first one while another one needs FULL rate.

        Args:
            converter (conv): Converter object of the link.
            mates (List[conv]): The links its QPLL setting reaches.
        """
        name = converter.name
        config = self._quad_config(converter)
        for pll in self._link_plls[name]:
            twins = getattr(self._pll_model(converter, pll), "full_twins", [])
            if not twins:
                continue
            needs_full = []
            for mate in mates:
                if pll not in self._link_plls[mate.name]:
                    continue
                other = self._quad_config(mate)
                needs_full.append(
                    logical_and(
                        [
                            other[f"{mate.name}_use_{pll}"] == 1,
                            other[f"{mate.name}_clkout_rate_{pll}"] == 1,
                            *(
                                other[f"{mate.name}_d_{pll}"] != twin
                                for twin in self._pll_model(
                                    mate, pll
                                ).full_twins
                            ),
                        ]
                    )
                )
            for twin in twins:
                own = [
                    config[f"{name}_clkout_rate_{pll}"] != 1,
                    config[f"{name}_d_{pll}"] != twin,
                ]
                self._add_equation([logical_or([*own, *needs_full])])
