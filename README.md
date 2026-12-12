# rowcompat

Which stored records would a JSON Schema change break — and which change broke
each one?

`rowcompat` reads a dataset with the schema it satisfies today and the schema you
propose, classifies every record, attributes each failure to a specific change,
and proposes a schema that keeps every previously valid record valid. It is a
command-line tool and a small Python library, standard library only.

## The gap this fills

A schema diff tells you that `required` gained a property. It cannot tell you
whether any row in your table is missing it. A validator tells you that a row is
invalid, but not which of the ten edits in the migration caused it. And neither
answers the question a migration review actually asks: *can I ship this, and if
not, what is the smallest change that makes it safe?*

`rowcompat` answers those three questions against real data:

| Question | Output |
|---|---|
| How many rows break? | Four-way classification: valid under both, valid today only (breaking), valid under the new schema only, invalid under both |
| Why did this row break? | The change id, measured by re-validating the row with exactly that change reverted |
| What would not break anything? | A minimum-cardinality proposed schema, certified by re-validating every previously valid row against it |
| Did anything change since the last accepted run? | A baseline comparison: new breaks, fixed breaks, still breaking, records added and gone |

## How attribution works

Attribution is measured, not inferred from the shape of the diff. For a breaking
record, `rowcompat` reverts one change at a time and re-validates. A change is
blamed only if reverting it makes the record pass. When no single revert is
enough, pairs of changes are tried, which is how a row that is missing a newly
required property *and* exceeds a new bound gets both causes named instead of
being reported as "unexplained".

Records that no combination explains are counted as `unattributed` rather than
guessed at. The bundled example has none.

## Quick start

```bash
git clone https://github.com/Wsh7Ash/rowcompat.git
cd rowcompat
python -m rowcompat demo
```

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
  ...
  C10 tightening required[phone]                  required-added
      property 'phone' is now required

ATTRIBUTION  which change explains how many breaking records
  primary  = breaking records this change is the first sufficient cause for
  involved = breaking records whose sufficient explanation includes this change
             (one or two reverts; includes primary)
  C5  properties.email.format                  primary=2     involved=2
  ...
  method: single-change=6, two-change=2

COMPATIBILITY-PRESERVING SCHEMA
  certified: every record valid under the old schema is accepted (10 records)
  minimum: 7 changes, proven (no smaller measured set covers every breaking record; 461 subsets examined)
  relaxed:
    C2  properties.currency.enum["GBP"]         enum-value-removed
    ...
  retained tightenings: C7, C9
  note: this is the smallest measured relaxation, not automatically the right one; a relaxation is a product decision.
```

The full output is in [`RESULTS.md`](RESULTS.md).

## Usage

```bash
python -m rowcompat scan --data records.jsonl --from schema-v1.json --to schema-v2.json
python -m rowcompat scan --data records.csv --from old.json --to new.json --report json
python -m rowcompat scan --data records.jsonl --from old.json --to new.json --id-field id --write-baseline accepted.json
python -m rowcompat scan --data records.jsonl --from old.json --to new.json --id-field id --baseline accepted.json
python -m rowcompat scan --data records.jsonl --from old.json --to new.json --schema-refs preserve --write-schema proposed.json
python -m rowcompat diff --from schema-v1.json --to schema-v2.json
python -m rowcompat demo
```

`scan` options:

| Option | Meaning |
|---|---|
| `--data` | JSON Lines, a JSON array, a single JSON object, or CSV |
| `--from`, `--to` | Current and proposed schema |
| `--format` | `auto` (default), `jsonl`, `json`, `csv` |
| `--id-field` | Field to cite in examples, so a row can be found again |
| `--report` | `text` (default), `json`, `markdown` |
| `--out` | Write to a file instead of stdout |
| `--max-examples` | How many breaking records to show (default 3) |
| `--fail-on` | `breaking` (default), `tightening`, `never` |
| `--no-suggest-fix` | Skip the compatibility-preserving proposal |
| `--schema-refs` | Shape of the proposal: `inline` (default) or `preserve` |
| `--write-schema` | Write the proposal to a file as a JSON Schema document |
| `--show-values` | Include failing values in examples (off by default) |
| `--allow-unreadable` | Report unreadable lines instead of failing the run |
| `--write-baseline` | Record this run's per-record outcome as the accepted baseline |
| `--baseline` | Compare against that record and gate on new breaks |

Exit codes are part of the contract, so a CI job can gate on them:

| Code | Meaning |
|---|---|
| `0` | No blocking finding, or the gate was disabled |
| `1` | Breaking records, or any tightening change with `--fail-on tightening` |
| `2` | The input could not be read, the schema is outside the supported subset, a baseline is not comparable with this run, or a schema was requested that could not be built |

With `--baseline`, `1` means a break that is **new** since the baseline; breaks
that were already accepted no longer fail the run.

## Values are hidden by default

A migration review usually runs against a production export. Examples therefore
report the line number, the failing keyword and path, and the change ids — not
the values. `--show-values` opts in, and the report says which mode it used.

## Gating on change, not on a count

A pipeline that fails on `breaking` fails forever once one record is known-bad,
and a team then disables it. `--write-baseline` records the outcome an owner has
reviewed; a later run with `--baseline` fails only on a break that is new:

```bash
# Record the reviewed state
python -m rowcompat scan --data export.jsonl --from old.json --to new.json \
  --id-field id --write-baseline accepted.json --fail-on never

