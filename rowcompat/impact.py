"""Classify records against two schemas, attribute failures to changes, and
propose a schema that keeps every previously valid record valid.

Attribution is measured, not inferred from the shape of the diff: a record is
re-validated against the new schema with exactly one change reverted, and the
change is only blamed if that revert makes the record pass.
"""

from __future__ import annotations

import copy
import itertools
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rowcompat import refs as refs_mod
from rowcompat.diff import Change, apply_revert, diff_schemas
from rowcompat.keys import record_digest_key, record_id_key
from rowcompat.schema import (
    SchemaError,
    Validator,
    Violation,
    check_schema,
    inline_refs,
)

VALID_BOTH = "valid-both"
VALID_OLD_ONLY = "valid-old-only"
VALID_NEW_ONLY = "valid-new-only"
INVALID_BOTH = "invalid-both"

CLASSIFICATIONS = (VALID_BOTH, VALID_OLD_ONLY, VALID_NEW_ONLY, INVALID_BOTH)

_PAIR_SEARCH_LIMIT = 14
_EXACT_COVER_LIMIT = 14
# Above the enumeration limit the cover search switches to branch-and-bound.
# The budget is counted in search nodes rather than seconds, so the verdict is
# deterministic: the same input either proves the same minimum or reports the
# same "not proven" result on every machine.
_BRANCH_NODE_BUDGET = 50_000
_FIX_ITERATION_LIMIT = 50

# The proposal search builds a fresh schema object for every candidate revert of
# every failing record, so an unbounded memo would grow with the dataset. The
# cache is keyed by object identity and holds a strong reference, which keeps the
# id from being reused; clearing it only costs a rebuild.
_VALIDATOR_CACHE_LIMIT = 512
_VALIDATOR_CACHE: dict[int, tuple[Any, Validator]] = {}


@dataclass
class Attribution:
    change_ids: list[str]
    method: str


@dataclass
class _Cover:
    relaxed: list[str]
    proven: bool
    lower_bound: int
    search_steps: int
    method: str


@dataclass(frozen=True)
class RecordOutcome:
    """One record's classification, plus the keys a baseline can recognise it by.

    Both identities are computed once, here, rather than by re-reading the
    dataset in the baseline writer: the keys must describe exactly the records
    the counts describe, and a second pass could disagree with the first.
    """

    line: int
    classification: str
    id_key: str | None
    digest_key: str


@dataclass
class ScanResult:
    total_records: int
    total_lines: int
    counts: dict[str, int]
    changes: list[Change]
    attribution: dict[str, dict[str, int]]
    attribution_methods: dict[str, int]
    examples: list[dict]
    unreadable: list[dict]
    suggestion: dict | None
    old_valid: int
    new_valid: int
    outcomes: list[RecordOutcome] = field(default_factory=list)

    @property
    def breaking(self) -> int:
        return self.counts[VALID_OLD_ONLY]

    def as_dict(self) -> dict[str, Any]:
        return {
            "records": {
                "read": self.total_records,
                "lines": self.total_lines,
                "unreadable": len(self.unreadable),
                "valid_old": self.old_valid,
                "valid_new": self.new_valid,
                "counts": {name: self.counts[name] for name in CLASSIFICATIONS},
            },
            "changes": [change.as_dict() for change in self.changes],
            "attribution": self.attribution,
            "attribution_methods": self.attribution_methods,
            "examples": self.examples,
            "unreadable": self.unreadable,
            "suggestion": self.suggestion,
        }


