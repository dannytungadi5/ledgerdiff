"""Record normalisation, key based matching, duplicate handling and tolerance.

Matching a key that appears more than once is the hard part.  Two rows with the
same key are paired by cost, not by the order they happen to sit in the file:
an exact match on amount and date wins, then an amount match, then a date
match, then the smallest relative difference.  When two different pairings cost
the same the tool says so with an ``ambiguous_pairing`` note instead of quietly
picking one.
"""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .csvio import read_table

from .dates import DateOrder, ParsedDate, compare_dates, infer_date_order, parse_date
from .model import InputError, Repair, Table, canonical_decimal, format_decimal
from .numbers import NumberFormat, infer_number_format, parse_amount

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
class Record:
    """One normalised transaction row."""

    side: str
    line: int
    key: Tuple[str, ...]
    amount: Optional[Decimal]
    moment: Optional[ParsedDate]
    values: Dict[str, str]
    all_values: Dict[str, str] = field(default_factory=dict)
    repairs: List[Repair] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    account: Optional[str] = None

    @property
    def key_text(self) -> str:
        return "|".join(self.key)


@dataclass
class Prepared:
    """A table that has been resolved against the matching configuration."""

    table: Table
    records: List[Record]
    number_format: NumberFormat
    date_order: DateOrder
    parts: List["Prepared"] = field(default_factory=list)
    source: Optional[str] = None
    compare_columns: List[str] = field(default_factory=list)


@dataclass
class Finding:
    """One line of the reconciliation report."""

    code: str
    severity: str
    key: str
    message: str
    line_a: Optional[int] = None
    line_b: Optional[int] = None
    detail: Dict[str, str] = field(default_factory=dict)


@dataclass
class MatchResult:
    matched: int = 0
    findings: List[Finding] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)

    @property
    def differences(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == "difference"]

    @property
    def notes(self) -> List[Finding]:
        return [finding for finding in self.findings if finding.severity == "note"]


def _clean_key(value: str) -> str:
    return " ".join((value or "").split())


def _clean_value(value: str) -> str:
    return " ".join((value or "").split())


def _require_column(table: Table, name: str, role: str) -> int:
    index = table.index_of(name)
    if index is None:
        raise InputError(
            "%s: %s column %r not found; columns present: %s"
            % (table.path, role, name, ", ".join(table.header))
        )
    return index


def prepare_table(
    table: Table,
    side: str,
    config: MatchConfig,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
) -> Prepared:
    """Turn a parsed table into normalised records."""

    key_indexes = [_require_column(table, name, "key") for name in config.key_columns]
    amount_index = _require_column(table, config.amount_column, "amount")
    date_index = _require_column(table, config.date_column, "date")
    compare_columns = list(config.compare_columns)

    account_index = None
    if config.account_column:
        account_index = _require_column(table, config.account_column, "account")
    number_format = infer_number_format(row.values[amount_index] for row in table.rows)
    if decimal_separator is not None:
        number_format.decimal_separator = decimal_separator
    if thousands_separator is not None:
        number_format.thousands_separator = thousands_separator
    if config.compare_all:
        reserved = set(key_indexes) | {amount_index, date_index}
        for position, column in enumerate(table.header):
            if position not in reserved and column not in compare_columns:
                compare_columns.append(column)
    for column in compare_columns:
        _require_column(table, column, "compare")
    date_order = infer_date_order(row.values[date_index] for row in table.rows)
    if config.date_order in ("dmy", "mdy"):
        date_order = DateOrder(config.date_order, True, {"forced": 1})

    records: List[Record] = []
    for row in table.rows:
        repairs = list(row.repairs)
        problems: List[str] = []
        key_values = tuple(_clean_key(row.values[index]) for index in key_indexes)
        if any(value == "" for value in key_values):
            problems.append("missing_key")

        parsed_amount = parse_amount(row.values[amount_index], number_format)
        repairs.extend(parsed_amount.repairs)
        if parsed_amount.value is None:
            problems.append("unparseable_amount")

        parsed_date = parse_date(row.values[date_index], date_order)
        repairs.extend(parsed_date.repairs)
        if not parsed_date.ok:
            problems.append("unparseable_date")

        account = None
        if account_index is not None:
            account = _clean_key(row.values[account_index])
            if account == "":
                account = "unknown"
                problems.append("missing_account")

        values = {name: _clean_value(table.value_at(row, name)) for name in compare_columns}
        all_values = {
            column: _clean_value(row.values[position])
            for position, column in enumerate(table.header)
            if position not in key_indexes
        }
        records.append(
            Record(
                side=side,
                line=row.line,
                key=key_values,
                amount=parsed_amount.value,
                moment=parsed_date if parsed_date.ok else None,
                values=values,
                all_values=all_values,
                repairs=repairs,
                problems=problems,
                account=account,
            )
        )
    return Prepared(table, records, number_format, date_order, compare_columns=compare_columns)


