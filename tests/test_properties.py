import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.impact import VALID_OLD_ONLY, scan
from rowcompat.report import render
from rowcompat.schema import Validator, check_schema

OLD = {
    "type": "object",
    "required": ["id", "amount"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string"},
        "amount": {"type": "number", "minimum": 0},
        "note": {"type": "string", "maxLength": 20},
        # Described but optional, so a row that already carries a currency is
        # valid today; the new schema is what makes it required and closed.
        "currency": {"type": "string"},
    },
}

NEW = {
    "type": "object",
    "required": ["id", "amount", "currency"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string", "minLength": 3},
        "amount": {"type": "number", "minimum": 0, "multipleOf": 0.01},
        "note": {"type": "string", "maxLength": 10},
        "currency": {"type": "string", "enum": ["USD", "EUR"]},
    },
}


def rows(*records):
    return list(enumerate(records, start=1))


class Invariants(unittest.TestCase):
    def test_identical_schemas_report_nothing(self):
        records = rows({"id": "abc", "amount": 1}, {"id": "abcd", "amount": 2})
        result = scan(records, OLD, OLD)
        self.assertEqual([], result.changes)
        self.assertEqual(0, result.breaking)
        self.assertIsNone(result.suggestion)
        self.assertIn("No breaking records", render(result, "text"))

    def test_every_breaking_record_passes_old_and_fails_new(self):
        records = rows(
            {"id": "ab"},
            {"id": "abcd", "amount": 3, "currency": "GBP"},
            {"id": "abcd", "amount": 3, "note": "x" * 15},
            {"id": "abcd", "amount": 1.005, "currency": "USD"},
        )
        result = scan(records, OLD, NEW, max_examples=10)
        old = Validator(OLD)
        new = Validator(NEW)
        seen = 0
        for line, record in records:
            if old.is_valid(record) and not new.is_valid(record):
                seen += 1
        self.assertEqual(seen, result.counts[VALID_OLD_ONLY])
        for example in result.examples:
            record = dict(records)[example["line"]]
            self.assertTrue(old.is_valid(record))
            self.assertFalse(new.is_valid(record))

    def test_certified_suggestion_accepts_all_old_valid_records(self):
        records = rows(
            {"id": "ab"},
            {"id": "abcd", "amount": 3, "currency": "GBP"},
            {"id": "abcd", "amount": 3, "note": "x" * 15},
        )
        result = scan(records, OLD, NEW)
        self.assertTrue(result.suggestion["certified"])
        proposed = Validator(result.suggestion["schema"])
        for _, record in records:
            if Validator(OLD).is_valid(record):
                self.assertTrue(proposed.is_valid(record), record)

    def test_suggestion_is_a_valid_schema(self):
        result = scan(rows({"id": "ab", "amount": 1}), OLD, NEW)
        self.assertIsNotNone(result.suggestion)
        check_schema(result.suggestion["schema"])

    def test_primary_cause_revert_clears_the_record(self):
        from rowcompat.diff import apply_revert
        from rowcompat.schema import inline_refs

        records = rows(
            {"id": "ab", "amount": 1},
            {"id": "abcd", "amount": 1.005, "currency": "USD"},
        )
        result = scan(records, OLD, NEW)
        by_id = {change.cid: change for change in result.changes}
        new_norm = inline_refs(NEW)
        for example in result.examples:
            if example["method"] != "single-change":
                continue
            change = by_id[example["causes"][0]]
            reverted = apply_revert(new_norm, change)
            record = dict(records)[example["line"]]
            self.assertTrue(Validator(reverted).is_valid(record))


class Rendering(unittest.TestCase):
    def setUp(self):
        self.result = scan(rows({"id": "ab", "amount": 1}), OLD, NEW)

    def test_json_is_stable(self):
        first = render(self.result, "json")
        second = render(self.result, "json")
        self.assertEqual(first, second)
        json.loads(first)

    def test_all_formats_render(self):
        for fmt in ("text", "json", "markdown"):
            with self.subTest(fmt=fmt):
                self.assertTrue(render(self.result, fmt))

    def test_unknown_format_is_refused(self):
        with self.assertRaises(ValueError):
            render(self.result, "yaml")


class Scale(unittest.TestCase):
    def test_many_records_stay_consistent(self):
        records = [
            (index, {"id": f"id-{index:04d}", "amount": index, "currency": "USD"})
            for index in range(1, 501)
        ]
        records.append((501, {"id": "x", "amount": 1, "currency": "GBP"}))
        result = scan(records, OLD, NEW)
        self.assertEqual(500, result.counts["valid-both"])
        self.assertEqual(1, result.breaking)
        self.assertTrue(result.suggestion["certified"])


if __name__ == "__main__":
    unittest.main()
