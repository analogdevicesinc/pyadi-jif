"""Designs of the MxFE boards.

AD9081, AD9082 and AD9209 on FMCA-EBZ, and the X-band phased array platform
(Stingray).

No design is entered yet: the boards are declared with their parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/mxfe.py``.

All four boards take their clocks from an HMC7044. The ADF4372 of the
zcu102 ``m8_l4_qpllrx`` tree and the ADF4371 of Stingray are not on a clock
path of the links.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="ad9081_fmca_ebz",
        title="AD9081-FMCA-EBZ",
        aliases=("ad9081", "ad9081-fmca-ebz"),
        hdl_project="ad9081_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9081"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)

register(
    BoardSpec(
        name="ad9082_fmca_ebz",
        title="AD9082-FMCA-EBZ",
        aliases=("ad9082", "ad9082-fmca-ebz"),
        hdl_project="ad9082_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9082"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)

register(
    BoardSpec(
        name="ad9209_fmca_ebz",
        title="AD9209-FMCA-EBZ",
        aliases=("ad9209", "ad9209-fmca-ebz"),
        hdl_project="ad9209_fmca_ebz",
        converters=(ConverterSlot("mxfe", "ad9209"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)

register(
    BoardSpec(
        name="stingray",
        title="X-Band Phased Array Platform (AD9081-FMCA-EBZ + ADXUD1AEBZ)",
        aliases=("ad9081_fmca_ebz_x_band", "xband"),
        hdl_project="ad9081_fmca_ebz_x_band",
        converters=(ConverterSlot("mxfe", "ad9081"),),
        clock=ClockNode("hmc7044", "hmc7044"),
    )
)