def scan(
    records: Iterable[tuple[int, Mapping[str, Any]]],
    from_schema: Any,
    to_schema: Any,
    *,
    id_field: str | None = None,
    max_examples: int = 3,
    suggest_fix: bool = True,
    schema_refs: str = "inline",
    show_values: bool = False,
    unreadable: Sequence[dict] | None = None,
    total_lines: int | None = None,
) -> ScanResult:
    """Compare every record against both schemas and explain the difference."""
    check_schema(from_schema)
    check_schema(to_schema)
    if schema_refs not in refs_mod.SCHEMA_FORMS:
        raise ValueError(f"unknown schema form {schema_refs!r}")

    old_validator = _validator_for(from_schema)
    new_validator = _validator_for(to_schema)
    changes = diff_schemas(from_schema, to_schema)
    by_id = {change.cid: change for change in changes}
    candidates = [change for change in changes if change.is_candidate]

    new_norm = inline_refs(to_schema)
    single_revert: dict[str, Any] = {}
    for change in candidates:
        try:
            single_revert[change.cid] = apply_revert(new_norm, change)
        except SchemaError:
            continue

    # A pair of reverts produces the same schema for every record, so the pair
    # schemas are built once and reused. Rebuilding them per record made the
    # pair search the dominant cost on datasets where many records break.
    pair_revert: dict[tuple[str, str], Any] = {}

    counts = {name: 0 for name in CLASSIFICATIONS}
    old_pass_records: list[tuple[int, Mapping[str, Any]]] = []
    examples: list[dict] = []
    attribution: dict[str, dict[str, int]] = {
        change.cid: {"primary": 0, "involved": 0} for change in changes
    }
    methods: Counter[str] = Counter()

    outcomes: list[RecordOutcome] = []
    for line, record in records:
        old_ok = old_validator.is_valid(record)
        new_ok = new_validator.is_valid(record)
        if old_ok and new_ok:
            classification = VALID_BOTH
        elif old_ok:
            classification = VALID_OLD_ONLY
        elif new_ok:
            classification = VALID_NEW_ONLY
        else:
            classification = INVALID_BOTH
        counts[classification] += 1
        outcomes.append(
            RecordOutcome(
                line=line,
                classification=classification,
                id_key=record_id_key(record, id_field),
                digest_key=record_digest_key(record),
            )
        )
        if classification == VALID_OLD_ONLY:
            old_pass_records.append((line, record))
            cause = _attribute(record, candidates, single_revert, pair_revert)
            methods[cause.method] += 1
            if cause.change_ids:
                attribution[cause.change_ids[0]]["primary"] += 1
                for cid in cause.change_ids:
                    attribution[cid]["involved"] += 1
            if len(examples) < max_examples:
                examples.append(
                    _example(
                        line,
                        record,
                        id_field,
                        new_validator.validate(record),
                        cause.change_ids,
                        cause.method,
                        show_values,
                    )
                )
        elif classification == VALID_BOTH:
            old_pass_records.append((line, record))

    suggestion = None
    if suggest_fix and counts[VALID_OLD_ONLY]:
        suggestion = _suggest(new_norm, old_pass_records, candidates, by_id)
        if schema_refs == "preserve":
            # The proposal is computed on the inlined schema; the preserved form
            # is a separate reconstruction that verifies itself, so a caller
            # can trust `refs.preserved` rather than the request flag.
            document, refs_info = refs_mod.preserve(suggestion["schema"], to_schema)
            suggestion = dict(suggestion, schema=document, refs=refs_info)

    read = sum(counts.values())
    return ScanResult(
        total_records=read,
        total_lines=total_lines if total_lines is not None else read,
        counts=counts,
        changes=changes,
        attribution=attribution,
        attribution_methods=dict(sorted(methods.items())),
        examples=examples,
        unreadable=list(unreadable or []),
        suggestion=suggestion,
        old_valid=counts[VALID_BOTH] + counts[VALID_OLD_ONLY],
        new_valid=counts[VALID_BOTH] + counts[VALID_NEW_ONLY],
        outcomes=outcomes,
    )


def _validator_for(schema: Any) -> Validator:
    key = id(schema)
    cached = _VALIDATOR_CACHE.get(key)
    if cached is not None and cached[0] is schema:
        return cached[1]
    validator = Validator(schema)
    if len(_VALIDATOR_CACHE) > _VALIDATOR_CACHE_LIMIT:
        _VALIDATOR_CACHE.clear()
    _VALIDATOR_CACHE[key] = (schema, validator)
    return validator


