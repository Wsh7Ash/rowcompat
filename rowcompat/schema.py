"""A documented subset of JSON Schema, used to answer one question reliably.

The subset exists so that every keyword rowcompat accepts is actually
evaluated. Unknown keywords are a schema error instead of being ignored,
because a silently ignored constraint would produce a false "safe to ship"
verdict. The accepted keywords are listed in ``SUPPORTED_KEYWORDS`` and
explained in ``docs/SCHEMA_SUBSET.md``.
"""

from __future__ import annotations

import copy
import datetime as dt
import ipaddress
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

TYPES = frozenset({"object", "array", "string", "number", "integer", "boolean", "null"})

ASSERTION_KEYWORDS = frozenset(
    {
        "type",
        "properties",
        "required",
        "additionalProperties",
        "enum",
        "const",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "items",
        "minItems",
        "maxItems",
        "uniqueItems",
        "minProperties",
        "maxProperties",
        "anyOf",
        "allOf",
        "oneOf",
        "not",
        "$ref",
    }
)

ANNOTATION_KEYWORDS = frozenset(
    {
        "$schema",
        "$id",
        "$comment",
        "title",
        "description",
        "examples",
        "default",
        "deprecated",
        "readOnly",
        "writeOnly",
        "$defs",
        "definitions",
    }
)

SUPPORTED_KEYWORDS = ASSERTION_KEYWORDS | ANNOTATION_KEYWORDS

KNOWN_FORMATS = frozenset({"date", "date-time", "email", "uri", "uuid", "ipv4", "ipv6"})

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+$")


class SchemaError(ValueError):
    """The schema document is outside the supported subset or malformed."""


@dataclass(frozen=True)
class Violation:
    """One failed assertion for one instance."""

    keyword: str
    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"keyword": self.keyword, "path": self.path, "message": self.message}


