"""Findings: the reasons a row does or does not reconcile.

Nothing here pairs rows. These functions take records that are already paired
or grouped and turn them into :class:`Finding` objects with a stable code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from .dates import compare_dates
from .model import decimal_policy, format_decimal
from .records import Prepared, Record, _value_signature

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
    # Stable reference to the decision this finding comes from. A finding that
    # covers one key group names that group's id; an aggregate finding names
    # every decision it covers, so no reader has to rebuild the link from the
    # account, the key and the line.
    decision_id: str = ""
    decision_ids: List[str] = field(default_factory=list)

def _account_sort_key(account: Optional[str]) -> tuple:
    return (account is None, account or "")


def account_label(account: Optional[str]) -> str:
    """How an account group is printed. Rows with no account are not an account."""

    return account if account is not None else "<no account>"


def _problem_message(problem: str) -> str:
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
        # A directory run reads one file per account, so the file a row came
        # from is the row's own, not the first file the side was read from.
        left_path = _source_of(rows, left.table.path)
        right_path = _source_of(other, right.table.path)
        if not other:
            findings.append(
                Finding(
                    code="duplicate_exact",
                    severity="note",
                    key=key_text,
                    message="%d identical rows in %s with no counterpart in %s"
                    % (len(rows), left_path, right_path),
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
                    % (len(rows), left_path, len(other), right_path),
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
                % (len(rows), _source_of(rows, right.table.path),
                   _source_of(list(buckets_left.values())[0] if buckets_left else [], left.table.path)),
                detail={"count": str(len(rows)), "side": "b"},
            )
        )
    return findings

def _source_of(rows: Sequence[Record], fallback: str) -> str:
    """The file a row came from, which a directory run reads one account per file."""

    for record in rows:
        if record.source:
            return record.source
    return fallback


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
                    % (_source_of(same, table_path), lines),
                    detail={"side": side, "lines": lines},
                )
            )
    return findings

def _side_totals(prepared: Prepared) -> Dict[Optional[str], List]:
    """Rows and exact totals per account for one side, in one pass.

    Walking every record once per account is accounts times rows, and on a real
    ledger that is the difference between seconds and minutes. This is one pass.
    """

    totals: Dict[Optional[str], List] = {}
    with decimal_policy():
        for record in prepared.records:
            entry = totals.get(record.account)
            if entry is None:
                entry = [0, Decimal(0), 0]
                totals[record.account] = entry
            entry[0] += 1
            if "unparseable_amount" in record.problems:
                entry[2] += 1
            elif record.amount is not None:
                entry[1] += record.amount
    return totals


def _account_presence_findings(
    left: Prepared, right: Prepared, include_missing: bool = False
) -> Tuple[List[Finding], set, set]:
    """Accounts that exist on one side only are reported as accounts.

    ``include_missing`` brings the rows whose account cell is empty in as a group
    of their own. It is on only when the run has an account column: without one
    every row has no account, and a group of everything is not an account.
    """

    left_totals = _side_totals(left)
    right_totals = _side_totals(right)
    accounts_left = set(left_totals)
    accounts_right = set(right_totals)
    if not include_missing:
        accounts_left.discard(None)
        accounts_right.discard(None)
    missing_in_b = accounts_left - accounts_right
    missing_in_a = accounts_right - accounts_left
    findings: List[Finding] = []
    for account in sorted(missing_in_b, key=_account_sort_key):
        rows, total, _skipped = left_totals[account]
        findings.append(
            Finding(
                code="account_missing_in_b",
                severity="difference",
                key=account or "",
                message="account %s has %d row(s) in a and no rows in b; its rows are not listed one by one"
                % (account_label(account), rows),
                detail={
                    "account": account or "",
                    "account_label": account_label(account),
                    "rows_a": str(rows),
                    "sum_a": format_decimal(total),
                },
            )
        )
    for account in sorted(missing_in_a, key=_account_sort_key):
        rows, total, _skipped = right_totals[account]
        findings.append(
            Finding(
                code="account_missing_in_a",
                severity="difference",
                key=account or "",
                message="account %s has %d row(s) in b and no rows in a; its rows are not listed one by one"
                % (account_label(account), rows),
                detail={
                    "account": account or "",
                    "account_label": account_label(account),
                    "rows_b": str(rows),
                    "sum_b": format_decimal(total),
                },
            )
        )
    return findings, missing_in_b, missing_in_a


def _balance_findings(
    left: Prepared,
    right: Prepared,
    config: MatchConfig,
    skip: Optional[set] = None,
    include_missing: bool = False,
) -> List[Finding]:
    """Per account totals, as a second signal next to row matching.

    One pass per side, then one comparison per account.
    """

    left_totals = _side_totals(left)
    right_totals = _side_totals(right)
    accounts = set(left_totals) | set(right_totals)
    if not include_missing:
        accounts.discard(None)
    findings: List[Finding] = []
    for account in sorted(accounts, key=_account_sort_key):
        if skip and account in skip:
            continue
        rows_a, sum_a, skipped_a = left_totals.get(account, [0, Decimal(0), 0])
        rows_b, sum_b, skipped_b = right_totals.get(account, [0, Decimal(0), 0])
        skipped = skipped_a + skipped_b
        if skipped:
            findings.append(
                Finding(
                    code="balance_skipped",
                    severity="note",
                    key=account or "",
                    message="account %s total not compared because %d row(s) have no usable amount"
                    % (account_label(account), skipped),
                    detail={
                        "account": account or "",
                        "account_label": account_label(account),
                        "skipped": str(skipped),
                    },
                )
            )
            continue
        within, delta, limit = config.tolerance.within(sum_a, sum_b)
        detail = {
            "account": account or "",
            "account_label": account_label(account),
            "sum_a": format_decimal(sum_a),
            "sum_b": format_decimal(sum_b),
            "delta": format_decimal(delta),
            "rows_a": str(rows_a),
            "rows_b": str(rows_b),
        }
        if within:
            findings.append(
                Finding(
                    code="balance_ok",
                    severity="note",
                    key=account or "",
                    message="account %s totals agree within %s"
                    % (account_label(account), format_decimal(limit)),
                    detail=detail,
                )
            )
        else:
            findings.append(
                Finding(
                    code="balance_mismatch",
                    severity="difference",
                    key=account or "",
                    message="account %s totals differ by %s, outside the %s tolerance"
                    % (account_label(account), format_decimal(delta), format_decimal(limit)),
                    detail=detail,
                )
            )
    return findings


def _classify(
    left: Record,
    right: Record,
    key_text: str,
    config: MatchConfig,
    compare_columns: Sequence[str] = (),
    column_names: Optional[Dict[str, str]] = None,
) -> List[Finding]:
    findings: List[Finding] = []
    account = left.account or right.account

    if left.amount is not None and right.amount is not None:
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

    names = column_names or {}
    for column in compare_columns:
        if column not in left.columns or column not in right.columns:
            continue
        left_value = left.values.get(column, "")
        right_value = right.values.get(column, "")
        if left_value != right_value:
            display = names.get(column, column)
            findings.append(
                Finding(
                    code="field_mismatch",
                    severity="difference",
                    key=key_text,
                    message="column %r differs: %r vs %r" % (display, left_value, right_value),
                    line_a=left.line,
                    line_b=right.line,
                    detail={"column": display, "value_a": left_value, "value_b": right_value},
                )
            )
    return findings
