# Export solved configurations to pyadi-dt

pyadi-jif can export a solved system as the versioned `adi.jif-dt` contract.
The contract contains solved electrical intent—JESD links, semantic clock
requirements, rates, dividers, and FPGA settings—but deliberately excludes
physical clock output channels and device-tree labels.

pyadi-dt owns that physical placement and joins each semantic ID to a board
profile before generating or modifying a device tree. This prevents requested
clock order inside the solver from being mistaken for HMC7044 or AD952x output
channel numbering.

## Solve and export an AD9680 system

The complete runnable example is checked by the normal example test suite:

```{literalinclude} ../../examples/ad9680_jif_dt_contract.py
:language: python
:caption: examples/ad9680_jif_dt_contract.py
```

Run it directly or redirect the portable result to a file:

```bash
python examples/ad9680_jif_dt_contract.py > ad9680.jif-dt.json
```

The important API boundary is:

```python
solution = system.solve()
contract = system.export_config(format="adi.jif-dt", solution=solution)
contract.to_json_file("ad9680.jif-dt.json")
```

Passing the existing `solution` avoids solving twice. If it is omitted,
`export_config()` solves the current system first.

## What the producer emits

For the AD9680 example, the contract contains one `ad9680.rx` link and four
semantic clock requirements:

- `ad9680.device-clock`
- `ad9680.sysref`
- `ad9680.fpga-ref`
- `ad9680.fpga-link`

A link with [sysref_source](#converters-sysref-source) set to `"none"` or
`"fabric"` has no `sysref` requirement. For `"fabric"` the `fpga_config` of the
link has `sysref_rate` and `sysref_period`.

The `source` of a clock is the chip that makes it. A clock from outside, of a
[`fixed_clock`](#fixed-clock) or an [`external_clock`](#external-converter-clock),
has the name of that source and no divider.

Each clock has a solved rate and channel divider, but no `output_index` or `dt_label`.
Those values depend on the carrier and FPGA design, not the solver. The
divider of a SYSREF from the generator of an AD9528 is `null`: the generator has
a K divider of its own, and the output has no channel divider.

The output begins with:

```json
{
  "clock_requirements": [
    {
      "divider": 3,
      "id": "ad9680.device-clock",
      "rate_hz": 1000000000,
      "role": "converter-device",
      "sink": "AD9680",
      "source": "HMC7044"
    }
  ],
  "producer": {
    "name": "pyadi-jif",
    "version": "0.1.8"
  },
  "schema": "adi.jif-dt",
  "version": "1.0"
}
```

## Consumer-side binding

pyadi-dt loads the JSON with its strict `JifDtContract` projection, then uses a
separate `JifDtBindings` object to map semantic requirements to physical clock
channels and XSA/device-tree labels. See the
[pyadi-dt interface contract documentation](https://github.com/analogdevicesinc/pyadi-dt/blob/main/doc/source/developer/jif_dt_contract.md)
for binding examples, validation order, and compatibility rules.

The producer and consumer both enforce contract version 1.0. Unsupported
versions, inconsistent JESD transport/lane rates, duplicate IDs, fractional
hertz, and non-JSON solver objects fail before a device tree can be changed.

SYSREF is the exception for fractional hertz. It divides the LMFC or LEMC of the
link, and that often isn't a whole number of hertz: 4882812.5 Hz for an AD9084
in mode 47 at 1.25 GSPS. If a channel divider makes SYSREF, `rate_hz` is the
nearest whole number. The export then gives a `UserWarning` with both rates, and
the solved one is in `exact_rate_hz` of the `metadata`, by the ID of the clock:

```json
{
  "metadata": {
    "exact_rate_hz": {
      "ad9084-rx.sysref": 1085069.4444444445
    },
    "solver": "CPLEX"
  }
}
```

The `divider` is that of the clock chip, and exact. It divides the VCO of the
chip, which the contract doesn't have. `rate_hz` times `divider` isn't that VCO
for a rounded clock: 1085069 × 2304 is 2499998976 Hz, and the VCO is at 2.5 GHz.
Take it from another clock of the same `source`, such as an `fpga-ref` of
312500000 Hz with a divider of 8. A rounded rate doesn't divide the LMFC or LEMC
either.

If the LMFC or LEMC is a whole number of hertz, ask for a whole SYSREF to avoid
the rounding. For an AD9084 in mode 47 at 2.5 GSPS:

```python
clocks = system.initialize()
clocks.constrain("AD9084_RX_sysref", equal_to=9765625, persistent=True)
```

The generator of an AD9528 has no channel divider that says the rate. A
fractional rate from it is still an error, which names `clock.sysref` and
`clock.sysref_from`, the settings that can give another rate.

An output with SYSREF for the FPGA ([`fpga.request_sysref`](#request-sysref)) has
the ID `<converter>.fpga-sysref`, the FPGA as its sink, and the role `other`:
version 1.0 has no role of its own for it.

## Current topology support

`system.export_config()` initially supports one non-nested ADC or DAC converter.
Nested transceivers and MxFE systems require an explicit follow-up extension so
their multiple links retain stable identities rather than relying on computed
dictionary key parsing.

The contract has one set of JESD parameters per link and one sink per clock. It
can't describe several chips on one FPGA link, so the export raises a
`ValueError` for a solution with `instances` above 1.