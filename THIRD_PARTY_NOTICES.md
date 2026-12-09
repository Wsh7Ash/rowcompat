# Third-party notices

`rowcompat` has **no runtime dependencies**. Everything it uses at run time is
part of the Python standard library.

## Runtime

| Component | License | Use |
|---|---|---|
| Python standard library | PSF License 2.0 | `json`, `csv`, `re`, `copy`, `dataclasses`, `datetime`, `ipaddress`, `urllib.parse`, `argparse` |

## Development and CI

| Component | License | Use |
|---|---|---|
| `ruff` | MIT | Linting; not imported by the package |
| GitHub Actions (`actions/checkout`, `actions/setup-python`) | MIT | CI only |

## Data and assets

- `examples/orders/*` was written for this repository. The identifiers are
  synthetic UUIDs, the email addresses use the reserved `example.com` domain,
  and the phone numbers are placeholders. No real customer data is included.
- No third-party schema, corpus or dataset is vendored.
- The JSON Schema specification (draft 2020-12) is referenced as documentation,
  not redistributed.

## Attribution

The JSON Schema subset implemented here follows the semantics of JSON Schema
draft 2020-12 as published by the JSON Schema organisation. Where this project
deliberately differs — `format` is asserted rather than annotation-only — the
difference is documented in [`docs/SCHEMA_SUBSET.md`](docs/SCHEMA_SUBSET.md).
