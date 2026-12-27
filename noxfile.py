# flake8: noqa
import os
import tempfile
from datetime import datetime
from pathlib import Path

import nox
from nox.sessions import Session

# Default tasks (nox no args)
# nox.options.sessions = "lint", "mypy", "pytype", "safety", "tests"
# nox.options.sessions = "lint", "mypy", "tests"
nox.options.sessions = "ty", "lint", "tests", "testsnb"
nox.options.error_on_missing_interpreters = False
nox.options.default_venv_backend = "uv"

locations = "adijif", "tests", "noxfile.py"
main_python = "3.10"
multi_python_versions_support = ["3.10", "3.11", "3.12", "3.13"]
package = "adijif"
ruff_version = "ruff==0.16.7"
# Keep the diagnostic baseline reproducible across local and CI environments.
ty_version = "ty==0.0.103"
# The test sessions install the cplex and gekko extras for every Python in the
# matrix (the cplex wheel puts cpoptimizer in the session's bin directory,
# which nox puts first on PATH), so a solver that is missing there is a broken
# environment, not a reason to skip. In tests and testsp the variable makes
# tests/conftest.py stop the run up front and tests/common.py fail instead of
# skipping. In testsnb it does nothing: "pytest --nbmake examples" never loads
# tests/conftest.py. It is passed there only so the three sessions run in the
# same environment; the notebooks call CPLEX directly and fail on their own
# when it is missing. A value set by the caller wins, for example
# ADIJIF_REQUIRE_SOLVER=cplex or ADIJIF_REQUIRE_SOLVER=0.
solver_guard_env = {
    "ADIJIF_REQUIRE_SOLVER": os.environ.get("ADIJIF_REQUIRE_SOLVER", "1")
}

VERSION_FILES = {
    Path("pyproject.toml"): 'version = "{version}"',
    Path("adijif/__init__.py"): '__version__ = "{version}"',
    Path("setup.cfg"): "current_version = {version}",
    Path("doc/source/conf.py"): "release = 'v{version}'",
    Path("doc/source/jif_dt.md"): (
        '"producer": {{\n    "name": "pyadi-jif",\n    "version": "{version}"'
    ),
}


def install_with_constraints(session, *args, **kwargs):
    session.install(*args, **kwargs)


def update_version(old_version: str, new_version: str) -> None:
    """Update every package-version surface, refusing partial replacements."""
    replacements = {}
    for path, template in VERSION_FILES.items():
        content = path.read_text()
        old = template.format(version=old_version)
        new = template.format(version=new_version)
        if content.count(old) != 1:
            raise RuntimeError(
                f"Expected exactly one {old_version} version in {path}"
            )
        replacements[path] = content.replace(old, new, 1)
    for path, content in replacements.items():
        path.write_text(content)


@nox.session(python=main_python)
def format(session):
    args = session.posargs or locations
    install_with_constraints(session, ruff_version)
    session.run("ruff", "format", *args)
    session.run("ruff", "check", "--fix", "--unsafe-fixes", *args)


@nox.session(python=main_python)
def lint(session):
    args = session.posargs or locations
    install_with_constraints(session, ruff_version)
    session.run("ruff", "check", *args)


@nox.session(python=main_python)
def ty(session):
    args = session.posargs or locations
    install_with_constraints(
        session,
        ty_version,
        ".[cplex,gekko,draw,mcp]",
        "pytest",
        "pytest-asyncio",
        "playwright",
        "numpy",
        "docplex",
        "gekko",
        "streamlit",
        "pandas",
        "mpmath",
        "rich",
    )
    session.run(
        "ty",
        "check",
        "--ignore",
        "invalid-parameter-default",
        "--ignore",
        "invalid-argument-type",
        "--ignore",
        "not-iterable",
        "--ignore",
        "unsupported-operator",
        "--ignore",
        "missing-attribute",
        "--ignore",
        "missing-union-attribute",
        "--ignore",
        "not-subscriptable",
        "--ignore",
        "invalid-assignment",
        "--ignore",
        "import-not-found",
        "--ignore",
        "possibly-missing-submodule",
        "--ignore",
        "incompatible-method-override",
        "--ignore",
        "incompatible-property-override",
        "--ignore",
        "incompatible-attribute-override",
        "--ignore",
        "not-callable",
        "--ignore",
        "invalid-explicit-return",
        "--ignore",
        "invalid-implicit-return",
        "--ignore",
        "invalid-generator-return-type",
        "--ignore",
        "unknown-argument",
        "--ignore",
        "invalid-type-form",
        "--ignore",
        "unresolved-reference",
        "--ignore",
        "unused-type-ignore-comment",
        *args,
    )


