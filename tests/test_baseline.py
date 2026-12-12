import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat import baseline as bl
from rowcompat.cli import main
from rowcompat.impact import VALID_BOTH, VALID_OLD_ONLY, scan
from rowcompat.keys import (
    DIGEST_MODE,
    ID_MODE,
    id_key,
    record_digest_key,
    record_id_key,
    schema_fingerprint,
)

EXAMPLES = ROOT / "examples" / "orders"
DATA = str(EXAMPLES / "records.jsonl")
OLD_PATH = str(EXAMPLES / "schema-v1.json")
NEW_PATH = str(EXAMPLES / "schema-v2.json")
OLD = json.loads(Path(OLD_PATH).read_text(encoding="utf-8"))
NEW = json.loads(Path(NEW_PATH).read_text(encoding="utf-8"))

FROM = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "total": {"type": "number"},
        "phone": {"type": "string"},
    },
    "required": ["id"],
    "additionalProperties": False,
}
TO = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "total": {"type": "number"},
        "phone": {"type": "string"},
    },
    "required": ["id", "phone"],
    "additionalProperties": False,
}

BREAKING = {"id": "a", "total": 1}
OK = {"id": "b", "total": 1, "phone": "+15551234567"}


def rows(*records):
    return [(index, record) for index, record in enumerate(records, start=1)]


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
    except SystemExit as exit_:
        code = int(exit_.code or 0)
    return code, out.getvalue(), err.getvalue()


def scan_rows(*records, id_field="id"):
    return scan(rows(*records), FROM, TO, id_field=id_field, suggest_fix=False)


class Identity(unittest.TestCase):
    def test_identity_follows_the_id_field(self):
        self.assertEqual(ID_MODE, bl.identity_for("id").mode)
        self.assertEqual("id", bl.identity_for("id").field)

    def test_identity_without_an_id_field_is_the_record_digest(self):
        self.assertEqual(DIGEST_MODE, bl.identity_for(None).mode)

    def test_identity_is_described_for_a_human(self):
        self.assertEqual("id-field 'id'", bl.identity_for("id").describe())
        self.assertEqual("record digest", bl.identity_for(None).describe())


class Keys(unittest.TestCase):
    def test_identifier_values_keep_their_json_type(self):
        self.assertEqual('id:"7"', id_key("7"))
        self.assertEqual("id:7", id_key(7))

    def test_boolean_identifiers_are_refused(self):
        # bool subclasses int; keying on it would collapse records onto two keys.
        self.assertIsNone(id_key(True))
        self.assertIsNone(id_key(False))

    def test_non_scalar_identifiers_are_refused(self):
        self.assertIsNone(id_key(["a"]))
        self.assertIsNone(id_key(None))

    def test_missing_id_field_is_not_a_key(self):
        self.assertIsNone(record_id_key({"other": 1}, "id"))
        self.assertIsNone(record_id_key({"id": 1}, None))

    def test_record_digest_ignores_key_order(self):
        self.assertEqual(
            record_digest_key({"a": 1, "b": [2, 3]}),
            record_digest_key({"b": [2, 3], "a": 1}),
        )

    def test_record_digest_changes_with_the_value(self):
        self.assertNotEqual(record_digest_key({"a": 1}), record_digest_key({"a": 2}))

    def test_schema_fingerprint_is_content_addressed(self):
        self.assertEqual(schema_fingerprint({"a": 1}), schema_fingerprint({"a": 1}))
        self.assertNotEqual(schema_fingerprint({"a": 1}), schema_fingerprint({"a": 2}))
        self.assertTrue(schema_fingerprint({"a": 1}).startswith("sha256:"))


