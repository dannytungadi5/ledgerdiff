"""Key based matching.

Rows that share a key are paired by cost, never by their position in the file.
This module owns the pairing rules and the ``match`` entry point; record
building lives in :mod:`ledgerdiff.records` and the reason vocabulary lives in
:mod:`ledgerdiff.findings`. The names that used to live here are re-exported so
existing imports keep working.
"""

from __future__ import annotations

import hashlib
import itertools
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

from .dates import compare_dates
from .findings import (
    Finding,
    _account_presence_findings,
    _balance_findings,
    _classify,
    _describe_record,
    _duplicate_findings,
    _field_order_findings,
    _problem_message,
)
from .model import InputError, canonical_decimal, decimal_policy, format_decimal, normalize_header
from .records import (
    Prepared,
    Record,
    _fingerprint,
    prepare_directory,
    prepare_table,
)

__all__ = [
    "Finding",
    "MatchConfig",
    "MatchResult",
    "Prepared",
    "Record",
    "Tolerance",
    "explain_key",
    "match",
    "prepare_directory",
    "prepare_table",
]

MAX_ENUMERATED_GROUP = 7
# Above this many rows on one side, one key group costs more memory than the
# guard can see: the greedy pass builds every candidate pair, which is the
# product of the two sides. A group of 1,000 by 1,000 reached 835 MiB from a
# 100 KB file, and 2,000 by 2,000 was killed by the kernel. The cap turns that
# into a refusal that names the key, the counts and the flag.
MAX_GROUP_ROWS = 400

@dataclass
class Tolerance:
    """How close two amounts must be to count as the same amount."""

    absolute: Decimal = Decimal("0")
    relative_percent: Optional[Decimal] = None
    relative_cap: Optional[Decimal] = None
    inclusive: bool = True

    def threshold(self, left: Decimal, right: Decimal) -> Decimal:
        limit = self.absolute
        if self.relative_percent is not None and self.relative_cap is not None:
            base = max(abs(left), abs(right))
            relative = base * self.relative_percent / Decimal(100)
            limit = max(limit, min(relative, self.relative_cap))
        return limit

    def within(self, left: Decimal, right: Decimal) -> Tuple[bool, Decimal, Decimal]:
        with decimal_policy():
            delta = abs(left - right)
            limit = self.threshold(left, right)
            if self.inclusive:
                return delta <= limit, delta, limit
            return delta < limit, delta, limit

    def describe(self) -> str:
        text = "absolute %s" % format_decimal(self.absolute)
        if self.relative_percent is not None:
            text += ", relative %s%% capped at %s" % (
                format_decimal(self.relative_percent),
                format_decimal(self.relative_cap),
            )
        text += ", %s" % ("boundary included" if self.inclusive else "boundary excluded")
        return text

@dataclass
class MatchConfig:
    key_columns: Sequence[str] = ("id",)
    amount_column: str = "amount"
    date_column: str = "date"
    compare_columns: Sequence[str] = ()
    tolerance: Tolerance = field(default_factory=Tolerance)
    date_granularity: str = "day"
    max_group_size: int = MAX_ENUMERATED_GROUP
    account_column: Optional[str] = None
    balance_check: bool = True
    compare_all: bool = False
    date_order: str = "auto"
    double_post_hint: bool = False

@dataclass
class KeyDecision:
    """What the reconciliation decided about one key group.

    The text report, the JSON report and ``--explain-key`` all read this, so
    there is one decision with three views instead of two computations that can
    disagree.
    """

    account: Optional[str]
    key_text: str
    pairs: List[Tuple[Record, Record]] = field(default_factory=list)
    identical_pairs: int = 0
    left_only: List[Record] = field(default_factory=list)
    right_only: List[Record] = field(default_factory=list)
    notes: List[Tuple[str, str]] = field(default_factory=list)
    account_missing: bool = False
    decision_id: str = ""
    key_parts: Tuple[str, ...] = ()

    @property
    def matched(self) -> int:
        return len(self.pairs)


@dataclass
class MatchResult:
    matched: int = 0
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
    decisions: List[KeyDecision] = field(default_factory=list)
    bad_rows: List[Record] = field(default_factory=list)
    compared_columns: List[str] = field(default_factory=list)
    compared_keys: List[str] = field(default_factory=list)
    ignored_columns: List[str] = field(default_factory=list)
    column_names: Dict[str, str] = field(default_factory=dict)

    @property
    def differences(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == "difference"]

    @property
    def notes(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == "note"]

