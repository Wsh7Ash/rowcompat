"""rowcompat: record-level compatibility analysis for JSON Schema changes."""

from rowcompat import baseline, refs
from rowcompat.diff import Change, diff_schemas
from rowcompat.impact import RecordOutcome, ScanResult, scan
from rowcompat.schema import (
    SchemaError,
    Validator,
    Violation,
    check_schema,
    expand_refs,
    inline_refs,
)

__all__ = [
    "Change",
    "RecordOutcome",
    "ScanResult",
    "SchemaError",
    "Validator",
    "Violation",
    "baseline",
    "check_schema",
    "diff_schemas",
    "expand_refs",
    "inline_refs",
    "refs",
    "scan",
]

__version__ = "0.3.0"