def json_equal(left: Any, right: Any) -> bool:
    """Equality with JSON value semantics: ``true`` is not ``1``."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return float(left) == float(right)
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return False
        return all(json_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        if len(left) != len(right):
            return False
        return all(json_equal(a, b) for a, b in zip(left, right))
    return left == right


def _is_type(instance: Any, name: str) -> bool:
    if name == "object":
        return isinstance(instance, dict)
    if name == "array":
        return isinstance(instance, list)
    if name == "string":
        return isinstance(instance, str)
    if name == "boolean":
        return isinstance(instance, bool)
    if name == "null":
        return instance is None
    if name == "number":
        return isinstance(instance, (int, float)) and not isinstance(instance, bool)
    if name == "integer":
        if isinstance(instance, bool):
            return False
        if isinstance(instance, int):
            return True
        return isinstance(instance, float) and instance.is_integer()
    raise SchemaError(f"unknown type name: {name!r}")


def _format_ok(value: str, name: str) -> bool:
    if name == "date":
        if not _DATE_RE.match(value):
            return False
        try:
            dt.date.fromisoformat(value)
        except ValueError:
            return False
        return True
    if name == "date-time":
        text = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            return False
        return parsed.tzinfo is not None
    if name == "email":
        return bool(_EMAIL_RE.match(value))
    if name == "uri":
        try:
            parts = urlsplit(value)
        except ValueError:
            return False
        return bool(parts.scheme)
    if name == "uuid":
        return bool(_UUID_RE.match(value))
    if name == "ipv4":
        try:
            ipaddress.IPv4Address(value)
        except ValueError:
            return False
        return True
    if name == "ipv6":
        try:
            ipaddress.IPv6Address(value)
        except ValueError:
            return False
        return True
    raise SchemaError(f"unknown format: {name!r}")


def _resolve_pointer(root: Any, ref: str) -> Any:
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise SchemaError(
            "only local JSON pointers are supported ($ref must start with '#/'), got "
            f"{ref!r}"
        )
    node = root
    for raw in ref[2:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            raise SchemaError(f"unresolvable $ref: {ref!r}")
    return node


def check_schema(document: Any, root: Any | None = None) -> None:
    """Raise ``SchemaError`` if ``document`` is outside the supported subset."""
    if root is None:
        root = document
    if isinstance(document, bool):
        return
    if not isinstance(document, dict):
        raise SchemaError(f"schema must be an object or a boolean, got {type(document).__name__}")

    unknown = sorted(set(document) - SUPPORTED_KEYWORDS)
    if unknown:
        raise SchemaError(
            "unsupported keyword(s) "
            + ", ".join(repr(name) for name in unknown)
            + "; see docs/SCHEMA_SUBSET.md for what rowcompat evaluates"
        )

    if "type" in document:
        declared = document["type"]
        if isinstance(declared, str):
            names = [declared]
        elif isinstance(declared, list) and declared:
            names = declared
        else:
            raise SchemaError("'type' must be a type name or a non-empty list of type names")
        for name in names:
            if not isinstance(name, str) or name not in TYPES:
                raise SchemaError(f"unknown type name: {name!r}")

    if "properties" in document:
        properties = document["properties"]
        if not isinstance(properties, dict):
            raise SchemaError("'properties' must be an object")
        for name, subschema in properties.items():
            if not isinstance(name, str):
                raise SchemaError("property names must be strings")
            check_schema(subschema, root)

    if "additionalProperties" in document:
        check_schema(document["additionalProperties"], root)

    if "required" in document:
        required = document["required"]
        if not isinstance(required, list) or not all(isinstance(item, str) for item in required):
            raise SchemaError("'required' must be a list of strings")

    if "enum" in document:
        enum = document["enum"]
        if not isinstance(enum, list) or not enum:
            raise SchemaError("'enum' must be a non-empty list")

    for keyword in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        if keyword in document and (
            isinstance(document[keyword], bool) or not isinstance(document[keyword], (int, float))
        ):
            raise SchemaError(f"{keyword!r} must be a number")

    if "multipleOf" in document:
        value = document["multipleOf"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise SchemaError("'multipleOf' must be a positive number")

    for keyword in (
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minProperties",
        "maxProperties",
    ):
        if keyword in document:
            value = document[keyword]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise SchemaError(f"{keyword!r} must be a non-negative integer")

    if "pattern" in document:
        pattern = document["pattern"]
        if not isinstance(pattern, str):
            raise SchemaError("'pattern' must be a string")
        try:
            re.compile(pattern)
        except re.error as error:
            raise SchemaError(f"invalid 'pattern': {error}") from error

    if "format" in document:
        name = document["format"]
        if not isinstance(name, str) or name not in KNOWN_FORMATS:
            raise SchemaError(
                f"unknown 'format' {name!r}; supported formats: "
                + ", ".join(sorted(KNOWN_FORMATS))
            )

    if "items" in document:
        check_schema(document["items"], root)

    if "uniqueItems" in document and not isinstance(document["uniqueItems"], bool):
        raise SchemaError("'uniqueItems' must be a boolean")

    for keyword in ("anyOf", "allOf", "oneOf"):
        if keyword in document:
            subschemas = document[keyword]
            if not isinstance(subschemas, list) or not subschemas:
                raise SchemaError(f"{keyword!r} must be a non-empty list of schemas")
            for subschema in subschemas:
                check_schema(subschema, root)

    if "not" in document:
        check_schema(document["not"], root)

    if "$ref" in document:
        target = _resolve_pointer(root, document["$ref"])
        if not isinstance(target, (dict, bool)):
            raise SchemaError(f"$ref does not point at a schema: {document['$ref']!r}")

    for container in ("$defs", "definitions"):
        if container in document:
            entries = document[container]
            if not isinstance(entries, dict):
                raise SchemaError(f"{container!r} must be an object")
            for subschema in entries.values():
                check_schema(subschema, root)


class Validator:
    """Evaluate instances against one schema in the supported subset."""

    def __init__(self, schema: Any):
        check_schema(schema)
        self.root = schema

    def validate(self, instance: Any) -> list[Violation]:
        violations: list[Violation] = []
        self._apply(self.root, instance, "$", violations, frozenset())
        violations.sort(key=lambda item: (item.path, item.keyword, item.message))
        return violations

    def is_valid(self, instance: Any) -> bool:
        return not self.validate(instance)

    # -- internals ---------------------------------------------------------

    def _apply(
        self,
        schema: Any,
        instance: Any,
        path: str,
        out: list[Violation],
        active: frozenset[tuple[int, str]],
    ) -> None:
        if schema is True:
            return
        if schema is False:
            out.append(Violation("false", path, "schema is false and accepts no value"))
            return
        if not isinstance(schema, dict):
            raise SchemaError(f"invalid subschema at {path}")

        marker = (id(schema), path)
        if marker in active:
            raise SchemaError(
                f"cyclic $ref encountered at {path}; recursive schemas are outside the subset"
            )
        active = active | {marker}

        if "$ref" in schema:
            target = _resolve_pointer(self.root, schema["$ref"])
            self._apply(target, instance, path, out, active)

        if "type" in schema:
            declared = schema["type"]
            names = [declared] if isinstance(declared, str) else declared
            if not any(_is_type(instance, name) for name in names):
                expected = " or ".join(names)
                out.append(
                    Violation("type", path, f"expected {expected}, got {_type_name(instance)}")
                )

        if "enum" in schema and not any(json_equal(instance, allowed) for allowed in schema["enum"]):
            out.append(Violation("enum", path, "value is not one of the allowed values"))

        if "const" in schema and not json_equal(instance, schema["const"]):
            out.append(Violation("const", path, "value does not equal the required constant"))

        if isinstance(instance, str):
            self._apply_string(schema, instance, path, out)
        if isinstance(instance, (int, float)) and not isinstance(instance, bool):
            self._apply_number(schema, instance, path, out)
        if isinstance(instance, dict):
            self._apply_object(schema, instance, path, out, active)
        if isinstance(instance, list):
            self._apply_array(schema, instance, path, out, active)

        for keyword in ("allOf", "anyOf", "oneOf"):
            if keyword in schema:
                self._apply_combinator(keyword, schema[keyword], instance, path, out, active)

        if "not" in schema and self._sub_valid(schema["not"], instance, path, active):
            out.append(Violation("not", path, "value matches a schema it must not match"))

    def _apply_string(self, schema: dict, instance: str, path: str, out: list[Violation]) -> None:
        if "minLength" in schema and len(instance) < schema["minLength"]:
            out.append(
                Violation(
                    "minLength", path, f"string is shorter than {schema['minLength']} characters"
                )
            )
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            out.append(
                Violation(
                    "maxLength", path, f"string is longer than {schema['maxLength']} characters"
                )
            )
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            out.append(Violation("pattern", path, "string does not match the required pattern"))
        if "format" in schema and not _format_ok(instance, schema["format"]):
            out.append(Violation("format", path, f"string is not a valid {schema['format']}"))

    def _apply_number(self, schema: dict, instance: float, path: str, out: list[Violation]) -> None:
        if "minimum" in schema and instance < schema["minimum"]:
            out.append(Violation("minimum", path, f"number is below {schema['minimum']}"))
        if "maximum" in schema and instance > schema["maximum"]:
            out.append(Violation("maximum", path, f"number is above {schema['maximum']}"))
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            out.append(
                Violation(
                    "exclusiveMinimum", path, f"number is not above {schema['exclusiveMinimum']}"
                )
            )
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            out.append(
                Violation(
                    "exclusiveMaximum", path, f"number is not below {schema['exclusiveMaximum']}"
                )
            )
        if "multipleOf" in schema:
            divisor = schema["multipleOf"]
            quotient = instance / divisor
            if abs(quotient - round(quotient)) > 1e-9:
                out.append(Violation("multipleOf", path, f"number is not a multiple of {divisor}"))

    def _apply_object(
        self,
        schema: dict,
        instance: dict,
        path: str,
        out: list[Violation],
        active: frozenset[tuple[int, str]],
    ) -> None:
        if "minProperties" in schema and len(instance) < schema["minProperties"]:
            out.append(
                Violation("minProperties", path, "object has fewer properties than required")
            )
        if "maxProperties" in schema and len(instance) > schema["maxProperties"]:
            out.append(
                Violation("maxProperties", path, "object has more properties than allowed")
            )

        required = schema.get("required", [])
        for name in required:
            if name not in instance:
                out.append(Violation("required", f"{path}.{name}", "required property is missing"))

        properties = schema.get("properties", {})
        for name, subschema in properties.items():
            if name in instance:
                self._apply(subschema, instance[name], f"{path}.{name}", out, active)

        additional = schema.get("additionalProperties", True)
        extras = [name for name in instance if name not in properties]
        if additional is False:
            for name in extras:
                out.append(
                    Violation(
                        "additionalProperties",
                        f"{path}.{name}",
                        "property is not allowed by the schema",
                    )
                )
        elif isinstance(additional, dict):
            for name in extras:
                self._apply(additional, instance[name], f"{path}.{name}", out, active)

    def _apply_array(
        self,
        schema: dict,
        instance: list,
        path: str,
        out: list[Violation],
        active: frozenset[tuple[int, str]],
    ) -> None:
        if "minItems" in schema and len(instance) < schema["minItems"]:
            out.append(Violation("minItems", path, "array has fewer items than required"))
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            out.append(Violation("maxItems", path, "array has more items than allowed"))
        if schema.get("uniqueItems") is True:
            for index, item in enumerate(instance):
                if any(json_equal(item, earlier) for earlier in instance[:index]):
                    out.append(
                        Violation("uniqueItems", f"{path}[{index}]", "array items are not unique")
                    )
        if "items" in schema:
            for index, item in enumerate(instance):
                self._apply(schema["items"], item, f"{path}[{index}]", out, active)

    def _apply_combinator(
        self,
        keyword: str,
        subschemas: list,
        instance: Any,
        path: str,
        out: list[Violation],
        active: frozenset[tuple[int, str]],
    ) -> None:
        results = [self._sub_valid(subschema, instance, path, active) for subschema in subschemas]
        if keyword == "allOf":
            for index, ok in enumerate(results):
                if not ok:
                    out.append(
                        Violation("allOf", path, f"value fails allOf branch {index + 1}")
                    )
        elif keyword == "anyOf" and not any(results):
            out.append(Violation("anyOf", path, "value matches none of the anyOf branches"))
        elif keyword == "oneOf":
            matches = sum(1 for ok in results if ok)
            if matches != 1:
                out.append(
                    Violation(
                        "oneOf", path, f"value must match exactly one oneOf branch, matched {matches}"
                    )
                )

    def _sub_valid(
        self, schema: Any, instance: Any, path: str, active: frozenset[tuple[int, str]]
    ) -> bool:
        scratch: list[Violation] = []
        self._apply(schema, instance, path, scratch, active)
        return not scratch


def _type_name(instance: Any) -> str:
    if instance is None:
        return "null"
    if isinstance(instance, bool):
        return "boolean"
    if isinstance(instance, int):
        return "integer"
    if isinstance(instance, float):
        return "number"
    if isinstance(instance, str):
        return "string"
    if isinstance(instance, list):
        return "array"
    if isinstance(instance, dict):
        return "object"
    return type(instance).__name__


def inline_refs(schema: Any) -> Any:
    """Return a copy of ``schema`` with every local ``$ref`` inlined.

    Recursive references are refused: the analysis needs a finite schema tree.
    Sibling keywords next to ``$ref`` are merged onto the resolved target, as
    draft 2020-12 requires them to be applied together.
    """
    return _inline(schema, schema, ())


def expand_refs(node: Any, root: Any) -> Any:
    """Return ``node`` with its local ``$ref`` expanded against ``root``.

    The same machinery as :func:`inline_refs`, exposed for a caller that holds
    one subschema and the document it must be resolved against.
    """
    return _inline(node, root, ())


def _inline(node: Any, root: Any, seen: tuple[str, ...]) -> Any:
    if isinstance(node, bool):
        return node
    if not isinstance(node, dict):
        raise SchemaError("invalid subschema during $ref inlining")
    if "$ref" in node:
        ref = node["$ref"]
        if ref in seen:
            raise SchemaError(
                f"recursive $ref {ref!r} cannot be inlined; recursive schemas are outside the subset"
            )
        target = _resolve_pointer(root, ref)
        merged = copy.deepcopy(target)
        if isinstance(merged, bool):
            if len(node) == 1:
                return merged
            raise SchemaError(f"$ref {ref!r} resolves to a boolean schema with sibling keywords")
        for keyword, value in node.items():
            if keyword != "$ref":
                merged[keyword] = copy.deepcopy(value)
        return _inline(merged, root, seen + (ref,))

    # Only schema positions are recursed into. Keywords such as "enum" or
    # "const" hold data, not schemas, and must be copied verbatim.
    inlined: dict[str, Any] = {}
    for keyword, value in node.items():
        if keyword == "properties":
            inlined[keyword] = {
                name: _inline(subschema, root, seen) for name, subschema in value.items()
            }
        elif keyword in {"additionalProperties", "items", "not"}:
            inlined[keyword] = (
                _inline(value, root, seen) if isinstance(value, (dict, bool)) else value
            )
        elif keyword in {"anyOf", "allOf", "oneOf"}:
            inlined[keyword] = [_inline(subschema, root, seen) for subschema in value]
        elif keyword in {"$defs", "definitions"}:
            inlined[keyword] = copy.deepcopy(value)
        else:
            inlined[keyword] = copy.deepcopy(value)
    return inlined


def load_schema_text(text: str, source: str = "<schema>") -> Any:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise SchemaError(f"{source}: not valid JSON: {error}") from error
    check_schema(document)
    return document


def iter_violation_paths(violations: Iterable[Violation]) -> list[str]:
    return [violation.path for violation in violations]
