import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat import impact
from rowcompat.impact import (
    INVALID_BOTH,
    VALID_BOTH,
    VALID_NEW_ONLY,
    VALID_OLD_ONLY,
    _branch_and_bound,
    scan,
)
from rowcompat.schema import Validator

OLD = {
    "type": "object",
    "required": ["id"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string"},
        "email": {"type": "string"},
        "tier": {"type": "string", "enum": ["free", "pro"]},
        "discount": {"type": "number"},
    },
}

NEW = {
    "type": "object",
    "required": ["id", "email"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "string"},
        "email": {"type": "string", "format": "email"},
        "tier": {"type": "string", "enum": ["free"]},
        "discount": {"type": "number", "maximum": 10},
    },
}


def rows(*records):
    return list(enumerate(records, start=1))


def counts(result):
    return {name: result.counts[name] for name in (VALID_BOTH, VALID_OLD_ONLY, VALID_NEW_ONLY, INVALID_BOTH)}


class Classification(unittest.TestCase):
    def test_four_classes(self):
        result = scan(
            rows(
                {"id": "1", "email": "a@example.com", "tier": "free"},
                {"id": "2", "email": "bad", "tier": "free"},
                {"id": "3", "email": "c@example.com", "tier": "pro"},
                {"id": "4", "email": "bad", "tier": "enterprise"},
            ),
            OLD,
            NEW,
            suggest_fix=False,
        )
        self.assertEqual(
            {VALID_BOTH: 1, VALID_OLD_ONLY: 2, VALID_NEW_ONLY: 0, INVALID_BOTH: 1}, counts(result)
        )

    def test_new_only_record(self):
        # A record that only the new schema accepts: the migration dropped a
        # requirement. OLD and NEW above cannot express this, because NEW is a
        # strict tightening of OLD, so the pair is local to this test.
        old_strict = {
            "type": "object",
            "required": ["id", "email"],
            "properties": {"id": {"type": "string"}, "email": {"type": "string"}},
        }
        new_loose = {
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "string"}, "email": {"type": "string"}},
        }
        result = scan(rows({"id": "1"}), old_strict, new_loose)
        self.assertEqual(1, result.counts[VALID_NEW_ONLY])

    def test_invalid_today_is_excluded_from_breaking(self):
        # Fails the old schema too (id must be a string), so it is not a
        # regression and must not be counted as breaking.
        result = scan(rows({"id": 5}), OLD, NEW, suggest_fix=False)
        self.assertEqual(0, result.counts[VALID_OLD_ONLY])
        self.assertEqual(1, result.counts[INVALID_BOTH])


class Attribution(unittest.TestCase):
    def test_single_change_is_named(self):
        result = scan(
            rows({"id": "1", "email": "not-an-email"}),
            OLD,
            NEW,
            suggest_fix=False,
        )
        example = result.examples[0]
        self.assertEqual("single-change", example["method"])
        format_change = next(c for c in result.changes if c.path == "properties.email.format")
        self.assertEqual([format_change.cid], example["causes"])
        self.assertEqual(1, result.attribution[format_change.cid]["primary"])

    def test_two_causes_on_one_record(self):
        result = scan(
            rows({"id": "1", "email": "not-an-email"}),
            OLD,
            NEW,
            suggest_fix=False,
        )
        self.assertEqual(1, len(result.examples[0]["causes"]))

        # Missing email and a bad discount trip two different changes.
        result = scan(
            rows({"id": "1", "discount": 99}),
            OLD,
            NEW,
            suggest_fix=False,
        )
        self.assertEqual("two-change", result.examples[0]["method"])
        self.assertEqual(2, len(result.examples[0]["causes"]))

    def test_attribution_counts_involved_changes(self):
        result = scan(
            rows(
                {"id": "1", "email": "bad"},
                {"id": "2", "discount": 99},
            ),
            OLD,
            NEW,
            suggest_fix=False,
        )
        involved = {cid: item["involved"] for cid, item in result.attribution.items()}
        self.assertEqual(3, sum(1 for value in involved.values() if value))
        paths = {
            change.path
            for change in result.changes
            if involved[change.cid]
        }
        self.assertEqual(
            {"properties.email.format", "required[email]", "properties.discount.maximum"},
            paths,
        )

    def test_identical_schema_attributes_nothing(self):
        result = scan(rows({"id": "1"}), OLD, OLD)
        self.assertEqual([], result.changes)
        self.assertIsNone(result.suggestion)


