"""Designs of the ADRV9025 family boards: the ADRV9025 evaluation board.

No design is entered yet: the board is declared with its parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/madura.py``.

The HDL project of the board is ``adrv9026``.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="adrv9025",
        title="ADRV9025 evaluation board",
        aliases=("adrv9026",),
        hdl_project="adrv9026",
        converters=(ConverterSlot("trx", "adrv9025"),),
        clock=ClockNode("ad9528", "ad9528"),
    )
)
