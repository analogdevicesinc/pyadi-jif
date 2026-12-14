"""LTC6948 Ultralow Noise Fractional-N Synthesizer with Integrated VCO model."""

from typing import Dict, List, Optional, Union

from docplex.cp.modeler import abs as cpo_abs
from docplex.cp.modeler import if_then
from docplex.cp.solution import CpoSolveResult  # type: ignore

from adijif.draw import Layout, Node
from adijif.plls.pll import pll
from adijif.solvers import CpoExpr, GK_Intermediate, integer_var, tround


class ltc6948_drawer:
    """LTC6948 diagram drawer."""

    show_rates = True

    def _init_diagram(self) -> None:
        """Initialize diagram with PLL block."""
        self.ic_diagram_node = Node("LTC6948")

        rdiv = Node("R", ntype="divider")
        self.ic_diagram_node.add_child(rdiv)

        pfd = Node("PFD", ntype="phase-frequency-detector")
        self.ic_diagram_node.add_child(pfd)

        vco = Node("VCO", ntype="vco")
        self.ic_diagram_node.add_child(vco)

        ndiv = Node("N", ntype="divider")
        self.ic_diagram_node.add_child(ndiv)

        output_dividers = Node("Output Dividers", ntype="shell")
        self.ic_diagram_node.add_child(output_dividers)

        od_node = Node("O", ntype="divider")
        output_dividers.add_child(od_node)

        self.ic_diagram_node.add_connection({"from": rdiv, "to": pfd})
        self.ic_diagram_node.add_connection({"from": pfd, "to": vco})
        self.ic_diagram_node.add_connection({"from": vco, "to": ndiv})
        self.ic_diagram_node.add_connection({"from": ndiv, "to": pfd})
        self.ic_diagram_node.add_connection({"from": vco, "to": od_node})

    def draw(
        self,
        lo: Optional[Layout] = None,
        input_ref: Optional[Node] = None,
    ) -> str:
        """Draw diagram in d2 language for LTC6948 with solved config.

        Args:
            lo (Layout, optional): Existing layout to add nodes to.
            input_ref (Node, optional): Existing input reference node.

        Returns:
            str: Diagram in d2 language
        """
        if not self._last_config:
            raise Exception("get_config must be called before draw")

        self._init_diagram()
        system_draw = lo is not None
        if not system_draw:
            lo = Layout("LTC6948 Example")
            lo.show_rates = self.show_rates

        lo.add_node(self.ic_diagram_node)

        rdiv = self.ic_diagram_node.get_child("R")
        rdiv.value = str(self._last_config["r"])

        if not system_draw:
            ref_in = Node("REF_IN", ntype="input")
            lo.add_node(ref_in)
            lo.add_connection(
                {
                    "from": ref_in,
                    "to": rdiv,
                    "rate": self._last_config["input_ref"],
                }
            )
        elif input_ref is not None:
            lo.add_connection(
                {
                    "from": input_ref,
                    "to": rdiv,
                    "rate": self._last_config["input_ref"],
                }
            )

        pfd = self.ic_diagram_node.get_child("PFD")
        vco = self.ic_diagram_node.get_child("VCO")
        ndiv = self.ic_diagram_node.get_child("N")

        f_pfd = self._last_config["input_ref"] / self._last_config["r"]
        self.ic_diagram_node.update_connection("R", "PFD", f_pfd)
        self.ic_diagram_node.update_connection(
            "PFD", "VCO", self._last_config["vco"]
        )
        ndiv.value = str(self._last_config["n"])

        output_dividers = self.ic_diagram_node.get_child("Output Dividers")
        od_node = output_dividers.get_child("O")
        od_node.value = str(self._last_config["o"])

        for key, val in self._last_config.get("output_clocks", {}).items():
            clk_node = Node(key, ntype="dummy")
            lo.add_node(clk_node)
            lo.add_connection(
                {
                    "from": od_node,
                    "to": clk_node,
                    "rate": val["rate"],
                }
            )

        return lo.draw()