def _order(cid: str) -> int:
    digits = cid[1:]
    return int(digits) if digits.isdigit() else 0


def _validates(schema: Any, record: Mapping[str, Any]) -> bool:
    if schema is None:
        return False
    return _validator_for(schema).is_valid(record)


def _attribute(
    record: Mapping[str, Any],
    candidates: list[Change],
    single_revert: dict[str, Any],
    pair_revert: dict[tuple[str, str], Any],
) -> Attribution:
    sufficient = [
        change.cid
        for change in candidates
        if _validates(single_revert.get(change.cid), record)
    ]
    if sufficient:
        return Attribution(sorted(sufficient, key=_order), "single-change")

    if 1 < len(candidates) <= _PAIR_SEARCH_LIMIT:
        for left, right in itertools.combinations(candidates, 2):
            combined = _pair_schema(left, right, single_revert, pair_revert)
            if combined is not None and _validates(combined, record):
                return Attribution(sorted([left.cid, right.cid], key=_order), "two-change")

    return Attribution([], "unattributed")


def _pair_schema(
    left: Change,
    right: Change,
    single_revert: dict[str, Any],
    pair_revert: dict[tuple[str, str], Any],
) -> Any:
    """The schema produced by reverting ``left`` and then ``right``.

    A pair of reverts produces the same schema for every record, so the result
    is cached and reused. ``None`` means the pair cannot be built.
    """
    key = (left.cid, right.cid)
    if key not in pair_revert:
        first = single_revert.get(left.cid)
        second = single_revert.get(right.cid)
        combined = None
        if first is not None and second is not None:
            try:
                combined = apply_revert(first, right)
            except SchemaError:
                combined = None
        pair_revert[key] = combined
    return pair_revert[key]


def _minimal_reverts(
    record: Mapping[str, Any], candidates: list[Change], base: Any
) -> list[str]:
    """Changes whose revert is needed to make ``record`` valid again.

    A record can be broken by more than one change at once (a missing required
    property and a tightened bound, for example), so a single-revert search is
    not enough. Each step reverts the change that removes the most violations;
    the walk stops when the record passes or when no remaining change helps.
    """
    chosen: list[str] = []
    current = base
    remaining = len(_validator_for(current).validate(record))
    while remaining:
        step: tuple[Any, str] | None = None
        step_count = remaining
        for change in candidates:
            if change.cid in chosen:
                continue
            try:
                candidate = apply_revert(current, change)
            except SchemaError:
                continue
            count = len(_validator_for(candidate).validate(record))
            if count < step_count:
                step, step_count = (candidate, change.cid), count
        if step is None:
            return []
        current, cid = step
        chosen.append(cid)
        remaining = step_count
    return chosen


def _example(
    line: int,
    record: Mapping[str, Any],
    id_field: str | None,
    violations: list[Violation],
    causes: list[str],
    method: str,
    show_values: bool,
) -> dict:
    payload: dict[str, Any] = {
        "line": line,
        "violations": [violation.as_dict() for violation in violations],
        "causes": causes,
        "method": method,
    }
    if id_field is not None and id_field in record:
        identifier = record[id_field]
        if isinstance(identifier, (str, int, float)) and not isinstance(identifier, bool):
            payload["id"] = identifier
    if show_values:
        payload["values"] = {
            violation.path: _value_at(record, violation.path) for violation in violations
        }
    return payload


def _value_at(record: Any, path: str) -> Any:
    """Resolve a validator path such as ``$.items[2].name`` against a record."""
    node = record
    for raw in path.lstrip("$").split("."):
        if not raw:
            continue
        name, _, rest = raw.partition("[")
        if name:
            if not isinstance(node, dict) or name not in node:
                return None
            node = node[name]
        if rest:
            index_text = rest.rstrip("]")
            if not index_text.isdigit():
                return None
            index = int(index_text)
            if not isinstance(node, list) or index >= len(node):
                return None
            node = node[index]
    return node


