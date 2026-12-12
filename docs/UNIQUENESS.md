# Why this tool did not already exist in this form

## The claim

Tools exist to diff two JSON Schemas, and tools exist to validate a record
against one schema. What is missing is the step between them: taking a schema
diff *and* a dataset and producing (a) how many records the change rejects,
(b) which specific edit rejects each one, measured rather than guessed, and
(c) a schema that keeps every currently valid record valid, verified against the
data.

## What was compared

The comparison below is from each project's documented purpose and scope. No
third-party tool was executed for this document, and no benchmark is claimed.

| Tool / family | Documented purpose | Why it is not this |
|---|---|---|
| `json-schema-diff` (npm) | Compute a patch between two JSON Schemas | Schema-to-schema only; no dataset, no per-record verdict |
| `openapi-diff`, `oasdiff` | Detect breaking changes between API descriptions | Rule-based over the document; does not read stored records |
| `jsonschema` / `ajv` / `fastjsonschema` | Validate an instance against a schema | Answers "is this valid", not "which edit made it invalid" |
| `buf breaking` | Enforce Protobuf compatibility rules in CI | Rule-based, Protobuf-specific, no data |
| Avro schema resolution | Decide whether a reader schema can read writer data | Type-system rules; no JSON Schema, no attribution |
| `squawk`, `atlas` | Lint risky SQL migrations | SQL DDL, not JSON records |
| Great Expectations, Soda | Assert expectations over data | Expectations are hand-written; not derived from a schema diff |
| JSON Schema "compatibility" blog posts and checkers | Classify a change as breaking or non-breaking | Classification by keyword rules, independent of the data |

The gap is consistent across all of them: the verdict is computed from the
schema pair alone, or from the data alone. Neither input is sufficient. A
`required` addition is breaking in principle and harmless in practice if every
row already has the property; a `pattern` addition is unclassifiable in
principle and either harmless or catastrophic in practice depending on the
values. Only the data can decide, and only the diff can explain.

## What is different here

1. **The verdict comes from the records.** Classification is four-way and
   empirical: valid under both, valid today only, valid under the new schema
   only, invalid under both. The last class matters — a row that is already
   invalid is not a regression, and counting it as one inflates the alarm.
2. **Attribution is causal and measured.** Each change carries its own revert
   instruction, so "did this change cause the failure?" is answered by undoing
   it and re-validating. Pairs are tried when one revert is not enough, which is
   the case that most tools would report as unexplained.
3. **The proposal is certified, not asserted.** The suggested schema is checked
   by re-validating every previously valid record, and the report prints the
   denominator. A proposal that cannot be certified says so.
4. **Refusal is a feature.** The subset is closed. An unsupported keyword stops
   the run, because the alternative — ignoring it — produces a confident wrong
   answer, which is the worst possible output for a release gate.
5. **It is safe to paste into a ticket.** Values are hidden by default; the
   report carries line numbers, keywords, paths and change ids.
6. **The gate can be about change.** Acceptance snapshots are a familiar idea
   (lockfiles, golden files, approval tests), but a snapshot of a *compatibility
   verdict* has to be bound to the schema pair and the record identity, or the
   comparison is meaningless. `--baseline` records those, refuses to compare
   across either, and reports new breaks, fixed breaks, added and gone records
   rather than a single boolean.

7. **The artifact keeps the author's shape.** Every tool that analyses a schema
   with `$ref` inlines it internally, and most then hand back the flattened
   tree. This one puts the definitions and references back: a definition relaxed
   the same way at all of its uses is rewritten in place, a use that was not
   relaxed is restored exactly, and a use that cannot be shared faithfully stays
   expanded and is counted. The rebuild is verified by expanding it again, so
   "preserved" is measured rather than claimed.

## Honest limits of the claim

- This is an assembly of known techniques (structural diff, revert-and-retest,
  minimum-cardinality relaxation with an exhaustive proof over the measured
  sets), not a new algorithm. The contribution is the combination and the
  refusal discipline, not novel theory.
- The comparison above is from documentation. A tool that does record-level
  impact analysis under a different name may exist; the search performed for
  this project did not find one, which is weaker than proving none exists.
- The preserved output is a reconstruction. A shared definition relaxed at only
  some of its uses cannot be expressed as a local override — a `$ref` with a
  keyword beside it is an intersection — so those uses are emitted expanded, and
  the report says how many.
- Certification is only as good as the dataset. A constraint that no row
  exercises is invisible to this analysis, and the tool cannot tell the
  difference between "safe" and "untested".
- The name was chosen after `migrationlens` was rejected: several existing
  GitHub repositories use it, one of them for SQL migration risk. `rowcompat`
  was checked for a name collision in the same pass.
