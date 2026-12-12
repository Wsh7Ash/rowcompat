"""Stable identifiers for records and schemas.

A baseline is only useful if the same record can be recognised in two runs.
Two identities are offered, and they answer different questions:

* ``id-field`` keys a record by the value an owner already cites in a report.
  It survives edits to every other field, which is what a migration review
  wants: the row is the same row even though its contents moved.
* ``record-digest`` keys a record by a hash of its canonical JSON. It needs no
  configured field, but an edited record is then indistinguishable from one
  row disappearing and another arriving.

The identity in use is recorded in the baseline, and a comparison refuses to
run across two different identities rather than silently matching nothing.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

ID_MODE = "id-field"
DIGEST_MODE = "record-digest"


def canonical_text(value: Any) -> str:
    """One text form per JSON value, so a hash is stable across runs."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=True,
        default=repr,
    )


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def schema_fingerprint(document: Any) -> str:
    """Identify a schema by its content, not by its path or file mtime."""
    return "sha256:" + _digest(canonical_text(document))


def id_key(value: Any) -> str | None:
    """Return the key for an identifier value, or ``None`` if it is not a scalar.

    ``True`` is rejected even though ``bool`` subclasses ``int``: keying on a
    boolean would collapse many records onto two keys.
    """
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return "id:" + canonical_text(value)


def record_id_key(record: Any, id_field: str | None) -> str | None:
    if id_field is None or not isinstance(record, dict) or id_field not in record:
        return None
    return id_key(record[id_field])


def record_digest_key(record: Any) -> str:
    return "row:" + _digest(canonical_text(record))


def key_value(key: str) -> Any:
    """Recover the identifier value from an ``id:`` key, for reporting."""
    if not key.startswith("id:"):
        return None
    try:
        return json.loads(key[3:])
    except json.JSONDecodeError:
        return None