def _header_map(prepared: Prepared) -> Dict[str, str]:
    """Canonical column name to the spelling this side uses for it."""

    if prepared.parts:
        mapping: Dict[str, str] = {}
        for part in prepared.parts:
            for canonical, display in part.header_map.items():
                mapping.setdefault(canonical, display)
        return mapping
    return dict(prepared.header_map)


def _harmonise_columns(
    left: Prepared, right: Prepared, config: MatchConfig
) -> Tuple[List[str], List[str], List[Finding], List[str]]:
    """Work out which columns can be compared across both sides.

    Columns are matched on their canonical name, so a difference in
    capitalisation or spacing is not a difference in schema, and the spelling
    each file uses is what the report shows. A column that only some files
    carry is a schema fact about those files, not an empty cell.
    """

    left_map = _header_map(left)
    right_map = _header_map(right)
    reserved = {normalize_header(name) for name in config.key_columns}
    reserved |= {normalize_header(config.amount_column), normalize_header(config.date_column)}

    if config.compare_all:
        wanted: List[str] = []
        for canonical in list(left_map) + list(right_map):
            if canonical in reserved or canonical in wanted:
                continue
            wanted.append(canonical)
    else:
        wanted = []
        for name in config.compare_columns:
            canonical = normalize_header(name)
            if canonical and canonical not in wanted:
                wanted.append(canonical)

    compared_keys: List[str] = []
    compared: List[str] = []
    findings: List[Finding] = []
    for canonical in wanted:
        display = left_map.get(canonical) or right_map.get(canonical) or canonical
        in_left = canonical in left_map
        in_right = canonical in right_map
        if in_left and in_right:
            compared_keys.append(canonical)
            compared.append(display)
            continue
        side = "a" if in_left else "b"
        code = "column_missing_in_b" if in_left else "column_missing_in_a"
        findings.append(
            Finding(
                code=code,
                severity="difference",
                key=display,
                message="column %r exists in %s but not on the other side, so it cannot be compared"
                % (display, side),
                detail={"column": display, "side": side},
            )
        )

    for side, prepared, side_map in (("a", left, left_map), ("b", right, right_map)):
        if not prepared.parts:
            continue
        for part in prepared.parts:
            for canonical in compared_keys:
                if canonical in part.header_map:
                    continue
                display = side_map.get(canonical) or canonical
                findings.append(
                    Finding(
                        code="column_missing_in_file",
                        severity="difference",
                        key=display,
                        message="column %r is compared on other files but %s does not have it"
                        % (display, part.table.path),
                        detail={
                            "column": display,
                            "side": side,
                            "file": part.table.path,
                        },
                    )
                )

    flagged = {finding.detail["column"] for finding in findings}
    ignored = [
        display
        for canonical, display in list(left_map.items()) + list(right_map.items())
        if canonical not in reserved
        and canonical not in compared_keys
        and display not in flagged
    ]
    unique_ignored: List[str] = []
    for column in ignored:
        if column not in unique_ignored:
            unique_ignored.append(column)
    return compared, compared_keys, findings, unique_ignored


def _pair_cost(left: Record, right: Record, config: MatchConfig) -> Tuple[Decimal, ...]:
    amount_bad = Decimal(1)
    ratio = Decimal(0)
    if left.amount is not None and right.amount is not None:
        within, delta, _limit = config.tolerance.within(left.amount, right.amount)
        amount_bad = Decimal(0) if within else Decimal(1)
        with decimal_policy():
            base = max(abs(left.amount), abs(right.amount), Decimal(1))
            ratio = (delta / base).quantize(Decimal("0.000001"))
    comparison = compare_dates(left.moment, right.moment, config.date_granularity)
    date_bad = Decimal(0) if comparison.equal else Decimal(1)
    day_delta = Decimal(abs(comparison.day_delta or 0))
    weighted = amount_bad * 2 + date_bad
    return (weighted, amount_bad, date_bad, ratio, day_delta)

