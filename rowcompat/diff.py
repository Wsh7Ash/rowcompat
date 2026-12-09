"""Structural diff between two schemas, with a revert instruction per change.

Every change carries the edit that would undo it. That is what makes causal
attribution possible: to test whether change C caused a record to fail, the
record is re-validated against the new schema with only C reverted.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from rowcompat.schema import SchemaError, check_schema, inline_refs, json_equal

TIGHTENING = "tightening"
RELAXING = "relaxing"
UNKNOWN = "unknown"
NEUTRAL = "neutral"

# Kinds whose direction cannot be ordered by inclusion (a new regex is neither
# strictly tighter nor looser than the old one), so they are attributed but
# never assumed harmless.
CANDIDATE_DIRECTIONS = frozenset({TIGHTENING, UNKNOWN})

_NUMERIC_MIN = ("minimum", "exclusiveMinimum")
_NUMERIC_MAX = ("maximum", "exclusiveMaximum")
_LENGTH_MIN = ("minLength", "minItems", "minProperties")
_LENGTH_MAX = ("maxLength", "maxItems", "maxProperties")


@dataclass(frozen=True)
class Change:
    """One difference, with the edit that reverts it."""

    cid: str
    path: str
    kind: str
    direction: str
    detail: str
    revert: tuple | None

    @property
    def is_candidate(self) -> bool:
        return self.direction in CANDIDATE_DIRECTIONS and self.revert is not None

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.cid,
            "path": self.path,
            "kind": self.kind,
            "direction": self.direction,
            "detail": self.detail,
        }


def _tokens_text(tokens: tuple[str, ...]) -> str:
    text = ""
    for token in tokens:
        if token.startswith("[") and token.endswith("]"):
            text += token
        else:
            text += ("." if text else "") + token
    return text or "<root>"


def _render_path(tokens: tuple[str, ...]) -> str:
    return _tokens_text(tokens)


def _parent(document: Any, tokens: tuple[str, ...], want: type = dict) -> Any:
    """Walk to ``tokens``, creating missing containers of the wanted type.

    A revert has to work even when an earlier revert removed the container it
    targets (for example restoring one enum value after the whole ``enum`` was
    dropped). Creating the container is the only behaviour that keeps every
    revert applicable.
    """
    node = document
    for token in tokens:
        if isinstance(node, list):
            node = node[int(token.strip("[]"))]
            continue
        if not isinstance(node, dict):
            raise SchemaError("revert path does not resolve to a container")
        if token not in node:
            node[token] = [] if token == tokens[-1] and want is list else {}
        node = node[token]
    if want is list and not isinstance(node, list):
        raise SchemaError("revert expected a list container")
    if want is dict and not isinstance(node, dict):
        raise SchemaError("revert expected an object container")
    return node


def apply_revert(document: Any, change: Change) -> Any:
    """Return a deep copy of ``document`` with ``change`` undone."""
    if change.revert is None:
        raise SchemaError(f"change {change.cid} is not revertable")
    result = copy.deepcopy(document)
    operation = change.revert[0]

    if operation == "set":
        _, tokens, value = change.revert
        target = _parent(result, tokens[:-1])
        target[tokens[-1]] = copy.deepcopy(value)
    elif operation == "delete":
        _, tokens = change.revert
        target = _parent(result, tokens[:-1])
        target.pop(tokens[-1], None)
    elif operation == "list_add":
        _, tokens, value = change.revert
        target = _parent(result, tokens, list)
        if value not in target:
            target.append(copy.deepcopy(value))
    elif operation == "list_remove":
        _, tokens, value = change.revert
        target = _parent(result, tokens, list)
        result_list = [item for item in target if item != value]
        target[:] = result_list
    elif operation == "dict_set":
        _, tokens, key, value = change.revert
        target = _parent(result, tokens)
        target[key] = copy.deepcopy(value)
    elif operation == "dict_remove":
        _, tokens, key = change.revert
        target = _parent(result, tokens)
        target.pop(key, None)
    elif operation == "replace_root":
        _, value = change.revert
        result = copy.deepcopy(value)
    else:  # pragma: no cover - defensive
        raise SchemaError(f"unknown revert operation {operation!r}")
    return result


class _Differ:
    def __init__(self) -> None:
        self.changes: list[Change] = []

    def emit(
        self,
        tokens: tuple[str, ...],
        kind: str,
        direction: str,
        detail: str,
        revert: tuple | None,
    ) -> None:
        self.changes.append(
            Change(
                cid="",
                path=_render_path(tokens),
                kind=kind,
                direction=direction,
                detail=detail,
                revert=revert,
            )
        )

    def walk(self, old: Any, new: Any, tokens: tuple[str, ...]) -> None:
        if old is True and new is True:
            return
        if old is False and new is False:
            return
        if old is True and new is False:
            revert = ("replace_root", False) if not tokens else ("set", tokens, False)
            self.emit(
                tokens,
                "schema-false",
                TIGHTENING,
                "schema now rejects every value",
                revert,
            )
            return
        if old is False and new is True:
            self.emit(tokens, "schema-true", RELAXING, "schema now accepts every value", None)
            return
        if isinstance(old, bool) or isinstance(new, bool):
            direction = TIGHTENING if new is False else RELAXING
            self.emit(
                tokens,
                "schema-replaced",
                direction,
                "schema replaced by a boolean schema",
                ("set", tokens, old) if tokens else ("replace_root", old),
            )
            return
        if not isinstance(old, dict) or not isinstance(new, dict):
            self.emit(tokens, "schema-replaced", UNKNOWN, "schema node replaced", None)
            return

        for keyword in sorted(set(old) | set(new)):
            if keyword in {"$defs", "definitions", "$schema", "$id", "$comment",
                           "title", "description", "examples", "default",
                           "deprecated", "readOnly", "writeOnly", "$ref"}:
                continue
            self.walk_keyword(old, new, tokens, keyword)

    def walk_keyword(
        self, old: dict, new: dict, tokens: tuple[str, ...], keyword: str
    ) -> None:
        present_old, present_new = keyword in old, keyword in new
        if keyword == "properties":
            self.walk_properties(
                old.get("properties", {}), new.get("properties", {}), tokens, new
            )
            return
        if keyword == "required":
            self.walk_required(old.get("required", []), new.get("required", []), tokens)
            return
        if keyword == "enum":
            self.walk_enum(old.get("enum"), new.get("enum"), tokens)
            return
        if keyword == "items":
            if present_old and present_new:
                self.walk(old["items"], new["items"], tokens + ("items",))
            elif present_new:
                self.emit(
                    tokens + ("items",),
                    "items-added",
                    TIGHTENING,
                    "array items are now constrained",
                    ("delete", tokens + ("items",)),
                )
            elif present_old:
                self.emit(
                    tokens + ("items",),
                    "items-removed",
                    RELAXING,
                    "array item constraints removed",
                    None,
                )
            return

        old_value = old.get(keyword)
        new_value = new.get(keyword)

        if not present_new:
            self.emit(
                tokens + (keyword,),
                f"{keyword}-removed",
                RELAXING,
                f"{keyword} constraint removed",
                None,
            )
            return

        if not present_old:
            kind, direction = self._added_kind(keyword)
            self.emit(
                tokens + (keyword,),
                kind,
                direction,
                f"{keyword} constraint added: {_short(new_value)}",
                ("delete", tokens + (keyword,)),
            )
            return

        if old_value == new_value:
            return

        kind, direction = self._changed_kind(keyword, old_value, new_value)
        self.emit(
            tokens + (keyword,),
            kind,
            direction,
            f"{keyword}: {_short(old_value)} -> {_short(new_value)}",
            ("set", tokens + (keyword,), old_value),
        )

    def _added_kind(self, keyword: str) -> tuple[str, str]:
        if keyword in _NUMERIC_MIN or keyword in _LENGTH_MIN:
            return (f"{keyword}-added", TIGHTENING)
        if keyword in _NUMERIC_MAX or keyword in _LENGTH_MAX:
            return (f"{keyword}-added", TIGHTENING)
        if keyword == "additionalProperties":
            return ("additional-properties-tightened", TIGHTENING)
        if keyword == "uniqueItems":
            return ("unique-items-added", TIGHTENING)
        if keyword == "format":
            return ("format-added", TIGHTENING)
        if keyword == "pattern":
            return ("pattern-added", TIGHTENING)
        if keyword == "const":
            return ("const-added", TIGHTENING)
        if keyword in {"allOf", "anyOf", "oneOf", "not"}:
            return (f"{keyword}-added", UNKNOWN)
        if keyword == "multipleOf":
            return ("multiple-of-added", TIGHTENING)
        return (f"{keyword}-added", UNKNOWN)

    def _changed_kind(self, keyword: str, old: Any, new: Any) -> tuple[str, str]:
        if keyword == "type":
            old_types = {old} if isinstance(old, str) else set(old)
            new_types = {new} if isinstance(new, str) else set(new)
            if new_types < old_types:
                return ("type-narrowed", TIGHTENING)
            if new_types > old_types:
                return ("type-widened", RELAXING)
            return ("type-changed", UNKNOWN)
        if keyword in _NUMERIC_MIN or keyword in _LENGTH_MIN:
            return (f"{keyword}-increased", TIGHTENING) if new > old else (f"{keyword}-decreased", RELAXING)
        if keyword in _NUMERIC_MAX or keyword in _LENGTH_MAX:
            return (f"{keyword}-decreased", TIGHTENING) if new < old else (f"{keyword}-increased", RELAXING)
        if keyword == "additionalProperties":
            if new is False:
                return ("additional-properties-tightened", TIGHTENING)
            if old is False:
                return ("additional-properties-relaxed", RELAXING)
            return ("additional-properties-changed", UNKNOWN)
        if keyword == "format":
            return ("format-changed", UNKNOWN)
        if keyword == "pattern":
            return ("pattern-changed", UNKNOWN)
        if keyword == "const":
            return ("const-changed", UNKNOWN)
        if keyword in {"anyOf", "allOf", "oneOf", "not"}:
            return (f"{keyword}-changed", UNKNOWN)
        return (f"{keyword}-changed", UNKNOWN)

    def walk_properties(
        self, old: dict, new: dict, tokens: tuple[str, ...], new_parent: dict
    ) -> None:
        rejects_extras = new_parent.get("additionalProperties", True) is False
        for name in sorted(set(old) | set(new)):
            if name in old and name in new:
                self.walk(old[name], new[name], tokens + ("properties", name))
            elif name in new:
                self.emit(
                    tokens + ("properties", name),
                    "property-added",
                    RELAXING,
                    f"property {name!r} is now described by the schema",
                    ("dict_remove", tokens + ("properties",), name),
                )
            else:
                # Removing the description only rejects data when the schema
                # also refuses undeclared properties.
                direction = TIGHTENING if rejects_extras else NEUTRAL
                self.emit(
                    tokens + ("properties", name),
                    "property-removed",
                    direction,
                    f"property {name!r} is no longer described"
                    + (" and is now rejected" if rejects_extras else ""),
                    ("dict_set", tokens + ("properties",), name, old[name])
                    if rejects_extras
                    else None,
                )

    def walk_required(
        self, old: list, new: list, tokens: tuple[str, ...]
    ) -> None:
        old_set, new_set = set(old), set(new)
        for name in sorted(new_set - old_set):
            self.emit(
                tokens + (f"required[{name}]",),
                "required-added",
                TIGHTENING,
                f"property {name!r} is now required",
                ("list_remove", tokens + ("required",), name),
            )
        for name in sorted(old_set - new_set):
            self.emit(
                tokens + (f"required[{name}]",),
                "required-removed",
                RELAXING,
                f"property {name!r} is no longer required",
                ("list_add", tokens + ("required",), name),
            )

    def walk_enum(self, old: list | None, new: list | None, tokens: tuple[str, ...]) -> None:
        if old is None and new is None:
            return
        if old is None:
            self.emit(
                tokens + ("enum",),
                "enum-added",
                TIGHTENING,
                f"a closed set of {len(new or [])} allowed values is now enforced",
                ("delete", tokens + ("enum",)),
            )
            return
        if new is None:
            self.emit(
                tokens + ("enum",),
                "enum-removed",
                RELAXING,
                "the closed set of allowed values was removed",
                ("set", tokens + ("enum",), old),
            )
            return
        removed = [v for v in old if not any(json_equal(v, other) for other in new)]
        added = [v for v in new if not any(json_equal(v, other) for other in old)]
        for value in removed:
            self.emit(
                tokens + (f"enum[{_short(value)}]",),
                "enum-value-removed",
                TIGHTENING,
                f"allowed value {_short(value)} removed",
                ("list_add", tokens + ("enum",), value),
            )
        for value in added:
            self.emit(
                tokens + (f"enum[{_short(value)}]",),
                "enum-value-added",
                RELAXING,
                f"allowed value {_short(value)} added",
                ("list_remove", tokens + ("enum",), value),
            )


def _short(value: Any, limit: int = 60) -> str:
    import json

    try:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:  # pragma: no cover - schemas are JSON by construction
        text = repr(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def diff_schemas(from_schema: Any, to_schema: Any) -> list[Change]:
    """Return the structural changes from ``from_schema`` to ``to_schema``.

    Both schemas are validated and inlined first. The result is ordered by
    path and then by kind so that ids and reports are deterministic.
    """
    check_schema(from_schema)
    check_schema(to_schema)
    old = inline_refs(from_schema)
    new = inline_refs(to_schema)
    differ = _Differ()
    differ.walk(old, new, ())
    ordered = sorted(differ.changes, key=lambda change: (change.path, change.kind, change.detail))
    return [
        Change(
            cid=f"C{index + 1}",
            path=change.path,
            kind=change.kind,
            direction=change.direction,
            detail=change.detail,
            revert=change.revert,
        )
        for index, change in enumerate(ordered)
    ]


def iter_candidates(changes: list[Change]) -> Iterator[Change]:
    for change in changes:
        if change.is_candidate:
            yield change
