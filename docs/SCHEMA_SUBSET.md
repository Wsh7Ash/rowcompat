# The supported JSON Schema subset

`rowcompat` does not implement all of JSON Schema. It implements a documented
subset, and it **refuses** everything else.

The refusal is the important part. A compatibility gate that silently ignores
`if`/`then` would report "no breaking records" for a schema whose conditional
requirement rejects half the table. A wrong answer that looks authoritative is
worse than no answer, so an unsupported keyword is an input error:

```text
rowcompat: unsupported keyword(s) 'if'; see docs/SCHEMA_SUBSET.md for what
rowcompat evaluates
```

Exit code `2`. Nothing is analysed.

## Assertion keywords

| Keyword | Semantics as implemented |
|---|---|
| `type` | One name or a non-empty list. `integer` accepts `2.0`; `number` and `integer` reject booleans |
| `properties` | Each declared property present in the instance is validated against its subschema |
| `required` | Missing names are reported at `$.name` |
| `additionalProperties` | `false` rejects undeclared properties; a schema validates them; absent means allowed |
| `enum` | JSON equality: `true` is not `1`, `1` equals `1.0` |
| `const` | Same equality rule as `enum` |
| `minimum`, `maximum` | Inclusive |
| `exclusiveMinimum`, `exclusiveMaximum` | Numeric form only (draft 2020-12). The draft-4 boolean form is refused |
| `multipleOf` | Tolerance `1e-9` on the quotient, so `19.99` is a multiple of `0.01` |
| `minLength`, `maxLength` | Counted in Unicode code points, not UTF-16 units |
| `pattern` | ECMA-262 search semantics: unanchored, so `abc` matches `xxabcxx` |
| `format` | **Asserted**, not annotation-only. See below |
| `items` | Applied to every element; tuple form (`prefixItems`) is refused |
| `minItems`, `maxItems` | Length bounds |
| `uniqueItems` | JSON equality, so `[1, true]` is unique |
| `minProperties`, `maxProperties` | Property-count bounds |
| `anyOf` | At least one branch must pass |
| `allOf` | Every failing branch is reported |
| `oneOf` | Exactly one branch must pass |
| `not` | Reported when the instance *matches* the subschema |
| `$ref` | Local JSON pointer only (`#/...`), resolved against the document root |

## Annotation keywords

Accepted and ignored for validation: `$schema`, `$id`, `$comment`, `title`,
`description`, `examples`, `default`, `deprecated`, `readOnly`, `writeOnly`,
`$defs`, `definitions`.

`$defs` and `definitions` are still walked by the subset guard, so an
unsupported keyword inside an unused definition is refused rather than hidden.

## Formats

| Format | Rule |
|---|---|
| `date` | `YYYY-MM-DD` and a real calendar date (`2026-02-29` is rejected) |
| `date-time` | ISO 8601 with a timezone; `Z` is accepted, a naive timestamp is not |
| `email` | One `@`, non-empty local and domain parts, no whitespace |
| `uri` | Parses and has a scheme; relative references are rejected |
| `uuid` | 8-4-4-4-12 hexadecimal |
| `ipv4`, `ipv6` | Parsed by `ipaddress` |

An unknown format name is refused. This is stricter than draft 2020-12, where
`format` is annotation-only by default. For a gate that decides whether data can
be migrated, an unchecked format is a silent hole, so the stricter reading is
the one implemented and documented.

## References

- Only local pointers (`#/$defs/name`, `#/properties/a`) are supported.
- A reference is **inlined** before diffing, so the analysis works on a finite
  tree.
- Sibling keywords next to `$ref` are merged onto the resolved target, as draft
  2020-12 requires.
- Recursive references are refused: `inline_refs` raises rather than looping.
- Remote references (`https://...`) are refused.

Because references are inlined, the proposed schema is normalised: it is
semantically equivalent for this subset, but it will not reproduce a `$defs`
block that was only reachable through references.

## Refused keywords

These are recognised as JSON Schema and deliberately not implemented:

`if`, `then`, `else`, `dependentRequired`, `dependentSchemas`,
`patternProperties`, `propertyNames`, `contains`, `minContains`, `maxContains`,
`prefixItems`, `unevaluatedProperties`, `unevaluatedItems`, `$dynamicRef`,
`$dynamicAnchor`, `$anchor`, `$vocabulary`, `contentEncoding`,
`contentMediaType`, `contentSchema`, `format` names outside the table above,
and the draft-4 boolean forms of `exclusiveMinimum` / `exclusiveMaximum`.

## Dataset formats

| Format | Notes |
|---|---|
| JSON Lines | One object per line. Blank lines are skipped. A non-object line is reported with its line number |
| JSON array | One object per element. A non-object element is reported with its index |
| JSON object | One record |
| CSV | Header row required. Values are coerced using the *new* schema's declared types |

CSV coercion rules:

- `integer` / `number` columns become numbers when they parse; otherwise the
  text is left in place so validation reports the type error.
- `boolean` accepts `true/false`, `yes/no`, `1/0` (case-insensitive).
- **A blank cell is read as an absent property.** CSV cannot distinguish an
  absent cell from an empty string, and treating a blank as a present `""` would
  make every row fail `required`, `enum` or `additionalProperties` for the wrong
  reason. The consequence is that a genuinely empty string cannot be expressed
  in CSV; use JSON Lines for that.

Unreadable lines are data about the dataset, not reasons to abort: they are
counted and reported, and excluded from the compatibility counts so a malformed
line cannot be mistaken for a schema regression. `scan` still exits `2` unless
`--allow-unreadable` is passed, because a truncated export is usually a mistake
worth stopping for.
