import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rowcompat.cli import main

EXAMPLES = ROOT / "examples" / "orders"
DATA = str(EXAMPLES / "records.jsonl")
OLD = str(EXAMPLES / "schema-v1.json")
NEW = str(EXAMPLES / "schema-v2.json")


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
    except SystemExit as exit_:
        code = int(exit_.code or 0)
    return code, out.getvalue(), err.getvalue()


class Demo(unittest.TestCase):
    def test_demo_prints_a_certified_report(self):
        code, out, _ = run(["demo"])
        self.assertEqual(0, code)
        self.assertIn("8 of 10 records that are valid today", out)
        self.assertIn("certified: every record valid under the old schema is accepted (10 records)", out)

    def test_demo_values_are_hidden(self):
        _, out, _ = run(["demo"])
        self.assertNotIn("secret", out)
        self.assertIn("values hidden", out)


class Scan(unittest.TestCase):
    def test_breaking_impact_exits_one(self):
        code, out, _ = run(["scan", "--data", DATA, "--from", OLD, "--to", NEW])
        self.assertEqual(1, code)
        self.assertIn("RESULT", out)

    def test_fail_on_never_exits_zero(self):
        code, _, _ = run(
            ["scan", "--data", DATA, "--from", OLD, "--to", NEW, "--fail-on", "never"]
        )
        self.assertEqual(0, code)

    def test_fail_on_tightening_with_no_breaking_records(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "ok.jsonl"
            data.write_text('{"id": "1", "email": "a@example.com", "total": 1.0, "currency": "USD", "phone": "+15551234567"}\n')
            code, _, _ = run(
                [
                    "scan",
                    "--data",
                    str(data),
                    "--from",
                    OLD,
                    "--to",
                    NEW,
                    "--fail-on",
                    "tightening",
                ]
            )
            self.assertEqual(1, code)

    def test_json_report_is_machine_readable(self):
        code, out, _ = run(
            [
                "scan",
                "--data",
                DATA,
                "--from",
                OLD,
                "--to",
                NEW,
                "--report",
                "json",
                "--fail-on",
                "never",
            ]
        )
        self.assertEqual(0, code)
        payload = json.loads(out)
        self.assertEqual(8, payload["records"]["counts"]["valid-old-only"])
        self.assertEqual(10, payload["records"]["valid_old"])
        self.assertTrue(payload["suggestion"]["certified"])

    def test_markdown_report(self):
        code, out, _ = run(
            [
                "scan",
                "--data",
                DATA,
                "--from",
                OLD,
                "--to",
                NEW,
                "--report",
                "markdown",
                "--fail-on",
                "never",
            ]
        )
        self.assertEqual(0, code)
        self.assertIn("| Class | Records |", out)
        self.assertIn("Compatibility-preserving schema".lower(), out.lower())

    def test_out_writes_a_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            code, out, err = run(
                [
                    "scan",
                    "--data",
                    DATA,
                    "--from",
                    OLD,
                    "--to",
                    NEW,
                    "--report",
                    "json",
                    "--out",
                    str(target),
                    "--fail-on",
                    "never",
                ]
            )
            self.assertEqual(0, code)
            self.assertEqual("", out)
            self.assertIn("wrote", err)
            self.assertTrue(target.exists())
            json.loads(target.read_text())


class Failures(unittest.TestCase):
    def test_unreadable_line_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "bad.jsonl"
            data.write_text('{"id": "1"}\n{broken}\n')
            code, _, err = run(["scan", "--data", str(data), "--from", OLD, "--to", NEW])
            self.assertEqual(2, code)
            self.assertIn("unreadable", err)

    def test_allow_unreadable_reports_instead_of_failing(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory) / "bad.jsonl"
            data.write_text('{"id": "1", "email": "a@example.com", "total": 1, "currency": "USD", "phone": "+15551234567"}\n{broken}\n')
            code, out, _ = run(
                [
                    "scan",
                    "--data",
                    str(data),
                    "--from",
                    OLD,
                    "--to",
                    NEW,
                    "--allow-unreadable",
                    "--fail-on",
                    "never",
                ]
            )
            self.assertEqual(0, code)
            self.assertIn("UNREADABLE", out)

    def test_unsupported_keyword_is_an_input_error(self):
        with tempfile.TemporaryDirectory() as directory:
            schema = Path(directory) / "schema.json"
            schema.write_text('{"type": "object", "if": {"required": ["a"]}}')
            code, _, err = run(["scan", "--data", DATA, "--from", OLD, "--to", str(schema)])
            self.assertEqual(2, code)
            self.assertIn("unsupported keyword", err)

    def test_missing_file_is_an_input_error(self):
        code, _, err = run(
            ["scan", "--data", "does-not-exist.jsonl", "--from", OLD, "--to", NEW]
        )
        self.assertEqual(2, code)
        self.assertTrue(err)


class Diff(unittest.TestCase):
    def test_diff_lists_changes_without_data(self):
        code, out, _ = run(["diff", "--from", OLD, "--to", NEW])
        self.assertEqual(0, code)
        self.assertIn("changes: 10", out)
        self.assertIn("required[phone]", out)

    def test_diff_json(self):
        code, out, _ = run(["diff", "--from", OLD, "--to", NEW, "--report", "json"])
        self.assertEqual(0, code)
        payload = json.loads(out)
        self.assertEqual(10, len(payload["changes"]))


class Metadata(unittest.TestCase):
    def test_version(self):
        code, out, _ = run(["--version"])
        self.assertEqual(0, code)
        self.assertIn("rowcompat 0.3.0", out)


if __name__ == "__main__":
    unittest.main()
