# flake8: noqa
import os

import pytest

from . import common

## Broken in 3.8+
# def pytest_exception_interact(node, call, report):
#     excinfo = call.excinfo
#     if "script" in node.funcargs:
#         excinfo.traceback = excinfo.traceback.cut(path=node.funcargs["script"])
#     report.longrepr = node.repr_failure(excinfo)

_SOLVER_HELP = {
    "cplex": "CPLEX (no cpoptimizer executable on PATH)",
    "gekko": "gekko (the gekko package does not import)",
}


def pytest_sessionstart(session):
    """Stop before the first test when a required solver is missing.

    Most solver tests call the solver directly rather than through
    common.skip_solver, so without this a machine that lost its solver would
    report hundreds of unrelated looking errors. See tests/common.py for the
    values ADIJIF_REQUIRE_SOLVER accepts.
    """
    try:
        missing = common.missing_required_solvers()
    except ValueError as exc:
        pytest.exit(str(exc), returncode=pytest.ExitCode.USAGE_ERROR)
    if missing:
        name = common.REQUIRE_SOLVER_ENV
        pytest.exit(
            f"{name}={os.environ[name]} requires a solver that is missing: "
            + ", ".join(_SOLVER_HELP[solver] for solver in missing)
            + ". Install it (pip install 'pyadi-jif[cplex,gekko]'), or unset "
            f"{name} to run without this check.",
            returncode=pytest.ExitCode.TESTS_FAILED,
        )