class Build(unittest.TestCase):
    def test_document_names_its_schema_pair_and_identity(self):
        result = scan_rows(BREAKING, OK)
        document = bl.build(result, FROM, TO, bl.identity_for("id"))
        self.assertEqual(bl.FORMAT, document["baseline"])
        self.assertEqual(schema_fingerprint(FROM), document["schema"]["from"])
        self.assertEqual(schema_fingerprint(TO), document["schema"]["to"])
        self.assertEqual({"mode": "id-field", "field": "id"}, document["identity"])
        self.assertEqual(2, document["records"]["read"])
        self.assertEqual(1, document["records"]["breaking"])

    def test_outcomes_are_keyed_by_id(self):
        document = bl.build(scan_rows(BREAKING, OK), FROM, TO, bl.identity_for("id"))
        self.assertEqual({'"a"': VALID_OLD_ONLY, '"b"': VALID_BOTH}, _strip(document["outcomes"]))

    def test_outcomes_are_keyed_by_digest_without_an_id_field(self):
        document = bl.build(
            scan_rows(BREAKING, OK, id_field=None), FROM, TO, bl.identity_for(None)
        )
        self.assertEqual(2, len(document["outcomes"]))
        self.assertTrue(all(key.startswith("row:") for key in document["outcomes"]))

    def test_records_without_the_id_field_are_counted_as_unkeyed(self):
        result = scan_rows(BREAKING, {"total": 1})
        document = bl.build(result, FROM, TO, bl.identity_for("id"))
        self.assertEqual(1, document["records"]["unkeyed"])
        self.assertEqual(1, len(document["outcomes"]))

    def test_baseline_is_byte_identical_between_runs(self):
        first = bl.render_document(bl.build(scan_rows(BREAKING, OK), FROM, TO, bl.identity_for("id")))
        second = bl.render_document(bl.build(scan_rows(BREAKING, OK), FROM, TO, bl.identity_for("id")))
        self.assertEqual(first, second)
        # A timestamp or a path in the document would break this, and with it
        # the ability to diff two recorded baselines.
        self.assertNotIn("timestamp", first)


class Read(unittest.TestCase):
    def _document(self):
        return bl.build(scan_rows(BREAKING), FROM, TO, bl.identity_for("id"))

    def test_round_trip(self):
        document = self._document()
        self.assertEqual(document, bl.read(bl.render_document(document)))

    def test_invalid_json_is_refused(self):
        with self.assertRaises(bl.BaselineError):
            bl.read("{not json}")

    def test_a_foreign_document_is_refused(self):
        with self.assertRaises(bl.BaselineError) as caught:
            bl.read(json.dumps({"baseline": "something-else/1"}))
        self.assertIn("not a rowcompat baseline", str(caught.exception))

    def test_missing_outcomes_are_refused(self):
        document = self._document()
        del document["outcomes"]
        with self.assertRaises(bl.BaselineError):
            bl.read(json.dumps(document))

    def test_unknown_classification_is_refused(self):
        document = self._document()
        document["outcomes"]["id:\"a\""] = "looks-fine"
        with self.assertRaises(bl.BaselineError):
            bl.read(json.dumps(document))

    def test_missing_schema_pair_is_refused(self):
        document = self._document()
        del document["schema"]
        with self.assertRaises(bl.BaselineError):
            bl.read(json.dumps(document))


