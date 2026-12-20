"""Key based matching.

Rows that share a key are paired by cost, never by their position in the file.
This module owns the pairing rules and the ``match`` entry point; record
building lives in :mod:`ledgerdiff.records` and the reason vocabulary lives in
:mod:`ledgerdiff.findings`. The names that used to live here are re-exported so
existing imports keep working.
"""

from __future__ import annotations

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
from .model import format_decimal, normalize_header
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

@dataclass
class MatchResult:
    matched: int = 0
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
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

    if max(len(smaller), len(larger)) > config.max_group_size:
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

def match(left: Prepared, right: Prepared, config: MatchConfig) -> MatchResult:
    """Reconcile two prepared tables."""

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

    clean_left = [record for record in left.records if not record.problems]
    clean_right = [record for record in right.records if not record.problems]

    compared_columns, compared_keys, schema_findings, ignored_columns = _harmonise_columns(
        left, right, config
    )
    result.compared_columns = compared_columns
    result.compared_keys = compared_keys
    result.ignored_columns = ignored_columns
    result.column_names = {key: name for key, name in zip(compared_keys, compared_columns)}
    for finding in schema_findings:
        result.findings.append(finding)
        stats[finding.code] += 1

    presence, missing_in_b, missing_in_a = _account_presence_findings(left, right)
    for finding in presence:
        result.findings.append(finding)
        stats[finding.code] += 1
    missing = missing_in_b | missing_in_a

    groups_left: Dict[Tuple[str, ...], List[Record]] = {}
    groups_right: Dict[Tuple[str, ...], List[Record]] = {}
    for record in clean_left:
        groups_left.setdefault((record.account, record.key), []).append(record)
    for record in clean_right:
        groups_right.setdefault((record.account, record.key), []).append(record)

    all_keys = list(groups_left.keys())
    for key in groups_right:
        if key not in groups_left:
            all_keys.append(key)

    for key in all_keys:
        left_rows = groups_left.get(key, [])
        right_rows = groups_right.get(key, [])
        key_text = "|".join(key[1])
        account = key[0]
        if account in missing:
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
            result.findings.append(finding)
            stats[finding.code] += 1
        for finding in _field_order_findings(key_text, "b", right_rows, right.table.path):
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
            result.findings.append(
                Finding(code=code, severity="note", key=key_text, message=message)
            )
            stats[code] += 1

        for left_record, right_record in pairs:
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

        for record in unpaired_left:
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

    if config.balance_check:
        for finding in _balance_findings(left, right, config, skip=missing):
            result.findings.append(finding)
            stats[finding.code] += 1

    result.stats = dict(stats)
    return result

def explain_key(
    left: Prepared, right: Prepared, config: MatchConfig, key_value: str
) -> List[str]:
    """Show how one key was paired: the rows, the costs and every best pairing."""

    def matches(record: Record) -> bool:
        return "|".join(record.key) == key_value or record.account == key_value

    left_rows = [record for record in left.records if matches(record)]
    right_rows = [record for record in right.records if matches(record)]
    if not left_rows and not right_rows:
        return []

    lines = ["key: %s" % key_value, ""]
    for label, rows in (("a", left_rows), ("b", right_rows)):
        lines.append("%s rows:" % label)
        for record in rows:
            lines.append(
                "  line %-4d amount=%-16s date=%s"
                % (
                    record.line,
                    format_decimal(record.amount) or "-",
                    record.moment.describe() if record.moment else "-",
                )
            )
        if not rows:
            lines.append("  none")
        lines.append("")

    if left_rows and right_rows:
        lines.append("pair costs (weighted, amount, date, ratio, days):")
        for left_record in left_rows:
            for right_record in right_rows:
                cost = _pair_cost(left_record, right_record, config)
                lines.append(
                    "  a%-4d b%-4d %s"
                    % (left_record.line, right_record.line, " ".join(str(part) for part in cost))
                )
        lines.append("")
        pairs, unpaired_left, unpaired_right, notes = _assign(left_rows, right_rows, config)
        lines.append("chosen pairing:")
        for left_record, right_record in pairs:
            lines.append("  a%-4d b%-4d" % (left_record.line, right_record.line))
        for record in unpaired_left:
            lines.append("  a%-4d unpaired" % record.line)
        for record in unpaired_right:
            lines.append("  b%-4d unpaired" % record.line)
        for code, message in notes:
            lines.append("%s: %s" % (code, message))
    else:
        lines.append("one side has no row for this key, so there is nothing to pair")
    return lines
