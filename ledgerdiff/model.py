"""Shared data structures and error types."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from decimal import Context, Decimal, ROUND_HALF_UP, localcontext
from typing import Dict, List, Optional

# One arithmetic policy for the whole tool. The parser accepts amounts below
# 1e30 with up to 30 decimal places, and an account total over a million rows
# adds six more digits, so 80 significant digits covers every sum, delta and
# tolerance product exactly. Rounding is only ever reached beyond that domain,
# and it is half-up rather than the decimal module's default half-even, so a
# figure a person can check by hand comes out the way they would compute it.
DECIMAL_PRECISION = 80
DECIMAL_CONTEXT = Context(prec=DECIMAL_PRECISION, rounding=ROUND_HALF_UP)


def decimal_policy():
    """The tool's arithmetic policy, applied to one computation only.

    It is a context manager rather than a process wide setting, so another
    thread, another library or a caller that changes the decimal context
    cannot change a result here.
    """

    return localcontext(DECIMAL_CONTEXT)


class LedgerDiffError(Exception):
    """Base class for failures that end the run with a documented exit code."""

    exit_code = 1

    def __init__(self, message: str, detail: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class UsageError(LedgerDiffError):
    """The command line asked for something that cannot be honoured."""

    exit_code = 2


class InputError(LedgerDiffError):
    """A file could not be read as a ledger at all."""

    exit_code = 3


@dataclass(frozen=True)
class Repair:
    """One thing the reader changed to make sense of the input."""

    code: str
    message: str
    line: Optional[int] = None


def normalize_header(name: str) -> str:
    """Canonical form used to match column names across files and flags."""

    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("\ufeff", "").strip().lower()
    cleaned = []
    for ch in text:
        if ch.isalnum():
            cleaned.append(ch)
        elif cleaned and cleaned[-1] != "_":
            cleaned.append("_")
    return "".join(cleaned).strip("_")


def format_decimal(value: Optional[Decimal]) -> str:
    """Render a Decimal without exponent notation, keeping its scale."""

    if value is None:
        return ""
    return format(value, "f")


def canonical_decimal(value: Optional[Decimal]) -> str:
    """Render a Decimal in a form that ignores trailing zeros.

    Trailing zeros are stripped from the digits themselves rather than through
    ``normalize()``, which rounds to the active context precision and would let
    two different amounts share a fingerprint.
    """

    if value is None:
        return ""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        return "0"
    return text


@dataclass
class RawRow:
    """One physical record as read from the file, before normalisation."""

    line: int
    values: List[str]
    repairs: List[Repair] = field(default_factory=list)


@dataclass
class Table:
    """A parsed ledger file."""

    path: str
    header: List[str]
    rows: List[RawRow]
    delimiter: str
    encoding: str
    file_repairs: List[Repair] = field(default_factory=list)
    # Column positions, filled on first use: every record asks for the same
    # handful of names, and re-normalising the whole header per row is work the
    # table can do once for itself.
    _index_cache: Dict[str, int] = field(
        default_factory=dict, repr=False, compare=False
    )

    def index_of(self, name: str) -> Optional[int]:
        wanted = normalize_header(name)
        cached = self._index_cache.get(wanted)
        if cached is not None:
            return None if cached < 0 else cached
        position = None
        for index, column in enumerate(self.header):
            if normalize_header(column) == wanted:
                position = index
                break
        self._index_cache[wanted] = -1 if position is None else position
        return position

    def value_at(self, row: RawRow, name: str) -> str:
        position = self.index_of(name)
        if position is None or position >= len(row.values):
            return ""
        return row.values[position]

    def repair_counts(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for repair in self.file_repairs:
            counts[repair.code] = counts.get(repair.code, 0) + 1
        for row in self.rows:
            for repair in row.repairs:
                counts[repair.code] = counts.get(repair.code, 0) + 1
        return counts

def escape_text(text: str) -> str:
    """Keep control characters from reaching a terminal.

    Every message that carries a cell, a column name or a path from the input
    goes through this, not only the body of the report, so a header containing
    an escape sequence cannot move the cursor of whoever reads stderr.
    """

    out = []
    for char in text:
        if char in "\n\t":
            out.append(" ")
        elif ord(char) < 32 or ord(char) == 127:
            out.append("\\x%02x" % ord(char))
        elif unicodedata.category(char) in ("Cf", "Co", "Cs"):
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    return "".join(out)

