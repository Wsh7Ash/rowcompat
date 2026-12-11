# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- The compatibility-preserving proposal is now a minimum-cardinality cover over
  the measured relaxation sets. Up to 14 candidate changes it is proven by
  exhaustive enumeration; above that by a branch-and-bound search with a fixed
  50,000-node budget, which falls back to the previous greedy loop and reports
  `not proven` with a lower bound when the budget runs out. The text, Markdown
  and JSON reports state the claim and the number of search steps examined.
- The text report shows a detail line for every structural change and a legend
  defining the `primary` and `involved` attribution columns, so the primary
  interface no longer requires opening the schema or the source to read.

### Added

- Six tests for the proposal: alternatives resolve to one change, ties resolve
  to the lower change id, every relaxation is necessary, the exact-limit
  fallback is reported as unproven, and the claim appears in all three report
  formats (122 tests total, up from 109).
- Eight tests for the branch-and-bound path: a 15-candidate diff is proven, a
  cover greedy misses is found, an exhausted budget falls back and reports
  `search-incomplete`, a search deeper than Python's recursion limit falls back
  instead of crashing, the report line counts search nodes, and three fixed
  instances pin the exact node counts so a pruning regression is visible (130
  tests total).
- Seven tests in `tests/test_report.py` covering the detail lines, the legend,
  the one-detail-line-per-change invariant, hidden values, format isolation and
  the no-changes case.

## [0.1.0] — 2026-12-09

First release.

### Added

- A documented JSON Schema subset with a closed keyword set: an unsupported
  keyword is an input error rather than a silently ignored constraint.
- `Validator` with sorted violations, JSON value equality (`true` is not `1`),
  code-point string lengths, asserted `format` values, and local `$ref`
  resolution with recursion refused.
- `diff_schemas`, which emits ordered changes with a direction (`tightening`,
  `relaxing`, `neutral`, `unknown`) and the revert instruction that undoes each
  one.
- `scan`, which classifies every record into four classes: valid under both,
  valid today only (breaking), valid under the new schema only, and invalid
  under both.
- Causal attribution by revert-and-revalidate: single changes first, then pairs,
  with unexplained records counted as `unattributed` rather than guessed.
- A compatibility-preserving schema proposal, certified by re-validating every
  previously valid record, with the relaxed and retained changes listed
  separately.
- Readers for JSON Lines, JSON arrays, single JSON objects and CSV, with
  type-directed CSV coercion and blank cells read as absent properties.
- Text, JSON and Markdown reports. Record values are hidden unless
  `--show-values` is passed.
- `scan`, `diff` and `demo` commands with exit codes `0` (no blocking finding),
  `1` (blocking finding) and `2` (unreadable input or unsupported schema).
- A bundled 12-record example with a 10-change migration, used by the demo and
  by tests that pin the documented numbers.
- 109 tests, including invariants that require a certified proposal to accept
  every previously valid record and a CSV export to produce the same counts as
  JSON Lines.
- Pair schemas are built once per scan rather than once per record, and the
  validator memo is bounded, so a dataset where many records need pair
  attribution does not rebuild the same schema or grow memory without limit.

### Fixed during development

- `not` was inverted: it reported a violation when the instance *failed* the
  subschema. A string was accepted by `{"not": {"type": "string"}}`.
- CSV blank cells were stored as `""`, so a column that was empty for most rows
  made every record fail `additionalProperties`.
- The proposal search only tried single reverts, so a record broken by two
  changes at once contributed no vote and the proposal was wrongly reported as
  uncertified.

[0.1.0]: https://github.com/Wsh7Ash/rowcompat/releases/tag/v0.1.0