def _assign(
    left_rows: Sequence[Record],
    right_rows: Sequence[Record],
    config: MatchConfig,
) -> Tuple[List[Tuple[Record, Record]], List[Record], List[Record], List[Tuple[str, str]]]:
    """Pair two sets of rows that share a key.

    Returns the pairs, the unpaired rows on each side and any notes as
    ``(code, message)`` tuples.
    """

    if not left_rows or not right_rows:
        return [], list(left_rows), list(right_rows), []

    left_rows = list(left_rows)
    right_rows = list(right_rows)
    swapped = len(left_rows) > len(right_rows)
    smaller, larger = (right_rows, left_rows) if swapped else (left_rows, right_rows)

    cache: Dict[Tuple[int, int], Tuple[Decimal, ...]] = {}

    def cached_cost(small_index: int, large_index: int) -> Tuple[Decimal, ...]:
        cache_key = (small_index, large_index)
        if cache_key not in cache:
            if swapped:
                cache[cache_key] = _pair_cost(larger[large_index], smaller[small_index], config)
            else:
                cache[cache_key] = _pair_cost(smaller[small_index], larger[large_index], config)
        return cache[cache_key]

    notes: List[Tuple[str, str]] = []

    biggest = max(len(smaller), len(larger))
    if biggest > MAX_GROUP_ROWS:
        raise InputError(
            "key %r appears %d time(s) in one file and %d time(s) in the other, above the "
            "limit of %d rows per key; a group that size costs memory as the product of the "
            "two sides, so it is refused rather than attempted. Split the file by account or "
            "by key and compare the parts"
            % (
                (left_rows[0].key if left_rows else right_rows[0].key),
                len(left_rows),
                len(right_rows),
                MAX_GROUP_ROWS,
            )
        )

    if biggest > config.max_group_size:
        candidates = []
        for small_index in range(len(smaller)):
            for large_index in range(len(larger)):
                candidates.append((cached_cost(small_index, large_index), small_index, large_index))
        candidates.sort()
        used_small = set()
        used_large = set()
        pairs: List[Tuple[Record, Record]] = []
        for _cost, small_index, large_index in candidates:
            if small_index in used_small or large_index in used_large:
                continue
            used_small.add(small_index)
            used_large.add(large_index)
            if swapped:
                pairs.append((larger[large_index], smaller[small_index]))
            else:
                pairs.append((smaller[small_index], larger[large_index]))
        notes.append(
            (
                "large_group_greedy",
                "key appears %d time(s) in one file and %d time(s) in the other, above the "
                "exact pairing limit of %d; rows were paired greedily so the pairing may "
                "not be optimal" % (len(left_rows), len(right_rows), config.max_group_size),
            )
        )
        used_left = {id(pair[0]) for pair in pairs}
        used_right = {id(pair[1]) for pair in pairs}
        return (
            pairs,
            [row for row in left_rows if id(row) not in used_left],
            [row for row in right_rows if id(row) not in used_right],
            notes,
        )

    best_cost: Optional[Tuple[Decimal, ...]] = None
    best_assignments: List[Tuple[int, ...]] = []
    for assignment in itertools.permutations(range(len(larger)), len(smaller)):
        total = [Decimal(0)] * 5
        for small_index, large_index in enumerate(assignment):
            cost = cached_cost(small_index, large_index)
            for position in range(5):
                total[position] += cost[position]
        total_tuple = tuple(total)
        if best_cost is None or total_tuple < best_cost:
            best_cost = total_tuple
            best_assignments = [assignment]
        elif total_tuple == best_cost:
            best_assignments.append(assignment)

    assignment = best_assignments[0]
    pairs = []
    for small_index, large_index in enumerate(assignment):
        if swapped:
            pairs.append((larger[large_index], smaller[small_index]))
        else:
            pairs.append((smaller[small_index], larger[large_index]))

    if len(best_assignments) > 1:
        alternatives = []
        for candidate in best_assignments[1:3]:
            rendered = []
            for small_index, large_index in enumerate(candidate):
                if swapped:
                    rendered.append("a%d<->b%d" % (larger[large_index].line, smaller[small_index].line))
                else:
                    rendered.append("a%d<->b%d" % (smaller[small_index].line, larger[large_index].line))
            alternatives.append(", ".join(rendered))
        notes.append(
            (
                "ambiguous_pairing",
                "%d pairings explain this key equally well; reported %s, other candidates: %s"
                % (
                    len(best_assignments),
                    ", ".join("a%d<->b%d" % (left.line, right.line) for left, right in pairs),
                    " | ".join(alternatives),
                ),
            )
        )

    used_left = {id(pair[0]) for pair in pairs}
    used_right = {id(pair[1]) for pair in pairs}
    return (
        pairs,
        [row for row in left_rows if id(row) not in used_left],
        [row for row in right_rows if id(row) not in used_right],
        notes,
    )

