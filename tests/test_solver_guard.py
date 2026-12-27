"""The solver guard: a missing solver must not turn a run silently green.

``skip_solver`` skips a test when its solver is not installed. With
``ADIJIF_REQUIRE_SOLVER`` set, the same condition is a failure, and the
session stops before the first test with one message.
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from . import common
from . import conftest as tests_conftest

REPO_ROOT = Path(__file__).resolve().parent.parent
GUARD = "ADIJIF_REQUIRE_SOLVER"

ON_VALUES = ["1", "true", "TRUE", "Yes", " yes ", "all"]
OFF_VALUES = ["", "0", "false", "No"]


def _set_solvers(monkeypatch, cplex, gekko):
    monkeypatch.setattr(common, "_CPLEX_AVAILABLE", cplex)
    monkeypatch.setattr(common, "GEKKO", object() if gekko else None)


def _set_guard(monkeypatch, value):
    if value is None:
        monkeypatch.delenv(GUARD, raising=False)
    else:
        monkeypatch.setenv(GUARD, value)


def _outcome(solver):
    """What skip_solver does: ("pass" | "skip" | "fail", message).

    pytest.raises(pytest.fail.Exception) must not be used to expect a failure
    here. A skip raised inside it passes straight through, and pytest then
    reports the calling test as skipped, so a skip_solver that always skips
    would leave the run green.
    """
    try:
        common.skip_solver(solver)
    except pytest.skip.Exception as exc:
        return "skip", str(exc)
    except pytest.fail.Exception as exc:
        return "fail", str(exc)
    return "pass", ""


def test_guard_variable_name():
    assert common.REQUIRE_SOLVER_ENV == GUARD


@pytest.mark.parametrize("solver", ["CPLEX", "cplex", "gekko", "GEKKO"])
@pytest.mark.parametrize("value", [None] + OFF_VALUES)
def test_missing_solver_skips_without_guard(monkeypatch, solver, value):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, value)

    with pytest.raises(pytest.skip.Exception, match="not available"):
        common.skip_solver(solver)


@pytest.mark.parametrize(
    "solver, named", [("CPLEX", "CPLEX"), ("gekko", "Gekko")]
)
@pytest.mark.parametrize("value", ON_VALUES)
def test_missing_solver_fails_with_guard(monkeypatch, solver, named, value):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, value)

    outcome, message = _outcome(solver)

    assert outcome == "fail"
    assert named in message
    assert "ADIJIF_REQUIRE_SOLVER" in message


@pytest.mark.parametrize("solver", ["CPLEX", "gekko"])
@pytest.mark.parametrize("value", [None, "0", "1", "cplex", "gekko"])
def test_present_solver_passes(monkeypatch, solver, value):
    _set_solvers(monkeypatch, cplex=True, gekko=True)
    _set_guard(monkeypatch, value)

    assert _outcome(solver) == ("pass", "")


def test_guard_can_require_cplex_only(monkeypatch):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, "CPLEX")

    outcome, message = _outcome("CPLEX")
    assert outcome == "fail"
    assert "CPLEX" in message
    assert _outcome("gekko")[0] == "skip"
    assert common.missing_required_solvers() == ["cplex"]


def test_guard_can_require_gekko_only(monkeypatch):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, "gekko")

    outcome, message = _outcome("gekko")
    assert outcome == "fail"
    assert "Gekko" in message
    assert _outcome("CPLEX")[0] == "skip"
    assert common.missing_required_solvers() == ["gekko"]


def test_guard_accepts_a_list_of_solvers(monkeypatch):
    _set_solvers(monkeypatch, cplex=False, gekko=True)
    _set_guard(monkeypatch, "gekko, cplex")

    assert sorted(common.required_solvers()) == ["cplex", "gekko"]
    assert common.missing_required_solvers() == ["cplex"]


def test_guard_counts_a_repeated_solver_once(monkeypatch):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, "gekko,cplex, GEKKO,cplex")

    assert common.required_solvers() == ("gekko", "cplex")
    assert common.missing_required_solvers() == ["gekko", "cplex"]

    with pytest.raises(pytest.exit.Exception) as excinfo:
        tests_conftest.pytest_sessionstart(session=None)

    assert excinfo.value.msg.count("no cpoptimizer executable") == 1
    assert excinfo.value.msg.count("does not import") == 1


@pytest.mark.parametrize("value", ["2", "on-ish", "cplex,gurobi", ","])
def test_unknown_guard_value_is_an_error(monkeypatch, value):
    # A mistyped value must not quietly switch the guard off.
    _set_solvers(monkeypatch, cplex=True, gekko=True)
    _set_guard(monkeypatch, value)

    with pytest.raises(ValueError, match="ADIJIF_REQUIRE_SOLVER"):
        common.required_solvers()
    with pytest.raises(pytest.exit.Exception, match="ADIJIF_REQUIRE_SOLVER"):
        tests_conftest.pytest_sessionstart(session=None)


def test_session_stops_when_a_required_solver_is_missing(monkeypatch):
    _set_solvers(monkeypatch, cplex=False, gekko=False)
    _set_guard(monkeypatch, "1")

    with pytest.raises(pytest.exit.Exception) as excinfo:
        tests_conftest.pytest_sessionstart(session=None)

    assert excinfo.value.returncode == pytest.ExitCode.TESTS_FAILED
    assert "CPLEX" in excinfo.value.msg
    assert "gekko" in excinfo.value.msg
    assert "ADIJIF_REQUIRE_SOLVER=1" in excinfo.value.msg


def test_session_names_only_the_missing_solver(monkeypatch):
    _set_solvers(monkeypatch, cplex=True, gekko=False)
    _set_guard(monkeypatch, "1")

    with pytest.raises(pytest.exit.Exception) as excinfo:
        tests_conftest.pytest_sessionstart(session=None)

    assert "gekko" in excinfo.value.msg
    assert "CPLEX" not in excinfo.value.msg


@pytest.mark.parametrize(
    "value, cplex, gekko",
    [
        (None, False, False),
        ("0", False, False),
        ("1", True, True),
        ("cplex", True, False),
        ("gekko", False, True),
    ],
)
def test_session_starts_when_nothing_required_is_missing(
    monkeypatch, value, cplex, gekko
):
    _set_solvers(monkeypatch, cplex=cplex, gekko=gekko)
    _set_guard(monkeypatch, value)

    assert tests_conftest.pytest_sessionstart(session=None) is None


def _collect_without_cpoptimizer(tmp_path, guard):
    """Start a pytest run of this file with no cpoptimizer on PATH."""
    env = dict(os.environ, PATH=str(tmp_path))
    env.pop(GUARD, None)
    env.pop("PYTEST_ADDOPTS", None)
    if guard is not None:
        env[GUARD] = guard
    return subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "--collect-only",
            "-q",
            str(Path(__file__).relative_to(REPO_ROOT)),
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


def test_run_without_cpoptimizer_stops_up_front(tmp_path):
    # End to end: pytest itself calls the hook, before it collects anything.
    result = _collect_without_cpoptimizer(tmp_path, guard="cplex")
    output = result.stdout + result.stderr

    assert result.returncode == pytest.ExitCode.TESTS_FAILED, output
    assert "ADIJIF_REQUIRE_SOLVER=cplex" in output
    assert "CPLEX" in output
    assert "test_run_without_cpoptimizer_stops_up_front" not in output


def test_run_without_cpoptimizer_starts_when_guard_is_off(tmp_path):
    result = _collect_without_cpoptimizer(tmp_path, guard=None)
    output = result.stdout + result.stderr

    assert result.returncode == pytest.ExitCode.OK, output
    assert "test_run_without_cpoptimizer_starts_when_guard_is_off" in output


# The guard only protects CI if nox hands the variable to pytest. noxfile.py
# is read, not imported, because nox is not installed in the test environment.
NOX_SOLVER_SESSIONS = ["tests", "testsp", "testsnb"]


def _noxfile():
    return ast.parse((REPO_ROOT / "noxfile.py").read_text())


def _pytest_runs(session_name):
    """The session.run("pytest", ...) calls of one nox session."""
    (session,) = [
        node
        for node in _noxfile().body
        if isinstance(node, ast.FunctionDef) and node.name == session_name
    ]
    return [
        node
        for node in ast.walk(session)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func) == "session.run"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "pytest"
    ]


@pytest.mark.parametrize("session_name", NOX_SOLVER_SESSIONS)
def test_nox_session_passes_the_guard_to_pytest(session_name):
    runs = _pytest_runs(session_name)

    assert runs, f"nox session {session_name} does not run pytest"
    for run in runs:
        env = {kw.arg: ast.unparse(kw.value) for kw in run.keywords}
        assert env.get("env") == "solver_guard_env", ast.unparse(run)


@pytest.mark.parametrize(
    "value, expected", [(None, "1"), ("cplex", "cplex"), ("0", "0")]
)
def test_nox_guard_defaults_on_and_the_caller_wins(
    monkeypatch, value, expected
):
    _set_guard(monkeypatch, value)
    (assign,) = [
        node
        for node in _noxfile().body
        if isinstance(node, ast.Assign)
        and ast.unparse(node.targets[0]) == "solver_guard_env"
    ]
    code = compile(ast.Expression(assign.value), "noxfile.py", "eval")

    assert eval(code, {"os": os}) == {GUARD: expected}  # noqa: S307