@nox.session(python=multi_python_versions_support)
def mypy(session):
    args = session.posargs or locations
    install_with_constraints(
        session, "mypy", "numpy", "docplex", "gekko", "streamlit"
    )
    session.run("mypy", *args)


@nox.session(python=main_python)
def pytype(session):
    """Run the static type checker."""
    args = session.posargs or ["--disable=import-error", *locations]
    install_with_constraints(session, "pytype")
    session.run("pytype", *args)


@nox.session(python=multi_python_versions_support)
def typeguard(session):
    args = session.posargs
    install_with_constraints(session, "pytest", "pytest-mock", "typeguard")
    session.run("pytest", f"--typeguard-packages={package}", *args)


@nox.session(python=multi_python_versions_support)
def xdoctest(session: Session) -> None:
    """Run examples with xdoctest."""
    args = session.posargs or ["all"]
    install_with_constraints(session, "xdoctest")
    session.run("python", "-m", "xdoctest", package, *args)


# @nox.session(python=main_python)
# def safety(session):
#     with tempfile.NamedTemporaryFile() as requirements:
#         session.run(
#             "poetry",
#             "export",
#             "--with",
#             "dev",
#             "--format=requirements.txt",
#             "--without-hashes",
#             f"--output={requirements.name}",
#             external=True,
#         )
#         install_with_constraints(session, "safety")
#         session.run("safety", "check", f"--file={requirements.name}", "--full-report")


@nox.session(python=multi_python_versions_support)
def tests(session):
    args = session.posargs or ["--cov=adijif"]
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,mcp]",
        "pytest",
        "pytest-cov",
        "pytest-asyncio",
        "pytest-xdist",
        "pytest-mock",
        "numpy",
        "coverage[toml]",
        "rich",
        "mpmath",
        "streamlit",
    )
    session.run(
        "pytest", "--ignore=tests/tools/e2e", *args, env=solver_guard_env
    )


@nox.session(python=main_python)
def generate_screenshots(session):
    args = session.posargs or ["--cov=adijif"]
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,mcp]",
        "pytest",
        "pytest-cov",
        "pytest-xdist",
        "pytest-mock",
        "numpy",
        "coverage[toml]",
        "rich",
        "mpmath",
        "streamlit",
        "webdriver-manager",
        "selenium",
    )
    session.run("python", "doc/helpers/gen_screenshots.py", *args)


@nox.session(python=multi_python_versions_support)
def testsp(session):
    import os

    args = [f"-n={os.cpu_count()}"] or ["--cov=adijif"]
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,mcp]",
        "pytest",
        "pytest-cov",
        "pytest-asyncio",
        "pytest-xdist",
        "pytest-mock",
        "numpy",
        "coverage[toml]",
        "rich",
        "mpmath",
        "streamlit",
    )
    session.run(
        "pytest", "--ignore=tests/tools/e2e", *args, env=solver_guard_env
    )


@nox.session(python=multi_python_versions_support)
def testsnb(session):
    import os

    args = ["--nbmake", "examples"]
    install_with_constraints(
        session,
        ".[cplex,gekko,draw]",
        "pytest",
        "pytest-cov",
        "pytest-xdist",
        "pytest-mock",
        "numpy",
        "coverage[toml]",
        "nbmake",
        "pandas",
        "itables",
        "git+https://github.com/analogdevicesinc/pyadi-dt.git@b0c91ce",
        "jinja2",
        "pillow",
        "mpmath",
        "streamlit",
    )
    session.run(
        "pytest", "--ignore=tests/tools/e2e", *args, env=solver_guard_env
    )


@nox.session(python=main_python)
def coverage(session: Session) -> None:
    """Upload coverage data."""
    install_with_constraints(session, "coverage[toml]")
    session.run("coverage", "xml", "--fail-under=0")
    # session.run("codecov", *session.posargs)