class Compare(unittest.TestCase):
    def _baseline(self, *records, id_field="id"):
        result = scan_rows(*records, id_field=id_field)
        return bl.build(result, FROM, TO, bl.identity_for(id_field))

    def _compare(self, document, *records, id_field="id"):
        return bl.compare(
            document,
            scan_rows(*records, id_field=id_field),
            identity=bl.identity_for(id_field),
            from_schema=FROM,
            to_schema=TO,
        )

    def test_unchanged_run_has_no_new_breaks(self):
        regression = self._compare(self._baseline(BREAKING, OK), BREAKING, OK)
        self.assertEqual(0, regression["counts"]["new_breaks"])
        self.assertEqual(1, regression["counts"]["still_breaking"])
        self.assertEqual("no-regression", regression["verdict"])

    def test_accepted_breaks_stay_accepted(self):
        # The point of a baseline: an accepted break must not fail every run.
        regression = self._compare(self._baseline(BREAKING), BREAKING)
        self.assertEqual(0, regression["counts"]["new_breaks"])
        self.assertEqual(1, regression["current"]["breaking"])

    def test_a_newly_breaking_record_is_a_regression(self):
        regression = self._compare(self._baseline(OK), OK, BREAKING)
        self.assertEqual(1, regression["counts"]["new_breaks"])
        self.assertEqual("regression", regression["verdict"])
        self.assertEqual(1, regression["counts"]["added"])
        self.assertEqual("a", regression["new_break_examples"][0]["id"])
        self.assertEqual(2, regression["new_break_examples"][0]["line"])

    def test_a_record_that_stopped_breaking_is_fixed(self):
        regression = self._compare(self._baseline(BREAKING), {"id": "a", "total": 1, "phone": "+1"})
        self.assertEqual(1, regression["counts"]["fixed_breaks"])
        self.assertEqual(0, regression["counts"]["new_breaks"])
        self.assertEqual("no-regression", regression["verdict"])

    def test_a_removed_record_is_reported_as_gone(self):
        regression = self._compare(self._baseline(BREAKING, OK), OK)
        self.assertEqual(1, regression["counts"]["gone"])
        self.assertEqual(0, regression["counts"]["new_breaks"])

    def test_records_without_the_identity_field_are_unkeyed(self):
        regression = self._compare(self._baseline(BREAKING), BREAKING, {"total": 1})
        self.assertEqual(1, regression["counts"]["unkeyed"])
        self.assertEqual(0, regression["counts"]["new_breaks"])

    def test_a_different_schema_pair_is_refused(self):
        document = self._baseline(BREAKING)
        other_to = dict(TO, required=["id"])
        with self.assertRaises(bl.BaselineError) as caught:
            bl.compare(
                document,
                scan_rows(BREAKING),
                identity=bl.identity_for("id"),
                from_schema=FROM,
                to_schema=other_to,
            )
        message = str(caught.exception)
        self.assertIn("different to schema", message)
        self.assertIn("record a new baseline", message)

    def test_a_different_identity_is_refused(self):
        with self.assertRaises(bl.BaselineError) as caught:
            bl.compare(
                self._baseline(BREAKING),
                scan_rows(BREAKING, id_field=None),
                identity=bl.identity_for(None),
                from_schema=FROM,
                to_schema=TO,
            )
        self.assertIn("different record identity", str(caught.exception))

    def test_a_different_id_field_is_refused(self):
        document = self._baseline(BREAKING)
        with self.assertRaises(bl.BaselineError):
            bl.compare(
                document,
                scan_rows(BREAKING),
                identity=bl.identity_for("other"),
                from_schema=FROM,
                to_schema=TO,
            )


