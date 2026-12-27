"""Designs of the AD9371 family boards: ADRV9371 and ADRV9375.

No design is entered yet: the board is declared with its parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/mykonos.py``.

One board entry covers both products: they share the HDL project and the
BOOT.BIN, and differ in the transceiver (AD9371 or AD9375). The variants
are named after the product; a variant for the AD9375 states its part with
``Variant.converters``.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="adrv9371x",
        title="ADRV9371-W/PCBZ, ADRV9375-W/PCBZ",
        aliases=(
            "adrv937x",
            "adrv9371",
            "adrv9375",
            "adrv9371-w-pcbz",
            "adrv9375-w-pcbz",
        ),
        hdl_project="adrv9371x",
        converters=(ConverterSlot("trx", "ad9371"),),
        clock=ClockNode("ad9528", "ad9528"),
    )
)