# Later: fail only if something broke that was not broken when it was accepted
python -m rowcompat scan --data export.jsonl --from old.json --to new.json \
  --id-field id --baseline accepted.json
```

The comparison reports new breaks, fixed breaks, records still breaking, records
added and records gone. It refuses (exit 2) when the baseline was recorded for a
different schema pair or a different record identity, because a comparison
across either would look meaningful and mean nothing. The baseline stores
outcomes only — no values, no relaxations — and is byte-identical between runs,
so two baselines can be diffed.

Identity is either the `--id-field` value (a row stays recognisable when its
other fields change) or a digest of the canonical record (needs no configured
field, but an edited row then reads as one gone and one added). Records that
lack the id field are counted as `unkeyed`, not as new breaks.

## What "certified" means, and what it does not

The proposal is certified when every record that was valid under the old schema
is valid under the proposed one, checked by re-validation rather than by
construction. That is a statement about *this dataset*. It is not a proof that
the proposal is right: relaxing a constraint is a product decision, and a
dataset that happens to contain no `GBP` rows cannot show that dropping `GBP`
from an enum is harmless. The report says so in its own output.

## Keeping the schema's shape

The analysis expands every `$ref`, because attribution re-validates a record
against a modified schema and a shared definition cannot be modified at one use
site alone. The *output* should not be an expanded blob, though: an owner
merges it into a schema tree that keeps its definitions. `--schema-refs
preserve` rebuilds the proposal in the shape `--to` was written in:

```bash
python -m rowcompat scan --data export.jsonl --from old.json --to new.json \
  --schema-refs preserve --write-schema proposed.json
```

- A definition whose uses were all relaxed the same way is rewritten inside
  `$defs`, and every use stays a `$ref` — what a person editing the tree would
  do.
- A use that was not relaxed is restored exactly, including any keyword written
  beside the reference.
- A definition relaxed at one of two uses cannot stay shared: a `$ref` plus a
  relaxed keyword beside it is the *intersection* of the two, not a replacement.
  That use stays expanded, and the count says so.

The result is verified by expanding it again and comparing it with the
proposal, so the report states what happened rather than what was requested. For
the bundled example: `schema form: preserved: 3 definitions, 3 references, 2
rewritten`. If the reconstruction is not exact, the flat proposal is written
instead and the reason is printed.

The default, `--schema-refs inline`, is unchanged and expands every reference.

## Supported schema subset

`rowcompat` evaluates a documented subset of JSON Schema and **refuses** any
keyword it does not implement. Silently ignoring `if`/`then` or
`patternProperties` would produce a confident "safe to ship" verdict that is
simply wrong, so an unsupported keyword is an input error (exit code 2) that
names the keyword.

Supported: `type`, `properties`, `required`, `additionalProperties`, `enum`,
`const`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`,
`multipleOf`, `minLength`, `maxLength`, `pattern`, `format`, `items`,
`minItems`, `maxItems`, `uniqueItems`, `minProperties`, `maxProperties`,
`anyOf`, `allOf`, `oneOf`, `not`, `$ref` (local), plus annotations.

