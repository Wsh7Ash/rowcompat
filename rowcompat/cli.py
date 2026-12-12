"""Command line interface.

Exit codes are part of the contract, so a CI job can gate on them:
  0  no blocking finding (or the gate was disabled)
  1  blocking finding: breaking records, or any tightening change with
     ``--fail-on tightening``
  2  the input could not be read or is outside the supported schema subset
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rowcompat import __version__
from rowcompat import baseline as baseline_mod
from rowcompat import refs as refs_mod
from rowcompat.diff import diff_schemas
from rowcompat.impact import scan
from rowcompat.reader import RecordError, read_records
from rowcompat.report import render
from rowcompat.schema import SchemaError, check_schema

PROG = "rowcompat"
DEFAULT_EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "orders"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Report which stored records a JSON Schema change would break, "
            "attribute each failure to a specific change, and propose a schema "
            "that keeps previously valid records valid."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan_parser = subparsers.add_parser(
        "scan", help="check a dataset against an old and a new schema"
    )
    scan_parser.add_argument("--data", required=True, help="JSONL, JSON array, or CSV records")
    scan_parser.add_argument("--from", dest="from_path", required=True, help="current schema")
    scan_parser.add_argument("--to", dest="to_path", required=True, help="proposed schema")
    scan_parser.add_argument(
        "--format",
        default="auto",
        choices=("auto", "jsonl", "json", "csv"),
        help="dataset format (default: detect)",
    )
    scan_parser.add_argument("--id-field", default=None, help="field to cite in examples")
    scan_parser.add_argument(
        "--report", default="text", choices=("text", "json", "markdown"), help="report format"
    )
    scan_parser.add_argument("--out", default="-", help="output path, or - for stdout")
    scan_parser.add_argument(
        "--max-examples", type=int, default=3, help="how many breaking records to show"
    )
    scan_parser.add_argument(
        "--fail-on",
        default="breaking",
        choices=("breaking", "tightening", "never"),
        help="what makes the command exit 1 (default: breaking records)",
    )
    scan_parser.add_argument(
        "--no-suggest-fix",
        action="store_true",
        help="skip the compatibility-preserving schema proposal",
    )
    scan_parser.add_argument(
        "--schema-refs",
        default="inline",
        choices=refs_mod.SCHEMA_FORMS,
        help=(
            "shape of the proposed schema: inline expands every $ref, preserve keeps "
            "$defs and $ref and verifies the result (default: inline)"
        ),
    )
    scan_parser.add_argument(
        "--write-schema",
        default=None,
        help="write the compatibility-preserving schema to a file",
    )
    scan_parser.add_argument(
        "--show-values",
        action="store_true",
        help="include failing values in examples (off by default: records may be production data)",
    )
    scan_parser.add_argument(
        "--allow-unreadable",
        action="store_true",
        help="treat unreadable dataset lines as reported data instead of an input error",
    )
    scan_parser.add_argument(
        "--baseline",
        default=None,
        help="compare against a baseline written by --write-baseline and gate on new breaks",
    )
    scan_parser.add_argument(
        "--write-baseline",
        default=None,
        help="record this run's outcome as the accepted baseline",
    )

    diff_parser = subparsers.add_parser(
        "diff", help="show the structural change between two schemas without data"
    )
    diff_parser.add_argument("--from", dest="from_path", required=True)
    diff_parser.add_argument("--to", dest="to_path", required=True)
    diff_parser.add_argument("--report", default="text", choices=("text", "json", "markdown"))
    diff_parser.add_argument("--out", default="-")

    demo_parser = subparsers.add_parser(
        "demo", help="run the bundled example and print its report"
    )
    demo_parser.add_argument("--data", default=None, help="override the bundled dataset")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            return _scan(args)
        if args.command == "diff":
            return _diff(args)
        if args.command == "demo":
            return _demo(args)
    except (SchemaError, RecordError, baseline_mod.BaselineError) as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"{PROG}: {error}", file=sys.stderr)
        return 2
    parser.error("unknown command")
    return 2


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _load_schema(path: str) -> object:
    text = _read_text(path)
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise SchemaError(f"{path}: not valid JSON: {error}") from error
    check_schema(document)
    return document


def _scan(args: argparse.Namespace) -> int:
    from_schema = _load_schema(args.from_path)
    to_schema = _load_schema(args.to_path)
    text = _read_text(args.data)
    source = read_records(text, path=args.data, fmt=args.format, schema=to_schema)
    if source.errors and not args.allow_unreadable:
        detail = "; ".join(
            f"line {item['line']}: {item['message']}" for item in source.errors[:3]
        )
        raise RecordError(
            f"{args.data}: {len(source.errors)} unreadable line(s) ({detail}). "
            "Fix the data or pass --allow-unreadable to report them instead."
        )

    result = scan(
        source.records,
        from_schema,
        to_schema,
        id_field=args.id_field,
        max_examples=max(0, args.max_examples),
        suggest_fix=not args.no_suggest_fix,
        schema_refs=args.schema_refs,
        show_values=args.show_values,
        unreadable=source.errors,
        total_lines=source.total_lines,
    )
    if args.write_schema and result.suggestion is None:
        print(
            f"{PROG}: no compatibility-preserving schema was built, so there is nothing "
            f"to write to {args.write_schema} (no breaking records, or --no-suggest-fix)",
            file=sys.stderr,
        )
        return 2
    identity = baseline_mod.identity_for(args.id_field)
    regression = None
    if args.baseline:
        document = baseline_mod.read(_read_text(args.baseline), path=args.baseline)
        regression = baseline_mod.compare(
            document,
            result,
            identity=identity,
            from_schema=from_schema,
            to_schema=to_schema,
            max_examples=max(0, args.max_examples),
        )

    output = render(result, args.report, show_values=args.show_values, regression=regression)
    _write(args.out, output)

    if args.write_schema:
        Path(args.write_schema).write_text(
            refs_mod.render_document(result.suggestion["schema"]), encoding="utf-8"
        )
        print(f"wrote schema {args.write_schema}", file=sys.stderr)

    if args.write_baseline:
        document = baseline_mod.build(result, from_schema, to_schema, identity)
        Path(args.write_baseline).write_text(
            baseline_mod.render_document(document), encoding="utf-8"
        )
        print(f"wrote baseline {args.write_baseline}", file=sys.stderr)

    if args.fail_on == "never":
        return 0
    if args.fail_on == "tightening" and any(
        change.direction == "tightening" for change in result.changes
    ):
        return 1
    if args.fail_on == "breaking":
        # With a baseline the gate is about change, not about the absolute
        # count: an accepted break must not fail every future run, which is
        # how a gate gets switched off.
        if regression is not None:
            return 1 if regression["counts"]["new_breaks"] else 0
        return 1 if result.breaking > 0 else 0
    return 0


def _diff(args: argparse.Namespace) -> int:
    from_schema = _load_schema(args.from_path)
    to_schema = _load_schema(args.to_path)
    changes = diff_schemas(from_schema, to_schema)
    if args.report == "json":
        payload = {"changes": [change.as_dict() for change in changes]}
        output = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    else:
        lines = [f"changes: {len(changes)}"]
        for change in changes:
            lines.append(
                f"  {change.cid:<4}{change.direction:<11}{change.path:<40}{change.kind}"
            )
            lines.append(f"      {change.detail}")
        output = "\n".join(lines) + "\n"
    _write(args.out, output)
    return 0


def _demo(args: argparse.Namespace) -> int:
    root = DEFAULT_EXAMPLES
    data = args.data or str(root / "records.jsonl")
    from_schema = _load_schema(str(root / "schema-v1.json"))
    to_schema = _load_schema(str(root / "schema-v2.json"))
    source = read_records(_read_text(data), path=data, schema=to_schema)
    result = scan(
        source.records,
        from_schema,
        to_schema,
        id_field="id",
        max_examples=3,
        suggest_fix=True,
    )
    print(render(result, "text"))
    return 0 if result.suggestion and result.suggestion["certified"] else 1


def _write(path: str, text: str) -> None:
    if path == "-":
        sys.stdout.write(text)
        return
    Path(path).write_text(text, encoding="utf-8")
    print(f"wrote {path}", file=sys.stderr)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