def _sufficient_sets(
    record: Mapping[str, Any],
    candidates: list[Change],
    base: Any,
    single_revert: dict[str, Any],
    pair_revert: dict[tuple[str, str], Any],
) -> list[frozenset[str]]:
    """Every measured set of reverts that makes ``record`` pass again.

    Singles and pairs are exhaustive for their sizes. A record that needs more
    than two reverts contributes the greedy walk's set, which is sufficient but
    not proven minimal; the cover search treats it as one option, not as the
    only one.
    """
    singles = [
        change.cid
        for change in candidates
        if _validates(single_revert.get(change.cid), record)
    ]
    if singles:
        return [frozenset((cid,)) for cid in singles]

    pairs: list[frozenset[str]] = []
    if 1 < len(candidates) <= _PAIR_SEARCH_LIMIT:
        for left, right in itertools.combinations(candidates, 2):
            combined = _pair_schema(left, right, single_revert, pair_revert)
            if combined is not None and _validates(combined, record):
                pairs.append(frozenset((left.cid, right.cid)))
    if pairs:
        return pairs

    walk = _minimal_reverts(record, candidates, base)
    return [frozenset(walk)] if walk else []


def _minimum_cover(
    failing: list[Mapping[str, Any]],
    candidates: list[Change],
    base: Any,
    single_revert: dict[str, Any],
    pair_revert: dict[tuple[str, str], Any],
) -> tuple[_Cover, int]:
    """Smallest measured set of relaxations that clears every failing record.

    The search is exact for up to ``_EXACT_COVER_LIMIT`` candidate changes by
    enumeration, and exact above it by branch-and-bound within
    ``_BRANCH_NODE_BUDGET`` nodes. If the budget runs out the previous greedy
    loop supplies a proposal and the result is reported as unproven.

    Returns the cover and the number of failing records for which no relaxation
    set could be measured at all.
    """
    signatures: set[frozenset[frozenset[str]]] = set()
    unresolvable = 0
    for record in failing:
        sets = _sufficient_sets(record, candidates, base, single_revert, pair_revert)
        if not sets:
            unresolvable += 1
            continue
        signatures.add(frozenset(sets))

    if not signatures:
        return _Cover([], True, 0, 0, "exact"), unresolvable

    lower_bound = max(min(len(option) for option in signature) for signature in signatures)
    ordered = sorted(candidates, key=lambda change: _order(change.cid))

    if len(ordered) <= _EXACT_COVER_LIMIT:
        return _enumerate_cover(signatures, ordered, lower_bound), unresolvable

    relaxed, steps = _branch_and_bound(signatures, ordered, _BRANCH_NODE_BUDGET)
    if relaxed is not None:
        return _Cover(relaxed, True, lower_bound, steps, "branch-and-bound"), unresolvable

    # The budget ran out before the search could prove anything, so the greedy
    # loop supplies a usable proposal and the report says the minimum was not
    # established.
    fallback = _greedy_relaxation(base, failing, candidates)
    return _Cover(fallback, False, lower_bound, steps, "greedy"), unresolvable


def _enumerate_cover(
    signatures: set[frozenset[frozenset[str]]],
    ordered: list[Change],
    lower_bound: int,
) -> _Cover:
    """Exhaustive search for small candidate sets.

    Subsets are enumerated in increasing size and lexicographic order, so the
    first covering subset is both minimum and the lexicographically first one.
    """
    examined = 0
    for size in range(lower_bound, len(ordered) + 1):
        for combo in itertools.combinations(ordered, size):
            examined += 1
            chosen = frozenset(change.cid for change in combo)
            if all(any(option <= chosen for option in signature) for signature in signatures):
                return _Cover(
                    [change.cid for change in combo], True, lower_bound, examined, "exact"
                )
    # Every signature is non-empty, so the full candidate set always covers.
    return _Cover([], False, lower_bound, examined, "exact")


