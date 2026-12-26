"""Designs of the remaining converter boards.

AD9083, AD9695, AD6676 and AD-FMCOMMS11-EBZ.

No design is entered yet: the boards are declared with their parts so that
every Kuiper entry resolves to a preset, and each preset is ``blocked``
until its variant is added to ``carriers`` here and its reference to
``releases/<release>/adc_misc.py``.

Two of the boards have no clock chip that Linux configures. Their clock is
declared as the part ``fixed_clock``, which adijif does not have yet:

- ad6676evb: the device tree states a fixed 200 MHz clock;
- fmcomms11: a fixed 122.88 MHz reference into an ADF4355-2.

ad9695_fmc is clocked by an external AD-SYNCHRONA14-EBZ, and its device
tree states three fixed rates. The clock is declared as the HMC7044 of the
Synchrona. Which VCXO the Synchrona ran from (100 MHz or 122.88 MHz) is
not confirmed, so no rate is entered.
"""

from adijif.boards.registry import register
from adijif.boards.types import BoardSpec, ClockNode, ConverterSlot

register(
    BoardSpec(
        name="ad9083_evb",
        title="AD9083-FMC-EBZ",
        aliases=("ad9083", "ad9083-fmc-ebz"),
        hdl_project="ad9083_evb",
        converters=(ConverterSlot("adc", "ad9083"),),
        clock=ClockNode("ad9528", "ad9528"),
    )
)

register(
    BoardSpec(
        name="ad9695_fmc",
        title="AD9695 evaluation board",
        aliases=("ad9695",),
        hdl_project="ad9695_fmc",
        converters=(ConverterSlot("adc", "ad9695"),),
        clock=ClockNode("synchrona", "hmc7044"),
        notes="clock chip of the external AD-SYNCHRONA14-EBZ; VCXO not entered",
    )
)

register(
    BoardSpec(
        name="ad6676evb",
        title="AD6676-EBZ",
        aliases=("ad6676", "ad6676-ebz"),
        hdl_project="ad6676evb",
        converters=(ConverterSlot("adc", "ad6676"),),
        clock=ClockNode("osc", "fixed_clock"),
    )
)

register(
    BoardSpec(
        name="fmcomms11",
        title="AD-FMCOMMS11-EBZ",
        aliases=("ad-fmcomms11-ebz",),
        hdl_project="fmcomms11",
        converters=(
            ConverterSlot("adc", "ad9625"),
            ConverterSlot("dac", "ad9162"),
        ),
        clock=ClockNode("ref", "fixed_clock"),
        notes="ADF4355-2 (sample clock) not entered",
    )
)
