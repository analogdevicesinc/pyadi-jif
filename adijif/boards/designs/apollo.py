"""Designs of the Apollo boards: AD9084-FMCA-EBZ.

No design is entered yet: the board is declared with its parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/apollo.py``.

The board carries an HMC7044, an ADF4382 that makes the converter clock
and an ADF4030 that makes SYSREF. The two PLLs are entered with the design
(``BoardSpec.plls``).
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="ad9084_ebz",
        title="AD9084-FMCA-EBZ",
        aliases=("ad9084", "apollo", "ad9084-fmca-ebz"),
        hdl_project="ad9084_ebz",
        converters=(ConverterSlot("apollo", "ad9084"),),
        clock=ClockNode("hmc7044", "hmc7044"),
        notes="ADF4382 (converter clock) and ADF4030 (SYSREF) not entered",
    )
)
