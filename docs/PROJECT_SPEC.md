# Project specification — rowcompat

## 1. Vision

Make a schema migration review an evidence-based decision instead of an
argument. A team that is about to tighten a JSON Schema should be able to see
how many stored records the change rejects, which edit rejects each one, and
what the smallest compatible alternative looks like — before the deploy, not
after the incident.

## 2. Target audience

Backend and platform engineers who own a JSON Schema for stored or exchanged
records; data engineers running a contract change over an export; API owners
tightening a request or response schema; reviewers who have to approve a
migration diff and want more than "the tests pass".

## 3. Problem statement

Schema changes are reviewed as text. A diff shows that `required` gained a
property and that an enum lost a value, but not whether any row in the table is
affected. Validators answer the per-row question but not the causal one: given
ten edits, which edit made this row invalid? And neither answers the question
that decides the release: what is the smallest change that keeps every
currently valid row valid?

The result is a familiar failure mode. A tightening ships because the diff looks
reasonable and the test fixtures happen to satisfy it; a subset of production
rows is rejected at read time; the rollback is a schema revert that also undoes
the intended fix.

## 4. Existing alternatives

| Category | Examples | What it answers | What it does not |
|---|---|---|---|
| Schema differ | `json-schema-diff`, `openapi-diff`, `jsonschema-diff` | Which keywords changed | Whether any record is affected |
| Compatibility linter | `buf breaking` (Protobuf), Avro schema resolution | Whether a change is compatible *by rule* | Whether the actual data is compatible |
| Validator | `jsonschema`, `ajv`, `fastjsonschema` | Whether one instance is valid | Which change caused it; what to do |
| Migration linter | `squawk`, `atlas` (SQL) | Whether a DDL statement is risky | Anything about JSON records |
| Data profiling | Great Expectations, Soda | Whether data meets expectations | Schema-change impact and attribution |

Each answers one of the three questions. The combination — classify against real
records, attribute causally by revert, then certify a compatible alternative —
is what this project implements.

## 5. Competitive differentiation

1. **Evidence, not inference.** A change is blamed only when reverting it makes
   the record pass. The tool never says "this probably broke it".
2. **Multi-cause attribution.** Records broken by two edits at once are named
   with both, instead of being dumped into an unexplained bucket.
3. **A verified proposal.** The suggested schema is certified by re-validating
   every previously valid record, and the report states the denominator.
4. **Refusal over approximation.** An unsupported keyword is an error, because a
   silently ignored constraint produces a false "safe to ship".
5. **Privacy by default.** Values are hidden unless explicitly requested, so a
   report can be pasted into a ticket without becoming a copy of the data.

## 6. Core functionality

1. Read records from JSON Lines, a JSON array, a single JSON object, or CSV.
2. Validate a documented JSON Schema subset, refusing anything outside it.
3. Diff two schemas into ordered changes, each with a direction and a revert.
4. Classify every record into four classes.
5. Attribute each breaking record to one change, or to a pair.
6. Propose a compatibility-preserving schema and certify it against the data.
7. Render text, JSON or Markdown, with values hidden by default.
8. Exit `0`/`1`/`2` so a pipeline can gate on the result.
9. Record the reviewed per-record outcome as a baseline, and gate a later run on
   breaks that are new since that baseline.
10. Rebuild the proposal in the shape the proposed schema was written in
    (`$defs` and `$ref`), verify the rebuild by expanding it again, and write it
    out as a schema document.

## 7. Technical architecture

- `schema.py` — subset guard, `Validator`, `inline_refs`, `json_equal`.
- `diff.py` — `Change`, `diff_schemas`, `apply_revert`.
- `impact.py` — `scan`, `ScanResult`, attribution, `_suggest`.
- `refs.py` — `preserve`, `describe`, `render_document`.
- `reader.py` — `read_records`, format detection, CSV coercion.
- `report.py` — `render` for text, JSON and Markdown.
- `cli.py` — `scan`, `diff`, `demo`, exit codes.

## 8. Main components