def _double_post_findings(
    clean_left: Sequence[Record],
    clean_right: Sequence[Record],
    pairs: Sequence[Tuple[Record, Record]],
    unpaired_left: Sequence[Record],
    unpaired_right: Sequence[Record],
) -> List[Finding]:
    """Flag a row that repeats another row's amount and date under a new key.

    The rule is narrow on purpose. One side must carry exactly one more copy of
    an amount-and-day pair than the other, that extra copy's key must be absent
    on the other side, the amount must not be zero and the date must be known.
    Two identical charges are common, so anything wider stays silent: this is a
    hint about a second posting, not a verdict.
    """

    paired_ids = {"a": {id(pair[0]) for pair in pairs}, "b": {id(pair[1]) for pair in pairs}}
    unpaired_ids = {
        "a": {id(record) for record in unpaired_left},
        "b": {id(record) for record in unpaired_right},
    }
    buckets: Dict[Tuple[object, str, str], Dict[str, List[Record]]] = {}
    for side, records in (("a", clean_left), ("b", clean_right)):
        for record in records:
            if record.amount is None or record.amount == 0:
                continue
            if record.moment is None:
                continue
            day = record.moment.utc_day()
            if day is None:
                continue
            bucket = buckets.setdefault(
                (record.account, canonical_decimal(record.amount), day.isoformat()),
                {"a": [], "b": []},
            )
            bucket[side].append(record)

    findings: List[Finding] = []
    for (account, amount, day), sides in buckets.items():
        for side, other in (("a", "b"), ("b", "a")):
            rows, other_rows = sides[side], sides[other]
            if len(rows) - len(other_rows) != 1:
                continue
            extra = [record for record in rows if id(record) in unpaired_ids[side]]
            twins = [record for record in rows if id(record) in paired_ids[side]]
            if len(extra) != 1 or len(twins) != 1:
                continue
            candidate, twin = extra[0], twins[0]
            if candidate.key_text in {"|".join(record.key) for record in other_rows}:
                continue
            findings.append(
                Finding(
                    code="possible_double_post",
                    severity="note",
                    key=candidate.key_text,
                    message=(
                        "this row repeats the amount and date of key %r on the same side "
                        "under a different key; a second posting is the likely explanation"
                        % twin.key_text
                    ),
                    line_a=candidate.line if side == "a" else None,
                    line_b=candidate.line if side == "b" else None,
                    detail={
                        "amount": format_decimal(candidate.amount),
                        "date": day,
                        "account": account or "",
                        "key_paired": twin.key_text,
                        "line_paired": str(twin.line),
                        "side": side,
                    },
                )
            )
    return findings


@dataclass
class ColumnPlan:
    """Which columns two sides can compare, decided once for a whole file.

    The account partition decides this once from the two headers and hands the
    same plan to every account, so a column that only one file carries is
    reported once instead of once per account.
    """

    compared_columns: List[str]
    compared_keys: List[str]
    schema_findings: List[Finding]
    ignored_columns: List[str]
    emit_schema: bool = True


