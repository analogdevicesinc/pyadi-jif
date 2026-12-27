"""Per-family test data, one module per board family.

A module is named after its family. Whoever enters a family edits the
module of that family and no shared test file.

``SPOT_CHECKS``
    For a boot directory, values of the solved configuration typed in from
    what the release ships, independent of the reference in
    ``adijif/boards/releases``. A key is a dotted path into the
    configuration ``system.solve()`` returns.
    ``tests/boards/test_kuiper_2026_r1.py`` requires an item for each boot
    directory that is not blocked in the manifest, with at least the rate
    of each converter clock, SYSREF and transceiver reference, the lane
    rate of each link and the rate the clock chip divides
    (``tests/boards/pinned.py``). They are the guard against a reference
    that agrees with itself and is that of another board.

``check_<what>()``
    Functions without arguments that assert what is particular to the
    family: the blockers an entry is expected to have until it is entered,
    the variants of a board, a value of a preset. ``test_registry.py`` runs
    each as a test of its own, ``<family>.check_<what>``. A check that
    solves calls ``skip_solver`` first.

The expectations every family shares (the status of each entry, that a
blocked entry says why, that the ready boards are listed) are read from
the manifest by the shared tests.
"""