| Component | Responsibility |
|---|---|
| `check_schema` | Refuse anything outside the subset, including inside `$defs` |
| `Validator.validate` | One instance to a sorted list of violations |
| `inline_refs` | Local references to a finite tree, refusing recursion |
| `diff_schemas` | Two schemas to ordered, revertable changes |
| `apply_revert` | One change undone on a copy of a schema |
| `scan` | Records plus two schemas to a complete `ScanResult` |
| `_minimal_reverts` | The changes needed to clear one record |
| `_suggest` | Minimum-cardinality relaxation plus certification |
| `refs.preserve` | The proposal rebuilt with the original `$defs`/`$ref`, verified by expansion |
| `read_records` | Text to records, line numbers and unreadable lines |

## 9. Data flow

```text
dataset ──> reader ──> records (line, object)
                          │
old schema ──> Validator ─┼─> classification
new schema ──> Validator ─┘        │
                                   ├─> attribution (revert + revalidate)
                                   ├─> proposal (minimum cover + certify)
                                   └─> report (text / json / markdown)
```

## 10. Dependencies

Python 3.11+ standard library only: `json`, `csv`, `re`, `copy`,
`dataclasses`, `datetime`, `ipaddress`, `urllib.parse`, `argparse`, `unittest`.
`ruff` is used for linting in CI; it is not a runtime dependency.

## 11. Security considerations

- The tool reads local files and writes only the report path the operator names.
- No network access, no subprocess, no shell, no `eval`.
- Values are hidden by default; `--show-values` is an explicit opt-in.
- Unreadable lines are reported with line numbers, not echoed.
- The schema subset is closed, so a hostile schema cannot reach an interpreter.
- See [`../SECURITY.md`](../SECURITY.md).

## 12. User workflows

- **Pre-merge gate:** run `scan --fail-on breaking` in CI against a sampled
  export; the job fails with the count and the causes.
- **Migration design:** run with the proposal enabled, read which tightenings
  break nothing (keep them) and which must be relaxed (a product decision).
- **Incident triage:** a read path started rejecting rows; run `scan` with the
  deployed and previous schema to see which change is responsible.
- **Review aid:** `diff` alone, with no data, for a schema-only review.

## 13. Testing strategy

- Unit tests per module: validator semantics, subset refusals, diff direction,
  revert mechanics, reader formats, report rendering, CLI exit codes.
- Property-style invariants over generated record sets: classification agrees
  with direct validation; every attributed change really clears its record; a
  certified proposal really accepts every previously valid record.
- Example tests pinning the documented numbers, so a change in behaviour cannot
  pass unnoticed.
- A CSV/JSONL parity test, because the two readers must not disagree.
- Baseline tests: identity keys, byte-identical documents across runs, every
  refusal path (foreign document, malformed document, different schema pair,
  different identity), and the CLI exit codes with and without a baseline.
- Reference-preservation tests: an unchanged use restored as a `$ref`, a
  definition rewritten when every use agrees, a use left inline when the
  definition is shared and relaxed at only one of them, removal of a keyword,
  sibling keywords beside a `$ref`, a `definitions` container, byte-stability,
  and a written document that accepts exactly the records the flat proposal
  accepts.

## 14. Definition of done

- 187 tests pass; `compileall` exits 0; `ruff check` is clean.
- `demo` exits 0 with a certified proposal over 10 previously valid records.
- Every documented number in the README is reproduced by a test.
- Unsupported keywords are refused, with a test for each refusal path.
- Limitations are stated, including the ones that make the tool less useful.

## 15. Known limitations

The supported subset; `$ref` inlining normalises the analysis, so the preserved
output is a reconstruction that is verified by expansion rather than a
normalisation, and a definition relaxed at only some of its uses cannot stay
shared; certification is dataset-relative; attribution is bounded to pairs; the relaxation is minimum
over the measured sets, proven by enumeration up to 14 candidate changes and by
branch-and-bound above that (unproven when its node budget runs out); CSV cannot
express an empty string; the dataset is held in memory; `format` is asserted
rather than annotation-only; a baseline comparison is dataset-relative, a digest
identity cannot follow an edited record, and the baseline stores outcomes rather
than the schema proposal.

## 16. Future development opportunities

- Sampling with a stable hash, so a large export can be gated on a
  representative subset reproducibly.
- A schema-diff against the preserved output, so an owner can see what the
  proposal changes in their own tree's shape.
- Adapters that read a schema from an OpenAPI document or a database catalog.
