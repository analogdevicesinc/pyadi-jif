"""Reader of the Kuiper manifest and of the per-family test data."""

import importlib
import os
import pkgutil
from typing import NamedTuple

from . import families

HERE = os.path.dirname(os.path.abspath(__file__))
RELEASE = "kuiper_2026_r1"
MANIFEST = os.path.join(HERE, f"{RELEASE}_manifest.txt")
STATUSES = ("ready", "partial", "blocked")


class Line(NamedTuple):
    family: str
    arch: str
    carrier: str
    name: str
    boot_dir: str
    status: str


def read_manifest(path=MANIFEST):
    """Lines of the manifest, each with the family of its group."""
    lines = []
    family = None
    with open(path) as handle:
        for number, raw in enumerate(handle, 1):
            text = raw.strip()
            if text.startswith("# family:"):
                family = text.split(":", 1)[1].strip()
                continue
            if not text or text.startswith("#"):
                continue
            fields = text.split()
            assert len(fields) == 5, f"{path}:{number}: expected 5 columns"
            assert family, f"{path}:{number}: entry before a '# family:' line"
            assert fields[4] in STATUSES, f"{path}:{number}: bad status"
            lines.append(Line(family, *fields))
    return lines


LINES = read_manifest()
BOOT_DIRS = [line.boot_dir for line in LINES]
BY_BOOT_DIR = {line.boot_dir: line for line in LINES}
BUILDABLE = [line.boot_dir for line in LINES if line.status != "blocked"]
BLOCKED = [line.boot_dir for line in LINES if line.status == "blocked"]


def family_modules():
    """The test data module of every family, by family name."""
    return {
        info.name: importlib.import_module(f"{families.__name__}.{info.name}")
        for info in sorted(
            pkgutil.iter_modules(families.__path__), key=lambda m: m.name
        )
    }


def spot_checks():
    """Spot checks of every family module, by boot directory."""
    found = {}
    for name, module in family_modules().items():
        for boot_dir, checks in module.SPOT_CHECKS.items():
            assert boot_dir not in found, f"{boot_dir} has spot checks twice"
            line = BY_BOOT_DIR.get(boot_dir)
            assert line is not None, f"{name}: unknown {boot_dir}"
            assert line.family == name, (
                f"{boot_dir} belongs to family {line.family}, not {name}"
            )
            found[boot_dir] = checks
    return found


def family_checks():
    """The ``check_*`` functions of every family module, with an id."""
    found = []
    for name, module in family_modules().items():
        for attr, item in sorted(vars(module).items()):
            if attr.startswith("check_") and callable(item):
                found.append((f"{name}.{attr}", item))
    return found


def ready_boards():
    """Boards with a line that is ready, read from the manifest alone."""
    return _boards_where(lambda line: line.status == "ready")


def boards_on(carrier):
    """Boards with a line on a Kuiper carrier name."""
    return _boards_where(lambda line: line.carrier == carrier)


def _boards_where(wanted):
    from adijif import boards

    names = {
        boards.from_kuiper(line.boot_dir).board.name
        for line in LINES
        if wanted(line)
    }
    return [name for name in boards.list_boards() if name in names]


def lookup(config, path):
    """Value at a dotted path of a solved configuration."""
    value = config
    for key in path.split("."):
        value = value[key]
    return value
