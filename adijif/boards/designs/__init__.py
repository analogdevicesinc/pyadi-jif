"""Board designs: the solver inputs, one module per board family.

Every module in this package is imported by the registry on first use and
registers its boards with :func:`adijif.boards.register`. There is no list
of modules to keep: adding a file adds a family.
"""
