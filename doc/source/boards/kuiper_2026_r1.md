# Kuiper Linux 2026_R1

These are the boot directories of Kuiper Linux 2026_R1 that have a JESD204 link, and what this version of **pyadi-jif** makes of each. The [status](#board-preset-status) of an entry is worked out from the board data.

The release is built from HDL commit `4840c81f2` and Linux commit `4b2e305bc496`. File and line numbers in the reference values refer to these two commits.

Pass a boot directory to `boards.from_kuiper`, or the names to `boards.get_preset`, `boards.build` and `boards.solve`.

```{exec_code}
:hide: True
:hide_output: True
# Write the tables from the catalog, so that this page can't be out of date.
# The include directives below read the files and the last block removes them.
import re
from collections import Counter

from adijif import boards

catalog = boards.catalog("kuiper_2026_r1")


def text(plain):
    return re.sub(r"([\\`*_{}\[\]<>#$~|])", r"\\\1", plain)


presets = [p for board in catalog["boards"] for p in board["presets"]]
counts = Counter(p["status"] for p in presets)
listing = ", ".join(f"{counts[s]} {s}" for s in ("ready", "partial", "blocked"))
lines = [
    f"{len(presets)} entries on {len(catalog['boards'])} boards: {listing}.",
    "",
    "| Board | Carrier | Variant | Status | Boot directory |",
    "| --- | --- | --- | --- | --- |",
]
for board in catalog["boards"]:
    for p in board["presets"]:
        status = p["status"] + (", provisional" if p["provisional"] else "")
        cells = (
            f"`{board['name']}`",
            f"`{p['carrier']}`",
            f"`{p['variant']}`",
            status,
            f"`{p['kuiper']['boot_dir']}`",
        )
        lines.append("| " + " | ".join(cells) + " |")
with open("source/boards/kuiper_2026_r1_matrix.inc", "w") as f:
    f.write("\n".join(lines) + "\n")

lines = []
for board in catalog["boards"]:
    blocked = [p for p in board["presets"] if p["blockers"]]
    if not blocked:
        continue
    lines += [f"### {text(board['title'])}", ""]
    # A blocker that several presets of a board share is listed once
    shared = {}
    named = set()
    for p in blocked:
        for blocker in p["blockers"]:
            name = f"`{p['carrier']}/{p['variant']}`"
            shared.setdefault(blocker, []).append(name)
            # "... on zcu102, variant 'm8_l4'" and "... for <boot directory>"
            preset = f"on {p['carrier']}, variant '{p['variant']}'"
            if preset in blocker or f" {p['kuiper']['boot_dir']} " in blocker:
                named.add(blocker)
    for blocker, names in shared.items():
        where = f" ({', '.join(names)})"
        if blocker in named or len(names) == len(board["presets"]):
            where = ""
        lines.append(f"- {text(blocker)}{where}")
    lines.append("")
with open("source/boards/kuiper_2026_r1_blockers.inc", "w") as f:
    f.write("\n".join(lines or ["No entry is blocked."]) + "\n")
```

## Entries

```{include} kuiper_2026_r1_matrix.inc
```

## Blockers

What stops each blocked entry, by board. If a blocker applies to some of the entries of a board, they're in parentheses, as carrier and variant.

```{include} kuiper_2026_r1_blockers.inc
```

```{exec_code}
:hide: True
:hide_output: True
import os

for name in ("matrix", "blockers"):
    os.remove(f"source/boards/kuiper_2026_r1_{name}.inc")
```
