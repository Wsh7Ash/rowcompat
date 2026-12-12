"""Emit the proposed schema in the shape its author wrote it.

The analysis inlines every ``$ref``, because attribution re-validates a record
against a modified schema and a shared definition cannot be modified at one use
site without changing every other one. Inlining is right for the analysis and
wrong for the artifact: an owner merges the proposal into an existing schema
tree that keeps its definitions, and a tree flattened into one object cannot be
merged into one that does not.

So this module does the reverse of inlining, in the two directions that are
faithful:

* a use site the proposal left alone becomes ``{"$ref": "..."}`` again, with any
  keywords that were written beside the reference restored beside it;
* when every use of a definition was relaxed to the same constraint, the
  definition itself is rewritten to that constraint and every use stays a
  ``$ref`` — which is what a person editing the tree would do.

A definition used twice cannot be relaxed at one use only: a ``$ref`` plus a
relaxed keyword beside it is the *intersection* of the two, not a replacement,
so that use stays expanded and is counted as left inline. Every document this
module returns is verified by expanding it again and comparing the result with
the proposal, so ``preserved`` is a measurement rather than a claim. When the
check fails the flat proposal is returned and the reason is stated.
"""

from __future__ import annotations

import copy
import json
from typing import Any

from rowcompat.keys import canonical_text
from rowcompat.schema import SchemaError, expand_refs, json_equal

SCHEMA_FORMS = ("inline", "preserve")
DEF_CONTAINERS = ("$defs", "definitions")

Token = tuple[str, Any]


def preserve(proposal: Any, original: Any) -> tuple[Any, dict[str, Any]]:
    """Rebuild the proposal with the definitions and references of ``original``.

    Returns the document and a record of what happened, so a caller never has
    to assume that preservation succeeded.
    """
    found = _definitions(original)
    info: dict[str, Any] = {
        "mode": "preserve",
        "preserved": False,
        "reason": None,
        "definitions": sum(len(entries) for _, entries, _ in found),
        "references": 0,
        "rewritten": 0,
        "left_inline": 0,
    }
    if not found:
        info["reason"] = "the new schema declares no $defs or definitions"
        return proposal, info

    flat = _without_definitions(proposal)
    if not isinstance(flat, dict):
        info["reason"] = "the proposal is not an object schema, so a $ref cannot be restored"
        return proposal, info

    sites = _sites(original, original, [], [])
    if not sites:
        info["reason"] = "the new schema contains no $ref to restore"
        return proposal, info

    document: Any = copy.deepcopy(flat)
    placed: dict[str, str] = {}
    for _, _, pointers in found:
        placed.update(pointers)
    rewritten: dict[str, Any] = {}
    for pointer, group in _grouped(sites).items():
        currents = [_get(document, tokens) for tokens, _, _, _ in group]
        unchanged = [json_equal(current, site[2]) for current, site in zip(currents, group)]
        common = _common(currents)
        name = placed.get(pointer)
        if name is not None and not any(unchanged) and common is not None:
            # Every use was relaxed to the same constraint, so the definition
            # can carry it and each use stays a reference.
            if not json_equal(common, _definition_value(found, name)):
                info["rewritten"] += 1
            rewritten[name] = common
            for tokens, _, _, _ in group:
                document = _set(document, tokens, {"$ref": pointer})
                info["references"] += 1
            continue
        for (tokens, _, _, written), current, same in zip(group, currents, unchanged):
            if isinstance(current, dict) and same:
                # The use was not relaxed, so the written form is restored
                # exactly, including any keyword beside the reference.
                siblings = {key: value for key, value in written.items() if key != "$ref"}
                replacement: dict[str, Any] = {"$ref": pointer}
                replacement.update(copy.deepcopy(siblings))
                document = _set(document, tokens, replacement)
                info["references"] += 1
            else:
                info["left_inline"] += 1

    if not isinstance(document, dict):  # pragma: no cover - guarded above
        info["reason"] = "the proposal is not an object schema, so a $ref cannot be restored"
        return proposal, info

    for container, entries, _ in found:
        document[container] = {
            name: copy.deepcopy(rewritten.get(name, value))
            for name, value in entries.items()
        }

    try:
        expanded_document = expand_refs(document, document)
    except SchemaError as error:
        info["reason"] = f"the preserved document could not be expanded: {error}"
        return proposal, info
    if canonical_text(_without_definitions(expanded_document)) != canonical_text(flat):
        info["reason"] = "the preserved document does not expand to the proposal"
        return proposal, info

    info["preserved"] = True
    return document, info


