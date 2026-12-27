# flake8: noqa
import os
import shutil

import pytest

try:
    from gekko import GEKKO  # type: ignore
except ImportError:
    GEKKO = None

_CPLEX_AVAILABLE = shutil.which("cpoptimizer") is not None

# Solver guard. skip_solver skips a test whose solver is not installed, which
# is right on a developer machine and wrong in CI: a machine that lost its
# solver would report green without running a single solver test. Setting
# ADIJIF_REQUIRE_SOLVER makes a missing solver a failure instead, and
# tests/conftest.py then stops the run before the first test.
#
# Accepted values (case and surrounding blanks are ignored):
#   unset, "", "0", "false", "no"   guard off, a missing solver skips
#   "1", "true", "yes", "all"       CPLEX and gekko are both required
#   "cplex" or "gekko"              only that solver is required; use "cplex"
#                                   where gekko is not installed on purpose
#                                   (for example pip install ".[cplex]")
#   "cplex,gekko"                   a comma separated list of the names above
# Any other value is an error, so that a typo cannot switch the guard off.
#
# CPLEX counts as present when the CP Optimizer executable (cpoptimizer, which
# the cplex wheel puts in the environment's bin directory) is on PATH. gekko
# counts as present when the package imports.
REQUIRE_SOLVER_ENV = "ADIJIF_REQUIRE_SOLVER"

_SOLVERS = ("cplex", "gekko")
_GUARD_OFF = ("", "0", "false", "no")
_GUARD_ALL = ("1", "true", "yes", "all")

_NOT_AVAILABLE = {
    "cplex": "CPLEX solver executable not available",
    "gekko": "Gekko not available",
}


def required_solvers():
    """Names of the solvers ADIJIF_REQUIRE_SOLVER requires, in lower case."""
    value = os.environ.get(REQUIRE_SOLVER_ENV, "").strip().lower()
    if value in _GUARD_OFF:
        return ()
    if value in _GUARD_ALL:
        return _SOLVERS
    # dict.fromkeys drops a repeated name and keeps the order.
    names = tuple(dict.fromkeys(name.strip() for name in value.split(",")))
    if any(name not in _SOLVERS for name in names):
        raise ValueError(
            f"{REQUIRE_SOLVER_ENV}={os.environ[REQUIRE_SOLVER_ENV]!r} is not"
            " understood. Use 1 (CPLEX and gekko), cplex, gekko, or 0."
        )
    return names


def solver_available(solver):
    """Whether the named solver can be used on this machine."""
    if solver.lower() == "gekko":
        return GEKKO is not None
    if solver.lower() == "cplex":
        return _CPLEX_AVAILABLE
    return True


def missing_required_solvers():
    """Required solvers that are not available, in lower case."""
    return [name for name in required_solvers() if not solver_available(name)]


def skip_solver(solver):
    if solver_available(solver):
        return
    reason = _NOT_AVAILABLE[solver.lower()]
    if solver.lower() in required_solvers():
        pytest.fail(
            f"{reason}, and {REQUIRE_SOLVER_ENV}="
            f"{os.environ[REQUIRE_SOLVER_ENV]} requires it",
            pytrace=False,
        )
    pytest.skip(reason)