def match(
    left: Prepared,
    right: Prepared,
    config: MatchConfig,
    plan: Optional[ColumnPlan] = None,
    defer_ids: bool = False,
) -> MatchResult:
    """Reconcile two prepared tables.

    Account presence findings are decided here, over the whole account set,
    because one account can only be missing relative to all the others. A
    caller that matches one account at a time passes ``plan`` so the column
    comparison is decided once for the file rather than once per account.
    """

    result = MatchResult()
    stats: Counter = Counter()

    for prepared in (left, right):
        for record in prepared.records:
            for problem in record.problems:
                stats[problem] += 1
                result.findings.append(
                    Finding(
                        code=problem,
                        severity="difference",
                        key=record.key_text,
                        message="%s: %s" % (prepared.table.path, _problem_message(problem)),
                        line_a=record.line if record.side == "a" else None,
                        line_b=record.line if record.side == "b" else None,
                        detail=_describe_record(record),
                    )
                )

    result.bad_rows = [
        record for record in list(left.records) + list(right.records) if record.problems
    ]

    clean_left = [record for record in left.records if not record.problems]
    clean_right = [record for record in right.records if not record.problems]

    if plan is None:
        plan = ColumnPlan(*_harmonise_columns(left, right, config))
    compared_columns = plan.compared_columns
    compared_keys = plan.compared_keys
    result.compared_columns = list(compared_columns)
    result.compared_keys = list(compared_keys)
    result.ignored_columns = list(plan.ignored_columns)
    result.column_names = {key: name for key, name in zip(compared_keys, compared_columns)}
    if plan.emit_schema:
        for finding in plan.schema_findings:
            result.findings.append(finding)
            stats[finding.code] += 1

    has_accounts = bool(config.account_column)
    presence_findings, missing_in_b, missing_in_a = _account_presence_findings(
        left, right, include_missing=has_accounts
    )
    for finding in presence_findings:
        result.findings.append(finding)
        stats[finding.code] += 1
    if config.account_column:
        empty_a = sum(1 for record in clean_left if record.account is None)
        empty_b = sum(1 for record in clean_right if record.account is None)
        if empty_a or empty_b:
            stats["empty_account"] += 1
            result.findings.append(
                Finding(
                    code="empty_account",
                    severity="note",
                    key="",
                    message=(
                        "%d row(s) in a and %d row(s) in b have an empty account "
                        "value; they are grouped as <no account> and compared with "
                        "each other" % (empty_a, empty_b)
                    ),
                    detail={
                        "account": "",
                        "account_label": "<no account>",
                        "rows_a": str(empty_a),
                        "rows_b": str(empty_b),
                    },
                )
            )
    missing = missing_in_b | missing_in_a

    groups_left: Dict[Tuple[str, ...], List[Record]] = {}
    groups_right: Dict[Tuple[str, ...], List[Record]] = {}
    for record in clean_left:
        groups_left.setdefault((record.account, record.key), []).append(record)
    for record in clean_right:
        groups_right.setdefault((record.account, record.key), []).append(record)

    all_pairs: List[Tuple[Record, Record]] = []
    all_unpaired_left: List[Record] = []
    all_unpaired_right: List[Record] = []

    all_keys = list(groups_left.keys())
    for key in groups_right:
        if key not in groups_left:
            all_keys.append(key)

    for key in all_keys:
        left_rows = groups_left.get(key, [])
        right_rows = groups_right.get(key, [])
        key_text = "|".join(key[1])
        account = key[0]
        decision = KeyDecision(
            account=account, key_text=key_text, key_parts=tuple(key[1])
        )
        if account in missing:
            decision.account_missing = True
            decision.left_only.extend(left_rows)
            decision.right_only.extend(right_rows)
            result.decisions.append(decision)
            continue

        buckets_left: Dict[object, List[Record]] = {}
        buckets_right: Dict[object, List[Record]] = {}
        for record in left_rows:
            buckets_left.setdefault(_fingerprint(record), []).append(record)
        for record in right_rows:
            buckets_right.setdefault(_fingerprint(record), []).append(record)

        paired_left: set = set()
        paired_right: set = set()
        for fingerprint, rows in buckets_left.items():
            other = buckets_right.get(fingerprint, [])
            paired = min(len(rows), len(other))
            for index in range(paired):
                paired_left.add(id(rows[index]))
                paired_right.add(id(other[index]))
                all_pairs.append((rows[index], other[index]))
                decision.pairs.append((rows[index], other[index]))
                decision.identical_pairs += 1
                result.matched += 1
                stats["identical_pairs"] += 1
                for finding in _classify(
                    rows[index],
                    other[index],
                    key_text,
                    config,
                    compared_keys,
                    result.column_names,
                ):
                    result.findings.append(finding)
                    stats[finding.code] += 1

        for finding in _duplicate_findings(key_text, buckets_left, buckets_right, left, right):
            _stamp_decision(finding, decision)
            result.findings.append(finding)
            stats[finding.code] += 1

        # rows that are duplicates of a row already paired on the other side
        explained_left: set = set()
        explained_right: set = set()
        for fingerprint, rows in buckets_left.items():
            if fingerprint not in buckets_right:
                continue
            other = buckets_right[fingerprint]
            for record in rows[min(len(rows), len(other)):]:
                explained_left.add(id(record))
        for fingerprint, rows in buckets_right.items():
            if fingerprint not in buckets_left:
                continue
            other = buckets_left[fingerprint]
            for record in rows[min(len(rows), len(other)):]:
                explained_right.add(id(record))

        for finding in _field_order_findings(key_text, "a", left_rows, left.table.path):
            _stamp_decision(finding, decision)
            result.findings.append(finding)
            stats[finding.code] += 1
        for finding in _field_order_findings(key_text, "b", right_rows, right.table.path):
            _stamp_decision(finding, decision)
            result.findings.append(finding)
            stats[finding.code] += 1

        remaining_left = [
            record
            for record in left_rows
            if id(record) not in paired_left and id(record) not in explained_left
        ]
        remaining_right = [
            record
            for record in right_rows
            if id(record) not in paired_right and id(record) not in explained_right
        ]

        pairs, unpaired_left, unpaired_right, notes = _assign(
            remaining_left, remaining_right, config
        )
        for code, message in notes:
            decision.notes.append((code, message))
            result.findings.append(
                Finding(code=code, severity="note", key=key_text, message=message)
            )
            stats[code] += 1

        for left_record, right_record in pairs:
            all_pairs.append((left_record, right_record))
            decision.pairs.append((left_record, right_record))
            result.matched += 1
            stats["paired"] += 1
            for finding in _classify(
                left_record,
                right_record,
                key_text,
                config,
                compared_keys,
                result.column_names,
            ):
                result.findings.append(finding)
                stats[finding.code] += 1

        decision.left_only.extend(unpaired_left)
        decision.right_only.extend(unpaired_right)
        result.decisions.append(decision)

        for record in unpaired_left:
            all_unpaired_left.append(record)
            result.findings.append(
                Finding(
                    code="only_in_a",
                    severity="difference",
                    key=key_text,
                    message="present only in %s" % left.table.path,
                    line_a=record.line,
                    detail={**_describe_record(record), "account": record.account or ""},
                )
            )
            stats["only_in_a"] += 1
        for record in unpaired_right:
            all_unpaired_right.append(record)
            result.findings.append(
                Finding(
                    code="only_in_b",
                    severity="difference",
                    key=key_text,
                    message="present only in %s" % right.table.path,
                    line_b=record.line,
                    detail={**_describe_record(record), "account": record.account or ""},
                )
            )
            stats["only_in_b"] += 1

    if config.double_post_hint:
        for finding in _double_post_findings(
            clean_left, clean_right, all_pairs, all_unpaired_left, all_unpaired_right
        ):
            result.findings.append(finding)
            stats[finding.code] += 1

    if config.balance_check:
        for finding in _balance_findings(
            left, right, config, skip=missing, include_missing=has_accounts
        ):
            result.findings.append(finding)
            stats[finding.code] += 1

    if not defer_ids:
        # A partitioned run assigns ids once, over the merged result, so an id
        # never depends on which account was reconciled first.
        _assign_decision_ids(result.decisions)
        _link_decisions(result)
    result.stats = dict(stats)
    return result

