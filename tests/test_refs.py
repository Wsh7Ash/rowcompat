"""Tests for the $defs/$ref-preserving shape of the proposed schema."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from rowcompat import refs
from rowcompat.cli import main
from rowcompat.keys import canonical_text
from rowcompat.schema import Validator, expand_refs, inline_refs

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "orders"
V1 = EXAMPLES / "schema-v1.json"
V2 = EXAMPLES / "schema-v2.json"
V2_REFS = EXAMPLES / "schema-v2-refs.json"
RECORDS = EXAMPLES / "records.jsonl"


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def _flat(schema: dict) -> dict:
    return {key: value for key, value in schema.items() if key not in refs.DEF_CONTAINERS}


class PreserveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.document = {
            "$defs": {"Code": {"type": "string", "enum": ["a", "b"]}},
            "type": "object",
            "properties": {"code": {"$ref": "#/$defs/Code"}},
        }
        self.proposal = inline_refs(self.document)

    def test_an_unchanged_site_becomes_a_ref_again(self):
        document, info = refs.preserve(self.proposal, self.document)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["references"], 1)
        self.assertEqual(info["definitions"], 1)
        self.assertEqual(info["rewritten"], 0)
        self.assertEqual(info["left_inline"], 0)
        self.assertEqual(document["properties"]["code"], {"$ref": "#/$defs/Code"})
        self.assertEqual(document["$defs"], self.document["$defs"])

    def test_a_relaxation_at_every_use_rewrites_the_definition(self):
        self.proposal["properties"]["code"]["enum"] = ["a", "b", "c"]
        document, info = refs.preserve(self.proposal, self.document)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["rewritten"], 1)
        self.assertEqual(document["properties"]["code"], {"$ref": "#/$defs/Code"})
        self.assertEqual(document["$defs"]["Code"]["enum"], ["a", "b", "c"])

    def test_a_relaxation_at_one_of_two_uses_leaves_that_use_inline(self):
        original = {
            "$defs": {"C": {"type": "string", "enum": ["a", "b"]}},
            "properties": {"x": {"$ref": "#/$defs/C"}, "y": {"$ref": "#/$defs/C"}},
        }
        proposal = inline_refs(original)
        # A $ref plus a relaxed keyword beside it would be an intersection, so
        # the relaxed use cannot stay shared.
        proposal["properties"]["x"]["enum"] = ["a", "b", "c"]
        document, info = refs.preserve(proposal, original)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["left_inline"], 1)
        self.assertEqual(info["references"], 1)
        self.assertEqual(info["rewritten"], 0)
        self.assertEqual(document["$defs"]["C"]["enum"], ["a", "b"])
        self.assertEqual(document["properties"]["y"], {"$ref": "#/$defs/C"})
        self.assertEqual(document["properties"]["x"]["enum"], ["a", "b", "c"])

    def test_the_result_expands_back_to_the_proposal(self):
        self.proposal["properties"]["code"]["enum"] = ["a", "b", "c"]
        document, info = refs.preserve(self.proposal, self.document)
        self.assertTrue(info["preserved"], info["reason"])
        expanded = expand_refs(document, document)
        self.assertEqual(canonical_text(_flat(expanded)), canonical_text(_flat(self.proposal)))

    def test_a_removed_keyword_at_a_sole_use_rewrites_the_definition(self):
        original = {
            "$defs": {"S": {"type": "string", "pattern": "^x"}},
            "properties": {"s": {"$ref": "#/$defs/S"}},
        }
        proposal = inline_refs(original)
        del proposal["properties"]["s"]["pattern"]
        document, info = refs.preserve(proposal, original)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["left_inline"], 0)
        self.assertEqual(info["references"], 1)
        self.assertEqual(info["rewritten"], 1)
        self.assertEqual(document["properties"]["s"], {"$ref": "#/$defs/S"})
        self.assertEqual(document["$defs"]["S"], {"type": "string"})

    def test_no_definitions_is_stated_rather_than_invented(self):
        proposal = {"type": "object"}
        document, info = refs.preserve(proposal, {"type": "object"})
        self.assertFalse(info["preserved"])
        self.assertIn("no $defs", info["reason"])
        self.assertIs(document, proposal)

    def test_a_definitions_container_is_kept_under_its_own_name(self):
        original = {
            "definitions": {"Code": {"type": "string"}},
            "properties": {"code": {"$ref": "#/definitions/Code"}},
        }
        document, info = refs.preserve(inline_refs(original), original)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertIn("definitions", document)
        self.assertNotIn("$defs", document)
        self.assertEqual(document["properties"]["code"], {"$ref": "#/definitions/Code"})

    def test_two_sites_are_two_references(self):
        original = {
            "$defs": {"C": {"type": "string"}},
            "properties": {"a": {"$ref": "#/$defs/C"}, "b": {"$ref": "#/$defs/C"}},
        }
        document, info = refs.preserve(inline_refs(original), original)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["references"], 2)
        self.assertEqual(document["properties"]["b"], {"$ref": "#/$defs/C"})

    def test_sibling_keywords_beside_a_ref_survive(self):
        original = {
            "$defs": {"S": {"type": "string"}},
            "properties": {"s": {"$ref": "#/$defs/S", "minLength": 2}},
        }
        document, info = refs.preserve(inline_refs(original), original)
        self.assertTrue(info["preserved"], info["reason"])
        self.assertEqual(info["references"], 1)
        self.assertEqual(document["properties"]["s"]["minLength"], 2)
        self.assertEqual(document["properties"]["s"]["$ref"], "#/$defs/S")

    def test_rendering_is_stable(self):
        document, _ = refs.preserve(self.proposal, self.document)
        again, _ = refs.preserve(self.proposal, self.document)
        self.assertEqual(refs.render_document(document), refs.render_document(again))

    def test_describe_states_what_happened(self):
        _, info = refs.preserve(self.proposal, self.document)
        described = refs.describe(info)
        self.assertIn("1 definition", described)
        self.assertIn("1 reference", described)
        self.assertNotIn("rewritten", described)
        _, flat = refs.preserve({"type": "object"}, {"type": "object"})
        self.assertIn("flat", refs.describe(flat))


class ExampleTest(unittest.TestCase):
    def test_the_refs_example_expands_to_the_flat_example(self):
        with_refs = json.loads(V2_REFS.read_text(encoding="utf-8"))
        flat = json.loads(V2.read_text(encoding="utf-8"))
        self.assertEqual(
            canonical_text(_flat(expand_refs(with_refs, with_refs))),
            canonical_text(flat),
        )

    def test_scan_counts_do_not_depend_on_the_schema_shape(self):
        _, flat_out, _ = run(
            [
                "scan", "--data", str(RECORDS), "--from", str(V1), "--to", str(V2),
                "--id-field", "id", "--report", "json",
            ]
        )
        _, shaped_out, _ = run(
            [
                "scan", "--data", str(RECORDS), "--from", str(V1), "--to", str(V2_REFS),
                "--id-field", "id", "--report", "json", "--schema-refs", "preserve",
            ]
        )
        flat = json.loads(flat_out)
        shaped = json.loads(shaped_out)
        self.assertEqual(flat["records"]["counts"], shaped["records"]["counts"])
        self.assertEqual(
            [change["kind"] for change in flat["changes"]],
            [change["kind"] for change in shaped["changes"]],
        )
        self.assertNotIn("refs", flat["suggestion"])
        self.assertTrue(shaped["suggestion"]["refs"]["preserved"])
        self.assertTrue(shaped["suggestion"]["certified"])


class CliSchemaTest(unittest.TestCase):
    def test_write_schema_preserves_definitions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "proposed.json"
            code, out, err = run(
                [
                    "scan", "--data", str(RECORDS), "--from", str(V1),
                    "--to", str(V2_REFS), "--id-field", "id",
                    "--schema-refs", "preserve", "--write-schema", str(path),
                    "--fail-on", "never",
                ]
            )
            self.assertEqual(code, 0, err)
            self.assertIn("wrote schema", err)
            self.assertIn("schema form:", out)
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("$defs", document)
            self.assertIn("$ref", document["properties"]["total"])

    def test_a_written_schema_accepts_the_same_records(self):
        with tempfile.TemporaryDirectory() as directory:
            for form in ("preserve", "inline"):
                path = Path(directory) / f"{form}.json"
                code, _, err = run(
                    [
                        "scan", "--data", str(RECORDS), "--from", str(V1),
                        "--to", str(V2_REFS), "--id-field", "id",
                        "--schema-refs", form, "--write-schema", str(path),
                        "--fail-on", "never",
                    ]
                )
                self.assertEqual(code, 0, err)
            preserved = Validator(
                json.loads((Path(directory) / "preserve.json").read_text(encoding="utf-8"))
            )
            flat = Validator(
                json.loads((Path(directory) / "inline.json").read_text(encoding="utf-8"))
            )
            for line in RECORDS.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                record = json.loads(line)
                self.assertEqual(preserved.is_valid(record), flat.is_valid(record))

    def test_write_schema_without_a_proposal_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "proposed.json"
            code, _, err = run(
                [
                    "scan", "--data", str(RECORDS), "--from", str(V1),
                    "--to", str(V1), "--write-schema", str(path),
                ]
            )
            self.assertEqual(code, 2)
            self.assertIn("nothing to write", err)
            self.assertFalse(path.exists())

    def test_the_json_report_carries_the_schema_form(self):
        code, out, err = run(
            [
                "scan", "--data", str(RECORDS), "--from", str(V1), "--to", str(V2_REFS),
                "--id-field", "id", "--report", "json", "--schema-refs", "preserve",
                "--fail-on", "never",
            ]
        )
        self.assertEqual(code, 0, err)
        payload = json.loads(out)
        info = payload["suggestion"]["refs"]
        self.assertEqual(info["mode"], "preserve")
        self.assertTrue(info["preserved"])
        self.assertIn("$ref", json.dumps(payload["suggestion"]["schema"]))

    def test_the_markdown_report_states_the_schema_form(self):
        code, out, err = run(
            [
                "scan", "--data", str(RECORDS), "--from", str(V1), "--to", str(V2_REFS),
                "--id-field", "id", "--report", "markdown", "--schema-refs", "preserve",
                "--fail-on", "never",
            ]
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Schema form: preserved:", out)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
