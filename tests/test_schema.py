import sys
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.schema import (
    SchemaError,
    Validator,
    check_schema,
    inline_refs,
    json_equal,
)


def errors(schema, instance):
    return [violation.keyword for violation in Validator(schema).validate(instance)]


class TypeRules(unittest.TestCase):
    def test_integral_float_is_an_integer(self):
        self.assertEqual([], errors({"type": "integer"}, 2.0))

    def test_fraction_is_not_an_integer(self):
        self.assertEqual(["type"], errors({"type": "integer"}, 2.5))

    def test_boolean_is_not_a_number(self):
        self.assertEqual(["type"], errors({"type": "number"}, True))
        self.assertEqual(["type"], errors({"type": "integer"}, False))

    def test_union_type_accepts_either(self):
        self.assertEqual([], errors({"type": ["string", "null"]}, None))
        self.assertEqual(["type"], errors({"type": ["string", "null"]}, 4))

    def test_json_equality_separates_true_from_one(self):
        self.assertFalse(json_equal(True, 1))
        self.assertTrue(json_equal(1, 1.0))


class StringRules(unittest.TestCase):
    def test_length_counts_code_points(self):
        # One code point, four UTF-16 units: the spec counts characters.
        self.assertEqual([], errors({"maxLength": 1}, "😀"))

    def test_pattern_is_a_search_not_a_full_match(self):
        self.assertEqual([], errors({"pattern": "abc"}, "xxabcxx"))

    def test_formats(self):
        cases = [
            ("date", "2026-02-29"),
            ("date-time", "2026-12-09T08:00:00+09:00"),
            ("date-time", "2026-12-09T08:00:00"),
            ("email", "not an email"),
            ("uuid", "3f2a1c40-1d2e-4f6a-9b7c-000000000001"),
            ("uri", "/relative"),
            ("ipv4", "256.1.1.1"),
            ("ipv6", "::1"),
        ]
        invalid = {
            ("date", "2026-02-29"),
            ("date-time", "2026-12-09T08:00:00"),
            ("email", "not an email"),
            ("uri", "/relative"),
            ("ipv4", "256.1.1.1"),
        }
        for fmt, value in cases:
            with self.subTest(fmt=fmt, value=value):
                keywords = errors({"type": "string", "format": fmt}, value)
                self.assertEqual(["format"] if (fmt, value) in invalid else [], keywords)

    def test_leap_day_is_rejected(self):
        self.assertEqual(["format"], errors({"format": "date"}, "2026-02-29"))
        self.assertEqual([], errors({"format": "date"}, "2024-02-29"))


class NumericRules(unittest.TestCase):
    def test_bounds_are_inclusive(self):
        self.assertEqual([], errors({"minimum": 0, "maximum": 10}, 0))
        self.assertEqual([], errors({"minimum": 0, "maximum": 10}, 10))

    def test_exclusive_bounds(self):
        self.assertEqual(["exclusiveMinimum"], errors({"exclusiveMinimum": 0}, 0))
        self.assertEqual(["exclusiveMaximum"], errors({"exclusiveMaximum": 10}, 10))

    def test_multiple_of(self):
        self.assertEqual([], errors({"multipleOf": 0.01}, 19.99))
        self.assertEqual(["multipleOf"], errors({"multipleOf": 0.01}, 19.999))


class ObjectAndArrayRules(unittest.TestCase):
    def test_required_names_the_missing_path(self):
        violations = Validator({"required": ["email"]}).validate({})
        self.assertEqual("$.email", violations[0].path)

    def test_additional_properties_false(self):
        self.assertEqual(
            ["additionalProperties"], errors({"properties": {"a": {}}, "additionalProperties": False}, {"b": 1})
        )

    def test_additional_properties_schema_is_applied(self):
        schema = {"properties": {"a": {}}, "additionalProperties": {"type": "string"}}
        self.assertEqual([], errors(schema, {"a": 1, "b": "x"}))
        self.assertEqual(["type"], errors(schema, {"a": 1, "b": 2}))

    def test_nested_errors_use_index_paths(self):
        schema = {"items": {"type": "object", "required": ["id"]}}
        violations = Validator(schema).validate([{"id": 1}, {}])
        self.assertEqual(["$[1].id"], [violation.path for violation in violations])
        self.assertEqual("required", violations[0].keyword)

    def test_unique_items(self):
        self.assertEqual(["uniqueItems"], errors({"uniqueItems": True}, [1, 1]))
        self.assertEqual([], errors({"uniqueItems": True}, [1, True]))

    def test_min_items(self):
        self.assertEqual(["minItems"], errors({"minItems": 2}, [1]))


class Combinators(unittest.TestCase):
    def test_any_of(self):
        schema = {"anyOf": [{"type": "string"}, {"type": "integer"}]}
        self.assertEqual([], errors(schema, 3))
        self.assertEqual(["anyOf"], errors(schema, 3.5))

    def test_all_of_reports_the_failing_branch(self):
        schema = {"allOf": [{"minimum": 0}, {"maximum": 5}]}
        self.assertEqual(["allOf"], errors(schema, 9))

    def test_one_of_requires_exactly_one_match(self):
        schema = {"oneOf": [{"type": "number"}, {"type": "integer"}]}
        self.assertEqual(["oneOf"], errors(schema, 3))

    def test_not(self):
        self.assertEqual(["not"], errors({"not": {"type": "string"}}, "x"))
        self.assertEqual([], errors({"not": {"type": "string"}}, 1))


class References(unittest.TestCase):
    SCHEMA: ClassVar[dict] = {
        "$defs": {"money": {"type": "number", "minimum": 0}},
        "type": "object",
        "properties": {"total": {"$ref": "#/$defs/money"}},
    }

    def test_ref_is_inlined_and_validated(self):
        inlined = inline_refs(self.SCHEMA)
        self.assertEqual({"type": "number", "minimum": 0}, inlined["properties"]["total"])
        self.assertEqual(["minimum"], errors(self.SCHEMA, {"total": -1}))

    def test_recursive_ref_is_refused(self):
        schema = {
            "$defs": {"node": {"type": "object", "properties": {"child": {"$ref": "#/$defs/node"}}}},
            "$ref": "#/$defs/node",
        }
        with self.assertRaises(SchemaError):
            inline_refs(schema)

    def test_external_ref_is_refused(self):
        with self.assertRaises(SchemaError):
            check_schema({"$ref": "https://example.com/schema.json"})


class SubsetGuardRails(unittest.TestCase):
    def test_unknown_keyword_is_an_error_not_a_silent_pass(self):
        with self.assertRaises(SchemaError):
            check_schema({"type": "object", "if": {"required": ["a"]}})

    def test_unknown_format_is_an_error(self):
        with self.assertRaises(SchemaError):
            check_schema({"format": "hostname"})

    def test_invalid_pattern_is_an_error(self):
        with self.assertRaises(SchemaError):
            check_schema({"pattern": "("})

    def test_boolean_schema(self):
        self.assertEqual(["false"], errors(False, {"a": 1}))
        self.assertEqual([], errors(True, {"a": 1}))

    def test_schema_must_be_an_object_or_boolean(self):
        with self.assertRaises(SchemaError):
            check_schema([{"type": "string"}])


if __name__ == "__main__":
    unittest.main()