def _branch_and_bound(
    signatures: set[frozenset[frozenset[str]]],
    ordered: list[Change],
    budget: int,
) -> tuple[list[str] | None, int]:
    """Exact minimum cover by branch-and-bound, for more candidates than enumeration.

    Each uncovered record is a constraint that must be satisfied by including
    one of its measured sufficient sets, so the search branches on constraints
    rather than on individual changes. A branch is pruned when the changes
    already chosen plus the cheapest way to satisfy every remaining constraint
    cannot beat the best cover found so far. The search is exhaustive within
    ``budget`` nodes; when the budget runs out it returns ``None`` and the
    caller falls back to greedy and reports the result as unproven.

    The search starts from a deterministic greedy cover, so it only has to
    prove that no smaller cover exists. The result is therefore stable across
    runs; the enumeration path used for small candidate sets additionally
    guarantees the lexicographically first minimum.
    """
    position = {change.cid: index for index, change in enumerate(ordered)}

    constraints: list[list[frozenset[str]]] = []
    for signature in signatures:
        options = sorted(
            signature,
            key=lambda option: (
                len(option),
                tuple(sorted(position[cid] for cid in option)),
            ),
        )
        minimal: list[frozenset[str]] = []
        for option in options:
            if not any(kept <= option for kept in minimal):
                minimal.append(option)
        constraints.append(minimal)
    # The third key makes the order total, so the search does not depend on the
    # iteration order of the signature set (which varies with hash seeds).
    constraints.sort(
        key=lambda options: (
            len(options),
            min(len(option) for option in options),
            tuple(
                sorted(tuple(sorted(position[cid] for cid in option)) for option in options)
            ),
        )
    )

    def greedy_seed() -> tuple[int, ...]:
        """A valid cover to prune against, chosen deterministically."""
        chosen: set[str] = set()
        uncovered = list(constraints)
        while uncovered:
            best_option: frozenset[str] | None = None
            best_key: tuple[int, int, tuple[int, ...]] | None = None
            for options in uncovered:
                for option in options:
                    gain = sum(
                        1 for item in uncovered if any(candidate <= option for candidate in item)
                    )
                    key = (
                        gain,
                        -len(option - chosen),
                        tuple(sorted(position[cid] for cid in option)),
                    )
                    if best_key is None or key > best_key:
                        best_key, best_option = key, option
            if best_option is None:
                break
            chosen |= best_option
            uncovered = [
                item for item in uncovered if not any(candidate <= chosen for candidate in item)
            ]
        return tuple(sorted(position[cid] for cid in chosen))

    seed = greedy_seed()
    best: tuple[int, ...] | None = seed
    best_size = len(seed)
    steps = 0
    exhausted = False

    def cheapest(uncovered: list[list[frozenset[str]]], chosen: frozenset[str]) -> int:
        """Fewest additional changes any single remaining constraint can need."""
        return max(min(len(option - chosen) for option in options) for options in uncovered)

    def search(chosen: frozenset[str], uncovered: list[list[frozenset[str]]]) -> None:
        nonlocal best, best_size, steps, exhausted
        steps += 1
        if steps > budget:
            exhausted = True
            return
        if not uncovered:
            key = tuple(sorted(position[cid] for cid in chosen))
            if len(key) < best_size:
                best, best_size = key, len(key)
            return
        # Only a strictly smaller cover is interesting: the seed already
        # supplies a valid one, and equal-size alternatives would not change
        # the answer.
        if len(chosen) + cheapest(uncovered, chosen) >= best_size:
            return
        options = min(
            uncovered,
            key=lambda item: (len(item), min(len(option - chosen) for option in item)),
        )
        for option in options:
            merged = chosen | option
            remaining = [
                item
                for item in uncovered
                if not any(candidate <= merged for candidate in item)
            ]
            search(merged, remaining)
            if exhausted:
                return

    try:
        search(frozenset(), constraints)
    except RecursionError:
        # The search is depth-first and its depth is bounded by the size of the
        # seed cover. A diff with hundreds of candidate changes can exceed
        # Python's recursion limit, which is a reason to stop proving, not a
        # reason to fail the scan.
        return None, steps
    if exhausted or best is None:
        return None, steps
    return [ordered[index].cid for index in best], steps


