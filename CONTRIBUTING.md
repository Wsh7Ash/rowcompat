# Contributing

## Before you start

`rowcompat` has one rule that shapes most design decisions: **never produce a
confident wrong verdict**. If a schema uses a keyword the tool does not
implement, the run must stop. If a record cannot be attributed, it must be
counted as `unattributed`, not guessed at. If a proposal cannot be certified, it
must say so.

A change that makes the tool quieter by ignoring something is a regression, even
if every test still passes.

## Setting up

Python 3.11 or newer. No runtime dependencies.

```bash
git clone https://github.com/Wsh7Ash/rowcompat.git
cd rowcompat
python -m unittest discover -s tests -v
python -m rowcompat demo
```

Linting uses `ruff`:

```bash
pip install ruff
ruff check rowcompat tests
```

## What a good change looks like

- **A test that fails first.** For a validator or attribution change, add the
  case that is currently wrong, watch it fail, then fix it.
- **No weakened assertions.** If a test fixture is wrong, fix the fixture and
  say why in a comment. Do not relax the assertion to match the bug.
- **Documented numbers stay true.** `tests/test_examples.py` pins the counts in
  the README and `RESULTS.md`. If behaviour changes, update the numbers and the
  prose together.
- **Determinism.** Nothing may depend on set iteration order, hash seeds or the
  clock. Output is compared byte-for-byte in tests.
- **Privacy.** Do not add record values to a report path that runs without
  `--show-values`.

## Adding a schema keyword

1. Add the keyword to `ASSERTION_KEYWORDS` or `ANNOTATION_KEYWORDS` in
   `rowcompat/schema.py`.
2. Validate its own shape in `check_schema`, including inside `$defs`.
3. Implement its evaluation in `Validator`.
4. Decide its diff behaviour in `diff.py`: a direction, and a revert that
   actually undoes it. A keyword with no revert cannot be attributed.
5. Add it to `docs/SCHEMA_SUBSET.md` with its exact semantics.
6. Add tests for: a passing instance, a failing instance, a malformed keyword
   value, and the diff direction.

If the revert cannot be expressed, the keyword should stay unsupported rather
than be added as a half-supported assertion.

## Reporting a bug

Include the version, a minimal schema pair, a minimal dataset, and the output you
expected. If the bug is a wrong verdict, say which record you believe is
misclassified and why — that is the most useful bug report this project can
receive.

Security issues go through [`SECURITY.md`](SECURITY.md), not the issue tracker.

## Style

- Standard library only at runtime.
- Type hints on public functions.
- Docstrings explain *why* a decision was made, not what the line does.
- Comments are for non-obvious constraints; the code should carry the rest.

## License

Contributions are accepted under the MIT license in [`LICENSE`](LICENSE).
