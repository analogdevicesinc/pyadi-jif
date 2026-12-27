# Changed results

A script written for an earlier version can get other results for the parts on this page, or an error where it had none. The page covers transceiver PLLs, lane rates, the AD9680, the AD9144 and AD9152, the AD9081 family, the AD9084 and AD9088, and the export to pyadi-dt.

## Transceiver PLLs

| Now | Before |
| --- | --- |
| The feedback divider of a Versal PLL is a whole number. A solve that needs a fraction fails and names [`xcvr_pll_fractional_n`](#xcvr-pll-fractional-n), which allows one | The solver could add a fraction to any divider, also one of 65536 / 65536, which can't be programmed |
| `n` of a solution is the whole part of the divider, and `n_dot_frac` the divider with its fraction | Both had the fraction |
| An RPLL drives lanes up to 12.5 Gbps | Up to 16 Gbps |
| The highest lane rate of a Versal transceiver [follows the speed grade](#fpgas-versal): 28.21 Gbps for the VCK190 and 32 Gbps for the VPK180 | 32.75 Gbps |
| The lowest lane rate of a Versal transceiver is 1.2 Gbps | No limit but the PLLs |
| The VCO of the LCPLL in a GTYE5 ends at 14.105 GHz with a `clkout_rate` of 1 | 16.375 GHz |
| The reference of the VCK190 ends at 820 MHz | 875 MHz |
| `force_lcpll` and `force_rpll` together, or two **force_** flags on another carrier, raise a `ValueError` | `AssertionError` |
| `sys_clk_select` takes `XCVR_LCPLL` and `XCVR_RPLL` on a Versal part | It refused them |
| A **force_** flag for a PLL that the transceiver doesn't have is an error, on every carrier | It had no effect |

A Versal system whose transceiver reference isn't fixed can come out with another reference rate or another PLL, where the old solution had a fraction. To keep the rate, [constrain the clock](optimization.md) after `sys.initialize()`, for example with `clocks.constrain("vck190_adc_ref_clk", equal_to=725e6)`. To keep the PLL, set `sys_clk_select`, which also takes a dict with a value per link. Both work where a whole divider makes the lane rate. An LCPLL makes 11.9625 Gbps from 725 MHz with an `n` of 33 and an `m` of 2. An RPLL has no whole divider for it, and its old solution with an `n` of 8.25 doesn't come back.

## Lane rates

The first check of a lane rate, that of the JESD204 mode, goes by the `bit_clock_max` of the part. It compared every part that has JESD204C with 32 Gbps, and every other part with 12.5 Gbps.

- **Parts with JESD204C**: a rate from the limit of the part up to 32 Gbps now stops at this check. The limits are 15.5 Gbps with JESD204B and 24.75 Gbps with JESD204C for the AD9081, AD9082, and AD9209, and 20 Gbps and 28.21 Gbps for the AD9084 and AD9088. `validate_config` refused such a rate before with an `AssertionError` that says `bit clock too fast for device`. It now raises an `Exception` that says `too high for JESD204C` and gives the limit. `get_jesd_config` had no error for it and now has.
- **Parts with JESD204B alone**: a rate from the limit of the part up to 12.5 Gbps now stops at this check too. The limits are 6.144 Gbps for the AD9371 and ADRV9371, 12.288 Gbps for the ADRV9009, and 12.4 Gbps for the AD9144 and AD9152. Here too, `validate_config` raises the `Exception`, which says `too high for JESD204B`, instead of the `AssertionError`, and `get_jesd_config` had no error for such a rate and now has. None of these parts takes more than 12.5 Gbps, so none accepts a rate that it refused before. The result of a rate search is the same for every part: a search always used the limit of the part.
- **Rates at a limit**: a lane rate, sample rate, or converter clock that float arithmetic puts a step past a limit is at the limit. It was refused.

## AD9680

- **Decimated links**: the ADC clock has a lowest rate of 300 MSPS and a highest of 1250 MSPS, and the sample rate of the link has both over the decimation. The 300 MSPS were applied to the sample rate itself, so that a link at 250 MSPS with a decimation of 4 was refused as `sample clock too slow for device`.
- **Rate searches**: with a decimation of more than 1, a search for the lowest rate returns a lower sample rate than before. A search for the highest sample rate stays at an ADC clock the part has: 312.5 MSPS with a decimation of 4, where it returned up to 625 MSPS. A script that sets `sample_clock_min` itself can leave that out.
- **A part with another `name`**: `get_required_clock_names` returns `<name>_ref_clk` and `<name>_sysref`, the names that the clocks already had in a system. It returned `AD9680_ref_clk` and `AD9680_sysref` for any name.
- **Changes after a solve**: another sample rate, decimation, JESD204 mode, or `K` builds the model again and keeps your clock constraints. The next `solve()` kept the old model, so that the clocks were those of the old rate, or it raised an error about the lane rate. After `initialize()`, `do_solve()` raises a `RuntimeError` for such a change. An objective added after `initialize()` is dropped with a `UserWarning`: add it again.

## AD9144 and AD9152

- **DAC clock**: a sample rate times an interpolation above the limit of the part, 2.8 GHz for the AD9144 and 2.25 GHz for the AD9152, raises an `Exception` that says `DAC Clock too fast`. With the direct clock it was solved before.
- **Rate searches**: `find_extreme_rate` and `get_max_sample_rates` stay at a DAC clock that the part has, so they return a lower rate with a larger interpolation. The highest sample rate of an AD9144 is 700 MSPS with an interpolation of 4 and 350 MSPS with 8, where it was 1060 MSPS. That of an AD9152 is 1125, 562.5, and 281.25 MSPS with 2, 4, and 8, where it was 1240 MSPS, the 12.4 Gbps of its lanes.
- **`lo_div_mode` of a solution**: it's the value that the data sheet has for register 0x08B, an integer from 1 to 3. It was one higher, and a float: 2.0 instead of 1 for a DAC clock of 2 GHz. A script that takes 1 off has to stop doing so.
- **On-chip PLL of the AD9144**: a DAC clock from 720 MHz up to 750 MHz now has the third mode, as the data sheet has it: the VCO runs at 16 times the DAC clock instead of 8 times. With 8, it ran below its 6 GHz. `lo_div_mode` reads 3 for these rates as before, because the old value was one too high.
- **Phase detector of the on-chip PLL**: it can now run at exactly 35 MHz, its lowest rate. A DAC clock of 420 MHz, which had no solution on an AD9144, needs that. Where a solution doesn't fix the reference, a DAC clock that is another multiple of 70 MHz can come out with another reference rate: 61.25 MHz instead of 490 MHz for 980 MHz, for example. Constrain the reference clock to keep the old one.
- **Interpolation of the AD9152**: `interpolation` in the converter section of a solution is the one that is set. It was always 1.
- **On-chip PLL at a limit**: a DAC clock that float arithmetic puts a step past a limit is at the limit. It was refused.
- **An AD9144 with another `name`**: `get_required_clock_names` returns `<name>_ref_clk` and `<name>_sysref` in lower case. It returned `ad9144_ref_clk` and `ad9144_sysref` for any name.
- **Changes after a solve**: another sample rate, interpolation, clocking option, JESD204 mode, or `K` builds the model again and keeps your clock constraints, as for the AD9680.

## AD9081 and AD9082

- **Dividers**: `l`, `d`, `m_vco`, `n_vco`, and `r` are [settings](#converters-clock-dividers) that the solver keeps to. A value that a script set before had no effect and now has one. A divider that isn't set reads as a list of all its values.
- **VCO**: it starts at 5.8 GHz instead of 6 GHz, for every part of the family. A combined or transmit part with a DAC clock of 5.8 to 6 GHz can now come out with a `d` of 1 instead of 2, and half the `n_vco`. The rates are the same. This is so for the examples `ad9081_rxtx_hmc7044.py`, `ad9081_rxtx_adf4030.py`, `ad9081_zcu102_xgt_wizard.py`, and `ad9082_rxtx_hmc7044.py`. Set `d` to 2 to keep the old one.
- **Example for the VCK190**: `ad9081_rxtx_hmc7044_vck190.py` has the new `d` too, and other transceiver settings, because its old solution had fractions. Both transceiver references are 362.5 MHz instead of 725 MHz. The receive link runs from the LCPLL with an `n` of 33 instead of the RPLL with 8.25, and the transmit link from the LCPLL with an `n` of 33 instead of 16.5. Setting `d` to 2 doesn't bring these back.
- **Receivers with the on-chip PLL**: the output of the PLL is held to the 2.9 to 12 GHz that the part needs. `ad9081_rx` and `ad9082_rx` can come out with other dividers and another device clock, also if a script sets none of them. An ADC clock of 2 GHz, for example, now has an `l` of 2 or more.
- **ADC clock**: an ADC clock faster than the part allows, 4 GHz or 6 GHz on an AD9082, raises a `ValueError` that says so, also in a combined part and with `clocking_option = "direct"`. Those two gave a solution before. A receiver with the on-chip PLL gave `No solution found`.
- **Settings without an effect**: a clock divider set on the `adc` or `dac` of a combined part raises a `ValueError`. So does `bit_clock_min` on any part with several links.
- **AD9082**: `ad9082_rx` takes sample rates up to 6 GSPS instead of 4 GSPS, so a search for the highest rate can return more.
- **Solution**: a part that only receives or only transmits has a `datapath_<name>` section, and the converter section of a receiver has `l`.

## AD9084 and AD9088

- **Framing**: `K`, `N`, and `HD` of a mode are [worked out from `F` and `Np`](#adijif-converters-ad9084). `K` was 4, `N` 12, and `HD` 1 for every mode.
- **LEMC and SYSREF**: both follow from `K`, so they are lower than before. Mode 47 at 2.5 GSPS has a `K` of 256 and an LEMC of 9.765625 MHz. It was 625 MHz, and the solver could choose a SYSREF that the link can't use.
- **Export to pyadi-dt**: with the lower LEMC, SYSREF is often not a whole number of hertz, and the [rate in the export is rounded](#export-to-pyadi-dt).
- **A `K` that doesn't fit `F`**: it raises a `ValueError`.
- **Changes after a solve**: another sample rate, clocking option, JESD204 mode, `K`, or data path rate builds the model again, and drops clock constraints that aren't persistent.
- **Device profiles**: [versions 9.1.0 and 10.1.x](converter_profiles.md) are read, and `K`, `N`, `CS`, and `HD` of the profile are applied. A profile for JESD204B raises a `ValueError`. The fine transmit paths and their crossbar are those of the profile. All eight paths were on before.
- **Fine transmit paths**: the solution has their crossbar as `fduc.sources`. A path that is on and has a source of 0 raises a `ValueError`.
- **Solution**: a part that only receives or only transmits has a `datapath_<name>` section.

(export-to-pyadi-dt)=
## Export to pyadi-dt

For every converter, a SYSREF from a channel divider that isn't a whole number of hertz can be exported. The export refused it before. The [`adi.jif-dt` contract](jif_dt.md) has the nearest whole number as its rate, next to the exact divider, and the solved rate in the `metadata`. A `UserWarning` gives both rates.
