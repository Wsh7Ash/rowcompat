# Security policy

## What this tool does with your data

`rowcompat` reads local files: a dataset and two schema documents. It writes a
report to stdout or to the path you name with `--out`. It makes no network
requests, starts no subprocess, and evaluates no code from the input.

The dataset is usually a production export, so the tool is built to avoid
copying it:

- **Values are hidden by default.** Examples report the line number, the failing
  keyword and path, and the change ids. `--show-values` is an explicit opt-in,
  and the report states which mode produced it.
- **Unreadable lines are reported, not echoed.** A malformed line is described
  by its line number and parse error, not by its content.
- **The JSON report contains no record values** unless `--show-values` was
  passed.

If you pass `--show-values` and attach the report to a ticket, you are
publishing the failing values. Treat that as a data-handling decision, not a
formatting one.

## Supported schema subset is a security boundary

The validator implements a closed subset and refuses anything else. This is
partly a correctness property and partly a safety one: an unsupported keyword
cannot reach an interpreter, and a schema cannot smuggle behaviour through a
keyword the tool does not understand. See
[`docs/SCHEMA_SUBSET.md`](docs/SCHEMA_SUBSET.md).

## Reporting a vulnerability

Open a private security advisory on the repository
(`Security` → `Advisories` → `Report a vulnerability`), or email the maintainer
listed in `pyproject.toml`. Please do not open a public issue for a
vulnerability.

Include:

- the version (`python -m rowcompat --version`),
- a minimal schema and dataset that reproduces the problem,
- what you expected and what happened,
- whether the issue can cause a wrong compatibility verdict, a crash, or
  disclosure of record values.

A wrong verdict is treated as a security-relevant defect, not a cosmetic one: a
gate that says "safe to ship" when the data says otherwise is the failure mode
this project exists to prevent.

## Scope

In scope:

- A schema or dataset that makes the tool report a verdict contradicted by its
  own validators.
- A path that discloses record values without `--show-values`.
- A crash or unbounded resource use from a crafted schema or dataset.
- A schema that escapes the subset guard.

Out of scope:

- The accuracy of a verdict relative to a dataset you did not supply.
- Denial of service through an intentionally enormous input file, beyond
  reporting that the dataset is held in memory.
- Vulnerabilities in Python itself or in `ruff`.

## Disclosure

The maintainer will acknowledge a report within seven days and aim to ship a fix
or a mitigation within thirty. Credit is given in `CHANGELOG.md` unless you ask
otherwise.