def _stamp_decision(finding: Finding, decision: KeyDecision) -> None:
    """Name the decision a group finding came from, at the moment it is created.

    The flattened key text is not unique, so a finding that waited for the
    linking pass could be attributed to a group it does not belong to.
    """

    # The id is assigned after every decision exists, so hold the decision here
    # and let the linking pass turn it into an id.
    finding.decision_ids = [decision]


def _decision_digest(decision: KeyDecision) -> str:
    """One digest over what a decision decides: its account and its key parts."""

    digest = hashlib.sha1()
    digest.update((decision.account or "").encode("utf-8"))
    digest.update(b"\x00")
    for part in decision.key_parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def _row_fingerprint(decision: KeyDecision) -> str:
    """A digest over the rows a decision holds, in an order that is not discovery order."""

    rows = []
    for left_record, right_record in decision.pairs:
        rows.append("a%d:b%d" % (left_record.line, right_record.line))
    for record in decision.left_only:
        rows.append("a%d:" % record.line)
    for record in decision.right_only:
        rows.append("b%d:" % record.line)
    digest = hashlib.sha1("\n".join(sorted(rows)).encode("utf-8"))
    return digest.hexdigest()


def _assign_decision_ids(decisions: List[KeyDecision]) -> None:
    """Give each decision an id that depends on what it decides, not on order.

    Eight hex digits is 32 bits, which is small enough that two different groups
    can share a prefix. The build before this one broke such a tie with a
    counter, so which of the two carried the suffix depended on the order the
    decisions were discovered in, and the same run over the same data could name
    a group differently once that order changed.

    The length now grows for the whole set instead: every id is the shortest
    prefix of its own digest that no other decision in the run shares, so a tie
    is broken by content. Two decisions that share a whole digest share an
    account and a key as well; those are separated by a digest of the rows they
    hold, taken in a sorted order, and never by position.
    """

    digests = [_decision_digest(decision) for decision in decisions]
    if not digests:
        return
    width = 8
    full = len(digests[0])
    while width < full:
        identifiers = [digest[:width] for digest in digests]
        if len(set(identifiers)) == len(identifiers):
            break
        width += 2
    identifiers = [digest[:width] for digest in digests]
    if len(set(identifiers)) != len(identifiers):
        identifiers = [
            "%s-%s" % (identifier, _row_fingerprint(decision)[:6])
            for identifier, decision in zip(identifiers, decisions)
        ]
    for decision, identifier in zip(decisions, identifiers):
        decision.decision_id = "d" + identifier


