# Developer documentation

**pyadi-jif** uses a modern python flow based around [Nox](https://nox.thea.codes/en/stable/) and [uv](https://docs.astral.sh/uv/). This is done to keep development isolated from the rest of developer's system and have consistent testing.

## Set up python

Python 3.9 is required for development as it is considered the _target_ release. **Nox** tests other variants when available as well. If you do not have 3.9 installed, [install uv](#install-uv) and then use it to install the Python 3.9:

```bash
uv venv venv --python 3.9
source venv/bin/activate
```

If Python 3.9 is your current installed python version, you can use virtualenvs directly:

```bash
# Linux/macOS
python3 -m venv venv
source venv/bin/activate
```

```ps1
# Windows
python3 -m venv venv
venv\Scripts\activate.bat
```

(install-uv)=
### Install uv

**uv** is a python virtual environment manager that is a bit more modern than virtualenv. It is a good option for managing virtual environments and python versions. To install **uv** follow the instructions on the [uv website](https://docs.astral.sh/uv/getting-started/installation/#standalone-installer).

## Set up Nox

Nox is a python automation tool that allows you to define reusable tasks in a `noxfile.py`. It is used to run tests, linters, and other tasks. To install nox:

```bash
(uv) pip install nox
```

### Running nox

To run nox, simply run the following command:

```bash
nox -s <session>
```

Where `<session>` is the name of the session defined in the `noxfile.py`. For example, to run the tests:
```bash
nox -s tests
```

### Tests and the solvers

Most tests solve a model and need a solver: CPLEX (the CP Optimizer executable `cpoptimizer`, which the `cplex` extra installs) or gekko. A test whose solver is missing is skipped, unless the environment variable `ADIJIF_REQUIRE_SOLVER` says that the solver is required. Then the run stops before the first test and names the solver that is missing, so that a machine without its solver cannot report a green run that solved nothing.

| `ADIJIF_REQUIRE_SOLVER` | Meaning |
| --- | --- |
| unset, empty, `0`, `false`, `no` | Guard off: a test whose solver is missing is skipped |
| `1`, `true`, `yes`, `all` | CPLEX and gekko are both required |
| `cplex` or `gekko` | Only that solver is required |
| `cplex,gekko` | A comma separated list of the names above |

Any other value is an error. The nox sessions `tests`, `testsp` and `testsnb` set the variable to `1` unless it is already set, and so does everything that runs through them (`make test`, `make testp`, CI). To run them on a machine without one of the solvers, set it yourself:

```bash
ADIJIF_REQUIRE_SOLVER=0 nox -s tests      # skip what cannot be solved here
ADIJIF_REQUIRE_SOLVER=cplex nox -s tests  # gekko is left out on purpose
```

A plain `pytest` run does not set the variable, so there the guard is off.

## Using make

Make is muscle memory for most developers so it is a driver of **pyadi-jif** development if you want to use it. Running `make help` provides the possible operations. Note that the Makefile wraps most commands in nox calls so you do not necessarily need to have tools installed globally.

```bash

make help

make[1]: Entering directory '/tmp/pyadi-jif'
clean                remove all build, test, coverage and Python artifacts
clean-build          remove build artifacts
clean-pyc            remove Python file artifacts
clean-test           remove test and coverage artifacts
test                 run tests
testp                run tests parallel
coverage             run test with coverage enabled
lint                 format, lint, and type check code
docs                 build documentation
```

## When committing code

Before committing code and creating pull-requests make sure all tests are passing. CI verifies commits but any assigned reviewers ignore any PRs that have not passed CI checks.

Please run the linters and formatters:

```bash
make lint
```

This command runs `ruff` for formatting and linting, as well as `ty` for consolidated checks including type-checking.

And finally run the tests:

```bash
make test
```
