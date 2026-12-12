# Results — rowcompat

Observed on 2026-12-09 locally on Windows, Python 3.13.15, re-verified on
2026-12-10 after the text-report readability change, re-verified again on
2026-12-11 after the minimum-cardinality proposal change, re-verified on
2026-12-12 after the baseline mode, and again after the preserved-schema form. The GitHub Actions workflow runs the same
suite on Ubuntu with Python 3.11–3.13. Nothing here is projected.

## Commands

```bash
python -m unittest discover -s tests -v
python -m compileall -q rowcompat tests
ruff check rowcompat tests
python -m rowcompat demo
```

## Counts

| Check | Result |
|---|---|
| Unit tests | **187 passed**, 0 failed |
| `compileall` | exit 0 |
| Baseline document | byte-identical across two runs |
| Report with a baseline | byte-identical across two runs |
| `ruff check` | clean, 0 findings |
| `demo` | exit 0, proposal certified |
| Bundled dataset | 12 records, 0 unreadable |
| Structural changes | 10 |
| Breaking records | 8 of 10 previously valid (80.0%) |
| Attributed | 8 of 8 (`single-change=6`, `two-change=2`, `unattributed=0`) |
| Certified proposal | 10 of 10 previously valid records accepted |
| Proposal minimality | 7 changes, proven (461 subsets examined) |

## Observed demo output

```text
rowcompat scan
records: 12 read from 12 lines, 0 unreadable

RESULT  8 of 10 records that are valid today (80.0%) are rejected by the new schema.
  valid under both                                      2
  valid today, rejected by new (breaking)               8
  valid only under new                                  1
  invalid under both (excluded)                         1

CHANGES (10)
  C1  relaxing   properties.channel               property-added
      property 'channel' is now described by the schema
  C2  tightening properties.currency.enum["GBP"]  enum-value-removed
      allowed value "GBP" removed
  C3  tightening properties.currency.enum["SAR"]  enum-value-removed
      allowed value "SAR" removed
  C4  tightening properties.discount.maximum      maximum-added
      maximum constraint added: 50
  C5  tightening properties.email.format          format-added
      format constraint added: "email"
  C6  tightening properties.legacy_ref            property-removed
      property 'legacy_ref' is no longer described and is now rejected
  C7  tightening properties.phone.pattern         pattern-added
      pattern constraint added: "^\\+?[0-9]{7,15}$"
  C8  tightening properties.total.multipleOf      multiple-of-added
      multipleOf constraint added: 0.01
  C9  tightening required[currency]               required-added
      property 'currency' is now required
  C10 tightening required[phone]                  required-added
      property 'phone' is now required

ATTRIBUTION  which change explains how many breaking records
  primary  = breaking records this change is the first sufficient cause for
  involved = breaking records whose sufficient explanation includes this change
             (one or two reverts; includes primary)
  C2  properties.currency.enum["GBP"]          primary=1     involved=1
  C3  properties.currency.enum["SAR"]          primary=1     involved=1
  C4  properties.discount.maximum              primary=1     involved=2
  C5  properties.email.format                  primary=2     involved=2
  C6  properties.legacy_ref                    primary=1     involved=1
  C8  properties.total.multipleOf              primary=1     involved=1
  C10 required[phone]                          primary=1     involved=2
  method: single-change=6, two-change=2

EXAMPLES (values hidden; pass --show-values to include them)
  line 2 id=3f2a1c40-1d2e-4f6a-9b7c-000000000002: format at $.email  [C5]
  line 3 id=3f2a1c40-1d2e-4f6a-9b7c-000000000003: format at $.email; required at $.phone  [C5,C10]
  line 4 id=3f2a1c40-1d2e-4f6a-9b7c-000000000004: enum at $.currency  [C2]

COMPATIBILITY-PRESERVING SCHEMA
  certified: every record valid under the old schema is accepted (10 records)
  minimum: 7 changes, proven (no smaller measured set covers every breaking record; 461 subsets examined)
  relaxed:
    C2  properties.currency.enum["GBP"]         enum-value-removed
    C3  properties.currency.enum["SAR"]         enum-value-removed
    C4  properties.discount.maximum             maximum-added
    C5  properties.email.format                 format-added
    C6  properties.legacy_ref                   property-removed
    C8  properties.total.multipleOf             multiple-of-added
    C10 required[phone]                         required-added
  retained tightenings: C7, C9
  note: this is the smallest measured relaxation, not automatically the right one; a relaxation is a product decision.

```

