"""Designs of the DAC evaluation boards.

AD9144, AD9154 and AD9172 on FMC-EBZ.

No design is entered yet: the boards are declared with their parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/dac_fmc.py``.

The three boards share the HDL project ``dac_fmc_ebz``. The AD9144 and
AD9154 boards take their clocks from an AD9516-1 that the firmware
configures as a divider tree; the AD9172 board has an HMC7044.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="ad9144_fmc_ebz",
        title="AD9144-FMC-EBZ",
        aliases=("ad9144",),
        hdl_project="dac_fmc_ebz",
        converters=(ConverterSlot("dac", "ad9144"),),
        clock=ClockNode("ad9516", "ad9516"),
    )
)

register(
    BoardSpec(
        name="ad9154_fmc_ebz",
        title="AD9154-FMC-EBZ",
        aliases=("ad9154",),
        hdl_project="dac_fmc_ebz",
        converters=(ConverterSlot("dac", "ad9154"),),
        clock=ClockNode("ad9516", "ad9516"),
    )
)

register(
    BoardSpec(
        name="ad9172_fmc_ebz",
        title="AD9172-FMC-EBZ",
        aliases=("ad9172", "ad9172_fmc"),
        hdl_project="dac_fmc_ebz",
        converters=(ConverterSlot("dac", "ad9172"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)
