"""Reconcile two ledgers one account at a time.

Holding both files as records is what makes peak memory follow the file size.
When the run has an account column there is a natural partition: an account's
rows on one side only ever pair with that account's rows on the other, so the
work can be done one account at a time and peak memory then follows the largest
account rather than both files.

Each file is walked once, and every row is written to one small file per
account, so the rows of the file are never all in memory at the same time. The
passes are:

1. one streaming pass per file, splitting rows by account into a temporary
   directory, and deciding the file's number format, date order and repair
   counts from the same cells the whole-file reader would see;
2. one ordinary reconciliation per account, over that account's two files;
3. one merge of the per-account results, with the column comparison decided
   once from the two headers.

With no account column there is nothing to partition on, and the caller uses the
ordinary whole-file path instead.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .csvio import scan_rows
from .dates import DateOrder, DateOrderVotes
from .findings import _account_sort_key
from .matching import (
    ColumnPlan,
    MatchConfig,
    MatchResult,
    Prepared,
    _harmonise_columns,
    match,
    prepare_table,
)
from .model import Table, normalize_header
from .numbers import NumberFormat, NumberFormatVotes
from .records import prepare_table as _records_prepare_table  # noqa: F401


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


def _quote(cell: str) -> str:
    text = cell or ""
    if any(char in text for char in ',"\n\r'):
        return '"' + text.replace('"', '""') + '"'
    return text


def split_by_account(
    path: str,
    config: MatchConfig,
    out_dir: Path,
    side: str,
    read_options: Optional[dict] = None,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
) -> Tuple[Set[str], Dict[str, str], SideFacts]:
    """Write one small file per account for this side, and describe the file.

    The file is walked once. Each data row is written to its account's file and
    then dropped, so the memory held is one row plus the open handles. The same
    walk decides the number format and the date order, from every cell in file
    order, and counts the repairs the report prints.
    """

    read_options = dict(read_options or {})
    facts = SideFacts(path=path)
    accounts: Set[str] = set()
    names: Dict[str, str] = {}
    handles: Dict[str, object] = {}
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

    def on_row(line: int, values: List[str], row_repairs) -> None:
        index = state["account"]
        account = values[index].strip() if index < len(values) else ""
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
        handle = handles.get(account)
        if handle is None:
            name = _safe_name(account, len(names))
            names[account] = name
            target = out_dir / ("%s_%s.csv" % (side, name))
            handle = target.open("w", encoding="utf-8", newline="")
            lines = (out_dir / ("%s_%s.lines" % (side, name))).open(
                "w", encoding="utf-8"
            )
            handles[account] = (handle, lines)
            header = state["header"]
            handle.write(",".join(_quote(cell) for cell in header) + "\n")
        handle, lines = handles[account]
        handle.write(",".join(_quote(cell) for cell in values) + "\n")
        lines.write("%d\n" % line)

    try:
        _header, delimiter, encoding, file_repairs = scan_rows(
            path, on_row, on_header=on_header, **read_options
        )
    finally:
        for handle, lines in handles.values():
            handle.close()
            lines.close()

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
    return accounts, names, facts


def _account_file(
    out_dir: Path, side: str, account: str, names: Dict[str, str]
) -> Optional[Path]:
    name = names.get(account)
    if name is None:
        return None
    path = out_dir / ("%s_%s.csv" % (side, name))
    return path if path.exists() else None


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

    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp)
        accounts_left, names_left, facts_left = split_by_account(
            left_path, config, out_dir, "a", read_options, decimal_a, thousands_a
        )
        accounts_right, names_right, facts_right = split_by_account(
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
                _account_file(out_dir, "a", account, names_left),
                _account_file(out_dir, "b", account, names_right),
                config,
                read_options,
                facts_left,
                facts_right,
                plan,
                decimal_a,
                thousands_a,
                decimal_b,
                thousands_b,
            )
            _merge(merged, part)
    return merged, facts_left, facts_right


def _match_one_account(
    left_file: Optional[Path],
    right_file: Optional[Path],
    config: MatchConfig,
    read_options: dict,
    facts_left: SideFacts,
    facts_right: SideFacts,
    plan: ColumnPlan,
    decimal_a,
    thousands_a,
    decimal_b,
    thousands_b,
) -> MatchResult:
    """Reconcile the two files of one account, or one side of a missing account."""

    sides = []
    for path, side, facts, decimal, thousands in (
        (left_file, "a", facts_left, decimal_a, thousands_a),
        (right_file, "b", facts_right, decimal_b, thousands_b),
    ):
        if path is None:
            sides.append(_empty_prepared(side, facts))
            continue
        prepared = prepare_table(
            _read_part(path, read_options),
            side,
            config,
            decimal_separator=decimal,
            thousands_separator=thousands,
            number_format=facts.number_format,
            date_order=facts.date_order,
        )
        _name_after_original(prepared, facts.path)
        _restore_line_numbers(prepared, path)
        sides.append(prepared)
    left, right = sides
    return match(left, right, config, plan=plan)


def _name_after_original(prepared: Prepared, path: str) -> None:
    """Report the account's rows under the file they came from.

    The rows of one account are read from a temporary file, but every message
    the report prints names the ledger the user passed in, exactly as the
    whole-file path names it.
    """

    prepared.table.path = path
    for record in prepared.records:
        record.source = path


def _restore_line_numbers(prepared: Prepared, part: Path) -> None:
    """Give every row back the line it has in the ledger the user passed in.

    Each account is read from a small file of its own, where the rows are
    numbered from one again. The sidecar written by the split pass holds the
    original line of each row in order, so the report can name the line the user
    would see in their own file.
    """

    sidecar = part.with_suffix(".lines")
    if not sidecar.exists():
        return
    originals = [int(value) for value in sidecar.read_text(encoding="utf-8").split()]
    if len(originals) != len(prepared.records):
        raise PartitionNotPossible(
            "%s: %d rows split but %d read back"
            % (part.name, len(originals), len(prepared.records))
        )
    for record, line in zip(prepared.records, originals):
        record.line = line


def _read_part(path: Path, read_options: dict):
    from .csvio import read_table

    return read_table(str(path), **read_options)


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