Two records are valid under both schemas, so they are not breaking and are not
attributed. `C7` (`phone.pattern`) and `C9` (`required[currency]`) are retained:
every previously valid record already satisfies them, so relaxing them would
give up a real tightening for nothing.

## Baseline mode (2026-12-12)

A gate that fails on every breaking record fails permanently once one record is
known-bad, and the team then disables it. `--write-baseline` records the outcome
an owner has reviewed; `--baseline` compares a later run against it.

Observed, on the bundled example after recording a baseline and immediately
re-running:

```text
BASELINE  compared with an accepted earlier scan
  identity: id-field 'id'
  accepted: 8 breaking of 12 records
  current:  8 breaking of 12 records
  new breaks 0, fixed 0, still breaking 8, added 0, gone 0, unkeyed 0
  gate: no new breaking records since the baseline
```

| Check | Result |
|---|---|
| Baseline recorded, same data re-scanned | exit 0 with 8 accepted breaks (previously exit 1 on every run) |
| One old-valid, new-invalid record appended | exit 1, `new breaks 1`, the new id printed |
| Run against a tightened `schema-v2` | exit 2, `different to schema … record a new baseline` |
| Baseline recorded with `--id-field id`, run without it | exit 2, `different record identity` |
| Same scan twice | baseline and report byte-identical |
| 5,001 records, 1 breaking, with baseline keys computed | 0.59 s |

The 5,001-record figure uses a different record mix from the 1.34 s measurement
above, so the two are not comparable; the digest of every record is included in
the 0.59 s.

### Defects found while building

- The Markdown renderer did not accept the new `regression` argument, so every
  `--report markdown` run with a baseline raised `TypeError`. Caught by the
  existing report tests (`test_report.TextReportReadability`), not by
  inspection; `render_markdown` gained the parameter it was being passed.
- The first CLI tests used ids `"1"` and `"2"`, which the example schema rejects
  as non-UUIDs, so both records were `invalid-both` and the gate correctly
  reported no new break. The tests now use UUIDs and assert the classification,
  not only the exit code — the same confusion the feature exists to prevent.

### Limits of the baseline

- It is dataset-relative in a new way: a record absent from the baseline that
  arrives breaking counts as a new break. That is what a gate should surface,
  but it means a partial export makes unrelated records look new.
- A digest identity cannot follow an edited record; it reports one gone and one
  added.
- The baseline stores outcomes only, so a change to the compatibility proposal
  is not tracked by it.
- `--fail-on tightening` stays absolute: it is a statement about the schema, not
  about the data, and a baseline does not soften it.

## Preserved schema form (2026-12-12)

The proposal is computed on the inlined schema. `--schema-refs preserve`
rebuilds it in the shape `--to` was written in, and `--write-schema` writes the
result.

Observed on the bundled migration with `--to examples/orders/schema-v2-refs.json`
(the same constraints as `schema-v2.json`, with `Money`, `CurrencyCode` and
`PhoneNumber` moved into `$defs`):

```text
  certified: every record valid under the old schema is accepted (10 records)
  minimum: 7 changes, proven (no smaller measured set covers every breaking record; 461 subsets examined)
  schema form: preserved: 3 definitions, 3 references, 2 rewritten
```

| Check | Result |
|---|---|
| `$defs`/`$ref` spelling vs the flat spelling | same 12 records, same 8 of 10 breaking, same 10 changes, same 7 relaxed |
| Written preserved document vs written flat document | accepts exactly the same records |
| `Money` | rewritten: `multipleOf` dropped, `$ref` kept |
| `CurrencyCode` | rewritten: `GBP` and `SAR` restored, `$ref` kept |
| `PhoneNumber` | unchanged: the migration relaxed `required[phone]`, not the pattern |
| Two builds of the same document | byte-identical |

`left_inline` was 0 here, so the written document keeps `$defs` and three
`$ref`s and nothing is expanded.

### Limits of the preserved form

- It is a reconstruction verified by expanding it again, not a normalisation of
  the input.
