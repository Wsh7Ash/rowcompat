import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.impact import scan
from rowcompat.reader import read_records
from rowcompat.report import _minimality_line, render, render_text

EXAMPLES = ROOT / "examples" / "orders"


def load(name):
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


class TextReportReadability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = load("schema-v1.json")
        cls.new = load("schema-v2.json")
        source = read_records(
            (EXAMPLES / "records.jsonl").read_text(encoding="utf-8"), schema=cls.new
        )
        cls.result = scan(source.records, cls.old, cls.new, id_field="id")
        cls.text = render_text(cls.result)

    def test_each_change_has_a_detail_line(self):
        # The summary line says what changed; the detail line says what that
        # change does. Without it a reader must open the schema to decode C2.
        self.assertIn("      property 'channel' is now described by the schema", self.text)
        self.assertIn('      allowed value "GBP" removed', self.text)
        self.assertIn('      format constraint added: "email"', self.text)

    def test_one_detail_line_per_change(self):
        # Exactly six spaces then text; the legend continuation is indented
        # further and the classification counts are right-aligned differently.
        detail_lines = [
            line for line in self.text.splitlines() if re.match(r"^      \S", line)
        ]
        self.assertEqual(len(self.result.changes), len(detail_lines))

    def test_attribution_legend_explains_both_columns(self):
        self.assertIn(
            "  primary  = breaking records this change is the first sufficient cause for",
            self.text,
        )
        self.assertIn(
            "  involved = breaking records whose sufficient explanation includes this change",
            self.text,
        )
        self.assertIn("(one or two reverts; includes primary)", self.text)

    def test_legend_precedes_the_attribution_rows(self):
        legend = self.text.index("  primary  =")
        first_row = self.text.index("  C2  properties.currency.enum")
        self.assertLess(legend, first_row)

    def test_minimum_line_states_the_claim(self):
        self.assertIn(
            "  minimum: 7 changes, proven (no smaller measured set covers every "
            "breaking record;",
            self.text,
        )
        self.assertIn("subsets examined)", self.text)

    def test_minimum_line_is_in_markdown_and_json(self):
        markdown = render(self.result, "markdown")
        self.assertIn("Minimum: 7 changes, proven", markdown)
        payload = json.loads(render(self.result, "json"))
        minimality = payload["suggestion"]["minimality"]
        self.assertTrue(minimality["proven"])
        self.assertEqual(7, minimality["size"])
        self.assertLessEqual(minimality["lower_bound"], minimality["size"])
        self.assertGreater(minimality["search_steps"], 0)

    def test_values_remain_hidden_by_default(self):
        self.assertIn("values hidden", self.text)
        self.assertNotIn("secret", self.text)

    def test_detail_and_legend_do_not_change_other_formats(self):
        # The legend is a text-report readability aid. JSON stays machine
        # readable; its `detail` field was already present before this change.
        payload = json.loads(render(self.result, "json"))
        self.assertEqual(10, len(payload["changes"]))
        self.assertIn("detail", payload["changes"][0])
        self.assertNotIn("primary  =", render(self.result, "markdown"))


class MinimalityLine(unittest.TestCase):
    def test_branch_and_bound_counts_search_nodes(self):
        line = _minimality_line(
            {
                "minimality": {
                    "size": 3,
                    "proven": True,
                    "method": "branch-and-bound",
                    "search_steps": 42,
                    "lower_bound": 2,
                    "reason": None,
                }
            }
        )
        self.assertIn("3 changes, proven", line)
        self.assertIn("42 search nodes examined", line)

    def test_exhausted_budget_names_the_reason(self):
        line = _minimality_line(
            {
                "minimality": {
                    "size": 4,
                    "proven": False,
                    "method": "greedy",
                    "search_steps": 50001,
                    "lower_bound": 2,
                    "reason": "search-incomplete",
                }
            }
        )
        self.assertIn("not proven", line)
        self.assertIn("did not finish within its budget", line)
        self.assertIn("lower bound 2", line)


class NoChanges(unittest.TestCase):
    def test_identical_schemas_have_no_detail_or_legend(self):
        schema = load("schema-v1.json")
        result = scan([(1, {"id": "1"})], schema, schema)
        text = render_text(result)
        self.assertIn("CHANGES  none", text)
        self.assertEqual([], [line for line in text.splitlines() if re.match(r"^      \S", line)])
        self.assertNotIn("primary  =", text)


if __name__ == "__main__":
    unittest.main()
