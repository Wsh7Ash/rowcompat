# Architecture

## Shape of the problem

Three questions, in order, each depending on the previous one:

1. **What changed?** A structural diff between two schemas.
2. **What does it break?** Every record validated against both schemas.
3. **Why, and what would not break?** Per-record causal attribution, then a
   relaxation search that is verified rather than assumed.

The design decision that makes step 3 possible is in step 1: every change
carries the edit that undoes it.

## Modules

```text
rowcompat/
├── schema.py   subset validator, subset guard, $ref inlining
├── diff.py     structural diff; Change carries (kind, direction, revert)
├── impact.py   classification, attribution, certified proposal
├── keys.py     record and schema identities
├── baseline.py accepted-outcome documents, comparability, comparison
├── refs.py     the proposal rebuilt in the shape the schema was written in
├── reader.py   JSONL / JSON / CSV readers with type coercion
├── report.py   text, JSON, Markdown rendering
└── cli.py      scan / diff / demo, exit codes
```

### `schema.py`

- `check_schema(document)` walks the whole document, including definitions, and
  raises `SchemaError` for anything outside the subset.
- `Validator` evaluates an instance and returns `Violation(keyword, path,
  message)` objects sorted by `(path, keyword, message)`, so output is stable.
- `inline_refs(schema)` returns a copy with local references resolved, refusing
  recursion. Only schema positions are recursed into: `enum` and `const` hold
  data, not schemas, and are copied verbatim.
- `json_equal` implements JSON value equality, which is not Python equality:
  `True == 1` in Python, and `true` is not `1` in JSON.

### `diff.py`

`diff_schemas(old, new)` inlines both schemas, walks them in parallel and emits
`Change(cid, path, kind, direction, detail, revert)`.

`direction` is one of:

| Direction | Meaning |
|---|---|
| `tightening` | The new schema accepts a subset of what the old one accepted |
| `relaxing` | The new schema accepts a superset |
| `neutral` | Cannot reject a value that was accepted (a removed property when extras are allowed) |
| `unknown` | Inclusion cannot be ordered (a changed regex, a changed format, a changed combinator) |

Only `tightening` and `unknown` changes are attribution candidates. A relaxing
change cannot explain a record that used to pass and now fails, so testing it
would waste reverts and invite false attribution.

`revert` is a small instruction tuple — `set`, `delete`, `list_add`,
`list_remove`, `dict_set`, `dict_remove`, `replace_root` — interpreted by
`apply_revert`. `_parent` creates missing containers while walking, so a revert
still applies after an earlier revert removed the container it targets (for
example restoring one enum value after the whole `enum` was dropped).

Change ids are assigned after sorting by `(path, kind, detail)`, so `C1…Cn` are
stable for a given pair of schemas.

### `impact.py`

`scan(records, old, new)` is the whole pipeline:

```text
validate against old ─┬─ valid ─┬─ valid under new ──> valid-both
                      │         └─ invalid ──────────> valid-old-only (breaking)
                      │                                   └─ attribute
                      └─ invalid ─┬─ valid under new ──> valid-new-only
                                  └─ invalid ──────────> invalid-both
```

Attribution for a breaking record:

1. Revert each candidate change individually and re-validate. Every change whose
   revert makes the record pass is named; method `single-change`.
2. If none does, try every pair (bounded by `_PAIR_SEARCH_LIMIT = 14`
   candidates, i.e. at most 91 pairs). Method `two-change`.
3. Otherwise `unattributed`, with no cause ids. Never guessed.

The proposal (`_suggest`) is a minimum-cardinality cover:

1. For each previously valid record the new schema rejects, collect every
   measured **sufficient set** of reverts: each single change that clears it,
   each pair that clears it, or — when neither exists — the greedy walk's set
   (revert the change that removes the most violations, repeat).
2. Deduplicate the sets by signature. A record is covered by a candidate set of
   changes when one of its sufficient sets is a subset of it.
3. Search for the smallest subset that covers every record. Up to 14 candidate
   changes the subsets are enumerated in increasing size and lexicographic
   order, so the first covering subset is the minimum and the number of subsets
   examined is reported. Above 14 candidates a branch-and-bound search branches
   on the uncovered records (each must be satisfied by one of its measured
   sets), prunes with the cheapest remaining constraint, and starts from a
   deterministic greedy cover; it is exact within a 50,000-node budget and
   reports the number of search nodes examined. If the budget runs out, the
   previous greedy loop supplies the proposal and the result is `not proven`
   with the per-record lower bound.
4. Apply the chosen reverts and **certify** by re-validating every previously
   valid record. `certified` is `not unresolved`, computed, never assumed.

`retained` is every candidate that was not relaxed — the tightenings that broke
nothing in this dataset.

### `keys.py` and `baseline.py`

