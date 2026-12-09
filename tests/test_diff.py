import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.diff import NEUTRAL, RELAXING, TIGHTENING, apply_revert, diff_schemas
from rowcompat.schema import Validator


def change_at(changes, path):
    matches = [change for change in changes if change.path == path]
    return matches[0] if matches else None


class BasicDiff(unittest.TestCase):
    def test_identical_schemas_have_no_changes(self):
        schema = {"type": "object", "required": ["id"]}
        self.assertEqual([], diff_schemas(schema, schema))

    def test_ids_are_deterministic_and_ordered(self):
        old = {"type": "object"}
        new = {"type": "object", "required": ["b", "a"], "properties": {}}
        first = diff_schemas(old, new)
        second = diff_schemas(old, new)
        self.assertEqual([c.cid for c in first], [c.cid for c in second])
        self.assertEqual([c.path for c in first], sorted(c.path for c in first))

    def test_required_added_is_tightening_and_revertable(self):
        old = {"required": ["id"]}
        new = {"required": ["id", "email"]}
        change = change_at(diff_schemas(old, new), "required[email]")
        self.assertEqual(TIGHTENING, change.direction)
        reverted = apply_revert(new, change)
        self.assertEqual({"required": ["id"]}, reverted)
        self.assertEqual([], Validator(reverted).validate({"id": 1}))

    def test_required_removed_is_relaxing(self):
        change = change_at(diff_schemas({"required": ["a"]}, {"required": []}), "required[a]")
        self.assertEqual(RELAXING, change.direction)

    def test_type_narrowing(self):
        change = change_at(diff_schemas({"type": ["string", "null"]}, {"type": "string"}), "type")
        self.assertEqual(TIGHTENING, change.direction)
        self.assertEqual("type-narrowed", change.kind)

    def test_type_widening(self):
        change = change_at(diff_schemas({"type": "string"}, {"type": ["string", "null"]}), "type")
        self.assertEqual(RELAXING, change.direction)


class EnumDiff(unittest.TestCase):
    def test_removed_value_is_individually_revertable(self):
        old = {"enum": ["USD", "EUR", "GBP"]}
        new = {"enum": ["USD", "EUR"]}
        change = change_at(diff_schemas(old, new), 'enum["GBP"]')
        self.assertEqual(TIGHTENING, change.direction)
        reverted = apply_revert(new, change)
        self.assertEqual([], Validator(reverted).validate("GBP"))

    def test_added_value_is_relaxing(self):
        change = change_at(diff_schemas({"enum": ["a"]}, {"enum": ["a", "b"]}), 'enum["b"]')
        self.assertEqual(RELAXING, change.direction)

    def test_enum_added_wholesale_is_one_change(self):
        changes = diff_schemas({"type": "string"}, {"type": "string", "enum": ["a", "b"]})
        enums = [c for c in changes if c.path == "enum"]
        self.assertEqual(1, len(enums))
        self.assertEqual(TIGHTENING, enums[0].direction)
        self.assertNotIn("enum", apply_revert({"type": "string", "enum": ["a"]}, enums[0]))

    def test_enum_removed_wholesale_is_relaxing(self):
        change = change_at(diff_schemas({"enum": ["a"]}, {"type": "string"}), "enum")
        self.assertEqual("enum-removed", change.kind)
        self.assertEqual(RELAXING, change.direction)


class PropertyDiff(unittest.TestCase):
    def test_removed_property_is_neutral_when_extras_are_allowed(self):
        old = {"properties": {"legacy": {"type": "string"}}}
        new = {"properties": {}}
        self.assertEqual(NEUTRAL, change_at(diff_schemas(old, new), "properties.legacy").direction)

    def test_removed_property_is_tightening_when_extras_are_rejected(self):
        old = {"properties": {"legacy": {"type": "string"}}}
        new = {"properties": {}, "additionalProperties": False}
        change = change_at(diff_schemas(old, new), "properties.legacy")
        self.assertEqual(TIGHTENING, change.direction)
        reverted = apply_revert(new, change)
        self.assertEqual([], Validator(reverted).validate({"legacy": "OLD-1"}))

    def test_added_property_is_relaxing(self):
        changes = diff_schemas({"properties": {}}, {"properties": {"channel": {"type": "string"}}})
        self.assertEqual(RELAXING, change_at(changes, "properties.channel").direction)

    def test_nested_paths(self):
        changes = diff_schemas(
            {"properties": {"user": {"properties": {"email": {"type": "string"}}}}},
            {"properties": {"user": {"properties": {"email": {"type": "string", "format": "email"}}}}},
        )
        self.assertIsNotNone(change_at(changes, "properties.user.properties.email.format"))


class BoundDiff(unittest.TestCase):
    def test_maximum_added(self):
        change = change_at(diff_schemas({"type": "number"}, {"type": "number", "maximum": 50}), "maximum")
        self.assertEqual(TIGHTENING, change.direction)
        self.assertNotIn("maximum", apply_revert({"type": "number", "maximum": 50}, change))

    def test_maximum_raised_is_relaxing(self):
        change = change_at(
            diff_schemas({"maximum": 50}, {"maximum": 80}), "maximum"
        )
        self.assertEqual(RELAXING, change.direction)

    def test_minimum_lowered_is_relaxing(self):
        change = change_at(diff_schemas({"minimum": 10}, {"minimum": 5}), "minimum")
        self.assertEqual(RELAXING, change.direction)

    def test_additional_properties_tightened(self):
        change = change_at(
            diff_schemas({"properties": {}}, {"properties": {}, "additionalProperties": False}),
            "additionalProperties",
        )
        self.assertEqual(TIGHTENING, change.direction)


class RevertMechanics(unittest.TestCase):
    def test_every_candidate_can_be_reverted(self):
        old = {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "string"},
                "score": {"type": "number"},
                "kind": {"enum": ["a", "b"]},
            },
            "additionalProperties": False,
        }
        new = {
            "type": "object",
            "required": ["id", "kind"],
            "properties": {
                "id": {"type": "string", "minLength": 3},
                "score": {"type": "number", "maximum": 5},
                "kind": {"enum": ["a"]},
            },
            "additionalProperties": False,
        }
        for change in diff_schemas(old, new):
            if not change.is_candidate:
                continue
            with self.subTest(change=change.path):
                apply_revert(new, change)

    def test_ref_schemas_are_compared_after_inlining(self):
        old = {"$defs": {"s": {"type": "string"}}, "properties": {"a": {"$ref": "#/$defs/s"}}}
        new = {"$defs": {"s": {"type": "string"}}, "properties": {"a": {"type": "string", "minLength": 2}}}
        changes = diff_schemas(old, new)
        self.assertEqual(["properties.a.minLength"], [change.path for change in changes])


if __name__ == "__main__":
    unittest.main()