class Suggestion(unittest.TestCase):
    def test_certified_suggestion_accepts_every_old_valid_record(self):
        records = rows(
            {"id": "1", "email": "a@example.com", "tier": "pro", "discount": 50},
            {"id": "2", "email": "bad", "tier": "free", "discount": 12},
            {"id": "3", "tier": "free"},
        )
        result = scan(records, OLD, NEW)
        self.assertTrue(result.suggestion["certified"])
        self.assertEqual(0, result.suggestion["unresolved_records"])
        self.assertEqual(3, result.suggestion["old_valid_records"])
        proposed = result.suggestion["schema"]
        for _, record in records:
            self.assertEqual([], Validator(proposed).validate(record))

    def test_suggestion_retains_tightenings_that_break_nothing(self):
        records = rows(
            {"id": "1", "email": "bad"},
            {"id": "2", "email": "a@example.com", "tier": "free", "discount": 5},
        )
        result = scan(records, OLD, NEW)
        relaxed_ids = {item["id"] for item in result.suggestion["relaxed"]}
        retained_ids = {item["id"] for item in result.suggestion["retained"]}
        self.assertIn("properties.email.format", {item["path"] for item in result.suggestion["relaxed"]})
        self.assertFalse(relaxed_ids & retained_ids)
        self.assertTrue(any(item["path"] == "properties.discount.maximum" for item in result.suggestion["retained"]))

    def test_no_suggestion_when_nothing_breaks(self):
        result = scan(rows({"id": "1", "email": "a@example.com", "tier": "free", "discount": 1}), OLD, NEW)
        self.assertEqual(0, result.breaking)
        # Nothing breaks, so there is nothing to relax and no proposal is made.
        self.assertIsNone(result.suggestion)


class MinimumCover(unittest.TestCase):
    def test_alternatives_resolve_to_one_change(self):
        # A record with `legacy` is rejected by two changes at once: the new
        # `additionalProperties: false` and the removal of `legacy` from
        # `properties`. Reverting either one clears it, so the minimum is one
        # change, not two, and the search must say so.
        old = {
            "type": "object",
            "properties": {"id": {"type": "string"}, "legacy": {"type": "string"}},
        }
        new = {
            "type": "object",
            "additionalProperties": False,
            "properties": {"id": {"type": "string"}},
        }
        result = scan(rows({"id": "1", "legacy": "x"}), old, new)
        suggestion = result.suggestion
        self.assertEqual(1, suggestion["minimality"]["size"])
        self.assertEqual(1, suggestion["minimality"]["lower_bound"])
        self.assertTrue(suggestion["minimality"]["proven"])
        self.assertTrue(suggestion["certified"])
        self.assertEqual(1, len(suggestion["relaxed"]))

    def test_tie_resolves_to_the_lower_change_id(self):
        # Two changes each clear the record; the tie must resolve by change id,
        # not by set iteration order.
        old = {
            "type": "object",
            "properties": {"id": {"type": "string"}, "legacy": {"type": "string"}},
        }
        new = {
            "type": "object",
            "additionalProperties": False,
            "properties": {"id": {"type": "string"}},
        }
        result = scan(rows({"id": "1", "legacy": "x"}), old, new)
        self.assertEqual(["C1"], [item["id"] for item in result.suggestion["relaxed"]])

    def test_every_relaxation_is_necessary(self):
        # Inclusion-minimality, checked directly: drop one relaxation from the
        # proposal and at least one previously valid record must fail again.
        from rowcompat.diff import apply_revert
        from rowcompat.schema import inline_refs

        records = rows(
            {"id": "1", "email": "bad", "tier": "pro"},
            {"id": "2", "tier": "free", "discount": 99},
        )
        result = scan(records, OLD, NEW)
        suggestion = result.suggestion
        by_id = {change.cid: change for change in result.changes}
        base = inline_refs(NEW)
        relaxed = [item["id"] for item in suggestion["relaxed"]]
        self.assertGreater(len(relaxed), 1)
        for omitted in relaxed:
            current = base
            for cid in relaxed:
                if cid != omitted:
                    current = apply_revert(current, by_id[cid])
            validator = Validator(current)
            self.assertTrue(
                any(not validator.is_valid(record) for _, record in records),
                f"{omitted} was relaxed but no record needs it",
            )

    def test_above_the_exact_limit_is_proven_by_branch_and_bound(self):
        # 15 candidates is one more than enumeration accepts, so this exercises
        # the branch-and-bound path rather than the fallback.
        names = [f"f{index:02d}" for index in range(15)]
        old = {
            "type": "object",
            "required": ["id"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string"},
                **{name: {"type": "string"} for name in names},
            },
        }
        new = {
            "type": "object",
            "required": ["id", *names],
            "additionalProperties": False,
            "properties": old["properties"],
        }
        record = {"id": "1", **{name: "x" for name in names[1:]}}
        result = scan(rows(record), old, new)
        minimality = result.suggestion["minimality"]
        self.assertTrue(minimality["proven"])
        self.assertEqual("branch-and-bound", minimality["method"])
        self.assertIsNone(minimality["reason"])
        self.assertEqual(1, minimality["size"])
        self.assertEqual(1, minimality["lower_bound"])
        # The seed is already minimum, so the root bound must stop the search
        # after one node rather than exploring the 15 candidates.
        self.assertEqual(1, minimality["search_steps"])
        self.assertTrue(result.suggestion["certified"])

    def test_branch_and_bound_finds_a_cover_greedy_misses(self):
        # Universe {1..6}; A={1,2,3,4}, B={1,2,5}, C={3,4,6}, D={5}, E={6}.
        # Greedy takes A (four records), then D and E: three changes. The
        # minimum is {B, C}: two changes. This is the shape enumeration cannot
        # reach above 14 candidates, so the search has to find it by pruning.
        def options(*ids):
            return frozenset(frozenset((cid,)) for cid in ids)

        signatures = {
            options("C1", "C2"),
            options("C1", "C3"),
            options("C2", "C4"),
            options("C3", "C5"),
        }
        ordered = [SimpleNamespace(cid=f"C{index}") for index in range(1, 6)]
        cover, steps = _branch_and_bound(signatures, ordered, 50_000)
        self.assertEqual(["C2", "C3"], cover)
        self.assertGreater(steps, 0)

    def test_exhausted_budget_falls_back_to_greedy_and_says_so(self):
        names = [f"f{index:02d}" for index in range(15)]
        old = {
            "type": "object",
            "required": ["id"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string"},
                **{name: {"type": "string"} for name in names},
            },
        }
        new = {
            "type": "object",
            "required": ["id", *names],
            "additionalProperties": False,
            "properties": old["properties"],
        }
        record = {"id": "1", **{name: "x" for name in names[1:]}}
        with mock.patch.object(impact, "_BRANCH_NODE_BUDGET", 0):
            result = scan(rows(record), old, new)
        minimality = result.suggestion["minimality"]
        self.assertFalse(minimality["proven"])
        self.assertEqual("greedy", minimality["method"])
        self.assertEqual("search-incomplete", minimality["reason"])
        self.assertEqual(1, minimality["size"])
        self.assertTrue(result.suggestion["certified"])

    def test_deep_search_falls_back_instead_of_crashing(self):
        # Depth is bounded by the seed cover, so a diff with hundreds of
        # candidate changes can exceed Python's recursion limit. That must end
        # the proof, not the scan.
        signatures = {
            frozenset({frozenset({f"C{index}"})}) for index in range(1, 201)
        }
        ordered = [SimpleNamespace(cid=f"C{index}") for index in range(1, 201)]
        limit = sys.getrecursionlimit()
        sys.setrecursionlimit(120)
        try:
            cover, _ = _branch_and_bound(signatures, ordered, 50_000)
        finally:
            sys.setrecursionlimit(limit)
        self.assertIsNone(cover)