A baseline answers a different question from a scan: not "is this migration
safe" but "did anything get worse since the state we accepted". It is therefore
bound to the two things that make an outcome comparable — the schema pair and
the record identity — and refuses to compare across either.

`keys.py` defines both identities. An `id:` key is the canonical JSON of the
`--id-field` value, which keeps a row recognisable when its other fields change.
A `row:` key is the SHA-256 of the canonical record, which needs no configured
field but cannot follow an edit. Both are computed once, inside `scan`, on the
`RecordOutcome` objects that the counts are built from, so a key can never
describe a different record than the one it counts.

`baseline.build` writes the document: format tag, schema fingerprints, identity,
counts and a sorted `outcomes` map. It contains no timestamp and no path, so the
same scan produces byte-identical output and two baselines can be diffed.
`baseline.read` validates the document. `baseline.compare` refuses (raises
`BaselineError`, exit 2) on a different schema fingerprint, identity mode or
identity field, then classifies every key as new break, fixed, still breaking,
added or gone. Keys that could not be formed are counted as `unkeyed` rather
than dropped, because a silently dropped record is a silently unmonitored one.

### `refs.py`

The analysis runs on the inlined schema, because a revert has to be applied to a
finite tree. The artifact should not be that tree: an owner merges it into a
schema that keeps its definitions. `refs.preserve` walks the *written* document,
records every `$ref` with the node it expands to, and puts references back:

- uses the proposal left alone are restored exactly, including keywords written
  beside the reference;
- when every use of a definition was relaxed to the same constraint, the
  definition is rewritten and the uses stay references;
- when a definition is used more than once and only some uses were relaxed, those
  uses stay expanded. A `$ref` with a relaxed keyword beside it is the
  intersection of the definition and the keyword, not a replacement, so the
  shorter document would mean something else.

The result is expanded again and compared with the proposal; if they differ, the
flat proposal is returned with a reason. `describe` turns that record into the
line the report prints, and `render_document` gives a stable text form.

### `reader.py`

Format detection: a leading `[` is a JSON array; a leading `{` is JSON Lines
(one object per line); anything else is CSV. `--format` overrides detection.

CSV coercion uses the *new* schema's declared property types, because that is
the schema the records are being tested against. A blank cell is omitted rather
than stored as `""`; see [`SCHEMA_SUBSET.md`](SCHEMA_SUBSET.md).

### `report.py` and `cli.py`

`render(result, fmt)` produces text, JSON or Markdown from the same
`ScanResult`. The JSON form is `ScanResult.as_dict()`, sorted, so two runs on the
same input are byte-identical. Values are omitted from examples unless
`show_values` is set.

## Invariants the tests hold

- Every record counted as `valid-old-only` really does pass the old validator
  and fail the new one.
- Every `single-change` attribution really is cleared by reverting exactly that
  change.
- A certified proposal really does accept every previously valid record.
- The same input produces the same report, including change ids.
- An unsupported keyword raises instead of being ignored.
- CSV and JSONL exports of the same rows produce the same counts.
- A baseline is byte-identical across two runs of the same input.
- A baseline comparison refuses a different schema pair or identity instead of
  reporting zeros.
- A preserved schema document expands back to the proposal it came from, or the
  preserve step reports why it could not.
- A written schema accepts exactly the records its flat twin accepts.

## Complexity

Let `n` be records and `c` the number of candidate changes.

- Classification: `O(n)` validations against two schemas.
- Attribution: `O(n · c)` validations for single reverts, plus `O(n · c²)` for
  pairs, only for records that need them.
- Proposal: `O(n · c²)` validations to collect the sufficient sets, then at
  most `2^c` subset checks for `c ≤ 14` (`_EXACT_COVER_LIMIT`), or a
  branch-and-bound search bounded at `_BRANCH_NODE_BUDGET = 50,000` nodes above
  that, each against the deduplicated signatures.

Measured: 5,001 records against the bundled 10-change migration in 1.34 s on
Python 3.13; 2,000 records that all need pair attribution in 15.1 s. The pair
search is the dominant cost when many records need it, which is why it is
bounded, why the bound is documented rather than silently raised, and why each
pair schema is built once per scan rather than once per record.

The validator memo is keyed by object identity and holds a strong reference, so
an id cannot be reused while the entry lives. It is cleared past 512 entries,
because the proposal search creates a fresh schema object per candidate revert
and an unbounded memo would grow with the dataset.

## Determinism

- Violations are sorted.
- Changes are sorted before ids are assigned.
- Attribution lists are sorted by change id.
- Subsets are enumerated in lexicographic order, so ties resolve to the lowest
  change ids.
- JSON output uses `sort_keys=True`.

No set iteration order, hash seed or wall-clock value reaches the output.
