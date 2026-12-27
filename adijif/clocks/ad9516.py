"""AD9516 clock distribution model."""

import os
import re
from collections.abc import Mapping as MappingABC
from math import ceil, isclose, prod
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Tuple, Union

from docplex.cp.modeler import element
from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.clocks.clock import clock
from adijif.common import _given_rate
from adijif.gekko_trans import RATE_TOLERANCE, _exceeds, _is_known
from adijif.solvers import CpoExpr, GK_Intermediate

_STAGES = {
    0: ("d0",),
    1: ("d1",),
    2: ("d2",),
    3: ("d3_1", "d3_2"),
    4: ("d4_1", "d4_2"),
}
"""Names of the cascaded dividers of every pair of outputs, in the order the
clock goes through them. Pair n is OUT(2n) and OUT(2n + 1)."""

_DIVIDERS = tuple(name for stages in _STAGES.values() for name in stages)

_PLL_SETTINGS = frozenset(
    {
        "a",
        "b",
        "k",
        "m1",
        "n",
        "n1",
        "n2",
        "p",
        "pfd_max",
        "pfd_min",
        "prescaler",
        "r",
        "r1",
        "r2",
        "ref_max",
        "ref_min",
        "sysref",
        "use_vcxo_double",
        "vco",
        "vco_max",
        "vco_min",
        "vcxo_doubler",
        "vcxo_max",
        "vcxo_min",
    }
)
"""Names the settings of an on-chip PLL or of a SYSREF generator have in the
other clock models."""


def _divider_setting(name: str, what: str) -> property:
    """Make the property of a divider.

    Args:
        name (str): Name of the setting.
        what (str): What it divides, the first line of its documentation.

    Returns:
        property: Setting that takes one value or a list to choose from.
    """

    def get(self: "ad9516") -> Union[int, List[int]]:
        return getattr(self, f"_{name}")

    def put(self: "ad9516", value: Union[int, List[int]]) -> None:
        self._check_in_range(value, getattr(self, f"{name}_available"), name)
        if value == []:
            raise ValueError(f"{name} needs a value, or a list of them")
        setattr(self, f"_{name}", self._own_selection(value))

    return property(get, put, doc=what)


def _limit_setting(name: str, what: str) -> property:
    """Make the property of a highest rate.

    Args:
        name (str): Name of the setting.
        what (str): What the limit is, its documentation.

    Returns:
        property: Setting that takes one positive rate in hertz.
    """

    def get(self: "ad9516") -> Union[int, float]:
        return getattr(self, f"_{name}")

    def put(self: "ad9516", value: Union[int, float]) -> None:
        setattr(self, f"_{name}", _given_rate(value, f"{name} of the AD9516"))

    return property(get, put, doc=what)