def _link_decisions(result: MatchResult) -> None:
    """Point every finding at the decision it comes from.

    A row finding names the decision whose group holds that row. A finding with
    no row of its own falls back to its key, then to its account, so a balance
    finding names every decision of that account.
    """

    by_key: Dict[str, List[KeyDecision]] = {}
    by_account: Dict[str, List[KeyDecision]] = {}
    by_row: Dict[Tuple[str, int], KeyDecision] = {}
    for decision in result.decisions:
        by_key.setdefault(decision.key_text, []).append(decision)
        if decision.account is not None:
            by_account.setdefault(decision.account, []).append(decision)
        for left_record, right_record in decision.pairs:
            by_row[(left_record.side, left_record.line)] = decision
            by_row[(right_record.side, right_record.line)] = decision
        for record in decision.left_only + decision.right_only:
            by_row[(record.side, record.line)] = decision

    for finding in result.findings:
        if finding.decision_ids and isinstance(finding.decision_ids[0], KeyDecision):
            stamped = sorted(
                decision.decision_id
                for decision in finding.decision_ids
                if isinstance(decision, KeyDecision)
            )
            finding.decision_ids = stamped
            finding.decision_id = stamped[0] if len(stamped) == 1 else ""
            continue
        chosen: List[KeyDecision] = []
        seen: set = set()

        def take(decision: KeyDecision) -> None:
            # Identity, not equality: comparing decisions compares their whole
            # pair lists, which turns a large account into a quadratic scan.
            key = id(decision)
            if key in seen:
                return
            seen.add(key)
            chosen.append(decision)

        for side, line in (
            ("a", finding.line_a),
            ("b", finding.line_b),
        ):
            if line is not None and (side, line) in by_row:
                take(by_row[(side, line)])
        account = (finding.detail or {}).get("account") or ""
        if not chosen:
            candidates = by_key.get(finding.key, [])
            if len({decision.account for decision in candidates}) > 1 and not account:
                # The same key text in more than one account: the text alone no
                # longer names a group, so this finding is left without a
                # decision rather than pointed at another account's.
                candidates = []
            for decision in candidates:
                if account and decision.account and account != decision.account:
                    continue
                take(decision)
        if not chosen:
            for decision in by_account.get(finding.key, []):
                take(decision)
        if not chosen and account:
            for decision in by_account.get(account, []):
                take(decision)
        # Sorted, so an aggregate lists the same ids in the same order however the
        # rows arrived: the set was already stable, the printed order was not.
        finding.decision_ids = sorted(decision.decision_id for decision in chosen)
        finding.decision_id = finding.decision_ids[0] if len(finding.decision_ids) == 1 else ""