@nox.session(python=main_python)
def docs(session: Session) -> None:
    """Build the documentation."""
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,tools]",
        "sphinx>=5.0",
        "myst-parser",
        "https://github.com/analogdevicesinc/doctools/releases/download/latest/adi-doctools.tar.gz",
        "sphinxcontrib-mermaid",
        "sphinx-simplepdf",
        "pillow",
        "sphinx-exec-code",
    )
    (session.chdir("doc"),)
    session.run("sphinx-build", "source", "build", "-W", "-jauto")


@nox.session(python=main_python)
def dev_release(session: Session) -> None:
    """Generate development release."""
    install_with_constraints(session, "numpy")
    import re

    toml_content = Path("pyproject.toml").read_text()
    match = re.search(
        r'^version = "(\d+\.\d+\.\d+)"', toml_content, re.MULTILINE
    )
    if not match:
        session.error("Could not find version in pyproject.toml")
        return
    current_version = match.group(1)
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    dev_version = f"{current_version}.dev{now}"
    print(f"Development version: {dev_version}")
    update_version(current_version, dev_version)

    try:
        session.run("uv", "build")

    finally:
        update_version(dev_version, current_version)


@nox.session(python=main_python)
def release(session: Session) -> None:
    """Generate release."""
    install_with_constraints(session, "numpy")

    session.run("uv", "build")


@nox.session(python=main_python, venv_backend="none")
def create_release(session: Session) -> None:
    """Bump version, commit, tag, and push. Usage: nox -s create_release -- [patch|minor|major]"""
    import re

    bump_type = (session.posargs or ["patch"])[0]
    if bump_type not in ("patch", "minor", "major"):
        session.error(
            f"Invalid bump type '{bump_type}'. Use patch, minor, or major."
        )

    with open("pyproject.toml") as f:
        toml_content = f.read()

    match = re.search(
        r'^version = "(\d+)\.(\d+)\.(\d+)"', toml_content, re.MULTILINE
    )
    if not match:
        session.error("Could not find version in pyproject.toml")

    major, minor, patch = (
        int(match.group(1)),
        int(match.group(2)),
        int(match.group(3)),
    )

    if bump_type == "major":
        major, minor, patch = major + 1, 0, 0
    elif bump_type == "minor":
        minor, patch = minor + 1, 0
    else:
        patch += 1

    old_version = f"{match.group(1)}.{match.group(2)}.{match.group(3)}"
    new_version = f"{major}.{minor}.{patch}"
    print(f"Bumping {bump_type}: {old_version} -> {new_version}")

    update_version(old_version, new_version)

    tag = f"v{new_version}"
    session.run(
        "git",
        "add",
        "pyproject.toml",
        "adijif/__init__.py",
        "setup.cfg",
        "doc/source/conf.py",
        "doc/source/jif_dt.md",
        external=True,
    )
    session.run(
        "git",
        "commit",
        "-m",
        f"Bump version: {old_version} -> {new_version}",
        external=True,
    )
    session.run("git", "tag", tag, external=True)
    session.run("git", "push", external=True)
    session.run("git", "push", "--tags", external=True)
    print(f"Released {tag}")


@nox.session(python=main_python)
def teste2e(session: Session) -> None:
    """Run E2E tests with Playwright."""
    args = session.posargs or []
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,tools,e2e]",
        "pytest",
        "pytest-timeout",
        "pytest-xdist",
        "playwright",
        "pytest-playwright",
        "pytest-base-url",
        "pillow",
        "pixelmatch",
    )
    session.run("playwright", "install", "chromium")
    session.run("pytest", "tests/tools/e2e", "-v", "--timeout=30", *args)


@nox.session(python=main_python)
def teste2e_update_baselines(session: Session) -> None:
    """Update visual regression baselines."""
    install_with_constraints(
        session,
        ".[cplex,gekko,draw,tools,e2e]",
        "pytest",
        "pytest-timeout",
        "playwright",
        "pytest-playwright",
        "pillow",
    )
    session.run("playwright", "install", "chromium")
    session.run(
        "pytest",
        "tests/tools/e2e/test_visual_regression_e2e.py",
        "--update-baselines",
        "-v",
        "--timeout=60",
    )
