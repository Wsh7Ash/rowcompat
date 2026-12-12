"""Report rendering.

Values are hidden unless the caller asked for them. A migration review is
usually run against a production export, and a report pasted into a ticket
should not become a copy of the customer data it describes.
"""

from __future__ import annotations

import json

from rowcompat import refs as refs_mod
from rowcompat.impact import (
    CLASSIFICATIONS,
    INVALID_BOTH,
    VALID_BOTH,
    VALID_NEW_ONLY,
    VALID_OLD_ONLY,
    ScanResult,
)

_LABELS = {
    VALID_BOTH: "valid under both",
    VALID_OLD_ONLY: "valid today, rejected by new (breaking)",
    VALID_NEW_ONLY: "valid only under new",
    INVALID_BOTH: "invalid under both (excluded)",
}


def verdict_line(result: ScanResult) -> str:
    if result.total_records == 0:
        return "No readable records were found, so no compatibility claim can be made."
    if result.breaking == 0:
        return (
            f"No breaking records: all {result.old_valid} records valid under the old schema "
            f"remain valid under the new one."
        )
    return (
        f"{result.breaking} of {result.old_valid} records that are valid today "
        f"({_percent(result.breaking, result.old_valid)}) are rejected by the new schema."
    )


def render_text(
    result: ScanResult, *, show_values: bool = False, regression: dict | None = None
) -> str:
    lines: list[str] = []
    lines.append("rowcompat scan")
    lines.append(
        f"records: {result.total_records} read from {result.total_lines} lines, "
        f"{len(result.unreadable)} unreadable"
    )
    lines.append("")
    lines.append("RESULT  " + verdict_line(result))
    for name in CLASSIFICATIONS:
        lines.append(f"  {_LABELS[name]:<48} {result.counts[name]:>6}")
    lines.append("")

    if regression is not None:
        lines.extend(_regression_text(regression))
        lines.append("")

    if result.changes:
        lines.append(f"CHANGES ({len(result.changes)})")
        width = max(len(change.path) for change in result.changes)
        for change in result.changes:
            lines.append(
                f"  {change.cid:<4}{change.direction:<11}{change.path:<{width + 2}}"
                f"{change.kind}"
            )
            lines.append(f"      {change.detail}")
        lines.append("")
    else:
        lines.append("CHANGES  none: the two schemas describe the same constraints")
        lines.append("")

    if result.breaking:
        lines.append("ATTRIBUTION  which change explains how many breaking records")
        lines.append("  primary  = breaking records this change is the first sufficient cause for")
        lines.append("  involved = breaking records whose sufficient explanation includes this change")
        lines.append("             (one or two reverts; includes primary)")
        for change in result.changes:
            counts = result.attribution.get(change.cid, {})
            primary = counts.get("primary", 0)
            involved = counts.get("involved", 0)
            if primary or involved:
                lines.append(
                    f"  {change.cid:<4}{change.path:<40} primary={primary:<5} involved={involved}"
                )
        if result.attribution_methods:
            methods = ", ".join(
                f"{name}={count}" for name, count in result.attribution_methods.items()
            )
            lines.append(f"  method: {methods}")
        lines.append("")

    if result.examples:
        scope = "values shown" if show_values else "values hidden; pass --show-values to include them"
        lines.append(f"EXAMPLES ({scope})")
        for example in result.examples:
            identifier = f" id={example['id']}" if "id" in example else ""
            causes = ",".join(example["causes"]) or "unattributed"
            failures = "; ".join(
                f"{violation['keyword']} at {violation['path']}"
                for violation in example["violations"]
            )
            lines.append(f"  line {example['line']}{identifier}: {failures}  [{causes}]")
            if show_values and "values" in example:
                for path, value in example["values"].items():
                    lines.append(f"    {path} = {json.dumps(value, ensure_ascii=False)}")
        lines.append("")

    if result.unreadable:
        lines.append(f"UNREADABLE ({len(result.unreadable)})")
        for item in result.unreadable[:10]:
            lines.append(f"  line {item['line']}: {item['message']}")
        if len(result.unreadable) > 10:
            lines.append(f"  ... {len(result.unreadable) - 10} more")
        lines.append("")

    suggestion = result.suggestion
    if suggestion is not None:
        lines.append("COMPATIBILITY-PRESERVING SCHEMA")
        if suggestion["certified"]:
            lines.append(
                "  certified: every record valid under the old schema is accepted "
                f"({suggestion['old_valid_records']} records)"
            )
        else:
            lines.append(
                "  NOT certified: "
                f"{suggestion['unresolved_records']} previously valid records are still rejected"
            )
        minimum = _minimality_line(suggestion)
        if minimum is not None:
            lines.append("  minimum: " + minimum)
        refs_info = suggestion.get("refs")
        if refs_info:
            lines.append("  schema form: " + refs_mod.describe(refs_info))
        if suggestion["relaxed"]:
            lines.append("  relaxed:")
            for item in suggestion["relaxed"]:
                lines.append(f"    {item['id']:<4}{item['path']:<40}{item['kind']}")
        else:
            lines.append("  relaxed: none")
        if suggestion["retained"]:
            lines.append("  retained tightenings: " + ", ".join(item["id"] for item in suggestion["retained"]))
        lines.append(
            "  note: this is the smallest measured relaxation, not automatically the right "
            "one; a relaxation is a product decision."
        )
    return "\n".join(lines).rstrip() + "\n"


