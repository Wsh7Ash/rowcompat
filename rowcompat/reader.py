"""Record readers.

Unreadable rows are data about the dataset, not reasons to abort: they are
counted, reported with their line number, and excluded from the compatibility
counts so a malformed line cannot be mistaken for a schema regression.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from rowcompat.schema import SchemaError

FORMATS = ("auto", "jsonl", "json", "csv")


@dataclass
class RecordSource:
    kind: str
    records: list[tuple[int, dict]] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)

    @property
    def total_lines(self) -> int:
        return len(self.records) + len(self.errors)


class RecordError(ValueError):
    """The dataset itself could not be read."""


def detect_format(text: str, path: str) -> str:
    stripped = text.lstrip()
    if not stripped:
        raise RecordError(f"{path}: the dataset is empty")
    if stripped.startswith("["):
        return "json"
    if stripped.startswith("{"):
        first_line = stripped.splitlines()[0].strip()
        if first_line.endswith("}") and stripped.count("\n") > 1:
            # An object per line: JSON Lines. A pretty-printed single object
            # starts the same way but its first line does not close.
            return "jsonl"
        return "jsonl"
    return "csv"


def read_records(
    text: str,
    *,
    path: str = "<data>",
    fmt: str = "auto",
    schema: Any | None = None,
) -> RecordSource:
    if fmt not in FORMATS:
        raise RecordError(f"unknown format {fmt!r}; choose one of {', '.join(FORMATS)}")
    kind = detect_format(text, path) if fmt == "auto" else fmt
    if kind == "jsonl":
        return _read_jsonl(text, path)
    if kind == "json":
        return _read_json(text, path)
    return _read_csv(text, path, schema)


def _read_jsonl(text: str, path: str) -> RecordSource:
    source = RecordSource("jsonl")
    for number, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError as error:
            source.errors.append(
                {"line": number, "message": f"invalid JSON: {error.msg} (column {error.colno})"}
            )
            continue
        if not isinstance(record, dict):
            source.errors.append(
                {"line": number, "message": f"record is {type(record).__name__}, not an object"}
            )
            continue
        source.records.append((number, record))
    if not source.records and not source.errors:
        raise RecordError(f"{path}: no records found")
    return source


def _read_json(text: str, path: str) -> RecordSource:
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise RecordError(f"{path}: invalid JSON: {error}") from error
    source = RecordSource("json")
    if isinstance(document, dict):
        source.records.append((1, document))
        return source
    if not isinstance(document, list):
        raise RecordError(f"{path}: a JSON dataset must be an array or an object")
    for index, record in enumerate(document, start=1):
        if not isinstance(record, dict):
            source.errors.append(
                {"line": index, "message": f"record is {type(record).__name__}, not an object"}
            )
            continue
        source.records.append((index, record))
    if not source.records and not source.errors:
        raise RecordError(f"{path}: the array is empty")
    return source


def _read_csv(text: str, path: str, schema: Any | None) -> RecordSource:
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise RecordError(f"{path}: CSV has no header row")
    headers = [name.strip() for name in reader.fieldnames]
    if any(not name for name in headers):
        raise RecordError(f"{path}: CSV has an empty column name")
    hints = _column_hints(schema)
    source = RecordSource("csv")
    for number, row in enumerate(reader, start=2):
        record: dict[str, Any] = {}
        for name in reader.fieldnames:
            raw = row.get(name)
            if raw is None or not raw.strip():
                # CSV cannot distinguish an absent cell from an empty string.
                # Omitting the key is the conservative reading: a blank column
                # must not be reported as a present value, which would fail
                # `required`, `enum` or `additionalProperties` for the wrong
                # reason. A genuinely empty string cannot be expressed in CSV.
                continue
            record[name.strip()] = _coerce(raw, hints.get(name.strip()))
        source.records.append((number, record))
    if not source.records:
        raise RecordError(f"{path}: CSV has a header but no rows")
    return source


def _column_hints(schema: Any) -> dict[str, str]:
    """Best-effort expected type per column, used only to coerce CSV strings."""
    if not isinstance(schema, dict):
        return {}
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return {}
    hints: dict[str, str] = {}
    for name, subschema in properties.items():
        if not isinstance(subschema, dict):
            continue
        declared = subschema.get("type")
        if isinstance(declared, str):
            hints[name] = declared
        elif isinstance(declared, list):
            for candidate in ("integer", "number", "boolean", "null", "string"):
                if candidate in declared:
                    hints[name] = candidate
                    break
    return hints


def _coerce(raw: Any, hint: str | None) -> Any:
    if raw is None:
        return None
    text = raw.strip()
    if hint in ("integer", "number"):
        try:
            if hint == "integer" and text.lstrip("-").isdigit():
                return int(text)
            return float(text) if text else text
        except ValueError:
            return raw
    if hint == "boolean":
        lowered = text.lower()
        if lowered in ("true", "yes", "1"):
            return True
        if lowered in ("false", "no", "0"):
            return False
        return raw
    if hint == "null" and text == "":
        return None
    return raw


def records_from(value: Iterable[Any]) -> list[tuple[int, dict]]:
    """Adapter for tests and library callers that already hold records."""
    rows: list[tuple[int, dict]] = []
    for index, record in enumerate(value, start=1):
        if not isinstance(record, dict):
            raise RecordError(f"record {index} is {type(record).__name__}, not an object")
        rows.append((index, record))
    return rows


_ = SchemaError  # imported for callers that catch both input errors together