class NodeCounts(unittest.TestCase):
    """Pin the search effort, not only the answer.

    A pruning regression — a dropped bound, a missing seed, a lost tie-break —
    still returns the right cover, so the node count is what makes it visible.
    These counts are exact and independent of hash order because the search
    orders its constraints by content. If a deliberate improvement changes them,
    update the numbers here rather than loosening the assertion.
    """

    def cover(self, size, edges):
        signatures = {
            frozenset({frozenset({f"C{left}"}), frozenset({f"C{right}"})})
            for left, right in edges
        }
        ordered = [SimpleNamespace(cid=f"C{index}") for index in range(1, size + 1)]
        return _branch_and_bound(signatures, ordered, 50_000)

    def test_star_seed_is_minimum_so_the_root_stops(self):
        # One change clears every record: the seed is already minimum and the
        # root bound must stop the search after a single node.
        cover, steps = self.cover(8, [(1, index) for index in range(2, 9)])
        self.assertEqual(["C1"], cover)
        self.assertEqual(1, steps)

    def test_path_of_six_examines_seven_nodes(self):
        cover, steps = self.cover(6, [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6)])
        self.assertEqual(["C2", "C3", "C5"], cover)
        self.assertEqual(7, steps)

    def test_cycle_of_eight_examines_fifteen_nodes(self):
        cover, steps = self.cover(
            8, [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (8, 1)]
        )
        self.assertEqual(["C2", "C4", "C6", "C8"], cover)
        self.assertEqual(15, steps)


class ExamplePrivacy(unittest.TestCase):
    def test_values_are_hidden_by_default(self):
        result = scan(rows({"id": "1", "email": "secret@example.com", "tier": "pro"}), OLD, NEW)
        self.assertNotIn("values", result.examples[0])

    def test_values_can_be_requested(self):
        result = scan(
            rows({"id": "1", "email": "secret", "tier": "free"}),
            OLD,
            NEW,
            show_values=True,
        )
        self.assertIn("$.email", result.examples[0]["values"])

    def test_id_field_is_reported(self):
        result = scan(rows({"id": "abc", "email": "bad"}), OLD, NEW, id_field="id")
        self.assertEqual("abc", result.examples[0]["id"])


class Determinism(unittest.TestCase):
    def test_same_input_same_report(self):
        records = rows(
            {"id": "1", "email": "bad"},
            {"id": "2", "tier": "pro"},
        )
        first = scan(records, OLD, NEW).as_dict()
        second = scan(records, OLD, NEW).as_dict()
        self.assertEqual(first, second)


if __name__ == "__main__":
    unittest.main()