- A definition used twice and relaxed at only one use cannot stay shared: the
  relaxed use is emitted expanded and counted, because `$ref` plus a relaxed
  keyword beside it is the intersection of the two. The synthetic case asserts
  `left_inline 1` for exactly this reason.
- A `$ref` inside a definition is left where it is written, so if rewriting one
  definition changes what another sees, the expansion check fails and the flat
  document is returned with the reason instead of a wrong one.

## Text report readability (2026-12-10)

The text report was the primary interface but was the weakest documented
dimension: `CHANGES` listed a kind without saying what the change does, and
`ATTRIBUTION` printed `primary` / `involved` without defining them. Both are now
self-explaining: each change carries a detail line (the same text the `diff`
command and the Markdown report already used), and the attribution block carries
a two-line legend defining both columns and noting that `involved` includes
`primary`.

Seven tests in `tests/test_report.py` pin the detail lines, the legend, its
position before the rows, the one-detail-line-per-change invariant, hidden
values by default, the absence of the legend from the JSON and Markdown formats,
and the no-changes case. The demo output was verified byte-identical across two
runs after the change.

## Minimum-cardinality proposal (2026-12-11)

The proposal used to be a greedy loop: relax the change that unblocks the most
records, repeat, then certify. It was certified but not proven minimum, and the
README said so. The search is now an exact minimum-cardinality cover over the
measured sufficient relaxation sets: for each breaking record, the sets of
reverts that clear it (singles, pairs, or a greedy walk for harder records) are
collected, then subsets of changes are enumerated in increasing size and
lexicographic order. The first subset that covers every record is the answer,
and the report states the proof: `no smaller measured set covers every breaking
record; 461 subsets examined`.

Two honest findings from building it:

- **Greedy already produced the minimum on every case tested.** In this diff
  structure a record's sufficient sets are largely forced: a record that
  violates two changes needs both reverted, and the `additionalProperties` /
  `property-removed` pair gives two alternatives that both clear the same
  record. The constructed counterexamples either collapsed to the same set or
  were not real alternatives. The change therefore buys a **proof and a stable
  tie-break**, not a smaller proposal on the bundled example: both algorithms
  relax the same seven changes there.
- **The claim is bounded by the measured sets.** A record that needs three or
  more reverts contributes one greedy walk's set, not every possible set, so
  the proof is over what was measured. Above 14 candidate changes the search
  switches to branch-and-bound (below); if its node budget runs out the report
  says `not proven` with the lower bound.

Six tests were added (122 total at that point; 130 after the branch-and-bound
extension below): alternatives resolve to one change, ties resolve to the lower
change id, every relaxation is necessary (drop one and a record fails again),
the exact-limit fallback reports `not proven`, and the text/Markdown/JSON
reports state the claim.

### Branch-and-bound above 14 candidates (2026-12-11)

Enumeration stops at 14 candidates because `2^14` subsets is the last size that
is cheap to walk. Above that the search now branches on the uncovered records
instead: each record must be satisfied by one of its measured sufficient sets,
so the search picks the most constrained record and tries each of its sets,
pruning a branch when the changes already chosen plus the cheapest way to
satisfy every remaining record cannot beat the best cover found. A deterministic
greedy cover seeds the incumbent, so the search only has to prove that nothing
smaller exists.

The budget is 50,000 search nodes, counted rather than timed, so the verdict is
the same on every machine. When the search finishes, the result is proven
minimum. When the budget runs out, the previous greedy loop supplies the
proposal and the report says `not proven` with the lower bound and the reason
`the exact search did not finish within its budget`.

Measured on synthetic cover instances (records broken by pairs of changes, the
shape that makes the cover hard):

| Candidates | Constraints | Result | Nodes | Time |
|---:|---:|---|---:|---:|
| 20 | 30 | proven, 9 changes | 511 | 0.02 s |
| 30 | 60 | budget exhausted, greedy fallback | 50,001 | 1.96 s |
| 40 | 80 | budget exhausted, greedy fallback | 50,001 | 3.12 s |

The first case is a real proof where enumeration would have needed up to `2^20`
subsets. The other two are random graphs, which are close to the worst case for
this search; they show the ceiling rather than a typical result. On the bundled
example the enumeration path is still used, so its output is unchanged.

