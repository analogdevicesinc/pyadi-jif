"""LTC6953 clock chip model."""

from typing import Dict, List, Union

from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.clocks.clock import clock
from adijif.draw import Layout, Node
from adijif.solvers import CpoExpr, GK_Intermediate


class ltc6953(clock):
    """LTC6953 clock chip model.

    This model currently supports all divider configurations
    """

    name = "LTC6953"

    input_ref = 1000000000

    # Ranges
    m_divider_min = 1
    m_divider_max = 1023
    m_available = [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        19,
        20,
        21,
        22,
        23,
        24,
        25,
        26,
        27,
        28,
        29,
        30,
        31,
        32,
        34,
        36,
        38,
        40,
        42,
        44,
        46,
        48,
        50,
        52,
        54,
        56,
        58,
        60,
        62,
        64,
        68,
        72,
        76,
        80,
        84,
        88,
        92,
        96,
        100,
        104,
        108,
        112,
        116,
        120,
        124,
        128,
        136,
        144,
        152,
        160,
        168,
        176,
        184,
        192,
        200,
        208,
        216,
        224,
        232,
        240,
        248,
        256,
        272,
        288,
        304,
        320,
        336,
        352,
        368,
        384,
        400,
        416,
        432,
        448,
        464,
        480,
        496,
        512,
        544,
        576,
        608,
        640,
        672,
        704,
        736,
        768,
        800,
        832,
        864,
        896,
        928,
        960,
        992,
        1024,
        1088,
        1152,
        1216,
        1280,
        1344,
        1408,
        1472,
        1536,
        1600,
        1664,
        1728,
        1792,
        1856,
        1920,
        1984,
        2048,
        2176,
        2304,
        2432,
        2560,
        2688,
        2816,
        2944,
        3072,
        3200,
        3328,
        3456,
        3584,
        3712,
        3840,
        3968,
        4096,
    ]

    """ Output dividers """

    # Defaults
    _m: Union[int, List[int]] = [
        1,
        2,
        3,
        4,
        5,
        6,
        7,
        8,
        9,
        10,
        11,
        12,
        13,
        14,
        15,
        16,
        17,
        18,
        19,
        20,
        21,
        22,
        23,
        24,
        25,
        26,
        27,
        28,
        29,
        30,
        31,
        32,
        34,
        36,
        38,
        40,
        42,
        44,
        46,
        48,
        50,
        52,
        54,
        56,
        58,
        60,
        62,
        64,
        68,
        72,
        76,
        80,
        84,
        88,
        92,
        96,
        100,
        104,
        108,
        112,
        116,
        120,
        124,
        128,
        136,
        144,
        152,
        160,
        168,
        176,
        184,
        192,
        200,
        208,
        216,
        224,
        232,
        240,
        248,
        256,
        272,
        288,
        304,
        320,
        336,
        352,
        368,
        384,
        400,
        416,
        432,
        448,
        464,
        480,
        496,
        512,
        544,
        576,
        608,
        640,
        672,
        704,
        736,
        768,
        800,
        832,
        864,
        896,
        928,
        960,
        992,
        1024,
        1088,
        1152,
        1216,
        1280,
        1344,
        1408,
        1472,
        1536,
        1600,
        1664,
        1728,
        1792,
        1856,
        1920,
        1984,
        2048,
        2176,
        2304,
        2432,
        2560,
        2688,
        2816,
        2944,
        3072,
        3200,
        3328,
        3456,
        3584,
        3712,
        3840,
        3968,
        4096,
    ]

    # Limits
    """ Internal limits """
    input_freq_max = 4.5e9

    # State management
    _clk_names: List[str] = []

    @property
    def m(self) -> Union[int, List[int]]:
        """Output dividers.

        Valid dividers are 1,2,3,4,5,6..32->(even)->4096

        Returns:
            int: Current allowable dividers
        """
        return self._m

    @m.setter
    def m(self, value: Union[int, List[int]]) -> None:
        """Output dividers.

        Valid dividers are 1,2,3,4,5,6..32->(even)->4096

        Args:
            value (int, list[int]): Allowable values for divider

        """
        self._check_in_range(value, self.m_available, "d")
        self._d = self._own_selection(value)
        # Keep the solver-facing field synchronized while preserving the
        # historical private storage used by downstream code.
        self._m = self._own_selection(value)

    def find_dividers(self) -> Dict:
        """Find the best dividers for the current configuration.

        NOT IMPLEMENTED YET

        Raises:
            NotImplementedError: Not implemented yet
        """
        raise NotImplementedError("find_dividers not implemented")

    def list_available_references(self) -> List[int]:
        """List the available reference frequencies.

        NOT IMPLEMENTED YET

        Raises:
            NotImplementedError: Not implemented yet
        """
        raise NotImplementedError("list_available_references not implemented")

    def get_config(self, solution: CpoSolveResult = None) -> Dict:
        """Extract configurations from solver results.

        Collect internal clock chip configuration and output clock definitions
        leading to connected devices (converters, FPGAs)

        Args:
            solution (CpoSolveResult): CPlex solution. Only needed for CPlex solver

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration

        Raises:
            Exception: If solver is not called first
        """
        if not self._clk_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )

        if solution:
            self._solution = solution

        out_dividers = [self._get_val(x) for x in self.config["out_dividers"]]

        config: Dict = {
            "out_dividers": out_dividers,
            "output_clocks": [],
        }

        # Handle different input_ref types
        if hasattr(self, "input_ref_arb") and self.input_ref_arb:
            # arb_source case
            input_ref_cfg = self.input_ref_arb.get_config(self._solution)  # type: ignore
            config["input_ref"] = list(input_ref_cfg.values())[0]
        else:
            # int/float or range case
            config["input_ref"] = self._get_val(
                self.input_ref
            )  # pytype: disable=attribute-error

        output_cfg = {}
        for i, div in enumerate(out_dividers):
            rate = config["input_ref"] / div  # type: ignore # noqa: B950
            output_cfg[self._clk_names[i]] = {"rate": rate, "divider": div}

        config["output_clocks"] = output_cfg

        return self._cache_config(config)

    def draw(self, lo: Layout = None) -> str:
        """Draw clock tree diagram for LTC6953.

        Args:
            lo: Layout for drawing

        Returns:
            str: SVG diagram string

        Raises:
            Exception: If no solution is saved
        """
        if not self._last_config:
            raise Exception("No solution to draw. Must call solve first.")

        system_draw = lo is not None
        if not system_draw:
            lo = Layout("LTC6953 Example", theme=self.diagram_theme)
        else:
            assert isinstance(lo, Layout), "lo must be a Layout object"

        ic_node = Node("LTC6953")
        lo.add_node(ic_node)
        # system_draw wires the converter and FPGA to this node
        self.ic_diagram_node = ic_node

        # Output dividers inside IC
        out_dividers_node = Node("Output Dividers", ntype="shell")
        ic_node.add_child(out_dividers_node)

        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
        else:
            ref_name = None
            for key in self._last_config.keys():
                if "input_ref" in key.lower():
                    ref_name = key
                    break
            try:
                to_node = lo.get_node(ref_name)
            except ValueError:
                # Nothing upstream placed a reference node to splice into
                # (the LTC6953 is the system clock chip); as in clock.draw,
                # feed it from its own REF_IN.
                ref_in = Node("REF_IN", ntype="input")
                lo.add_node(ref_in)
            else:
                from_node = lo.get_connection(to=to_node.name)
                assert from_node, "No connection found"
                assert isinstance(from_node, list), "Connection must be a list"
                assert len(from_node) == 1, "Only one connection allowed"
                ref_in = from_node[0]["from"]
                lo.remove_node(to_node.name)

        input_ref = self._last_config["input_ref"]
        lo.add_connection({"from": ref_in, "to": ic_node, "rate": input_ref})

        # Add each output clock with its divider
        for i, (clk_name, clk_cfg) in enumerate(
            self._last_config["output_clocks"].items()
        ):
            div_node = Node(f"D{i}", ntype="divider")
            div_node.value = str(int(clk_cfg["divider"]))
            out_dividers_node.add_child(div_node)

            clk_node = Node(clk_name, ntype="out_clock_connected")
            lo.add_node(clk_node)
            lo.add_connection(
                {"from": div_node, "to": clk_node, "rate": clk_cfg["rate"]}
            )

        if not system_draw:
            return lo.draw()

    def _setup_solver_constraints(self, input_ref: int) -> None:
        """Apply constraints to solver model.

        Args:
            input_ref (int): Input reference frequency in hertz
        """
        self.config = {}
        if not isinstance(input_ref, (int, float)):
            input_ref_result = input_ref(self.model)  # type: ignore
            # Handle range type (returns dict with "range" key)
            if isinstance(input_ref_result, dict):
                self.config["input_ref_set"] = input_ref_result
                self.input_ref_arb = None
                input_ref = self.config["input_ref_set"]["range"]
            # Handle arb_source type (returns direct expression)
            else:
                self.config["input_ref_set"] = None
                self.input_ref_arb = input_ref  # Store original for get_config
                input_ref = input_ref_result
        else:
            self.config["input_ref_set"] = None
            self.input_ref_arb = None
        self.input_ref = input_ref

        self._add_equation(
            [
                input_ref <= self.input_freq_max,
            ]
        )

    def setup_constraints(self, input_ref: int) -> None:
        """Wire solver variables and divider constraints for the chip.

        Public entry point used by both standalone mode (called from
        ``set_requested_clocks``) and system mode (called from
        ``adijif.system.initialize``). Must run before any
        ``request_clock_constraint`` call or ``solve``.

        Args:
            input_ref (int): Input reference frequency in hertz, range
                expression, or arb_source callable.
        """
        self._last_config = None
        if isinstance(input_ref, (float, int)):
            assert self.input_freq_max >= input_ref >= 0, (
                "Input frequency out of range"
            )

        # Setup clock chip internal constraints
        self._setup_solver_constraints(input_ref)

        # Add requested clocks to output constraints
        self.config["out_dividers"] = []
        self._clk_names = []  # Reset

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get abstract clock output.

        Args:
            clk_name (str):  String of clock name

        Returns:
            (int or float or CpoExpr or GK_Intermediate): Abstract
                or concrete clock reference

        Raises:
            Exception: Invalid solver
        """
        if self.solver == "gekko":
            __m = self._m if isinstance(self._m, list) else [self._m]
            if sorted(__m) != sorted(self.m_available):
                raise Exception(
                    "For solver gekko m is not configurable for LTC6953"
                )
            mp = self.model.Var(integer=True, lb=1, ub=32)
            nx = self.model.Var(integer=True, lb=0, ub=7)
            od = self.model.Intermediate(mp * pow(2, nx))
        elif self.solver == "CPLEX":
            od = self._convert_input(self._m, f"m_{clk_name}")
        else:
            raise Exception("Unknown solver {}".format(self.solver))
        self.config["out_dividers"].append(od)
        self._clk_names.append(clk_name)
        return self.input_ref / od

    def set_requested_clocks(
        self, input_ref: int, out_freqs: List, clk_names: List[str]
    ) -> None:
        """Define necessary clocks to be generated in model.

        Args:
            input_ref (int): Input reference frequency in hertz
            out_freqs (List): list of required clocks to be output
            clk_names (List[str]):  list of strings of clock names

        Raises:
            Exception: If len(out_freqs) != len(clk_names)
        """
        self._last_config = None
        if len(clk_names) != len(out_freqs):
            raise Exception("clk_names is not the same size as out_freqs")

        # Setup clock chip internal constraints
        self.setup_constraints(input_ref)
        # After setup_constraints, which resets the list
        self._clk_names = list(clk_names)

        # Add requested clocks to output constraints
        for out_freq, clk_name in zip(out_freqs, clk_names):  # noqa: B905
            if self.solver == "gekko":
                __m = self._m if isinstance(self._m, list) else [self._m]
                if sorted(__m) != sorted(self.m_available):
                    raise Exception(
                        "For solver gekko m is not configurable for LTC6953"
                    )

                mp = self.model.Var(integer=True, lb=1, ub=32)
                nx = self.model.Var(integer=True, lb=0, ub=7)
                od = self.model.Intermediate(mp * pow(2, nx))

            elif self.solver == "CPLEX":
                od = self._convert_input(self._m, f"m_{out_freq}_{clk_name}")

            self._add_equation([self.input_ref / od == out_freq])
            self.config["out_dividers"].append(od)
