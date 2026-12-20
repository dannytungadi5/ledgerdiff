"""Record building and normalisation.

A table of rows becomes a list of :class:`Record` objects: key values cleaned,
amount parsed to an exact decimal, date parsed with the file's own convention,
and every repair kept so the report can explain it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .csvio import read_table
from .dates import DateOrder, ParsedDate, infer_date_order, parse_date
from .model import InputError, Repair, Table, canonical_decimal, normalize_header, escape_text
from .numbers import NumberFormat, infer_number_format, parse_amount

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
    source: Optional[str] = None
    columns: frozenset = frozenset()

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
    header_map: Dict[str, str] = field(default_factory=dict)

def _clean_key(value: str) -> str:
    return " ".join((value or "").split())


def normalize_account(value: Optional[str]) -> Optional[str]:
    """The one account spelling rule, shared by every path that groups rows.

    An account name is compared after the same clean-up wherever it is read: the
    whole-file path and the account partition both call this, so a name with
    doubled internal spaces or padding is one account in both. Returning
    ``None`` for an empty cell keeps the empty group out of the account
    comparison, which is the behaviour the whole-file path already had.
    """

    text = " ".join((value or "").split())
    return text or None

def _clean_value(value: str) -> str:
    return " ".join((value or "").split())

_ROLE_FLAGS = {
    "key": "--key",
    "amount": "--amount",
    "date": "--date",
    "account": "--account-column",
    "compare": "--compare",
}


def _require_column(table: Table, name: str, role: str) -> int:
    index = table.index_of(name)
    if index is None:
        present = ", ".join(escape_text(column) for column in table.header) or "none"
        raise InputError(
            "%s: %s column %r not found; columns present: %s. Pass %s to name the "
            "column this file uses"
            % (
                escape_text(table.path),
                role,
                escape_text(name),
                present,
                _ROLE_FLAGS.get(role, "--" + role),
            )
        )
    return index

def prepare_table(
    table: Table,
    side: str,
    config: MatchConfig,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
    number_format: Optional[NumberFormat] = None,
    date_order: Optional[DateOrder] = None,
) -> Prepared:
    """Turn a parsed table into normalised records.

    ``number_format`` and ``date_order`` let a caller hand in a convention that
    was decided somewhere else. The account partition decides both once per
    file, from the same cells in the same order as this function would see
    them, so every account is read under the file's convention rather than
    under its own small sample.
    """

    key_indexes = [_require_column(table, name, "key") for name in config.key_columns]
    amount_index = _require_column(table, config.amount_column, "amount")
    date_index = _require_column(table, config.date_column, "date")
    compare_columns = list(config.compare_columns)

    account_index = None
    if config.account_column:
        account_index = _require_column(table, config.account_column, "account")
    if number_format is None:
        number_format = infer_number_format(
            row.values[amount_index] for row in table.rows
        )
    else:
        number_format = NumberFormat(
            number_format.decimal_separator,
            number_format.thousands_separator,
            dict(number_format.evidence),
        )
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
    if config.date_order in ("dmy", "mdy"):
        date_order = DateOrder(config.date_order, True, {"forced": 1})
    elif date_order is None:
        date_order = infer_date_order(row.values[date_index] for row in table.rows)

    header_map: Dict[str, str] = {}
    for column in table.header:
        header_map.setdefault(normalize_header(column), column)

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
            # One rule for every path: normalize_account collapses internal
            # whitespace the way the account partition does, and an empty cell
            # is not an account called "unknown" but no account at all, so the
            # row is grouped with the other empty cells and the run says once
            # how many rows that group holds.
            account = normalize_account(row.values[account_index])

        values = {
            normalize_header(name): _clean_value(table.value_at(row, name))
            for name in compare_columns
        }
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
                source=table.path,
                columns=frozenset(header_map),
            )
        )
    return Prepared(
        table,
        records,
        number_format,
        date_order,
        compare_columns=compare_columns,
        header_map=header_map,
    )

def _fingerprint(record: Record) -> Tuple[str, str, Tuple[Tuple[str, str], ...]]:
    amount = canonical_decimal(record.amount)
    day = ""
    if record.moment is not None and record.moment.utc_day() is not None:
        day = record.moment.utc_day().isoformat()
    return (amount, day, tuple(sorted(record.values.items())))

def _value_signature(record: Record) -> Tuple[str, ...]:
    return tuple(sorted(value for value in record.all_values.values() if value))

def prepare_directory(
    path: str,
    side: str,
    config: MatchConfig,
    decimal_separator: Optional[str] = None,
    thousands_separator: Optional[str] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    max_bytes: int = 64 * 1024 * 1024,
    max_rows: int = 1000000,
    max_field_bytes: int = 1024 * 1024,
) -> Prepared:
    """Read every file in a directory, one account per file.

    The account id is the file name without its extension, so an account that
    exists on one side only is visible as an account, not as a pile of rows.
    """

    root = Path(path)
    if not root.is_dir():
        raise InputError("%s: is not a directory" % path)
    try:
        entries = sorted(root.iterdir())
    except OSError as error:
        raise InputError("%s: cannot be listed (%s)" % (path, error.strerror))
    files: List[Path] = []
    for child in entries:
        if child.name.startswith("."):
            continue
        if not child.is_file():
            raise InputError(
                "%s: entry is not a regular file; a directory of ledgers may hold only files"
                % child
            )
        files.append(child)
    if not files:
        raise InputError("%s: no files to read in this directory" % path)

    parts: List[Prepared] = []
    for file_path in files:
        table = read_table(
            str(file_path),
            delimiter=delimiter,
            encoding=encoding,
            max_bytes=max_bytes,
            max_rows=max_rows,
            max_field_bytes=max_field_bytes,
        )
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
            record.source = str(file_path)
        parts.append(part)

    records = [record for part in parts for record in part.records]
    first = parts[0]
    header_map: Dict[str, str] = {}
    for part in parts:
        for canonical, display in part.header_map.items():
            header_map.setdefault(canonical, display)
    return Prepared(
        table=first.table,
        records=records,
        number_format=first.number_format,
        date_order=first.date_order,
        parts=parts,
        source=str(root),
        compare_columns=list(first.compare_columns),
        header_map=header_map,
    )