Eight tests cover the new path: a 15-candidate diff is proven, a cover that
greedy misses is found, an exhausted budget falls back and reports
`search-incomplete`, a search deeper than Python's recursion limit falls back
instead of crashing, the report line counts search nodes, and three fixed
instances pin the exact node counts (1 for a star, 7 for a path of six, 15 for
a cycle of eight) so a pruning regression that still returns the right cover is
visible. The counts are stable across hash seeds because the search orders its
constraints by content.

## Measured performance

| Input | Time |
|---|---|
| 5,001 records, 10 changes, 1 breaking | 1.34 s |
| 2,000 records, every one needing pair attribution | 15.1 s |
| JSON report render of that result | < 0.001 s |

The pair search dominates when many records need it; the bundled example needs
it for two records. The first measurement of the 2,000-record case was 35.9 s:
the pair schemas were rebuilt for every record even though a pair of reverts
produces the same schema each time. Building each pair once brought it to
15.1 s (2.4×) with byte-identical output. The remaining cost is validation, not
schema construction.

## CSV parity

The bundled 12 records were exported to CSV with the same columns and re-scanned:

| Reader | valid-both | breaking | new-only | invalid-both | retained |
|---|---:|---:|---:|---:|---|
| JSON Lines | 2 | 8 | 1 | 1 | C7, C9 |
| CSV | 2 | 8 | 1 | 1 | C7, C9 |

Identical. `tests/test_examples.py` asserts this, so the two readers cannot
drift apart silently.

## Defects found while building

These were found by the tests and the example, not by inspection after the fact.

### 1. `not` was inverted

`Validator` reported a violation when the instance *failed* the `not`
subschema, which is the opposite of the keyword's meaning. A schema
`{"not": {"type": "string"}}` accepted every string and rejected every number.

Caught by `test_schema.Combinators.test_not`. Fixed by inverting the condition.
This is the class of bug that matters most here: a validator that is wrong in
either direction produces a wrong compatibility verdict, and the verdict is the
product.

### 2. CSV blank cells were read as present empty strings

A CSV export of the example has a `channel` column that is empty for 11 of 12
rows. The reader stored `channel: ""`, so all 12 records failed the old schema's
`additionalProperties: false` and the CSV scan reported 12 `invalid-both`
records where JSONL reported 2/8/1/1.

Caught by the parity measurement, then pinned by a test. Fixed by treating a
blank cell as an absent property — the conservative reading, because a blank
must not be reported as a value that satisfies `required` or fails `enum`.

### 3. The proposal search only tried single reverts

The first `_suggest` implementation asked, for each failing record, which *one*
change would clear it. A record broken by two changes at once (missing a newly
required property *and* exceeding a new bound) cleared by neither, so it
contributed no vote, the loop stopped, and the proposal was reported as
uncertified even though relaxing both changes would have worked.

Caught by `test_impact.Suggestion.test_certified_suggestion_accepts_every_old_valid_record`.
Fixed by computing a minimal revert set per record (greedily reverting the change
that removes the most violations) and voting with every change in that set.

## Negative controls

The suite contains tests that require the tool to *not* claim things:

| Control | Required behaviour |
|---|---|
| A record invalid under both schemas | Not counted as breaking |
| Identical schemas | No changes, no proposal |
| A record valid under both | Not attributed, not counted as breaking |
| An unsupported keyword (`if`) | `SchemaError`, exit 2 |
| An unknown format (`hostname`) | `SchemaError` |
| A recursive `$ref` | `SchemaError`, not a hang |
| A non-object JSONL line | Reported with its line number, not silently dropped |
| A blank CSV cell | Absent, not `""` |

## Limits of this evidence

- A green run shows the implementation matches its own tests and the bundled
  example. It is not evidence about a third-party schema or dataset.
- The 1.63 s figure is one machine, one input shape. It is a measurement, not a
  benchmark, and it is not compared against another tool.
- No external implementation was executed for the comparison in
  [`docs/UNIQUENESS.md`](docs/UNIQUENESS.md).
- Coverage was not measured. The test count is exact; the claim "the suite
  covers the refusal paths" is a reading of the test names, not a computed
  metric.
- The minimality proof is over the measured sufficient sets. It is not a proof
  that no smaller relaxation exists for a record whose true minimum needs three
  or more reverts and whose greedy walk found a larger sufficient set. Above 14
  candidates it also depends on the branch-and-bound search finishing within its
  50,000-node budget; when it does not, the report says so.
