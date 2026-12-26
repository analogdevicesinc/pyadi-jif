"""Designs of the ADRV9009 family boards.

ADRV9009, ADRV9008-1, ADRV9008-2, AD-FMCOMMS8-EBZ and the ADRV9009-ZU11EG
system on module.

No design is entered yet: the boards are declared with their parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/talise.py``.

The single-chip boards take their clocks from an AD9528. FMCOMMS8 holds two
ADRV9009 and an HMC7044. The system on module holds two ADRV9009 and an
HMC7044, fed by further clock chips on the ADRV2CRR-FMC carrier (two
HMC7044 and an AD9545), which are entered as ``BoardSpec.upstream`` with
the design. With FMCOMMS8 fitted there are four ADRV9009 and a fourth
HMC7044.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="adrv9009",
        title="ADRV9009-W/PCBZ",
        aliases=("adrv9009-w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9009"),),
        clock=ClockNode("ad9528", "ad9528"),
    )
)

register(
    BoardSpec(
        name="adrv9008_1",
        title="ADRV9008-1W/PCBZ",
        aliases=("adrv9008-1w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9008_1"),),
        clock=ClockNode("ad9528", "ad9528"),
        notes="RX only. Shares its BOOT.BIN with adrv9008_2",
    )
)

register(
    BoardSpec(
        name="adrv9008_2",
        title="ADRV9008-2W/PCBZ",
        aliases=("adrv9008-2w-pcbz",),
        hdl_project="adrv9009",
        converters=(ConverterSlot("trx", "adrv9008_2"),),
        clock=ClockNode("ad9528", "ad9528"),
        notes="TX and observation RX. Shares its BOOT.BIN with adrv9008_1",
    )
)

register(
    BoardSpec(
        name="fmcomms8",
        title="AD-FMCOMMS8-EBZ",
        aliases=("ad-fmcomms8-ebz",),
        hdl_project="fmcomms8",
        converters=(ConverterSlot("trx", "adrv9009", instances=2),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)

register(
    BoardSpec(
        name="adrv9009zu11eg",
        title="ADRV9009-ZU11EG on ADRV2CRR-FMC",
        aliases=("adrv9009-zu11eg", "adrv9009zu11eg_adrv2crr"),
        hdl_project="adrv9009zu11eg",
        converters=(ConverterSlot("trx", "adrv9009", instances=2),),
        clock=ClockNode("hmc7044_som", "hmc7044"),
        notes="carrier HMC7044, external HMC7044 and AD9545 not entered",
    )
)

register(
    BoardSpec(
        name="adrv9009zu11eg_fmcomms8",
        title="ADRV9009-ZU11EG on ADRV2CRR-FMC with AD-FMCOMMS8-EBZ",
        aliases=("adrv9009zu11eg+fmcomms8",),
        hdl_project="adrv9009zu11eg",
        converters=(ConverterSlot("trx", "adrv9009", instances=4),),
        clock=ClockNode("hmc7044_som", "hmc7044"),
        notes="carrier, external and FMCOMMS8 HMC7044 and AD9545 not entered",
    )
)