def explain_decision(
    result: MatchResult, key_value: str, config: Optional[MatchConfig] = None
) -> List[str]:
    """Render the decision the run already made about one key.

    This is a view of the same computation the report describes: nothing is
    re-paired here, so the explanation cannot disagree with the verdict.
    """

    by_id = [d for d in result.decisions if d.decision_id == key_value]
    by_account = [
        d for d in result.decisions if d.account is not None and d.account == key_value
    ]
    by_key = [d for d in result.decisions if d.key_text == key_value]
    namespaces = [
        (name, matches)
        for name, matches in (
            ("decision id", by_id),
            ("account", by_account),
            ("key", by_key),
        )
        if matches
    ]
    if len(namespaces) > 1:
        # One token, several namespaces: say so and explain every match rather
        # than silently letting the first one win and hiding the others.
        selector = "ambiguous"
        chosen = []
        for _name, matches in namespaces:
            for decision in matches:
                if decision not in chosen:
                    chosen.append(decision)
    elif namespaces:
        selector, chosen = namespaces[0]
    else:
        selector, chosen = "none", []
    bad = [
        record
        for record in result.bad_rows
        if record.key_text == key_value or (record.account or "") == key_value
    ]
    if not chosen and not bad:
        return []

    lines: List[str] = ["selector: %s %r" % (selector, key_value)]
    if selector == "ambiguous":
        lines.append(
            "  this token matches more than one kind of selector: %s; every match is explained below"
            % ", ".join("%s (%d)" % (name, len(matches)) for name, matches in namespaces)
        )
    lines.append("")
    for record in bad:
        lines.append(
            "key: %s  unreadable row  problems: %s"
            % (record.key_text or "<none>", ", ".join(record.problems))
        )
        lines.append(
            "  side %s line %-4d file=%s"
            % (
                record.side,
                record.line,
                (record.source or "").rsplit("/", 1)[-1] or "-",
            )
        )
        lines.append("")
    for decision in chosen:
        header = "decision: %s  key: %s" % (
            decision.decision_id,
            decision.key_text or "<none>",
        )
        if decision.account:
            header += "  account: %s" % decision.account
        if decision.account_missing:
            header += "  account present on one side only"
        lines.append(header)
        lines.append(
            "rows: %d paired, %d only in a, %d only in b"
            % (decision.matched, len(decision.left_only), len(decision.right_only))
        )
        lines.append("")

        pairs_by_left = {id(left): right for left, right in decision.pairs}
        pairs_by_right = {id(right): left for left, right in decision.pairs}
        for label, side in (("a", "left"), ("b", "right")):
            rows = (
                [left for left, _right in decision.pairs]
                + decision.left_only
                if side == "left"
                else [right for _left, right in decision.pairs] + decision.right_only
            )
            lines.append("%s rows:" % label)
            for record in rows:
                if side == "left":
                    partner = pairs_by_left.get(id(record))
                else:
                    partner = pairs_by_right.get(id(record))
                if partner is None:
                    state = "unpaired"
                else:
                    state = "paired with %s line %d" % (
                        "b" if side == "left" else "a",
                        partner.line,
                    )
                lines.append(
                    "  line %-4d amount=%-18s date=%-24s file=%s  %s"
                    % (
                        record.line,
                        format_decimal(record.amount) or "-",
                        record.moment.describe() if record.moment else "-",
                        (record.source or "").rsplit("/", 1)[-1] or "-",
                        state,
                    )
                )
            if not rows:
                lines.append("  none")
            lines.append("")

        if decision.pairs:
            lines.append("chosen pairing:")
            for left_record, right_record in decision.pairs:
                if config is not None:
                    cost = _pair_cost(left_record, right_record, config)
                    lines.append(
                        "  a%-4d <-> b%-4d  cost %s"
                        % (
                            left_record.line,
                            right_record.line,
                            " ".join(str(part) for part in cost),
                        )
                    )
                else:
                    lines.append(
                        "  a%-4d <-> b%-4d" % (left_record.line, right_record.line)
                    )
            lines.append("")
        for code, message in decision.notes:
            lines.append("%s: %s" % (code, message))
        lines.append("")

    chosen_ids = {decision.decision_id for decision in chosen}
    chosen_accounts = {
        decision.account for decision in chosen if decision.account is not None
    }
    chosen_account_values = {decision.account for decision in chosen}

    def belongs(finding: Finding) -> bool:
        """Whether an account level finding is about the group being explained.

        A finding that names its decision, or its account, is taken. A finding
        that only shares the key text is taken only when it names no account at
        all, because the same key can exist in two accounts and a note from one
        of them must not appear under the other.
        """

        if chosen_ids & set(finding.decision_ids):
            return True
        detail_account = (finding.detail or {}).get("account") or None
        if detail_account is not None:
            return detail_account in chosen_account_values
        return finding.key == key_value

    aggregates = [
        finding
        for finding in result.findings
        if finding.line_a is None
        and finding.line_b is None
        and finding.code not in ("column_missing_in_b", "column_missing_in_a")
        and belongs(finding)
    ]
    if aggregates:
        account_level = [
            finding for finding in aggregates if (finding.detail or {}).get("account")
        ]
        group_level = [finding for finding in aggregates if finding not in account_level]
        if account_level:
            lines.append("account level findings:")
        for finding in account_level:
            detail = " ".join(
                "%s=%s" % (name, value)
                for name, value in sorted((finding.detail or {}).items())
                if name != "account"
            )
            lines.append("  %s: %s" % (finding.code, finding.message))
            if detail:
                lines.append("    %s" % detail)
            if finding.decision_ids:
                lines.append("    decisions: %s" % ", ".join(finding.decision_ids))
        if group_level:
            lines.append("group level findings:")
        for finding in group_level:
            detail = " ".join(
                "%s=%s" % (name, value)
                for name, value in sorted((finding.detail or {}).items())
                if name != "account"
            )
            lines.append("  %s: %s" % (finding.code, finding.message))
            if detail:
                lines.append("    %s" % detail)
            if finding.decision_ids:
                lines.append("    decisions: %s" % ", ".join(finding.decision_ids))
        lines.append("")
    return lines


def explain_key(
    left: Prepared, right: Prepared, config: MatchConfig, key_value: str
) -> List[str]:
    """Explain one key by running the reconciliation and reading its decision."""

    return explain_decision(match(left, right, config), key_value, config)


