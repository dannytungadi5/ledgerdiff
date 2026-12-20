"""Reconcile two ledgers one account at a time.

Holding both files as records is what makes peak memory follow the file size.
When the run has an account column there is a natural partition: an account's
rows on one side only ever pair with that account's rows on the other, so the
work can be done one account at a time and peak memory then follows the largest
account rather than both files.

Each file is walked once, and every row is written to one small part per
account, so the rows of the file are never all in memory at the same time. The
passes are:

1. one streaming pass per file, splitting rows by account into a temporary
   directory, and deciding the file's number format, date order and repair
   counts from the same cells the whole-file reader would see;
2. one ordinary reconciliation per account, over that account's two parts;
3. one merge of the per-account results, with the column comparison decided
   once from the two headers.

A part is written in a format of the partition's own, one JSON object per row,
never in the source file's CSV. The source delimiter, quoting and encoding
therefore cannot change the meaning of a value on the way through, and a value
that held a delimiter, a quote or a line break arrives at the per-account read
exactly as the reader repaired it. Each part also carries the line the row has
in the ledger the user passed in, so the report names the user's lines.

At most ``MAX_OPEN_PARTS`` parts are open at once. A pair with thousands of
accounts would otherwise hold one handle per account and fail at whatever the
machine's limit happens to be; the parts that are not open are reopened for
append when their account comes round again.

With no account column there is nothing to partition on, and the caller uses the
ordinary whole-file path instead.
"""

from __future__ import annotations

import json
import tempfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .csvio import read_header, scan_rows
from .dates import DateOrder, DateOrderVotes
from .findings import _account_sort_key
from .matching import (
    ColumnPlan,
    _assign_decision_ids,
    _link_decisions,
    MatchConfig,
    MatchResult,
    Prepared,
    _harmonise_columns,
    match,
    prepare_table,
)
from .model import RawRow, Repair, Table, normalize_header
from .numbers import NumberFormat, NumberFormatVotes
from .records import normalize_account

# Parts held open at once while a file is split. Small enough that a pair with
# thousands of accounts stays far below any per-process handle limit, large
# enough that the usual ledger keeps every part open.
MAX_OPEN_PARTS = 16

PART_SUFFIX = ".rows"


class PartitionNotPossible(Exception):
    """The pair cannot be partitioned; the caller falls back to whole files."""


@dataclass
class SideFacts:
    """What the streaming pass learned about one file, for the report."""

    path: str
    rows: int = 0
    delimiter: str = ","
    encoding: str = "utf-8"
    repairs: Dict[str, int] = field(default_factory=dict)
    number_format: NumberFormat = field(default_factory=NumberFormat)
    date_order: DateOrder = field(default_factory=DateOrder)
    accounts: int = 0
    header: List[str] = field(default_factory=list)


def _account_index(header: List[str], account_column: str) -> int:
    wanted = normalize_header(account_column)
    for index, name in enumerate(header):
        if normalize_header(name) == wanted:
            return index
    raise KeyError(account_column)


def _column_index(header: List[str], column: str) -> int:
    wanted = normalize_header(column)
    for index, name in enumerate(header):
        if normalize_header(name) == wanted:
            return index
    return -1


def _safe_name(account: str, index: int) -> str:
    keep = "".join(
        char if char.isalnum() or char in "-_." else "_" for char in account
    )[:60]
    return "%03d_%s" % (index, keep or "no_account")


def _part_path(out_dir: Path, side: str, account: Optional[str], index: int) -> Path:
    return out_dir / ("%s_%s%s" % (side, _safe_name(account or "", index), PART_SUFFIX))