Formats: `date`, `date-time`, `email`, `uri`, `uuid`, `ipv4`, `ipv6`.

See [`docs/SCHEMA_SUBSET.md`](docs/SCHEMA_SUBSET.md) for the exact semantics and
the list of what is refused.

## Architecture

```text
rowcompat/
├── schema.py   subset validator, subset guard, $ref inlining
├── diff.py     structural diff; every change carries its own revert
├── impact.py   classification, causal attribution, certified proposal
├── keys.py     record and schema identities (id value or canonical digest)
├── baseline.py accepted-outcome documents, comparability, comparison
├── refs.py     the proposal rebuilt in the shape the schema was written in
├── reader.py   JSONL / JSON / CSV readers with type coercion
├── report.py   text, JSON and Markdown rendering
└── cli.py      scan / diff / demo
examples/orders/  a 12-row dataset with a 10-change migration
tests/            187 tests
```

Data flow: dataset → reader → validator pair → classification → per-record
revert-and-revalidate → attribution → minimum relaxation → certification →
report. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Testing and observed results

```bash
python -m unittest discover -s tests -v
python -m compileall -q rowcompat tests
ruff check rowcompat tests
bash scripts/demo.sh
```

| Check | Result |
|---|---|
| Unit tests | **187 passed**, 0 failed |
| `ruff check` | clean |
| `demo` | exit 0, proposal certified |
| Baseline document | byte-identical across two runs |
| Baseline gate | 8 accepted breaks exit 0; one new break exits 1 |
| Proposal minimality | 7 changes, proven (461 subsets examined) |
| 5,001-record scan | 1.34 s |
| 2,000 records all needing pair attribution | 15.1 s |
| CSV export of the example | identical counts and retained set to JSONL |

The suite covers the validator subset (including the refusal paths), diff
direction and revert mechanics, classification, attribution, certification,
reader formats, CLI exit codes, and property-style invariants such as "every
record counted as breaking really does pass the old schema and fail the new
one". Details and the defects found while building are in
[`RESULTS.md`](RESULTS.md).

## Limitations

- **The subset is the boundary.** Anything outside it is refused, not
  approximated. `if`/`then`/`else`, `dependentRequired`, `dependentSchemas`,
  `patternProperties`, `propertyNames`, `contains`, `prefixItems`,
  `unevaluatedProperties`, remote `$ref` and recursive `$ref` are all
  unsupported.
- **`$ref` is inlined by default.** Attribution needs the expansion, and the
  default proposal is the expanded form: a `$defs` block reachable only through
  references is not reproduced. `--schema-refs preserve` restores the shape
  where it can do so exactly, and never when a shared definition was relaxed at
  only some of its uses — a `$ref` plus a relaxed keyword is the intersection of
  the two, not a replacement, so that use stays expanded and the report says so.
  Either way the document is semantically equivalent for the supported subset.
- **Certification is dataset-relative.** It proves compatibility with the rows
  you supplied, not with rows that do not exist yet.
- **Attribution is bounded.** Single changes, then pairs, up to 14 candidate
  changes. A record that needs three simultaneous reverts is reported as
  `unattributed` rather than guessed.
- **The proposal is minimum over the measured relaxation sets.** Up to 14
  candidate changes the search is exhaustive by enumeration, so the reported
  set is the smallest one that clears every breaking record and the report
  proves no smaller measured set does. Above 14 candidates it switches to a
  branch-and-bound search with a fixed 50,000-node budget, which proves the
  same claim whenever it finishes; if the budget runs out it falls back to the
  previous greedy loop and says `not proven` with a lower bound. A record that
  needs three or more reverts contributes a greedy walk's set, which is
  sufficient but not proven minimal.
- **CSV cannot express an empty string.** A blank cell is read as an absent
  property, which is the conservative reading; a genuinely empty string is not
  representable.
- **No streaming.** The dataset is read into memory, so the practical ceiling is
  the memory available for the parsed rows.
- **Formats are asserted, not just annotated.** `format` is checked, which is
  stricter than draft 2020-12's default of annotation-only. That is deliberate
  for a compatibility gate, and it is why an unknown format is refused.

## Contributing and license

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`SECURITY.md`](SECURITY.md).

MIT. See [`LICENSE`](LICENSE).