def _greedy_relaxation(
    base: Any,
    failing: list[Mapping[str, Any]],
    candidates: list[Change],
) -> list[str]:
    """Fallback for more candidate changes than the exact search will take."""
    relaxed: list[str] = []
    current = copy.deepcopy(base)
    remaining = list(candidates)
    by_id = {change.cid: change for change in candidates}

    for _ in range(_FIX_ITERATION_LIMIT):
        still_failing = [record for record in failing if not _validates(current, record)]
        if not still_failing:
            break
        votes: Counter[str] = Counter()
        for record in still_failing:
            for cid in _minimal_reverts(record, remaining, current):
                votes[cid] += 1
        if not votes:
            break
        cid = min(votes.items(), key=lambda item: (-item[1], _order(item[0])))[0]
        change = by_id.get(cid)
        if change is None:
            break
        try:
            current = apply_revert(current, change)
        except SchemaError:
            break
        relaxed.append(cid)
        remaining = [item for item in remaining if item.cid != cid]
    return relaxed


def _suggest(
    new_norm: Any,
    old_pass_records: list[tuple[int, Mapping[str, Any]]],
    candidates: list[Change],
    by_id: dict[str, Change],
) -> dict:
    """Propose the smallest measured set of relaxations that clears every record.

    The proposal is verified by re-validating every previously valid record
    against it. When that verification fails, the result says so instead of
    being presented as safe.
    """
    failing = [
        record for _, record in old_pass_records if not _validates(new_norm, record)
    ]

    single_revert: dict[str, Any] = {}
    for change in candidates:
        try:
            single_revert[change.cid] = apply_revert(new_norm, change)
        except SchemaError:
            continue
    pair_revert: dict[tuple[str, str], Any] = {}

    cover, unresolvable = _minimum_cover(
        failing, candidates, new_norm, single_revert, pair_revert
    )

    current = copy.deepcopy(new_norm)
    build_errors: list[str] = []
    for cid in cover.relaxed:
        change = by_id.get(cid)
        if change is None:
            build_errors.append(cid)
            continue
        try:
            current = apply_revert(current, change)
        except SchemaError:
            build_errors.append(cid)

    unresolved = [line for line, record in old_pass_records if not _validates(current, record)]
    retained = [change.cid for change in candidates if change.cid not in cover.relaxed]

    if build_errors:
        reason = "build-error"
    elif unresolvable:
        reason = "unresolvable"
    elif cover.method == "greedy":
        reason = "search-incomplete"
    else:
        reason = None

    return {
        "certified": not unresolved,
        "old_valid_records": len(old_pass_records),
        "unresolved_records": len(unresolved),
        "unresolved_examples": unresolved[:3],
        "relaxed": [
            {
                "id": cid,
                "path": by_id[cid].path,
                "kind": by_id[cid].kind,
                "detail": by_id[cid].detail,
            }
            for cid in sorted(cover.relaxed, key=_order)
        ],
        "retained": [
            {"id": cid, "path": by_id[cid].path, "kind": by_id[cid].kind} for cid in retained
        ],
        "minimality": {
            "proven": cover.proven and reason is None,
            "method": cover.method,
            "size": len(cover.relaxed),
            "lower_bound": cover.lower_bound,
            "search_steps": cover.search_steps,
            "candidate_changes": len(candidates),
            "unresolvable_records": unresolvable,
            "build_errors": build_errors,
            "reason": reason,
        },
        "schema": current,
    }