def render_markdown(
    result: ScanResult, *, show_values: bool = False, regression: dict | None = None
) -> str:
    lines: list[str] = []
    lines.append("# rowcompat report")
    lines.append("")
    lines.append(f"**{verdict_line(result)}**")
    lines.append("")
    lines.append(
        f"- Records read: {result.total_records} from {result.total_lines} lines "
        f"({len(result.unreadable)} unreadable)"
    )
    lines.append(f"- Valid under old schema: {result.old_valid}")
    lines.append(f"- Valid under new schema: {result.new_valid}")
    lines.append("")
    lines.append("## Classification")
    lines.append("")
    lines.append("| Class | Records |")
    lines.append("| --- | ---: |")
    for name in CLASSIFICATIONS:
        lines.append(f"| {_LABELS[name]} | {result.counts[name]} |")
    lines.append("")
    if regression is not None:
        lines.extend(_regression_markdown(regression))
        lines.append("")
    lines.append("## Changes")
    lines.append("")
    if result.changes:
        lines.append("| Id | Direction | Path | Kind | Detail |")
        lines.append("| --- | --- | --- | --- | --- |")
        for change in result.changes:
            lines.append(
                f"| {change.cid} | {change.direction} | `{change.path}` | {change.kind} "
                f"| {_escape(change.detail)} |"
            )
    else:
        lines.append("No structural changes.")
    lines.append("")
    if result.breaking:
        lines.append("## Attribution")
        lines.append("")
        lines.append("| Change | Primary cause | Records involved |")
        lines.append("| --- | ---: | ---: |")
        for change in result.changes:
            counts = result.attribution.get(change.cid, {})
            if counts.get("primary") or counts.get("involved"):
                lines.append(
                    f"| {change.cid} `{change.path}` | {counts.get('primary', 0)} "
                    f"| {counts.get('involved', 0)} |"
                )
        lines.append("")
    if result.examples:
        lines.append("## Examples")
        lines.append("")
        if not show_values:
            lines.append("_Values are hidden. Re-run with `--show-values` to include them._")
            lines.append("")
        for example in result.examples:
            causes = ", ".join(example["causes"]) or "unattributed"
            failures = "; ".join(
                f"`{violation['keyword']}` at `{violation['path']}`"
                for violation in example["violations"]
            )
            lines.append(f"- line {example['line']}: {failures} (causes: {causes})")
        lines.append("")
    if result.suggestion is not None:
        suggestion = result.suggestion
        lines.append("## Compatibility-preserving schema")
        lines.append("")
        lines.append(
            "Certified: "
            + ("yes" if suggestion["certified"] else f"no ({suggestion['unresolved_records']} still rejected)")
        )
        minimum = _minimality_line(suggestion)
        if minimum is not None:
            lines.append("")
            lines.append("Minimum: " + minimum)
        refs_info = suggestion.get("refs")
        if refs_info:
            lines.append("")
            lines.append("Schema form: " + refs_mod.describe(refs_info))
        lines.append("")
        if suggestion["relaxed"]:
            for item in suggestion["relaxed"]:
                lines.append(f"- relaxed {item['id']} `{item['path']}` ({item['kind']})")
        if suggestion["retained"]:
            lines.append(
                "- retained: " + ", ".join(item["id"] for item in suggestion["retained"])
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_json(result: ScanResult, *, regression: dict | None = None) -> str:
    payload = result.as_dict()
    if regression is not None:
        payload["regression"] = regression
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def render(
    result: ScanResult,
    fmt: str,
    *,
    show_values: bool = False,
    regression: dict | None = None,
) -> str:
    if fmt == "text":
        return render_text(result, show_values=show_values, regression=regression)
    if fmt == "markdown":
        return render_markdown(result, show_values=show_values, regression=regression)
    if fmt == "json":
        return render_json(result, regression=regression)
    raise ValueError(f"unknown report format {fmt!r}")


def _regression_gate(regression: dict) -> str:
    new = regression["counts"]["new_breaks"]
    if new == 0:
        return "no new breaking records since the baseline"
    noun = "record" if new == 1 else "records"
    return f"{new} new breaking {noun} since the baseline"


def _regression_text(regression: dict) -> list[str]:
    identity = regression["identity"]
    described = (
        f"id-field {identity['field']!r}" if identity["mode"] == "id-field" else "record digest"
    )
    counts = regression["counts"]
    accepted = regression["baseline"]
    current = regression["current"]
    lines = ["BASELINE  compared with an accepted earlier scan"]
    lines.append(f"  identity: {described}")
    lines.append(
        f"  accepted: {_count(accepted['breaking'])} breaking of {_count(accepted['records'])} records"
    )
    lines.append(
        f"  current:  {current['breaking']} breaking of {current['records']} records"
    )
    lines.append(
        "  "
        f"new breaks {counts['new_breaks']}, fixed {counts['fixed_breaks']}, "
        f"still breaking {counts['still_breaking']}, added {counts['added']}, "
        f"gone {counts['gone']}, unkeyed {counts['unkeyed']}"
    )
    lines.append("  gate: " + _regression_gate(regression))
    if regression["new_break_examples"]:
        lines.append("  new breaks:")
        for entry in regression["new_break_examples"]:
            identifier = f" id={entry['id']}" if "id" in entry else ""
            lines.append(f"    line {entry.get('line', '?')}{identifier}")
    if counts["unkeyed"]:
        lines.append(
            "  note: records without the identity field cannot be compared and are "
            "counted as unkeyed, not as new"
        )
    return lines


def _regression_markdown(regression: dict) -> list[str]:
    identity = regression["identity"]
    described = (
        f"`{identity['field']}`" if identity["mode"] == "id-field" else "record digest"
    )
    counts = regression["counts"]
    lines = ["## Baseline comparison", ""]
    lines.append(f"Identity: {described}. **{_regression_gate(regression).capitalize()}.**")
    lines.append("")
    lines.append("| Measure | Value |")
    lines.append("| --- | ---: |")
    lines.append(f"| New breaks | {counts['new_breaks']} |")
    lines.append(f"| Fixed since baseline | {counts['fixed_breaks']} |")
    lines.append(f"| Still breaking | {counts['still_breaking']} |")
    lines.append(f"| Records added | {counts['added']} |")
    lines.append(f"| Records gone | {counts['gone']} |")
    lines.append(f"| Records without identity | {counts['unkeyed']} |")
    return lines


def _count(value: object) -> str:
    return "unknown" if value is None else str(value)


_REASON_TEXT = {
    "search-incomplete": "the exact search did not finish within its budget",
    "unresolvable": "some breaking records have no measured relaxation set",
    "build-error": "a relaxation could not be applied",
}


def _minimality_line(suggestion: dict) -> str | None:
    """One line stating what the proposal's minimality claim actually is."""
    minimality = suggestion.get("minimality")
    if not minimality:
        return None
    size = minimality["size"]
    if size == 0:
        return "no measured relaxation set covers every breaking record"
    if minimality["proven"]:
        unit = "search nodes" if minimality["method"] == "branch-and-bound" else "subsets"
        return (
            f"{size} changes, proven (no smaller measured set covers every breaking "
            f"record; {minimality['search_steps']} {unit} examined)"
        )
    reason = _REASON_TEXT.get(minimality["reason"], "the search was not exhaustive")
    return (
        f"not proven ({reason}); {size} changes relaxed, "
        f"lower bound {minimality['lower_bound']}"
    )


def _percent(part: int, whole: int) -> str:
    return f"{100.0 * part / whole:.1f}%" if whole else "0%"


def _escape(text: str) -> str:
    return text.replace("|", "\\|")