def _fingerprint(record: Record) -> Tuple[str, str, Tuple[Tuple[str, str], ...]]:
    amount = canonical_decimal(record.amount)
    day = ""
    if record.moment is not None and record.moment.utc_day() is not None:
        day = record.moment.utc_day().isoformat()
    return (amount, day, tuple(sorted(record.values.items())))


def _value_signature(record: Record) -> Tuple[str, ...]:
    return tuple(sorted(value for value in record.all_values.values() if value))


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


def _problem_message(problem: str) -> str:
    if problem == "missing_account":
        return "row has an empty account value"
    if problem == "missing_key":
        return "row has an empty key value"
    if problem == "unparseable_amount":
        return "amount could not be read as a number"
    if problem == "unparseable_date":
        return "date could not be read"
    return problem


def _describe_record(record: Record) -> Dict[str, str]:
    detail = {"line": str(record.line)}
    if record.amount is not None:
        detail["amount"] = format_decimal(record.amount)
    if record.moment is not None:
        detail["date"] = record.moment.describe()
    return detail


def _duplicate_findings(
    key_text: str,
    buckets_left: Dict[object, List[Record]],
    buckets_right: Dict[object, List[Record]],
    left: Prepared,
    right: Prepared,
) -> List[Finding]:
    findings: List[Finding] = []
    for fingerprint, rows in buckets_left.items():
        other = buckets_right.get(fingerprint, [])
        if len(rows) < 2 and len(other) < 2:
            continue
        if not other:
            findings.append(
                Finding(
                    code="duplicate_exact",
                    severity="note",
                    key=key_text,
                    message="%d identical rows in %s with no counterpart in %s"
                    % (len(rows), left.table.path, right.table.path),
                    detail={"count": str(len(rows)), "side": "a"},
                )
            )
            continue
        if len(rows) == len(other):
            findings.append(
                Finding(
                    code="duplicate_exact",
                    severity="note",
                    key=key_text,
                    message="%d identical rows in each file were paired as duplicates" % len(rows),
                    detail={"count": str(len(rows))},
                )
            )
        else:
            findings.append(
                Finding(
                    code="duplicate_count_mismatch",
                    severity="difference",
                    key=key_text,
                    message="identical rows appear %d time(s) in %s but %d time(s) in %s"
                    % (len(rows), left.table.path, len(other), right.table.path),
                    detail={"count_a": str(len(rows)), "count_b": str(len(other))},
                )
            )
    for fingerprint, rows in buckets_right.items():
        if fingerprint in buckets_left or len(rows) < 2:
            continue
        findings.append(
            Finding(
                code="duplicate_exact",
                severity="note",
                key=key_text,
                message="%d identical rows in %s with no counterpart in %s"
                % (len(rows), right.table.path, left.table.path),
                detail={"count": str(len(rows)), "side": "b"},
            )
        )
    return findings