def split_by_account(
    path: str,
    config: MatchConfig,
    out_dir: Path,
    side: str,
    read_options: Optional[dict] = None,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
) -> Tuple[Set[Optional[str]], Dict[Optional[str], Path], SideFacts]:
    """Write one part per account for this side, and describe the file.

    The file is walked once. Each data row is written to its account's part and
    then dropped, so the memory held is one row plus the open parts. The same
    walk decides the number format and the date order, from every cell in file
    order, and counts the repairs the report prints.
    """

    read_options = dict(read_options or {})
    facts = SideFacts(path=path)
    accounts: Set[Optional[str]] = set()
    parts: Dict[Optional[str], Path] = {}
    handles: "OrderedDict[Optional[str], object]" = OrderedDict()
    repairs: Dict[str, int] = {}
    number_votes = NumberFormatVotes()
    date_votes = DateOrderVotes()
    state: Dict[str, object] = {}

    def on_header(header: List[str]) -> None:
        state["header"] = header
        facts.header = list(header)
        state["account"] = _account_index(header, config.account_column or "")
        state["amount"] = _column_index(header, config.amount_column)
        state["date"] = _column_index(header, config.date_column)

    def handle_for(account: Optional[str]):
        handle = handles.get(account)
        if handle is not None:
            handles.move_to_end(account)
            return handle
        # A part is closed before the next one is opened, so the count never
        # goes above the cap even for an instant.
        while len(handles) >= MAX_OPEN_PARTS:
            _closed, oldest = handles.popitem(last=False)
            oldest.close()
        if account in parts:
            handle = parts[account].open("a", encoding="utf-8", newline="")
        else:
            parts[account] = _part_path(out_dir, side, account, len(parts))
            handle = parts[account].open("w", encoding="utf-8", newline="")
        handles[account] = handle
        return handle

    def on_row(line: int, values: List[str], row_repairs) -> None:
        index = state["account"]
        account = (
            normalize_account(values[index]) if index < len(values) else None
        )
        accounts.add(account)
        facts.rows += 1
        amount_index = state["amount"]
        if 0 <= amount_index < len(values):
            number_votes.add(values[amount_index])
        date_index = state["date"]
        if 0 <= date_index < len(values):
            date_votes.add(values[date_index])
        for repair in row_repairs:
            repairs[repair.code] = repairs.get(repair.code, 0) + 1
        record = {
            "l": line,
            "v": values,
            "r": [[repair.code, repair.message] for repair in row_repairs],
        }
        handle_for(account).write(json.dumps(record, ensure_ascii=False) + "\n")

    try:
        _header, delimiter, encoding, file_repairs = scan_rows(
            path, on_row, on_header=on_header, **read_options
        )
    finally:
        for handle in handles.values():
            handle.close()

    facts.delimiter = delimiter
    facts.encoding = encoding
    for repair in file_repairs:
        repairs[repair.code] = repairs.get(repair.code, 0) + 1
    facts.repairs = repairs
    facts.number_format = number_votes.result()
    if decimal_separator is not None:
        facts.number_format.decimal_separator = decimal_separator
    if thousands_separator is not None:
        facts.number_format.thousands_separator = thousands_separator
    facts.date_order = date_votes.result()
    facts.accounts = len(accounts)
    return accounts, parts, facts


def _header_stub(path: str, facts: SideFacts) -> Prepared:
    """A side that carries the file's header and no records."""

    table = Table(
        path=path, header=list(facts.header), rows=[], delimiter=facts.delimiter,
        encoding=facts.encoding,
    )
    header_map: Dict[str, str] = {}
    for column in facts.header:
        header_map.setdefault(normalize_header(column), column)
    return Prepared(
        table=table,
        records=[],
        number_format=facts.number_format,
        date_order=facts.date_order,
        source=path,
        header_map=header_map,
    )


def _read_part(part: Path, facts: SideFacts) -> Table:
    """Read one account's part back as a table in the ledger's own terms.

    The part holds the values exactly as the reader repaired them and the line
    each row has in the ledger the user passed in, so nothing here depends on
    the source file's delimiter, quoting or encoding.
    """

    rows: List[RawRow] = []
    with part.open("r", encoding="utf-8") as handle:
        for text in handle:
            item = json.loads(text)
            line = int(item["l"])
            rows.append(
                RawRow(
                    line=line,
                    values=list(item["v"]),
                    repairs=[
                        Repair(code, message, line)
                        for code, message in item.get("r") or []
                    ],
                )
            )
    return Table(
        path=facts.path,
        header=list(facts.header),
        rows=rows,
        delimiter=facts.delimiter,
        encoding=facts.encoding,
    )