class ltc6948(pll, ltc6948_drawer):
    """LTC6948 Ultralow Noise Fractional-N Synthesizer with Integrated VCO.

    Supports LTC6948-1, LTC6948-2, LTC6948-3, and LTC6948-4 variants in both
    integer-N and fractional-N modes.

    https://www.analog.com/media/en/technical-documentation/data-sheets/6948fa.pdf
    """

    name = "ltc6948"

    # Variant VCO frequency ranges (Hz)
    variant_vco_ranges: Dict[str, tuple] = {
        "LTC6948-1": (int(2.24e9), int(3.74e9)),
        "LTC6948-2": (int(3.08e9), int(4.91e9)),
        "LTC6948-3": (int(3.84e9), int(5.79e9)),
        "LTC6948-4": (int(4.20e9), int(6.39e9)),
    }

    # Reference input frequency limits (Hz)
    input_freq_min = int(10e6)
    input_freq_max = int(425e6)

    # PFD frequency limits (Hz)
    pfd_freq_max_int = int(100e6)
    pfd_freq_max_frac = int(76.1e6)

    # VCO frequency limits across LTC6948-1..4 by default (Hz)
    vco_freq_min = int(2.24e9)
    vco_freq_max = int(6.39e9)

    # Fractional denominator (18-bit delta-sigma modulator)
    _MOD = 2**18  # 262144
    _f_num_min_max = [0, 2**18 - 1]

    # Divider ranges
    r_available = [*range(1, 31 + 1)]
    n_int_available = [*range(32, 1023 + 1)]
    n_frac_available = [*range(35, 1019 + 1)]
    o_available = [*range(1, 6 + 1)]

    _r: Union[int, List[int]] = [*range(1, 31 + 1)]
    _n: Union[int, List[int]] = [*range(32, 1023 + 1)]
    _o: Union[int, List[int]] = [*range(1, 6 + 1)]
    _mode: Union[str, List[str]] = ["integer", "fractional"]
    _variant: Optional[str] = None
    _clk_names: List[str] = []

    @property
    def variant(self) -> Optional[str]:
        """Selected LTC6948 variant (LTC6948-1..4) or None for full range."""
        return self._variant

    @variant.setter
    def variant(self, value: Optional[Union[str, int]]) -> None:
        """Select LTC6948 variant and update VCO frequency limits.

        Args:
            value (str, int, optional): Variant name ('LTC6948-1'..'LTC6948-4',
                '1'..'4', 1..4) or None to reset to full family range.

        Raises:
            ValueError: If variant is not recognized.
        """
        if value is None:
            self._variant = None
            self.vco_freq_min = int(2.24e9)
            self.vco_freq_max = int(6.39e9)
            return

        key = str(value).upper()
        if key in ("1", "2", "3", "4"):
            key = f"LTC6948-{key}"
        if key not in self.variant_vco_ranges:
            raise ValueError(
                f"Unknown LTC6948 variant '{value}'. "
                f"Valid options: {list(self.variant_vco_ranges.keys())}"
            )
        self._variant = key
        self.vco_freq_min, self.vco_freq_max = self.variant_vco_ranges[key]

    @property
    def mode(self) -> Union[str, List[str]]:
        """PLL mode: 'integer', 'fractional', or ['integer', 'fractional']."""
        return self._mode

    @mode.setter
    def mode(self, value: Union[str, List[str]]) -> None:
        """Set PLL mode."""
        valid = ["integer", "fractional"]
        if isinstance(value, str):
            if value not in valid:
                raise ValueError(f"mode must be one of {valid}")
            self._mode = value
        elif isinstance(value, list):
            if not value or any(v not in valid for v in value):
                raise ValueError(f"mode entries must be in {valid}")
            self._mode = self._own_selection(value)
        else:
            raise TypeError("mode must be str or list of str")

    @property
    def r(self) -> Union[int, List[int]]:
        """Reference input divider R (1..31)."""
        return self._r

    @r.setter
    def r(self, value: Union[int, List[int]]) -> None:
        """Set reference input divider R."""
        self._check_in_range(value, self.r_available, "r")
        self._r = self._own_selection(value)

    @property
    def n(self) -> Union[int, List[int]]:
        """VCO feedback divider N (32..1023 int, 35..1019 frac)."""
        return self._n

    @n.setter
    def n(self, value: Union[int, List[int]]) -> None:
        """Set VCO feedback divider N."""
        allowed = (
            self.n_frac_available
            if self._mode == "fractional"
            else self.n_int_available
        )
        self._check_in_range(value, allowed, "n")
        self._n = self._own_selection(value)

    @property
    def o(self) -> Union[int, List[int]]:
        """RF output divider O (1..6)."""
        return self._o

    @o.setter
    def o(self, value: Union[int, List[int]]) -> None:
        """Set RF output divider O."""
        self._check_in_range(value, self.o_available, "o")
        self._o = self._own_selection(value)

    def get_config(self, solution: Optional[CpoSolveResult] = None) -> Dict:
        """Extract configurations from solver results.

        Args:
            solution (CpoSolveResult, optional): CPLEX solution.

        Returns:
            Dict: Dictionary of clocking rates and dividers for configuration.

        Raises:
            Exception: If set_requested_clocks / request_clock_constraint
                was not called first.
        """
        if not self._clk_names:
            raise Exception(
                "set_requested_clocks must be called before get_config"
            )

        if solution:
            self._solution = solution

        r_val = self._get_val(self.config["r"])
        n_int_val = self._get_val(self.config["n_int"])
        o_val = self._get_val(self.config["o"])

        if self._mode == "integer" or self._mode == ["integer"]:
            mode = "integer"
        elif self._mode == "fractional" or self._mode == ["fractional"]:
            mode = "fractional"
        else:
            mode = (
                "integer"
                if self._get_val(self.config["frac_0_int_1"]) == 1
                else "fractional"
            )

        if hasattr(self, "input_ref_arb") and self.input_ref_arb:
            ref_cfg = self.input_ref_arb.get_config(self._solution)  # type: ignore
            ref_val = list(ref_cfg.values())[0]
        else:
            ref_val = self._get_val(self.input_ref)

        f_num_val = (
            0 if mode == "integer" else self._get_val(self.config["f_num"])
        )
        n_eff = n_int_val + f_num_val / self._MOD
        vco = ref_val / r_val * n_eff  # type: ignore
        rf_out = tround(vco / o_val)  # type: ignore

        config: Dict = {
            "r": r_val,
            "n": n_eff if mode == "fractional" else n_int_val,
            "n_int": n_int_val,
            "o": o_val,
            "mode": mode,
            "input_ref": ref_val,
            "vco": vco,
            "rf_out_frequency": rf_out,
        }
        if self._variant:
            config["variant"] = self._variant
        if mode == "fractional":
            config["f_num"] = f_num_val
            config["MOD"] = self._MOD

        output_config = {}
        for clk in self._clk_names:
            output_config[clk] = {
                "rate": rf_out,
                "divider": o_val,
            }
        config["output_clocks"] = output_config

        return self._cache_config(config)

    def _setup_solver_constraints(
        self, input_ref: Union[int, float, CpoExpr, GK_Intermediate]
    ) -> None:
        """Apply constraints to solver model.

        Args:
            input_ref (int, float, CpoExpr, GK_Intermediate): Input reference
                frequency in hertz, range, or arb_source callable.

        Raises:
            NotImplementedError: If solver is not CPLEX.
        """
        self.config = {}
        self.input_ref_arb = None

        if self.solver != "CPLEX":
            raise NotImplementedError("Only CPLEX solver is supported")

        expr_types = tuple(filter(None, [int, float, CpoExpr, GK_Intermediate]))
        if not isinstance(input_ref, expr_types):
            input_ref_result = input_ref(self.model)  # type: ignore
            if isinstance(input_ref_result, dict):
                self.config["input_ref_set"] = input_ref_result
                input_ref = self.config["input_ref_set"]["range"]
            else:
                self.input_ref_arb = input_ref
                input_ref = input_ref_result
        self.input_ref = input_ref

        pfx = f"{self.name}_"
        self.config["r"] = self._convert_input(self._r, name=pfx + "r")
        self.config["o"] = self._convert_input(self._o, name=pfx + "o")
        self.config["n_int"] = self._convert_input(
            self._n, name=pfx + "n_int"
        )

        if self._mode == "integer" or self._mode == ["integer"]:
            self.config["frac_0_int_1"] = 1
        elif self._mode == "fractional" or self._mode == ["fractional"]:
            self.config["frac_0_int_1"] = 0
        else:
            self.config["frac_0_int_1"] = self._convert_input(
                [0, 1], name=pfx + "frac_0_int_1"
            )

        if "fractional" in self._mode:
            self.config["f_num"] = integer_var(
                min=self._f_num_min_max[0],
                max=self._f_num_min_max[1],
                name=pfx + "f_num",
            )
            if self._mode == "fractional" or self._mode == ["fractional"]:
                self.config["n"] = self._add_intermediate(
                    self.config["n_int"] + self.config["f_num"] / self._MOD
                )
            else:
                self._add_equation(
                    if_then(
                        self.config["frac_0_int_1"] == 1,
                        self.config["f_num"] == 0,
                    )
                )
                self._add_equation(
                    if_then(
                        self.config["frac_0_int_1"] == 0,
                        self.config["n_int"] >= 35,
                    )
                )
                self._add_equation(
                    if_then(
                        self.config["frac_0_int_1"] == 0,
                        self.config["n_int"] <= 1019,
                    )
                )
                self.config["n"] = self._add_intermediate(
                    self.config["n_int"] + self.config["f_num"] / self._MOD
                )
        else:
            self.config["n"] = self.config["n_int"]

        self.config["f_pfd"] = self._add_intermediate(
            input_ref / self.config["r"]
        )
        self.config["vco"] = self._add_intermediate(
            self.config["f_pfd"] * self.config["n"]
        )

        # PFD max depends on integer vs fractional mode
        if self._mode == "integer" or self._mode == ["integer"]:
            self._add_equation(self.config["f_pfd"] <= self.pfd_freq_max_int)
        elif self._mode == "fractional" or self._mode == ["fractional"]:
            self._add_equation(self.config["f_pfd"] <= self.pfd_freq_max_frac)
        else:
            self._add_equation(
                [
                    if_then(
                        self.config["frac_0_int_1"] == 1,
                        self.config["f_pfd"] <= self.pfd_freq_max_int,
                    ),
                    if_then(
                        self.config["frac_0_int_1"] == 0,
                        self.config["f_pfd"] <= self.pfd_freq_max_frac,
                    ),
                ]
            )
            # Prefer integer mode when both are allowed
            self._add_objective(
                self.config["frac_0_int_1"],
                sense="max",
                tier=0,
                name="ltc6948.integer_mode",
            )

        eqs = [
            self.config["vco"] <= self.vco_freq_max,
            self.config["vco"] >= self.vco_freq_min,
        ]
        if not isinstance(input_ref, (int, float)):
            eqs.extend(
                [
                    input_ref <= self.input_freq_max,
                    input_ref >= self.input_freq_min,
                ]
            )
        self._add_equation(eqs)

    def setup_constraints(self, input_ref: int) -> None:
        """Wire solver variables and PLL constraints for the part.

        Args:
            input_ref (int): Reference frequency in hertz, range, or
                arb_source callable.
        """
        self._last_config = None
        if isinstance(input_ref, (float, int)):
            assert self.input_freq_max >= input_ref >= self.input_freq_min, (
                f"Input frequency {input_ref} out of range "
                f"[{self.input_freq_min}, {self.input_freq_max}]"
            )
        self._setup_solver_constraints(input_ref)

    def request_clock_constraint(
        self, clk_name: str
    ) -> Union[int, float, CpoExpr, GK_Intermediate]:
        """Get abstract RF output clock expression.

        Args:
            clk_name (str): Output clock name.

        Returns:
            CpoExpr: Abstract RF output frequency expression (vco / o).
        """
        if not hasattr(self, "_clk_names") or self._clk_names is None:
            self._clk_names = []
        if clk_name not in self._clk_names:
            self._clk_names.append(clk_name)

        return self.config["vco"] / self.config["o"]

    def set_requested_clocks(
        self,
        ref_in: Union[int, float, CpoExpr, GK_Intermediate],
        out_freq: Union[int, float],
        clk_name: str = "CLK",
        tolerance: float = 0.0,
    ) -> None:
        """Define necessary output clock to be generated in standalone mode.

        Args:
            ref_in (int, float, range, arb_source): Reference frequency in Hz.
            out_freq (int, float): Desired RF output frequency in Hz.
            clk_name (str): Output clock name. Defaults to "CLK".
            tolerance (float): Relative frequency tolerance (e.g. 1e-6).
                When > 0, allows solving within ±tolerance and minimizes error.
        """
        self._clk_names = [clk_name]
        self.setup_constraints(ref_in)
        rf_out = self.config["vco"] / self.config["o"]

        if tolerance == 0:
            self._add_equation(rf_out == out_freq)
        else:
            self._add_equation(
                [
                    rf_out <= out_freq * (1 + tolerance),
                    rf_out >= out_freq * (1 - tolerance),
                ]
            )
            self._add_objective(
                cpo_abs(rf_out - out_freq),
                sense="min",
                tier=1,
                name="ltc6948.freq_error",
            )