def _field_order_findings(
    key_text: str, side: str, rows: Sequence[Record], table_path: str
) -> List[Finding]:
    findings: List[Finding] = []
    by_signature: Dict[Tuple[str, ...], List[Record]] = {}
    for record in rows:
        signature = _value_signature(record)
        if signature:
            by_signature.setdefault(signature, []).append(record)
    for _signature, same in by_signature.items():
        if len(same) < 2:
            continue
        layouts = {tuple(sorted(record.all_values.items())) for record in same}
        if len(layouts) > 1:
            lines = ", ".join(str(record.line) for record in same)
            findings.append(
                Finding(
                    code="duplicate_field_order",
                    severity="note",
                    key=key_text,
                    message="the same values appear in a different column order in %s (lines %s)"
                    % (table_path, lines),
                    detail={"side": side, "lines": lines},
                )
            )
    return findings


def prepare_directory(
    path: str,
    side: str,
    config: MatchConfig,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
) -> Prepared:
    """Read every file in a directory, one account per file.

    The account id is the file name without its extension, so an account that
    exists on one side only is visible as an account, not as a pile of rows.
    """

    root = Path(path)
    if not root.is_dir():
        raise InputError("%s: is not a directory" % path)
    files = sorted(
        child for child in root.iterdir() if child.is_file() and not child.name.startswith(".")
    )
    if not files:
        raise InputError("%s: no files to read in this directory" % path)

    parts: List[Prepared] = []
    for file_path in files:
        table = read_table(str(file_path))
        part = prepare_table(
            table,
            side,
            config,
            decimal_separator=decimal_separator,
            thousands_separator=thousands_separator,
        )
        account = file_path.stem
        for record in part.records:
            record.account = account
        parts.append(part)

    records = [record for part in parts for record in part.records]
    first = parts[0]
    return Prepared(
        table=first.table,
        records=records,
        number_format=first.number_format,
        date_order=first.date_order,
        parts=parts,
        source=str(root),
        compare_columns=list(first.compare_columns),
    )


def _account_presence_findings(
    left: Prepared, right: Prepared
) -> Tuple[List[Finding], set, set]:
    """Accounts that exist on one side only are reported as accounts."""

    accounts_left = {record.account for record in left.records if record.account is not None}
    accounts_right = {record.account for record in right.records if record.account is not None}
    missing_in_b = accounts_left - accounts_right
    missing_in_a = accounts_right - accounts_left
    findings: List[Finding] = []
    for account in sorted(missing_in_b):
        rows = [record for record in left.records if record.account == account]
        total = sum((record.amount for record in rows if record.amount is not None), Decimal(0))
        findings.append(
            Finding(
                code="account_missing_in_b",
                severity="difference",
                key=account,
                message="account has %d row(s) in a and no file in b; its rows are not listed one by one"
                % len(rows),
                detail={"account": account, "rows_a": str(len(rows)), "sum_a": format_decimal(total)},
            )
        )
    for account in sorted(missing_in_a):
        rows = [record for record in right.records if record.account == account]
        total = sum((record.amount for record in rows if record.amount is not None), Decimal(0))
        findings.append(
            Finding(
                code="account_missing_in_a",
                severity="difference",
                key=account,
                message="account has %d row(s) in b and no file in a; its rows are not listed one by one"
                % len(rows),
                detail={"account": account, "rows_b": str(len(rows)), "sum_b": format_decimal(total)},
            )
        )
    return findings, missing_in_b, missing_in_a