def describe(info: dict[str, Any]) -> str:
    """One line a report can print about how the document was shaped."""
    if info["mode"] != "preserve":
        return "flat (every $ref expanded)"
    if not info["preserved"]:
        return f"flat ({info['reason']})"
    parts = [
        _plural(info["definitions"], "definition"),
        _plural(info["references"], "reference"),
    ]
    if info["rewritten"]:
        parts.append(f"{info['rewritten']} rewritten")
    if info["left_inline"]:
        parts.append(f"{info['left_inline']} left inline")
    return "preserved: " + ", ".join(parts)


def render_document(document: Any) -> str:
    """Stable text for a schema document, so two builds can be compared."""
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _definitions(schema: Any) -> list[tuple[str, dict, dict[str, str]]]:
    """Each definitions container, its entries, and a pointer-to-name map."""
    found: list[tuple[str, dict, dict[str, str]]] = []
    if isinstance(schema, dict):
        for container in DEF_CONTAINERS:
            entries = schema.get(container)
            if isinstance(entries, dict) and entries:
                pointers = {
                    f"#/{container}/{_escape(name)}": name for name in entries
                }
                found.append((container, entries, pointers))
    return found


def _escape(name: str) -> str:
    return name.replace("~", "~0").replace("/", "~1")


def _without_definitions(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return schema
    if not any(container in schema for container in DEF_CONTAINERS):
        return schema
    return {key: value for key, value in schema.items() if key not in DEF_CONTAINERS}


def _sites(node: Any, root: Any, tokens: list[Token], out: list) -> list:
    """Every ``$ref`` in the literal document, with the node it expands to.

    The walk follows the written document rather than the expanded tree: a
    ``$ref`` inside a referenced definition is left where it is, because it is
    already written once.
    """
    if not isinstance(node, dict):
        return out
    if "$ref" in node:
        try:
            expanded = expand_refs(node, root)
        except SchemaError:
            return out
        out.append((list(tokens), node["$ref"], expanded, copy.deepcopy(node)))
        return out
    for keyword, value in node.items():
        if keyword in DEF_CONTAINERS:
            continue
        if keyword == "properties" and isinstance(value, dict):
            for name, subschema in value.items():
                _sites(subschema, root, tokens + [("key", keyword), ("key", name)], out)
        elif keyword in {"items", "additionalProperties", "not"}:
            _sites(value, root, tokens + [("key", keyword)], out)
        elif keyword in {"anyOf", "allOf", "oneOf"} and isinstance(value, list):
            for index, subschema in enumerate(value):
                _sites(
                    subschema, root, tokens + [("key", keyword), ("index", index)], out
                )
    return out


def _grouped(sites: list) -> dict[str, list]:
    grouped: dict[str, list] = {}
    for site in sites:
        grouped.setdefault(site[1], []).append(site)
    return grouped


def _common(values: list) -> Any | None:
    """The one value all ``values`` share, or ``None`` if they differ."""
    if not values or any(not isinstance(value, dict) for value in values):
        return None
    first = values[0]
    if all(json_equal(first, other) for other in values[1:]):
        return copy.deepcopy(first)
    return None


def _definition_value(found: list, name: str) -> Any:
    for _, entries, pointers in found:
        if name in pointers.values():
            return entries[name]
    return None


def _get(document: Any, tokens: list[Token]) -> Any:
    node = document
    for kind, value in tokens:
        if kind == "index":
            if not isinstance(node, list) or value >= len(node):
                return None
            node = node[value]
        else:
            if not isinstance(node, dict) or value not in node:
                return None
            node = node[value]
    return node


def _set(document: Any, tokens: list[Token], value: Any) -> Any:
    if not tokens:
        return value
    parent = _get(document, tokens[:-1])
    kind, key = tokens[-1]
    if kind == "index":
        if not isinstance(parent, list) or key >= len(parent):
            raise SchemaError("preserved path does not resolve to a list")
    elif not isinstance(parent, dict):
        raise SchemaError("preserved path does not resolve to an object")
    parent[key] = value
    return document
