"""Baseline documents: the outcome of a scan an owner has accepted.

A gate that fails on every breaking record fails forever once one known-bad
record exists, and a team then disables it. A baseline records the outcome that
was reviewed and accepted, so the next run fails on what *changed* — a new
record that breaks, or a record that was fixed — instead of on what was already
true when the baseline was written.

Two rules keep a baseline from becoming a way to hide a regression:

* It is bound to the schema pair and to the record identity it was recorded
  with. Comparing across a different schema is refused, not approximated.
* It records outcomes only. Relaxations, attributions and values are not
  persisted, so a baseline file is not a copy of the dataset it describes.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from rowcompat.impact import (
    CLASSIFICATIONS,
    VALID_BOTH,
    VALID_NEW_ONLY,
    VALID_OLD_ONLY,
    ScanResult,
)
from rowcompat.keys import (
    DIGEST_MODE,
    ID_MODE,
    canonical_text,
    key_value,
    schema_fingerprint,
)

FORMAT = "rowcompat-baseline/1"
BASELINE_FORMATS = (FORMAT,)
_IDENTITY_MODES = (ID_MODE, DIGEST_MODE)


class BaselineError(ValueError):
    """The baseline cannot be read, or cannot be compared with this run."""


@dataclass(frozen=True)
class Identity:
    mode: str
    field: str | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"mode": self.mode}
        if self.field is not None:
            payload["field"] = self.field
        return payload

    def describe(self) -> str:
        if self.mode == ID_MODE:
            return f"id-field {self.field!r}"
        return "record digest"


def identity_for(id_field: str | None) -> Identity:
    if id_field is None:
        return Identity(DIGEST_MODE, None)
    return Identity(ID_MODE, id_field)


def _identity_from(document: Any) -> Identity:
    if not isinstance(document, dict):
        raise BaselineError("the baseline identity is not an object")
    mode = document.get("mode")
    if mode not in _IDENTITY_MODES:
        raise BaselineError(
            f"the baseline identity mode {mode!r} is not one of {', '.join(_IDENTITY_MODES)}"
        )
    field = document.get("field")
    if mode == ID_MODE:
        if not isinstance(field, str) or not field:
            raise BaselineError("the baseline identity mode is id-field but names no field")
        return Identity(ID_MODE, field)
    if field is not None:
        raise BaselineError("the baseline identity mode is record-digest but names a field")
    return Identity(DIGEST_MODE, None)


def _outcome_key(outcome: Any, identity: Identity) -> str | None:
    if identity.mode == ID_MODE:
        return outcome.id_key
    return outcome.digest_key


def build(
    result: ScanResult,
    from_schema: Any,
    to_schema: Any,
    identity: Identity,
) -> dict[str, Any]:
    """Turn a finished scan into a baseline document.

    The document carries no timestamp and no path, so the same scan of the same
    files produces byte-identical output and two baselines can be diffed.
    """
    outcomes: dict[str, str] = {}
    unkeyed = 0
    for outcome in result.outcomes:
        key = _outcome_key(outcome, identity)
        if key is None:
            unkeyed += 1
            continue
        outcomes[key] = outcome.classification
    return {
        "baseline": FORMAT,
        "schema": {
            "from": schema_fingerprint(from_schema),
            "to": schema_fingerprint(to_schema),
        },
        "identity": identity.as_dict(),
        "records": {
            "read": result.total_records,
            "unkeyed": unkeyed,
            "breaking": result.breaking,
            "counts": {name: result.counts[name] for name in CLASSIFICATIONS},
        },
        "outcomes": dict(sorted(outcomes.items())),
    }


def render_document(document: dict[str, Any]) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def read(text: str, *, path: str = "<baseline>") -> dict[str, Any]:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise BaselineError(f"{path}: not valid JSON: {error}") from error
    if not isinstance(document, dict):
        raise BaselineError(f"{path}: a baseline must be a JSON object")
    if document.get("baseline") not in BASELINE_FORMATS:
        found = document.get("baseline")
        raise BaselineError(
            f"{path}: not a rowcompat baseline (found {found!r}, expected {FORMAT!r})"
        )
    outcomes = document.get("outcomes")
    if not isinstance(outcomes, dict):
        raise BaselineError(f"{path}: the baseline has no outcomes object")
    for key, classification in outcomes.items():
        if not isinstance(key, str) or classification not in CLASSIFICATIONS:
            raise BaselineError(f"{path}: the baseline has an invalid outcome entry {key!r}")
    schema = document.get("schema")
    if not isinstance(schema, dict) or not schema.get("from") or not schema.get("to"):
        raise BaselineError(f"{path}: the baseline does not identify its schema pair")
    _identity_from(document.get("identity"))
    return document


def compare(
    baseline: dict[str, Any],
    result: ScanResult,
    *,
    identity: Identity,
    from_schema: Any,
    to_schema: Any,
    max_examples: int = 3,
) -> dict[str, Any]:
    """Compare this run against a baseline, or refuse to.

    The refusal cases are the point: two runs over different schemas or
    different record identities produce a comparison that looks meaningful and
    is not. They raise :class:`BaselineError` rather than reporting zeros.
    """
    recorded_identity = _identity_from(baseline.get("identity"))
    if recorded_identity != identity:
        raise BaselineError(
            "the baseline was recorded with a different record identity "
            f"({recorded_identity.describe()}, this run uses {identity.describe()}); "
            "re-record it with --write-baseline"
        )

    recorded_schema = baseline["schema"]
    current = {
        "from": schema_fingerprint(from_schema),
        "to": schema_fingerprint(to_schema),
    }
    for side in ("from", "to"):
        if recorded_schema[side] != current[side]:
            raise BaselineError(
                f"the baseline was recorded for a different {side} schema "
                f"({_short(recorded_schema[side])} recorded, {_short(current[side])} now); "
                "a dataset outcome is not comparable across schemas, so record a new baseline"
            )

    if not result.outcomes:
        raise BaselineError("this scan did not collect record outcomes, so it cannot be compared")

    recorded: dict[str, str] = baseline["outcomes"]
    current_map: dict[str, str] = {}
    unkeyed = 0
    lines: dict[str, int] = {}
    for outcome in result.outcomes:
        key = _outcome_key(outcome, identity)
        if key is None:
            unkeyed += 1
            continue
        current_map[key] = outcome.classification
        lines[key] = outcome.line

    new_breaks: list[dict[str, Any]] = []
    fixed: list[dict[str, Any]] = []
    still_breaking = 0
    added = 0
    gone = 0
    unchanged = 0
    for key, classification in current_map.items():
        previous = recorded.get(key)
        if previous is None:
            added += 1
            if classification == VALID_OLD_ONLY:
                new_breaks.append(_entry(key, lines.get(key), classification))
            continue
        if previous == classification:
            unchanged += 1
        if classification == VALID_OLD_ONLY:
            if previous == VALID_OLD_ONLY:
                still_breaking += 1
            else:
                new_breaks.append(_entry(key, lines.get(key), classification))
        elif previous == VALID_OLD_ONLY:
            fixed.append(_entry(key, lines.get(key), classification))
    for key in recorded:
        if key not in current_map:
            gone += 1

    new_breaks.sort(key=lambda item: (item["line"] or 0, item["key"]))
    fixed.sort(key=lambda item: (item["line"] or 0, item["key"]))
    return {
        "comparable": True,
        "identity": identity.as_dict(),
        "schema": current,
        "baseline": {
            "records": (baseline.get("records") or {}).get("read"),
            "breaking": (baseline.get("records") or {}).get("breaking"),
        },
        "current": {"records": result.total_records, "breaking": result.breaking},
        "counts": {
            "new_breaks": len(new_breaks),
            "fixed_breaks": len(fixed),
            "still_breaking": still_breaking,
            "added": added,
            "gone": gone,
            "unkeyed": unkeyed,
            "unchanged": unchanged,
        },
        "new_break_examples": new_breaks[: max(0, max_examples)],
        "fixed_break_examples": fixed[: max(0, max_examples)],
        "verdict": "regression" if new_breaks else "no-regression",
    }


def _short(fingerprint: str) -> str:
    return fingerprint.split(":", 1)[-1][:12]


def _entry(key: str, line: int | None, classification: str) -> dict[str, Any]:
    entry: dict[str, Any] = {"key": key, "classification": classification}
    identifier = key_value(key)
    if identifier is not None:
        entry["id"] = identifier
    if line is not None:
        entry["line"] = line
    return entry


def _describe_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{name}={counts[name]}" for name in CLASSIFICATIONS)


_ = (VALID_BOTH, VALID_NEW_ONLY, canonical_text, _describe_counts)