class Cli(unittest.TestCase):
    def test_baseline_accepts_the_examples_breaking_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "baseline.json"
            code, out, err = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(path), "--fail-on", "never"]
            )
            self.assertEqual(0, code)
            self.assertIn("wrote baseline", err)
            self.assertTrue(path.exists())
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(8, payload["records"]["breaking"])
            self.assertEqual(12, len(payload["outcomes"]))

            code, out, _ = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(path)]
            )
            self.assertEqual(0, code)
            self.assertIn("BASELINE", out)
            self.assertIn("new breaks 0", out)
            self.assertIn("no new breaking records since the baseline", out)

    def test_a_new_break_fails_against_a_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            data = Path(directory) / "data.jsonl"
            data.write_text(
                '{"id": "3f2a1c40-1d2e-4f6a-9b7c-000000000001", "email": "a@example.com",'
                ' "total": 1.0, "currency": "USD", "phone": "+15551234567"}\n',
                encoding="utf-8",
            )
            run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            data.write_text(
                data.read_text(encoding="utf-8")
                + '{"id": "3f2a1c40-1d2e-4f6a-9b7c-000000000002", "email": "a@example.com",'
                ' "total": 1.0, "currency": "USD"}\n',
                encoding="utf-8",
            )
            code, out, _ = run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(baseline)]
            )
            self.assertEqual(1, code)
            self.assertIn("new breaks 1", out)
            self.assertIn("id=3f2a1c40-1d2e-4f6a-9b7c-000000000002", out)

    def test_a_schema_change_is_an_input_error_not_a_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            other = Path(directory) / "other.json"
            other.write_text(json.dumps(dict(NEW, required=["id"])), encoding="utf-8")
            run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            code, _, err = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", str(other),
                 "--id-field", "id", "--baseline", str(baseline)]
            )
            self.assertEqual(2, code)
            self.assertIn("different to schema", err)

    def test_fail_on_never_overrides_the_baseline(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            data = Path(directory) / "data.jsonl"
            data.write_text(
                '{"id": "3f2a1c40-1d2e-4f6a-9b7c-000000000003", "email": "a@example.com",'
                ' "total": 1.0, "currency": "USD", "phone": "+15551234567"}\n',
                encoding="utf-8",
            )
            run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            code, _, _ = run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(baseline), "--fail-on", "never"]
            )
            self.assertEqual(0, code)

    def test_tightening_gate_still_looks_at_the_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            data = Path(directory) / "data.jsonl"
            data.write_text(
                '{"id": "3f2a1c40-1d2e-4f6a-9b7c-000000000004", "email": "a@example.com",'
                ' "total": 1.0, "currency": "USD", "phone": "+15551234567"}\n'
                '{"id": "3f2a1c40-1d2e-4f6a-9b7c-000000000005", "email": "a@example.com",'
                ' "total": 1.0, "currency": "USD", "phone": "+15551234567"}\n',
                encoding="utf-8",
            )
            run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            code, _, _ = run(
                ["scan", "--data", str(data), "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(baseline), "--fail-on", "tightening"]
            )
            self.assertEqual(1, code)

    def test_json_report_carries_the_regression(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            code, out, _ = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(baseline), "--report", "json",
                 "--fail-on", "never"]
            )
            self.assertEqual(0, code)
            payload = json.loads(out)
            self.assertEqual(0, payload["regression"]["counts"]["new_breaks"])
            self.assertEqual("id-field", payload["regression"]["identity"]["mode"])
            # The absolute counts are still there; a baseline adds to the report,
            # it does not replace it.
            self.assertEqual(8, payload["records"]["counts"]["valid-old-only"])

    def test_markdown_report_states_the_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            code, out, _ = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--id-field", "id", "--baseline", str(baseline), "--report", "markdown",
                 "--fail-on", "never"]
            )
            self.assertEqual(0, code)
            self.assertIn("## Baseline comparison", out)
            self.assertIn("No new breaking records since the baseline.", out)

    def test_a_missing_baseline_file_is_an_input_error(self):
        code, _, err = run(
            ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
             "--baseline", "does-not-exist.json"]
        )
        self.assertEqual(2, code)
        self.assertTrue(err)

    def test_baseline_without_an_id_field_uses_digests_end_to_end(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "baseline.json"
            run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--write-baseline", str(baseline), "--fail-on", "never"]
            )
            payload = json.loads(baseline.read_text(encoding="utf-8"))
            self.assertEqual("record-digest", payload["identity"]["mode"])
            code, out, _ = run(
                ["scan", "--data", DATA, "--from", OLD_PATH, "--to", NEW_PATH,
                 "--baseline", str(baseline)]
            )
            self.assertEqual(0, code)
            self.assertIn("record digest", out)


def _strip(outcomes):
    """Drop the ``id:`` prefix so a test reads the identifier values."""
    return {key.split(":", 1)[1]: value for key, value in outcomes.items()}


if __name__ == "__main__":
    unittest.main()
