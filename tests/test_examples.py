import csv
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.impact import scan
from rowcompat.reader import read_records
from rowcompat.schema import check_schema

EXAMPLES = ROOT / "examples" / "orders"


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


class BundledExample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = load("schema-v1.json")
        cls.new = load("schema-v2.json")
        cls.source = read_records(
            (EXAMPLES / "records.jsonl").read_text(encoding="utf-8"), schema=cls.new
        )
        cls.result = scan(cls.source.records, cls.old, cls.new, id_field="id")

    def test_schemas_are_in_the_supported_subset(self):
        check_schema(self.old)
        check_schema(self.new)

    def test_dataset_is_readable(self):
        self.assertEqual(12, len(self.source.records))
        self.assertEqual([], self.source.errors)

    def test_documented_counts(self):
        self.assertEqual(2, self.result.counts["valid-both"])
        self.assertEqual(8, self.result.counts["valid-old-only"])
        self.assertEqual(1, self.result.counts["valid-new-only"])
        self.assertEqual(1, self.result.counts["invalid-both"])

    def test_documented_change_count(self):
        self.assertEqual(10, len(self.result.changes))

    def test_suggestion_is_certified_against_every_old_valid_record(self):
        suggestion = self.result.suggestion
        self.assertTrue(suggestion["certified"])
        self.assertEqual(10, suggestion["old_valid_records"])
        self.assertEqual(0, suggestion["unresolved_records"])

    def test_suggestion_keeps_constraints_that_break_nothing(self):
        retained = {item["path"] for item in self.result.suggestion["retained"]}
        self.assertEqual({"properties.phone.pattern", "required[currency]"}, retained)

    def test_every_breaking_record_is_attributed(self):
        self.assertNotIn("unattributed", self.result.attribution_methods)
        self.assertEqual(8, sum(item["primary"] for item in self.result.attribution.values()))

    def test_csv_export_gives_the_same_answer_as_jsonl(self):
        # A CSV export of the same rows must not change the verdict. Blank cells
        # are read as absent, so a column that is empty for most rows does not
        # turn every record into an `additionalProperties` failure.
        records = [record for _, record in self.source.records]
        columns = sorted({name for record in records for name in record})
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns, restval="")
        writer.writeheader()
        for record in records:
            writer.writerow({name: record.get(name, "") for name in columns})
        source = read_records(buffer.getvalue(), fmt="csv", schema=self.new)
        self.assertEqual([], source.errors)
        result = scan(source.records, self.old, self.new, id_field="id")
        self.assertEqual(self.result.counts, result.counts)
        self.assertEqual(
            {item["path"] for item in self.result.suggestion["retained"]},
            {item["path"] for item in result.suggestion["retained"]},
        )


if __name__ == "__main__":
    unittest.main()