def match_by_account(
    left_path: str,
    right_path: str,
    config: MatchConfig,
    read_options: Optional[dict] = None,
    decimal_a=None,
    thousands_a=None,
    decimal_b=None,
    thousands_b=None,
) -> Tuple[MatchResult, SideFacts, SideFacts]:
    """Reconcile two files one account at a time.

    Returns the merged result and what the two streaming passes learned about
    each file, which is what the report needs and what the records would
    otherwise have told it.
    """

    if not config.account_column:
        raise ValueError("match_by_account needs an account column")
    read_options = dict(read_options or {})

    # The account column is checked on both headers before a single part is
    # written. Falling back to the whole-file path here keeps one message and
    # one exit code for a missing column: that path names the file the user
    # passed in and exits 3, instead of letting the partition leak a KeyError
    # that a caller could read as a difference.
    wanted = normalize_header(config.account_column)
    for path in (left_path, right_path):
        header = read_header(path, **read_options)
        if wanted not in {normalize_header(column) for column in header}:
            raise PartitionNotPossible(
                "%s: no account column %r" % (path, config.account_column)
            )

    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp)
        accounts_left, parts_left, facts_left = split_by_account(
            left_path, config, out_dir, "a", read_options, decimal_a, thousands_a
        )
        accounts_right, parts_right, facts_right = split_by_account(
            right_path, config, out_dir, "b", read_options, decimal_b, thousands_b
        )
        if facts_left.rows == 0 or facts_right.rows == 0:
            raise PartitionNotPossible("one side has no data rows")

        plan = ColumnPlan(
            *_harmonise_columns(
                _header_stub(left_path, facts_left),
                _header_stub(right_path, facts_right),
                config,
            ),
            emit_schema=False,
        )

        merged = MatchResult()
        for finding in plan.schema_findings:
            merged.findings.append(finding)
            merged.stats[finding.code] = merged.stats.get(finding.code, 0) + 1
        for account in sorted(accounts_left | accounts_right, key=_account_sort_key):
            part = _match_one_account(
                parts_left.get(account),
                parts_right.get(account),
                config,
                facts_left,
                facts_right,
                plan,
                decimal_a,
                thousands_a,
                decimal_b,
                thousands_b,
            )
            _merge(merged, part)
        _assign_decision_ids(merged.decisions)
        _link_decisions(merged)
    return merged, facts_left, facts_right


def _match_one_account(
    left_file: Optional[Path],
    right_file: Optional[Path],
    config: MatchConfig,
    facts_left: SideFacts,
    facts_right: SideFacts,
    plan: ColumnPlan,
    decimal_a,
    thousands_a,
    decimal_b,
    thousands_b,
) -> MatchResult:
    """Reconcile the two parts of one account, or one side of a missing account."""

    sides = []
    for path, side, facts, decimal, thousands in (
        (left_file, "a", facts_left, decimal_a, thousands_a),
        (right_file, "b", facts_right, decimal_b, thousands_b),
    ):
        if path is None:
            sides.append(_empty_prepared(side, facts))
            continue
        prepared = prepare_table(
            _read_part(path, facts),
            side,
            config,
            decimal_separator=decimal,
            thousands_separator=thousands,
            number_format=facts.number_format,
            date_order=facts.date_order,
        )
        _name_after_original(prepared, facts.path)
        sides.append(prepared)
    left, right = sides
    # The ids are assigned once, over the merged result, so a decision carries
    # the same id whether it was reconciled before or after another account.
    return match(left, right, config, plan=plan, defer_ids=True)


def _name_after_original(prepared: Prepared, path: str) -> None:
    """Report the account's rows under the file they came from.

    The rows of one account are read from a part, but every message the report
    prints names the ledger the user passed in, exactly as the whole-file path
    names it.
    """

    prepared.table.path = path
    for record in prepared.records:
        record.source = path


def _empty_prepared(side: str, facts: SideFacts) -> Prepared:
    """A side with no rows, keeping the file's own convention."""

    table = Table(path="", header=[], rows=[], delimiter=facts.delimiter, encoding=facts.encoding)
    return Prepared(
        table=table,
        records=[],
        number_format=facts.number_format,
        date_order=facts.date_order,
        source="",
        header_map={},
    )


def _merge(target: MatchResult, part: MatchResult) -> None:
    target.matched += part.matched
    target.findings.extend(part.findings)
    target.decisions.extend(part.decisions)
    target.bad_rows.extend(part.bad_rows)
    target.compared_columns = part.compared_columns
    target.compared_keys = part.compared_keys
    target.ignored_columns = part.ignored_columns
    target.column_names = part.column_names
    for code, count in part.stats.items():
        target.stats[code] = target.stats.get(code, 0) + count