def _balance_findings(
    left: Prepared, right: Prepared, config: MatchConfig, skip: Optional[set] = None
) -> List[Finding]:
    """Per account totals, as a second signal next to row matching."""

    accounts = {record.account for record in left.records if record.account is not None}
    accounts |= {record.account for record in right.records if record.account is not None}
    findings: List[Finding] = []
    for account in sorted(accounts):
        if skip and account in skip:
            continue
        left_rows = [record for record in left.records if record.account == account]
        right_rows = [record for record in right.records if record.account == account]
        skipped = [
            record
            for record in left_rows + right_rows
            if "unparseable_amount" in record.problems
        ]
        if skipped:
            findings.append(
                Finding(
                    code="balance_skipped",
                    severity="note",
                    key=account,
                    message="account total not compared because %d row(s) have no usable amount"
                    % len(skipped),
                    detail={"account": account, "skipped": str(len(skipped))},
                )
            )
            continue
        sum_a = sum((record.amount for record in left_rows if record.amount is not None), Decimal(0))
        sum_b = sum((record.amount for record in right_rows if record.amount is not None), Decimal(0))
        within, delta, limit = config.tolerance.within(sum_a, sum_b)
        detail = {
            "account": account,
            "sum_a": format_decimal(sum_a),
            "sum_b": format_decimal(sum_b),
            "delta": format_decimal(delta),
            "rows_a": str(len(left_rows)),
            "rows_b": str(len(right_rows)),
        }
        if within:
            findings.append(
                Finding(
                    code="balance_ok",
                    severity="note",
                    key=account,
                    message="account totals agree within %s" % format_decimal(limit),
                    detail=detail,
                )
            )
        else:
            findings.append(
                Finding(
                    code="balance_mismatch",
                    severity="difference",
                    key=account,
                    message="account totals differ by %s, outside the %s tolerance"
                    % (format_decimal(delta), format_decimal(limit)),
                    detail=detail,
                )
            )
    return findings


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
                    rows[index], other[index], key_text, config, left.compare_columns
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
                left_record, right_record, key_text, config, left.compare_columns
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


def _classify(
    left: Record,
    right: Record,
    key_text: str,
    config: MatchConfig,
    compare_columns: Sequence[str] = (),
) -> List[Finding]:
    findings: List[Finding] = []
    account = left.account or right.account

    if left.amount is None or right.amount is None:
        findings.append(
            Finding(
                code="missing_amount",
                severity="difference",
                key=key_text,
                message="one side has no amount",
                line_a=left.line,
                line_b=right.line,
                detail={"line_a": str(left.line), "line_b": str(right.line)},
            )
        )
    else:
        within, delta, limit = config.tolerance.within(left.amount, right.amount)
        detail = {
            "amount_a": format_decimal(left.amount),
            "amount_b": format_decimal(right.amount),
            "delta": format_decimal(delta),
            "tolerance": format_decimal(limit),
        }
        if account:
            detail["account"] = account
        if within:
            if delta != 0:
                findings.append(
                    Finding(
                        code="within_tolerance",
                        severity="note",
                        key=key_text,
                        message="amounts differ by %s, inside the %s tolerance"
                        % (format_decimal(delta), format_decimal(limit)),
                        line_a=left.line,
                        line_b=right.line,
                        detail=detail,
                    )
                )
        else:
            findings.append(
                Finding(
                    code="amount_outside_tolerance",
                    severity="difference",
                    key=key_text,
                    message="amounts differ by %s, outside the %s tolerance"
                    % (format_decimal(delta), format_decimal(limit)),
                    line_a=left.line,
                    line_b=right.line,
                    detail=detail,
                )
            )

    comparison = compare_dates(left.moment, right.moment, config.date_granularity)
    date_detail = {
        "date_a": left.moment.describe() if left.moment else "",
        "date_b": right.moment.describe() if right.moment else "",
    }
    if account:
        date_detail["account"] = account
    if not comparison.equal:
        findings.append(
            Finding(
                code="date_mismatch",
                severity="difference",
                key=key_text,
                message=comparison.detail,
                line_a=left.line,
                line_b=right.line,
                detail=date_detail,
            )
        )
    elif comparison.code in ("date_timezone_conflict", "naive_assumed_utc", "day_precision"):
        findings.append(
            Finding(
                code=comparison.code,
                severity="note",
                key=key_text,
                message=comparison.detail,
                line_a=left.line,
                line_b=right.line,
                detail=date_detail,
            )
        )

    for column in compare_columns:
        left_value = left.values.get(column, "")
        right_value = right.values.get(column, "")
        if left_value != right_value:
            findings.append(
                Finding(
                    code="field_mismatch",
                    severity="difference",
                    key=key_text,
                    message="column %r differs: %r vs %r" % (column, left_value, right_value),
                    line_a=left.line,
                    line_b=right.line,
                    detail={"column": column, "value_a": left_value, "value_b": right_value},
                )
            )
    return findings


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
