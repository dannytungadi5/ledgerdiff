"""Tolerant decimal parsing for transaction amounts.

Rules, in the order they are applied:

1. Unicode is normalised, so non breaking spaces and typographic minus signs
   are handled like their ASCII equivalents.
2. Accounting parentheses mean a negative amount: ``(1,234.50)`` -> ``-1234.50``.
3. Currency words and symbols are removed (``Rp``, ``IDR``, ``$``, ``EUR`` ...).
4. When a value contains both ``,`` and ``.`` the right most one is the decimal
   separator and the other one groups thousands.
5. A single separator followed by exactly three digits is genuinely ambiguous
   (``1.234`` is 1234 in one convention and 1.234 in another).  The file wide
   format detected by :func:`infer_number_format` decides; when the file gives
   no evidence the separator is read as a decimal point and the cell is flagged
   with the ``ambiguous_separator`` repair so the report shows it.
6. Values are returned as :class:`decimal.Decimal`.  No float conversion ever
   happens, so very large amounts and cent level differences stay exact.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional

from .model import Repair

_EMPTY_TOKENS = {"", "-", "--", "n/a", "na", "null", "none", "nan", "?"}
_CURRENCY_WORDS = (
    "rp.",
    "rp",
    "idr",
    "usd",
    "eur",
    "gbp",
    "jpy",
    "sgd",
    "aud",
    "cad",
    "chf",
    "myr",
    "php",
    "thb",
    "vnd",
    "inr",
    "cny",
    "krw",
    "aed",
    "sar",
)
_CURRENCY_SYMBOLS = "$€£¥₩₹₽₺₦₱฿"
_GROUPING_CHARS = ("'", "\u00a0", "\u202f", "\u2009", "\u2007", " ")
_SCIENTIFIC = re.compile(r"^[0-9]+(?:[.,][0-9]+)?[eE][+-]?[0-9]+$")
_ALLOWED = set("0123456789.,' \u00a0\u202f\u2009\u2007+-")


@dataclass
class NumberFormat:
    """The separator convention detected for one file."""

    decimal_separator: Optional[str] = None
    thousands_separator: Optional[str] = None
    evidence: Dict[str, int] = field(default_factory=dict)

    def describe(self) -> str:
        if self.decimal_separator is None:
            return "no decimal separator evidence"
        return "decimal %r, thousands %r" % (
            self.decimal_separator,
            self.thousands_separator,
        )


@dataclass
class ParsedNumber:
    """Result of parsing one amount cell."""

    value: Optional[Decimal]
    repairs: List[Repair] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.value is not None


def _strip_wrappers(text: str) -> "tuple[str, bool, List[Repair]]":
    """Strip the accounting wrappers, in whatever order they were written.

    Parentheses, a sign, a currency word and a currency symbol can appear in any
    order: ``-USD 1,234.00``, ``USD -1,234.00``, ``($1,234.00)`` and
    ``1,234.00 USD-`` all mean the same amount. The strip therefore repeats
    until nothing changes, instead of assuming the sign comes last, which read
    ``-USD 1,234.00`` as unparseable because the code word was no longer at
    either end of the cell.
    """

    repairs: List[Repair] = []
    raw = text if isinstance(text, str) else ("" if text is None else str(text))
    value = unicodedata.normalize("NFKC", raw)
    for dash in ("\u2212", "\u2013", "\u2014"):
        value = value.replace(dash, "-")
    value = value.strip()
    if value.lower() in _EMPTY_TOKENS:
        return "", False, repairs

    negative = False
    parenthesised = False
    changed = True
    while changed:
        changed = False
        value = value.strip()
        if not value:
            break
        if len(value) > 2 and value.startswith("(") and value.endswith(")"):
            if not parenthesised:
                repairs.append(
                    Repair("negative_parentheses", "parentheses read as a negative amount")
                )
                parenthesised = True
            negative = not negative
            value = value[1:-1].strip()
            changed = True
            continue
        if value[0] in "-+":
            if value[0] == "-":
                negative = not negative
            value = value[1:].strip()
            changed = True
            continue
        if value[-1] in "-+":
            if value[-1] == "-":
                negative = not negative
            value = value[:-1].strip()
            changed = True
            continue
        lowered = value.lower()
        for word in _CURRENCY_WORDS:
            if lowered.startswith(word):
                value = value[len(word) :].strip()
                repairs.append(Repair("currency_marker", "currency code removed"))
                changed = True
                break
            if lowered.endswith(word) and len(value) > len(word):
                value = value[: -len(word)].strip()
                repairs.append(Repair("currency_marker", "currency code removed"))
                changed = True
                break
        if changed:
            continue
        for symbol in _CURRENCY_SYMBOLS:
            if symbol in value:
                value = value.replace(symbol, "").strip()
                repairs.append(Repair("currency_marker", "currency symbol removed"))
                changed = True
                break

    return value, negative, repairs


class NumberFormatVotes:
    """Separator evidence collected one cell at a time.

    ``infer_number_format`` is this object run over a whole file. The account
    partition feeds the same object while it streams a file, so both paths
    decide the format from the same cells in the same order.
    """

    def __init__(self) -> None:
        self.decimal_votes: Dict[str, int] = {}
        self.group_votes: Dict[str, int] = {}

    def add(self, cell: str) -> None:
        decimal_votes = self.decimal_votes
        group_votes = self.group_votes
        core, _negative, _repairs = _strip_wrappers(cell)
        if not core:
            return
        for separator in (".", ","):
            if separator not in core:
                continue
            pieces = core.split(separator)
            tail = len(pieces[-1])
            if len(pieces) > 2:
                if pieces[0] and all(len(piece) == 3 for piece in pieces[1:]):
                    group_votes[separator] = group_votes.get(separator, 0) + 1
                elif pieces[0] and all(len(piece) == 3 for piece in pieces[1:-1]):
                    group_votes[separator] = group_votes.get(separator, 0) + 1
                else:
                    decimal_votes[separator] = decimal_votes.get(separator, 0) + 1
            elif 1 <= tail <= 2:
                decimal_votes[separator] = decimal_votes.get(separator, 0) + 1
            elif tail > 3:
                other = "," if separator == "." else "."
                if pieces[0] and other in pieces[-1]:
                    group_votes[separator] = group_votes.get(separator, 0) + 1
            elif tail == 3:
                other = "," if separator == "." else "."
                if other in core:
                    group_votes[separator] = group_votes.get(separator, 0) + 1

    def result(self) -> NumberFormat:
        decimal_votes = self.decimal_votes
        group_votes = self.group_votes
        evidence: Dict[str, int] = {}
        for separator, votes in decimal_votes.items():
            evidence["decimal %r" % separator] = votes
        for separator, votes in group_votes.items():
            evidence["thousands %r" % separator] = votes

        decimal_separator: Optional[str] = None
        if decimal_votes:
            decimal_separator = max(decimal_votes.items(), key=lambda item: item[1])[0]
        thousands_separator: Optional[str] = None
        if group_votes:
            candidate = max(group_votes.items(), key=lambda item: item[1])[0]
            if candidate != decimal_separator:
                thousands_separator = candidate
        if decimal_separator == "." and thousands_separator is None and "," in group_votes:
            thousands_separator = ","
        if decimal_separator == "," and thousands_separator is None and "." in group_votes:
            thousands_separator = "."
        return NumberFormat(decimal_separator, thousands_separator, evidence)


def infer_number_format(cells: Iterable[str]) -> NumberFormat:
    """Detect the decimal and thousands separators used by one file."""

    votes = NumberFormatVotes()
    for cell in cells:
        votes.add(cell)
    return votes.result()


MAX_AMOUNT_MAGNITUDE = Decimal("1e30")
MAX_AMOUNT_SCALE = 30


def _out_of_range(value: Decimal) -> bool:
    """True when an amount is outside the range this tool will compare.

    The bound keeps a hostile cell such as 1e999999 from turning one row into
    megabytes of digits in the report, while leaving any real ledger amount
    untouched.
    """

    if not value.is_finite():
        return True
    if abs(value) >= MAX_AMOUNT_MAGNITUDE:
        return True
    exponent = value.as_tuple().exponent
    return isinstance(exponent, int) and exponent < -MAX_AMOUNT_SCALE


def _range_repair(text: str) -> Repair:
    return Repair(
        "amount_out_of_range",
        "%r is outside the supported range (magnitude below 1e30, at most 30 decimal places)"
        % text,
    )


def parse_amount(text: str, number_format: Optional[NumberFormat] = None) -> ParsedNumber:
    """Parse one amount cell into an exact Decimal."""

    number_format = number_format or NumberFormat()
    core, negative, repairs = _strip_wrappers(text)
    if not core:
        return ParsedNumber(None, [Repair("empty_amount", "no amount value")])

    if _SCIENTIFIC.match(core):
        try:
            value = Decimal(core.replace(",", "."))
        except InvalidOperation:
            return ParsedNumber(
                None,
                [Repair("unparseable_amount", "cannot read %r as a number" % text)],
            )
        repairs.append(Repair("scientific_notation", "read exponent notation"))
        if _out_of_range(value):
            return ParsedNumber(None, repairs + [_range_repair(text)])
        return ParsedNumber(-value if negative else value, repairs)

    unexpected = sorted({char for char in core if char not in _ALLOWED})
    if unexpected:
        return ParsedNumber(
            None,
            [
                Repair(
                    "unparseable_amount",
                    "cannot read %r as a number (unexpected %s)"
                    % (text, "".join(unexpected)),
                )
            ],
        )

    signs = core.count("-") + core.count("+")
    if signs:
        return ParsedNumber(
            None,
            [Repair("unparseable_amount", "cannot read %r as a number (sign in the middle)" % text)],
        )

    separators = [char for char in (".", ",") if char in core]
    decimal_separator: Optional[str] = None
    thousands_separator: Optional[str] = None

    if len(separators) == 2:
        decimal_separator = "." if core.rfind(".") > core.rfind(",") else ","
        thousands_separator = "," if decimal_separator == "." else "."
    elif len(separators) == 1:
        separator = separators[0]
        pieces = core.split(separator)
        if len(pieces) > 2:
            if pieces[0] and all(len(piece) == 3 for piece in pieces[1:]):
                thousands_separator = separator
            else:
                decimal_separator = separator
                repairs.append(
                    Repair(
                        "irregular_grouping",
                        "read the last %r in %r as the decimal point" % (separator, text),
                    )
                )
        else:
            head, tail = pieces
            if tail == "":
                decimal_separator = separator
                repairs.append(
                    Repair("trailing_separator", "trailing separator ignored in %r" % text)
                )
            elif len(tail) == 3 and head and head != "0":
                if number_format.decimal_separator == separator:
                    decimal_separator = separator
                elif number_format.thousands_separator == separator:
                    thousands_separator = separator
                elif number_format.decimal_separator and number_format.decimal_separator != separator:
                    thousands_separator = separator
                else:
                    decimal_separator = separator
                    repairs.append(
                        Repair(
                            "ambiguous_separator",
                            "%r has one %r and three trailing digits; read as a decimal point"
                            % (text, separator),
                        )
                    )
            else:
                decimal_separator = separator

    digits = core
    for char in _GROUPING_CHARS:
        digits = digits.replace(char, "")
    if thousands_separator:
        digits = digits.replace(thousands_separator, "")
    if decimal_separator:
        if digits.count(decimal_separator) > 1:
            repairs.append(
                Repair("unparseable_amount", "more than one decimal point in %r" % text)
            )
            return ParsedNumber(None, repairs)
        digits = digits.replace(decimal_separator, ".")
    if digits in ("", "."):
        return ParsedNumber(None, [Repair("empty_amount", "no amount value")])

    try:
        value = Decimal(digits)
    except InvalidOperation:
        return ParsedNumber(
            None, [Repair("unparseable_amount", "cannot read %r as a number" % text)]
        )
    if _out_of_range(value):
        return ParsedNumber(None, repairs + [_range_repair(text)])
    return ParsedNumber(-value if negative else value, repairs)
