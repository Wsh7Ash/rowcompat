import sys
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.reader import RecordError, read_records


class JsonLines(unittest.TestCase):
    def test_reads_objects_and_keeps_line_numbers(self):
        source = read_records('{"a": 1}\n\n{"a": 2}\n')
        self.assertEqual([(1, {"a": 1}), (3, {"a": 2})], source.records)

    def test_invalid_line_is_reported_not_fatal(self):
        source = read_records('{"a": 1}\n{oops}\n')
        self.assertEqual(1, len(source.records))
        self.assertEqual(1, len(source.errors))
        self.assertEqual(2, source.errors[0]["line"])

    def test_non_object_line_is_an_error(self):
        # The first line makes this JSON Lines, so the array on line 2 is a
        # record that is not an object rather than a JSON array dataset.
        source = read_records('{"a": 1}\n[1, 2]\n')
        self.assertEqual(1, len(source.records))
        self.assertEqual(1, len(source.errors))
        self.assertEqual(2, source.errors[0]["line"])
        self.assertIn("not an object", source.errors[0]["message"])


class JsonArray(unittest.TestCase):
    def test_array_of_objects(self):
        source = read_records('[{"a": 1}, {"a": 2}]')
        self.assertEqual("json", source.kind)
        self.assertEqual(2, len(source.records))

    def test_single_object_is_one_record(self):
        source = read_records('{"a": 1}')
        self.assertEqual([(1, {"a": 1})], source.records)

    def test_scalar_is_rejected(self):
        with self.assertRaises(RecordError):
            read_records("42")

    def test_empty_array_is_rejected(self):
        with self.assertRaises(RecordError):
            read_records("[]")


class Csv(unittest.TestCase):
    SCHEMA: ClassVar[dict] = {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "active": {"type": "boolean"},
            "name": {"type": "string"},
        },
    }

    def test_coerces_by_declared_type(self):
        source = read_records("id,active,name\n7,true,Ana\n", schema=self.SCHEMA)
        self.assertEqual(7, source.records[0][1]["id"])
        self.assertTrue(source.records[0][1]["active"])
        self.assertEqual("Ana", source.records[0][1]["name"])

    def test_unparseable_value_is_left_as_text_for_validation(self):
        source = read_records("id\nabc\n", schema=self.SCHEMA)
        self.assertEqual("abc", source.records[0][1]["id"])

    def test_header_without_rows_is_rejected(self):
        with self.assertRaises(RecordError):
            read_records("id,name\n")

    def test_explicit_format_overrides_detection(self):
        source = read_records("id\n1\n", fmt="csv", schema=self.SCHEMA)
        self.assertEqual("csv", source.kind)


class EmptyInput(unittest.TestCase):
    def test_empty_dataset_is_rejected(self):
        with self.assertRaises(RecordError):
            read_records("   \n")

    def test_unknown_format_is_rejected(self):
        with self.assertRaises(RecordError):
            read_records("{}", fmt="xml")


if __name__ == "__main__":
    unittest.main()
