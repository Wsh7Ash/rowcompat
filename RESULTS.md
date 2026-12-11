# Results — rowcompat

Observed on 2026-12-09 locally on Windows, Python 3.13.15, re-verified on
2026-12-10 after the text-report readability change, and re-verified again on
2026-12-11 after the minimum-cardinality proposal change. The GitHub Actions
workflow runs the same suite on Ubuntu with Python 3.11–3.13. Nothing here is
projected.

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
| Unit tests | **122 passed**, 0 failed |
| `compileall` | exit 0 |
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
  the proof is over what was measured. Above 14 candidate changes the exact
  search is skipped and the report says `not proven` with the lower bound.

Six tests were added (122 total): alternatives resolve to one change, ties
resolve to the lower change id, every relaxation is necessary (drop one and a
record fails again), the exact-limit fallback reports `not proven`, and the
text/Markdown/JSON reports state the claim.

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
  or more reverts and whose greedy walk found a larger sufficient set.