class ad9516(clock):
    """AD9516 clock distribution model.

    A clock on the CLK input goes through the VCO divider, which can be
    bypassed, and then through five channel dividers. Each of them feeds a
    pair of outputs, so the two have one rate and the chip makes five
    different ones at most:

    =====================  ================  =====================
    Outputs                Settings          Divides by
    =====================  ================  =====================
    OUT0, OUT1 (LVPECL)    ``d0``            1 to 32
    OUT2, OUT3 (LVPECL)    ``d1``            1 to 32
    OUT4, OUT5 (LVPECL)    ``d2``            1 to 32
    OUT6, OUT7 (LVDS)      ``d3_1, d3_2``    (1 to 32) * (1 to 32)
    OUT8, OUT9 (LVDS)      ``d4_1, d4_2``    (1 to 32) * (1 to 32)
    =====================  ================  =====================

    The last four can be CMOS instead, see :attr:`cmos_outputs`. The second
    stage of a pair is used with the first one only: a chip that divides by
    7 has it in ``d3_1``.

    The ``vcxo`` of the model is the rate on the CLK input. **The on-chip PLL
    is not modelled**, nor is its VCO, and a setting for it is refused. The
    other thing left out is the path from CLK straight to an LVPECL output,
    around all dividers, which goes up to 2.95 GHz.

    A clock gets its output from :attr:`outputs`, or the solver chooses one
    that is free.

    The limits are those of the AD9516-1 data sheet, Rev. C. A design that
    runs the chip faster raises the limit it goes past: :attr:`clk_max`,
    :attr:`channel_divider_max`, :attr:`lvpecl_max`, :attr:`lvds_max` or
    :attr:`cmos_max`.
    """

    name = "AD9516"

    output_names = tuple(f"OUT{n}" for n in range(10))
    """Outputs of the chip."""

    # Table 30 and Table 60: bypassed, or 2 to 6
    vco_divider_available = [1, 2, 3, 4, 5, 6]
    d0_available = [*range(1, 33)]
    d1_available = [*range(1, 33)]
    d2_available = [*range(1, 33)]
    d3_1_available = [*range(1, 33)]
    d3_2_available = [*range(1, 33)]
    d4_1_available = [*range(1, 33)]
    d4_2_available = [*range(1, 33)]
    cmos_outputs_available = [*output_names[6:]]

    _vco_divider: Union[int, List[int]] = [1, 2, 3, 4, 5, 6]
    _d0: Union[int, List[int]] = [*range(1, 33)]
    _d1: Union[int, List[int]] = [*range(1, 33)]
    _d2: Union[int, List[int]] = [*range(1, 33)]
    _d3_1: Union[int, List[int]] = [*range(1, 33)]
    _d3_2: Union[int, List[int]] = [*range(1, 33)]
    _d4_1: Union[int, List[int]] = [*range(1, 33)]
    _d4_2: Union[int, List[int]] = [*range(1, 33)]

    _clk_max: Union[int, float] = 2.4e9
    _channel_divider_max: Union[int, float] = 1.6e9
    _lvpecl_max: Union[int, float] = 1.6e9
    _lvds_max: Union[int, float] = 800e6
    _cmos_max: Union[int, float] = 250e6

    _model_settings = (
        "_vco_divider",
        *(f"_{name}" for name in _DIVIDERS),
        "_outputs",
        "_cmos_outputs",
        "_clk_max",
        "_channel_divider_max",
        "_lvpecl_max",
        "_lvds_max",
        "_cmos_max",
    )
    _selection_settings = (
        "_vco_divider",
        *(f"_{name}" for name in _DIVIDERS),
        "_cmos_outputs",
    )
    _mapping_settings = ("outputs",)

    _shared_dividers = ("vco_divider",)

    # State of the model
    _outputs: Dict[str, str] = {}
    _cmos_outputs: List[str] = []
    _clk_names: List[str] = []
    _needed: Dict[str, Union[int, float]] = {}

    vco_divider = _divider_setting(
        "vco_divider",
        "VCO divider, between CLK and every channel divider: 1 to bypass it,"
        " or 2 to 6",
    )
    d0 = _divider_setting("d0", "Channel divider 0, of OUT0 and OUT1: 1 to 32")
    d1 = _divider_setting("d1", "Channel divider 1, of OUT2 and OUT3: 1 to 32")
    d2 = _divider_setting("d2", "Channel divider 2, of OUT4 and OUT5: 1 to 32")
    d3_1 = _divider_setting(
        "d3_1", "First stage of channel divider 3, of OUT6 and OUT7: 1 to 32"
    )
    d3_2 = _divider_setting(
        "d3_2",
        "Second stage of channel divider 3, of OUT6 and OUT7: 1 to 32. More"
        " than 1 needs a first stage of more than 1",
    )
    d4_1 = _divider_setting(
        "d4_1", "First stage of channel divider 4, of OUT8 and OUT9: 1 to 32"
    )
    d4_2 = _divider_setting(
        "d4_2",
        "Second stage of channel divider 4, of OUT8 and OUT9: 1 to 32. More"
        " than 1 needs a first stage of more than 1",
    )

    clk_max = _limit_setting(
        "clk_max",
        """Highest rate on CLK in hertz, 2.4 GHz (Table 3 of the data sheet).
        With the VCO divider bypassed :attr:`channel_divider_max` holds as
        well.""",
    )
    channel_divider_max = _limit_setting(
        "channel_divider_max",
        """Highest rate into the channel dividers in hertz, 1.6 GHz. It is the
        rate on CLK over the VCO divider, so it is the limit of CLK when that
        divider is bypassed (Table 3 of the data sheet, distribution only).""",
    )
    lvpecl_max = _limit_setting(
        "lvpecl_max",
        """Highest rate of OUT0 to OUT5 behind their dividers in hertz, 1.6
        GHz (front page of the data sheet).""",
    )
    lvds_max = _limit_setting(
        "lvds_max",
        "Highest rate of an LVDS output in hertz, 800 MHz (Table 4 of the"
        " data sheet).",
    )
    cmos_max = _limit_setting(
        "cmos_max",
        "Highest rate of a CMOS output in hertz, 250 MHz (Table 4 of the data"
        " sheet).",
    )

    def __setattr__(self, name: str, value: Any) -> None:  # noqa: ANN401
        """Refuse the settings that other clock chips have for their PLL.

        Args:
            name (str): Name of the attribute.
            value (Any): Its value.

        Raises:
            AttributeError: It is one of an on-chip PLL, which the model
                doesn't have.
        """
        if name in _PLL_SETTINGS:
            raise AttributeError(
                f"The model of the {self.name} has no {name}: it is the clock"
                " distribution behind the CLK input, without the on-chip PLL"
                " and a SYSREF generator. The dividers are vco_divider, "
                + ", ".join(_DIVIDERS)
            )
        super().__setattr__(name, value)

    # -- outputs -------------------------------------------------------------

    @classmethod
    def _output(cls, value: Union[int, str]) -> str:
        """Read the name of an output.

        Args:
            value (int, str): ``6``, ``"6"``, ``"OUT6"`` or ``"out6"``.

        Returns:
            str: The name, as in ``"OUT6"``.

        Raises:
            ValueError: The chip has no such output.
        """
        name = str(value).upper().removeprefix("OUT")
        if isinstance(value, bool) or f"OUT{name}" not in cls.output_names:
            raise ValueError(
                f"The {cls.name} has no output {value!r}. It has"
                f" {', '.join(cls.output_names)}"
            )
        return f"OUT{name}"

    @property
    def outputs(self) -> Dict[str, str]:
        """Output that makes a clock, by the name of the clock.

        For a board whose wiring is known. A clock that isn't named gets one
        of the other outputs from the solver, and a name that no part asks
        for only keeps its output free. GEKKO needs an output for every
        clock.

        Returns:
            Dict[str, str]: ``"OUT0"`` to ``"OUT9"`` by clock name. Set it as
                a whole, with such a name or the number of the output.
        """
        return dict(self._outputs)

    @outputs.setter
    def outputs(self, value: Mapping[str, Union[int, str]]) -> None:
        """Set the output that makes a clock.

        Args:
            value (Mapping[str, Union[int, str]]): Output by clock name.

        Raises:
            ValueError: No mapping, an output the chip doesn't have, or one
                output for two clocks.
        """
        if not isinstance(value, MappingABC):
            raise ValueError(
                f"outputs takes a dict of outputs by clock name, not {value!r}"
            )
        found = {str(name): self._output(out) for name, out in value.items()}
        clocks: Dict[str, str] = {}
        for name, out in found.items():
            if out in clocks:
                raise ValueError(
                    f"outputs has {out} for {clocks[out]} and for {name}"
                )
            clocks[out] = name
        self._outputs = found

    @property
    def cmos_outputs(self) -> List[str]:
        """Outputs that are set up as CMOS, of OUT6 to OUT9.

        The others of the four are LVDS. CMOS has a lower limit,
        :attr:`cmos_max`.

        Returns:
            List[str]: Names of the outputs, none by default.
        """
        return list(self._cmos_outputs)

    @cmos_outputs.setter
    def cmos_outputs(
        self, value: Union[int, str, Iterable[Union[int, str]]]
    ) -> None:
        """Set which of OUT6 to OUT9 are CMOS.

        Args:
            value (int, str, Iterable[Union[int, str]]): The outputs.

        Raises:
            ValueError: An output that is LVPECL, or none of the chip.
        """
        if isinstance(value, (int, str)):
            value = [value]
        found = sorted({self._output(out) for out in value})
        lvpecl = [
            out for out in found if out not in self.cmos_outputs_available
        ]
        if lvpecl:
            raise ValueError(
                f"{', '.join(lvpecl)} can't be CMOS: OUT0 to OUT5 are LVPECL"
            )
        self._cmos_outputs = found

    def _free_outputs(self) -> List[str]:
        """Outputs that :attr:`outputs` gives to no clock.

        Returns:
            List[str]: Their names.
        """
        taken = self._outputs.values()
        return [out for out in self.output_names if out not in taken]

    def _limit_of(self, out: str) -> Tuple[Union[int, float], str]:
        """Find the highest rate of an output.

        Args:
            out (str): Name of the output.

        Returns:
            Tuple[Union[int, float], str]: Rate in hertz and the setting it is.
        """
        if out not in self.cmos_outputs_available:
            return self.lvpecl_max, "lvpecl_max"
        if out in self._cmos_outputs:
            return self.cmos_max, "cmos_max"
        return self.lvds_max, "lvds_max"

    @classmethod
    def _pair_of(cls, out: str) -> int:
        """Number of the channel divider of an output.

        Args:
            out (str): Name of the output.

        Returns:
            int: 0 to 4.
        """
        return cls.output_names.index(out) // 2

    # -- dividers that are given ---------------------------------------------

    @staticmethod
    def _choices(value: Union[int, List[int]]) -> List[int]:
        """List the values of a divider the solver can choose from.

        Args:
            value (int, List[int]): Setting of the divider.

        Returns:
            List[int]: The values, lowest first.
        """
        return sorted(set(value if isinstance(value, list) else [value]))

    def _given_dividers(self) -> Dict[str, int]:
        """Dividers the solver has no choice of.

        Returns:
            Dict[str, int]: Value by the key in the solution.
        """
        return {
            name: values[0]
            for name, values in self._divider_choices().items()
            if len(values) == 1
        }

    def _divider_choices(self) -> Dict[str, List[int]]:
        """Values every divider can have.

        Returns:
            Dict[str, List[int]]: The values by the key in the solution.
        """
        return {
            name: self._choices(getattr(self, name))
            for name in ("vco_divider", *_DIVIDERS)
        }

    @classmethod
    def _stages_of(cls, out: str) -> Tuple[str, ...]:
        """Names of the dividers in front of an output.

        Args:
            out (str): Name of the output.

        Returns:
            Tuple[str, ...]: One, or the two that OUT6 to OUT9 have.
        """
        return _STAGES[cls._pair_of(out)]

    @classmethod
    def _dividers_of_channel(cls, channel: Union[int, None]) -> Tuple[str, ...]:
        """Keys of the solution the divider of an output is the product of.

        Args:
            channel (int): Number of the output, None when it isn't known.

        Returns:
            Tuple[str, ...]: The two stages of OUT6 to OUT9. Nothing for the
            others, whose one stage is the divider itself.
        """
        stages = cls._stages_at(channel)
        return stages if len(stages) > 1 else ()

    @classmethod
    def _stages_at(cls, channel: Union[int, None]) -> Tuple[str, ...]:
        """Names of the dividers in front of the output with a number.

        Args:
            channel (int): Number of the output, None when it isn't known.

        Returns:
            Tuple[str, ...]: One or two, none for a number without an output.
        """
        if channel not in range(len(cls.output_names)):
            return ()
        return _STAGES[channel // 2]

    def _has_given_divider(self, output: Mapping[str, Any]) -> bool:
        """Say whether the divider of a clock in a solution was given.

        Args:
            output (Mapping[str, Any]): Entry of ``output_clocks``.

        Returns:
            bool: True when each stage in front of its output was.
        """
        out = output.get("output")
        if out not in self.output_names:
            return False
        given = self._given_dividers()
        return all(name in given for name in self._stages_of(out))

    def _channel_of(self, output: Mapping[str, Any]) -> Union[int, None]:
        """Number of the output that makes a clock in a solution.

        Args:
            output (Mapping[str, Any]): Entry of ``output_clocks``.

        Returns:
            int: 0 to 9, None for an entry without an output.
        """
        out = output.get("output")
        if out not in self.output_names:
            return None
        return self.output_names.index(out)

    def _made_at_channel(
        self, config: Mapping[str, Any], channel: Union[int, None]
    ) -> Union[Tuple[float, int], None]:
        """Rate and divider an output has in a solution, with a clock or not.

        Args:
            config (Mapping[str, Any]): Solved configuration of the chip.
            channel (int): Number of the output, None when it isn't known.

        Returns:
            Tuple[float, int]: Rate in hertz and divider of the channel. None
            when the solution doesn't have the divider.
        """
        names = self._stages_at(channel)
        if not names or any(config.get(name) is None for name in names):
            return None
        divider = prod(int(config[name]) for name in names)
        return config["vcxo"] / (config["vco_divider"] * divider), divider

    # -- model ---------------------------------------------------------------

    def _least_divider(self, limit: Union[int, float]) -> int:
        """Lowest number the rate on CLK has to be divided by for a limit.

        Args:
            limit (int, float): Highest rate in hertz.

        Returns:
            int: The number, 1 or more.
        """
        return max(1, ceil(self.vcxo / limit * (1 - RATE_TOLERANCE)))

    def _allowed_vco_dividers(self) -> List[int]:
        """Values of the VCO divider that keep a known rate within limits.

        Returns:
            List[int]: The values.

        Raises:
            ValueError: The rate on CLK is too fast, for the input or with
                every value of the divider.
        """
        choices = self._choices(self.vco_divider)
        if not _is_known(self.vcxo):
            return choices
        if _exceeds(self.vcxo, self.clk_max):
            raise ValueError(
                f"The {self.name} takes {self.clk_max} Hz on CLK, not"
                f" {self.vcxo} Hz. The setting clk_max has the limit"
            )
        least = self._least_divider(self.channel_divider_max)
        allowed = [value for value in choices if value >= least]
        if not allowed:
            raise ValueError(
                f"The channel dividers of the {self.name} take"
                f" {self.channel_divider_max} Hz, and {self.vcxo} Hz on CLK"
                f" over a vco_divider of {max(choices)} is more. The setting"
                " channel_divider_max has the limit"
            )
        return allowed

    def _stage_choices(self, pair: int) -> List[List[int]]:
        """Values of each stage of a channel divider.

        Args:
            pair (int): Number of the channel divider.

        Returns:
            List[List[int]]: One list per stage.

        Raises:
            ValueError: The settings use the second stage without the first
                one.
        """
        names = _STAGES[pair]
        choices = [self._choices(getattr(self, name)) for name in names]
        if len(names) == 2 and max(choices[0]) == 1 and min(choices[1]) > 1:
            raise ValueError(
                f"{names[1]} of {min(choices[1])} needs a {names[0]} of more"
                f" than 1: the {self.name} can't bypass the first stage alone"
            )
        return choices

    def _variable(self, name: str, choices: List[int]) -> Any:  # noqa: ANN401
        """Make a variable, or a number where there is one choice only.

        Args:
            name (str): Name of the setting.
            choices (List[int]): Values to choose from.

        Returns:
            Any: Variable of the solver or an integer.
        """
        if len(choices) == 1:
            return choices[0]
        return self._convert_input(choices, f"ad9516_{name}")

    def _divider_of(self, pair: int) -> Any:  # noqa: ANN401
        """Get the total of a channel divider.

        The variables are made when a clock can need them, since GEKKO
        doesn't take one without an equation.

        Args:
            pair (int): Number of the channel divider.

        Returns:
            Any: Expression of the solver, or an integer when it is given.
        """
        names = _STAGES[pair]
        if names[0] not in self.config:
            for name, choices in zip(  # noqa: B905
                names, self._stage_choices(pair)
            ):
                self.config[name] = self._variable(name, choices)
            if len(names) == 2:
                first, second = (self.config[name] for name in names)
                # No second stage behind a bypassed first one: 1 leaves 1 for
                # the second, and 2 or more all of 1 to 32
                if not (_is_known(first) and _is_known(second)):
                    self._add_equation([32 * (first - 1) >= second - 1])
        total = 1
        for name in names:
            total = self.config[name] * total
        return total

    def setup_constraints(self, vcxo: Union[int, float, Any]) -> None:
        """Take the rate on CLK and set up the VCO divider.

        Args:
            vcxo (int, float, range, arb_source): Rate on the CLK input in
                hertz.

        Raises:
            ValueError: The settings and the rate on CLK have no solution.
        """
        self._last_config = None
        self._clk_names = []
        self._needed = {}
        self.config = {"placed": {}, "totals": {}}
        if _is_known(vcxo):
            vcxo = _given_rate(vcxo, f"The CLK input of the {self.name}")
        self.vcxo = self._parse_reference(vcxo)
        for pair in _STAGES:
            self._stage_choices(pair)
        self.config["vco_divider"] = self._variable(
            "vco_divider", self._allowed_vco_dividers()
        )
        if not _is_known(self.vcxo):
            highest = self.channel_divider_max * (1 + RATE_TOLERANCE)
            self._add_equation(
                [
                    self.vcxo <= self.clk_max * (1 + RATE_TOLERANCE),
                    self.vcxo <= self.config["vco_divider"] * highest,
                ]
            )

    def _limit_the_rate(self, total: Any, out: Any) -> None:  # noqa: ANN401
        """Hold a clock to the limit of its output.

        Args:
            total (Any): Divider between CLK and the output.
            out (Any): Name of the output, or the variable with its number.
        """
        limits = [self._limit_of(name)[0] for name in self.output_names]
        if _is_known(self.vcxo):
            # In whole numbers, which leaves no float for the solver
            least = [self._least_divider(limit) for limit in limits]
            if isinstance(out, str):
                needed = least[self.output_names.index(out)]
            else:
                needed = element(least, out)
            if not _is_known(total) or not _is_known(needed):
                self._add_equation([total >= needed])
            elif total < needed:
                limit, setting = self._limit_of(out)
                raise ValueError(
                    f"{out} of the {self.name} has {self.vcxo / total} Hz"
                    f" from {self.vcxo} Hz over {total}, and {limit} Hz is"
                    f" its limit. The setting {setting} has it"
                )
            return
        highest = [limit * (1 + RATE_TOLERANCE) for limit in limits]
        if isinstance(out, str):
            limit = highest[self.output_names.index(out)]
        else:
            limit = element(highest, out)
        self._add_equation([self.vcxo <= total * limit])

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get abstract clock output.

        Args:
            clk_name (str): Name of the clock. One that :attr:`outputs` has
                an output for gets that one.

        Returns:
            (int or float or CpoExpr or GK_Intermediate): Abstract
                or concrete clock reference

        Raises:
            ValueError: A second clock of the name, no output is left for
                it, its output is beyond a limit, or GEKKO would have to
                choose the output.
        """
        if clk_name in self._clk_names:
            raise ValueError(f"The {self.name} has a clock {clk_name} already")
        out: Any = self._outputs.get(clk_name)
        if out is not None:
            channel = self._divider_of(self._pair_of(out))
        else:
            out, channel = self._choose_output(clk_name)
        total = channel * self.config["vco_divider"]
        self._limit_the_rate(total, out)
        self.config["placed"][clk_name] = out
        self.config["totals"][clk_name] = total
        self._clk_names.append(clk_name)
        return self.vcxo / total

    def _choose_output(self, clk_name: str) -> Tuple[Any, Any]:
        """Let the solver choose the output of a clock.

        Args:
            clk_name (str): Name of the clock.

        Returns:
            Tuple[Any, Any]: Variable with the number of the output, and the
            total of the channel divider that it has.

        Raises:
            ValueError: No output is left, or the solver is GEKKO.
        """
        free = self._free_outputs()
        others = [
            out
            for name, out in self.config["placed"].items()
            if name not in self._outputs
        ]
        if len(others) >= len(free):
            taken = ", ".join(sorted(self._outputs.values())) or "none"
            raise ValueError(
                f"The {self.name} has {len(self.output_names)} outputs, and"
                f" none is left for {clk_name}. Taken by the setting outputs:"
                f" {taken}"
            )
        if self.solver == "gekko":
            raise ValueError(
                f"With GEKKO the setting outputs of the {self.name} needs an"
                f" output for {clk_name}: only CPLEX chooses one"
            )
        if len(free) == 1:
            return free[0], self._divider_of(self._pair_of(free[0]))
        numbers = [self.output_names.index(out) for out in free]
        out = self._convert_input(numbers, f"ad9516_output_{clk_name}")
        self._add_equation([out != other for other in others])
        dividers = [self._divider_of(pair) for pair in _STAGES]
        return out, element(dividers, out // 2)

    def _connect_rates(
        self,
        output: Any,  # noqa: ANN401
        required: Any,  # noqa: ANN401
        name: str,
    ) -> None:
        """Make the rate of an output the one a part asks for.

        Where the rate on CLK and the one asked for are numbers, the divider
        between them is one too, so the solver has no float to compare.

        Args:
            output (Any): Rate of the output, a number or an expression.
            required (Any): Rate asked for, a number or an expression.
            name (str): Name of the output, for the error message.

        Raises:
            ValueError: The chip can't make the rate, or not next to the
                others.
        """
        total = self.config.get("totals", {}).get(name)
        if total is None or not _is_known(required):
            super()._connect_rates(output, required, name)
            return
        self._check_rate(name, required)
        if _is_known(total) or not _is_known(self.vcxo):
            super()._connect_rates(output, required, name)
            return
        ratio = self.vcxo / required
        # A rounding step below 1 is 1
        if round(ratio) < 1 or not isclose(
            ratio, round(ratio), rel_tol=RATE_TOLERANCE
        ):
            raise ValueError(
                f"{name} needs {required} Hz, which is {self.vcxo} Hz on the"
                f" CLK input of the {self.name} over {ratio:.12g}, and the"
                " dividers are whole numbers"
            )
        self._add_equation([total == round(ratio)])

    def _check_rate(self, name: str, rate: Union[int, float]) -> None:
        """Compare a rate that is known before a solve with the limits.

        Args:
            name (str): Name of the clock.
            rate (int, float): Rate it needs in hertz.

        Raises:
            ValueError: No output, or not that of the clock, is so fast, or
                the clocks need more than the five channel dividers.
        """
        placed = self.config["placed"][name]
        known = isinstance(placed, str)
        candidates = [placed] if known else self._free_outputs()
        limit, setting = max(self._limit_of(out) for out in candidates)
        if _exceeds(rate, limit):
            raise ValueError(
                f"{name} needs {rate} Hz, and"
                + (
                    f" {placed} of the {self.name} makes {limit} Hz at most."
                    if known
                    else f" no output of the {self.name} makes more than"
                    f" {limit} Hz."
                )
                + f" The setting {setting} has the limit"
            )
        self._needed[name] = rate
        by_rate: Dict[Union[int, float], List[str]] = {}
        for clk_name, needed in self._needed.items():
            same = [
                other
                for other in by_rate
                if isclose(other, needed, rel_tol=RATE_TOLERANCE)
            ]
            by_rate.setdefault(same[0] if same else needed, []).append(clk_name)
        pairs = sum((len(names) + 1) // 2 for names in by_rate.values())
        if pairs > len(_STAGES):
            listing = "; ".join(
                f"{needed:.12g} Hz for {', '.join(names)}"
                for needed, names in by_rate.items()
            )
            raise ValueError(
                f"The {self.name} has five channel dividers, each for a pair"
                f" of outputs, and these clocks need {pairs}: {listing}"
            )

    def _describe_no_solution(self) -> str:
        """Say what the chip can't do, for a solve that found nothing.

        Returns:
            str: A sentence to append.
        """
        limits = ", ".join(
            f"{setting} {getattr(self, setting):.12g} Hz"
            for setting in (
                "clk_max",
                "channel_divider_max",
                "lvpecl_max",
                "lvds_max",
                "cmos_max",
            )
        )
        return (
            f". The reason can be the {self.name}: it makes five different"
            " rates at most, one per pair of outputs, OUT0 to OUT5 divide by"
            f" 32 at most, and its limits are {limits}"
        )

    def set_requested_clocks(
        self,
        vcxo: Union[int, float, Any],
        out_freqs: List[Union[int, float]],
        clk_names: List[str],
    ) -> None:
        """Define necessary clocks to be generated in model.

        Args:
            vcxo (int, float, range, arb_source): Rate on the CLK input
            out_freqs (List[int, float]): Rates of the clocks in hertz
            clk_names (List[str]): Names of the clocks

        Raises:
            Exception: If len(out_freqs) != len(clk_names)
        """
        if len(clk_names) != len(out_freqs):
            raise Exception("clk_names is not the same size as out_freqs")
        self.setup_constraints(vcxo)
        for name, rate in zip(clk_names, out_freqs):  # noqa: B905
            self._connect_rates(self.request_clock_constraint(name), rate, name)

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: ``vcxo`` is the rate on the CLK input. ``vco_divider`` and
            the dividers of the settings, such as ``d3_1``, follow. A divider
            behind which there is no clock is left out unless it is given.
            ``output_clocks`` has the ``rate``, the ``output`` and the
            ``divider`` of every clock: that of the channel, over both
            stages, without the VCO divider.

        Raises:
            Exception: No clock was requested.
        """
        if not self._clk_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )
        if solution:
            self._solution = solution
        vcxo = self.vcxo
        if self.vcxo_arb:
            found = self.vcxo_arb.get_config(self._solution)
            (vcxo,) = found.values()
        elif not _is_known(vcxo):
            vcxo = self._get_val(vcxo)

        placed = {}
        for name, out in self.config["placed"].items():
            if not isinstance(out, str):
                out = self.output_names[int(self._get_val(out))]
            placed[name] = out
        used = {self._pair_of(out) for out in placed.values()}
        given = self._given_dividers()
        dividers = {}
        for pair, stages in _STAGES.items():
            for name in stages:
                if pair in used:
                    dividers[name] = int(
                        round(self._get_val(self.config[name]))
                    )
                elif name in given:
                    dividers[name] = given[name]
        config: Dict[str, Any] = {
            "vcxo": vcxo,
            "vco_divider": int(
                round(self._get_val(self.config["vco_divider"]))
            ),
            **dividers,
            "output_clocks": {},
        }
        for name, out in placed.items():
            divider = prod(dividers[stage] for stage in self._stages_of(out))
            config["output_clocks"][name] = {
                "rate": vcxo / (config["vco_divider"] * divider),
                "divider": divider,
                "output": out,
            }
        return self._cache_config(config)

    # -- register file -------------------------------------------------------

    @classmethod
    def read_register_file(cls, path: Union[str, os.PathLike]) -> Dict:
        """Read the dividers and the outputs from a register file.

        That is the ``.stp`` file of the evaluation software, which the Linux
        driver loads as firmware: rows of address, value in binary and value
        in hexadecimal digits, each in quotes and with or without ``0x``. A
        line of another form is skipped, and a register without a row is 0,
        both as in the driver (``ad9517_parse_firmware`` of ``drivers/iio/frequency/ad9517.c``).

        Set the dividers on a clock chip with::

            found = adijif.ad9516.read_register_file("board.stp")
            for name, value in found["dividers"].items():
                setattr(sys.clock, name, value)

        Args:
            path (str, os.PathLike): Path of the file.

        Returns:
            Dict: ``dividers`` has ``vco_divider`` and the channel dividers
            by the name of the setting. ``outputs_on`` lists the outputs the
            file switches on, and ``cmos_outputs`` those set up as CMOS. An
            output that isn't on can be in use all the same: a driver can
            switch it on later, as the one of Linux does when another driver
            asks for the clock.

        Raises:
            ValueError: The file has no register, one the chip doesn't have,
                or a setup the model can't have.
        """
        registers: Dict[int, int] = {}
        # What sscanf("%x") takes: spaces in front, and a prefix
        number = r"\s*(?:0x)?([0-9a-f]+)"
        row = re.compile(f'"{number}","{number}","{number}', re.I)
        text = Path(path).read_text(encoding="latin-1")
        for line in text.split("\n"):
            match = row.match(line)
            if match is None:
                continue
            address, _, value = (int(digits, 16) for digits in match.groups())
            if address > 0x232:
                raise ValueError(
                    f"{path} has a register {address:#x}, and the last one of"
                    f" the {cls.name} is 0x232"
                )
            registers[address] = value & 0xFF
        if not registers:
            raise ValueError(f"{path} has no register of an {cls.name}")
        return cls._decode_registers(registers, str(path))

    @classmethod
    def _decode_registers(cls, registers: Mapping[int, int], what: str) -> Dict:
        """Decode the distribution section of the register map.

        Args:
            registers (Mapping[int, int]): Value by address. One that is
                missing is 0.
            what (str): Where they come from, for the error messages.

        Returns:
            Dict: As :meth:`read_register_file` returns it.

        Raises:
            ValueError: The VCO is the source, the VCO divider is off,
                outputs are connected around the dividers, or the second
                stage of a divider is used without the first.
        """

        def get(address: int) -> int:
            return registers.get(address, 0)

        def cycles(address: int) -> int:
            # High and low cycles of the output, less one each (Table 58)
            return (get(address) >> 4) + (get(address) & 0xF) + 2

        source = get(0x1E1)
        if source & 2:
            raise ValueError(
                f"{what} runs the outputs from the VCO of the {cls.name}"
                " (register 0x1E1), and the model has the CLK input only"
            )
        bypassed = bool(source & 1)
        vco_divider = 1 if bypassed else (get(0x1E0) & 7) + 2
        if vco_divider > 6:
            raise ValueError(
                f"{what} holds the VCO divider still (register 0x1E0 is"
                f" {get(0x1E0):#04x})"
            )
        dividers = {"vco_divider": vco_divider}
        for pair in range(3):
            base = 0x190 + 3 * pair
            if get(base + 2) & 2 and not bypassed:
                raise ValueError(
                    f"{what} connects OUT{2 * pair} and OUT{2 * pair + 1} to"
                    f" CLK around the dividers (register {base + 2:#x}),"
                    " which the model doesn't have"
                )
            bypass = get(base + 1) & 0x80
            dividers[f"d{pair}"] = 1 if bypass else cycles(base)
        for pair in (3, 4):
            base = 0x199 + 5 * (pair - 3)
            stages = _STAGES[pair]
            for name, address, bit in zip(  # noqa: B905
                stages, (base, base + 2), (0x10, 0x20)
            ):
                bypass = get(base + 3) & bit
                dividers[name] = 1 if bypass else cycles(address)
            first, second = (dividers[name] for name in stages)
            if first == 1 and second > 1:
                raise ValueError(
                    f"{what} bypasses {stages[0]} of divider {pair} (register"
                    f" {base + 3:#x}), and {stages[1]} divides by {second}."
                    " The model uses the second stage behind the first one"
                    " only"
                )
        levels = {
            out: get(0xF0 + n if n < 6 else 0x140 + n - 6)
            for n, out in enumerate(cls.output_names)
        }
        lvpecl = cls.output_names[:6]
        return {
            "dividers": dividers,
            "outputs_on": [
                out
                for out, value in levels.items()
                if not value & (3 if out in lvpecl else 1)
            ],
            "cmos_outputs": [
                out
                for out, value in levels.items()
                if out not in lvpecl and value & 8
            ],
        }

    # -- not implemented -----------------------------------------------------

    def find_dividers(self, *args: Any, **kwargs: Any) -> Dict:
        """Find the dividers without a solver, which isn't implemented.

        Args:
            args (Any): Not used.
            kwargs (Any): Not used.

        Raises:
            NotImplementedError: Always.
        """
        raise NotImplementedError("find_dividers not implemented")

    def list_available_references(self, *args: Any, **kwargs: Any) -> List[int]:
        """List the rates for CLK, which isn't implemented.

        Args:
            args (Any): Not used.
            kwargs (Any): Not used.

        Raises:
            NotImplementedError: Always.
        """
        raise NotImplementedError("list_available_references not implemented")
