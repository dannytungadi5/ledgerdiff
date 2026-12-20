"""What the findings cost, by reason code.

An operator reading a report wants one thing before the rows: which kinds of
difference there are, how many, and how much money they carry. This module
aggregates findings the run has already made. It decides nothing: it does not
pair, match, tolerate, or change a verdict, and it cannot change an exit code.

The rule, stated exactly:

* every code that appears in the run is listed, with the number of findings
  that carry it, differences and notes alike;
* a code is money-bearing when its findings carry an amount: the delta of a
  tolerance or balance finding, or the amount of a row present on one side only;
* for a money-bearing code the total is the sum of the absolute values of those
  amounts, so a surplus and a shortfall of the same size do not cancel;
* a money-bearing finding that carries no amount is counted in ``not_summed``
  and is never guessed at; in this build that count is always zero, because a
  row whose amount cannot be read is reported under its own code,
  ``unparseable_amount``, which is not a money code, so the field is a guard for
  a future finding rather than a number a reader will see;
* the sums are taken in a context wide enough for the tool's whole exact domain,
  so a total is exact rather than rounded.
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, Iterable, List, Optional

from .model import format_decimal

# The codes whose findings carry money. A row present on one side only carries
# its own amount; a tolerance or balance finding carries the delta it measured.
MONEY_CODES = frozenset(
    {
        "amount_outside_tolerance",
        "within_tolerance",
        "only_in_a",
        "only_in_b",
        "balance_mismatch",
        "balance_ok",
        # An account present on one side only is not listed row by row, so its
        # total is the only place its money appears. It is the account's own
        # sum, not a delta, and the rows behind it are not counted again.
        "account_missing_in_a",
        "account_missing_in_b",
    }
)

# Where each code keeps its amount. A tolerance or balance finding carries the
# delta it measured; a row present on one side carries its own amount; an
# account missing on a side carries that account's total on the side it has.
AMOUNT_KEYS = {
    "amount_outside_tolerance": ("delta",),
    "within_tolerance": ("delta",),
    "balance_mismatch": ("delta",),
    "balance_ok": ("delta",),
    "only_in_a": ("amount",),
    "only_in_b": ("amount",),
    "account_missing_in_a": ("sum_b",),
    "account_missing_in_b": ("sum_a",),
}

# What the total is and is not, printed with every summary so the number cannot
# be read as the money in dispute.
TOTAL_NOTE = (
    "the total adds absolute amounts, so money counted under two codes is "
    "counted twice; it is not the money in dispute"
)

# Wide enough for the whole exact domain: an amount below 1e30 with at most 30
# decimals is 60 significant digits, and a million of them add 6 more.
_SUM_PRECISION = 200


@dataclass
class CodeTotal:
    """One reason code in the materiality summary."""

    code: str
    severity: str
    count: int = 0
    total: Decimal = Decimal(0)
    not_summed: int = 0

    @property
    def money(self) -> bool:
        return self.code in MONEY_CODES

    def as_json(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "count": self.count,
            "total": format_decimal(self.total) if self.money else None,
            "not_summed": self.not_summed if self.money else 0,
        }


@dataclass
class Materiality:
    """The summary: one row per code, and the run's own totals."""

    codes: List[CodeTotal] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        # Summed in its own context, at the same precision the per-code totals
        # were accumulated in, so the headline cannot round differently from the
        # detail it summarizes.
        with decimal.localcontext() as context:
            context.prec = _SUM_PRECISION
            return sum((code.total for code in self.codes), Decimal(0))

    @property
    def findings(self) -> int:
        return sum(code.count for code in self.codes)

    @property
    def not_summed(self) -> int:
        return sum(code.not_summed for code in self.codes)

    def as_json(self) -> Dict[str, object]:
        return {
            "codes": [code.as_json() for code in self.codes],
            "total": format_decimal(self.total),
            "not_summed": self.not_summed,
            "findings": self.findings,
            "note": TOTAL_NOTE,
        }

    def lines(self) -> List[str]:
        """The text report's block, one line per code, sorted by code."""

        if not self.codes:
            return ["Materiality by reason code: nothing to total"]
        head = (
            "Materiality by reason code: %d code(s), %s in all over %d finding(s) "
            "in the run, %d without an amount"
            % (
                len(self.codes),
                format_decimal(self.total),
                self.findings,
                self.not_summed,
            )
        )
        rows = [head, "  " + TOTAL_NOTE]
        for code in self.codes:
            if not code.money:
                amount = "not money"
            elif code.count == code.not_summed:
                amount = "not summed"
            else:
                amount = format_decimal(code.total)
            rows.append(
                "  %-24s %-10s %d finding(s)  %s"
                % (code.code, code.severity, code.count, amount)
            )
        return rows


def _amount(finding) -> Optional[Decimal]:
    """The money one finding carries, or None when it carries none."""

    keys = AMOUNT_KEYS.get(finding.code)
    if keys is None:
        return None
    detail = finding.detail or {}
    for key in keys:
        value = detail.get(key)
        if value is None or value == "":
            continue
        try:
            return Decimal(str(value))
        except (decimal.InvalidOperation, ValueError):
            return None
    return None


def summarize(findings: Iterable) -> Materiality:
    """Aggregate findings into one row per reason code.

    One pass over the findings, so a spooled run can summarize as it writes and
    the peak does not move.
    """

    totals: Dict[str, CodeTotal] = {}
    with decimal.localcontext() as context:
        context.prec = _SUM_PRECISION
        for finding in findings:
            code = finding.code
            row = totals.get(code)
            if row is None:
                row = CodeTotal(code=code, severity=finding.severity)
                totals[code] = row
            row.count += 1
            if code not in MONEY_CODES:
                continue
            amount = _amount(finding)
            if amount is None:
                row.not_summed += 1
                continue
            row.total += abs(amount)
        ordered = [totals[code] for code in sorted(totals)]
        return Materiality(codes=ordered)
