"""Per-family test data, one module per board family.

A module is named after its family and defines ``SPOT_CHECKS``: for a boot
directory, values of the solved configuration typed in from what the
release ships, independent of the reference in ``adijif/boards/releases``.
A key is a dotted path into the configuration ``system.solve()`` returns.

``tests/boards/test_kuiper_2026_r1.py`` loads every module of this package
and requires an entry here for each boot directory that is not blocked.
"""
