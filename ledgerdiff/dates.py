"""Tolerant date parsing and comparison.

Supported shapes: ISO dates and timestamps (with ``Z``, ``UTC``, ``GMT`` or a
numeric offset), day-first and month-first numeric dates, two digit years,
``DD MMM YYYY`` and ``MMM DD, YYYY``, and compact ``YYYYMMDD``.

Comparison happens at day granularity by default.  An aware timestamp is
normalised to UTC before its calendar day is taken, so the same instant written
in two timezones is not a difference; it is reported with the
``date_timezone_conflict`` reason instead.  A timestamp without an offset is
read as UTC and flagged when that assumption changes the answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from .model import Repair

_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_ISO_DATE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_COMPACT_DATE = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_ISO_TIMESTAMP = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?"
    r"\s*(Z|UTC|GMT|[+-]\d{2}:?\d{2})?$",
    re.IGNORECASE,
)
_NUMERIC_DATE = re.compile(
    r"^(\d{1,2})([/.\-])(\d{1,2})\2(\d{2,4})"
    r"(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?"
    r"\s*(Z|UTC|GMT|[+-]\d{2}:?\d{2})?$",
    re.IGNORECASE,
)
_NAMED_DATE = re.compile(r"^(\d{1,2})[ \-]([A-Za-z]{3,9})[ \-](\d{2,4})$")
_NAMED_DATE_US = re.compile(r"^([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{2,4})$")


@dataclass
class DateOrder:
    """Day-first versus month-first convention for one file."""

    order: str = "dmy"
    confident: bool = False
    evidence: Dict[str, int] = field(default_factory=dict)


@dataclass
class ParsedDate:
    """One parsed date cell."""

    raw: str
    day: Optional[date] = None
    moment: Optional[datetime] = None
    aware: bool = False
    repairs: List[Repair] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.day is not None or self.moment is not None

    def utc_day(self) -> Optional[date]:
        if self.moment is None:
            return self.day
        moment = self.moment
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).date()

    def local_day(self) -> Optional[date]:
        if self.moment is None:
            return self.day
        return self.moment.date()

    def describe(self) -> str:
        if self.moment is not None:
            if self.aware:
                return self.moment.isoformat()
            return self.moment.isoformat() + " (no offset)"
        return self.day.isoformat() if self.day else self.raw


@dataclass
class DateComparison:
    """Outcome of comparing two parsed dates."""

    equal: bool
    code: str
    detail: str
    day_delta: Optional[int] = None


def _checked_offset(
    raw: str, text: Optional[str]
) -> Tuple[Optional[timezone], Optional[ParsedDate]]:
    """Build the zone for one cell, or the parsed date that says why it cannot.

    Every format that carries a UTC offset goes through here, so an impossible
    offset is an unreadable date in all of them and never an uncaught error.
    """

    try:
        return _offset(text), None
    except ValueError:
        return None, ParsedDate(
            raw,
            repairs=[
                Repair(
                    "invalid_offset",
                    "%r carries a UTC offset outside -23:59 to +23:59" % raw,
                )
            ],
        )


def _offset(text: Optional[str]) -> Optional[timezone]:
    if not text:
        return None
    token = text.strip().upper()
    if token in ("Z", "UTC", "GMT"):
        return timezone.utc
    sign = 1 if token[0] == "+" else -1
    body = token[1:].replace(":", "")
    hours = int(body[:2])
    minutes = int(body[2:4]) if len(body) >= 4 else 0
    if hours > 23 or minutes > 59:
        raise ValueError("offset %r is outside the real range -23:59 to +23:59" % token)
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def _two_digit_year(year: int) -> int:
    return 2000 + year if year < 70 else 1900 + year


class DateOrderVotes:
    """Day-first versus month-first evidence collected one cell at a time.

    ``infer_date_order`` is this object run over a whole file. The account
    partition feeds the same object while it streams a file, so both paths
    decide the order from the same cells in the same order.
    """

    def __init__(self) -> None:
        self.day_first = 0
        self.month_first = 0

    def add(self, cell: str) -> None:
        match = _NUMERIC_DATE.match((cell or "").strip())
        if not match:
            return
        first = int(match.group(1))
        second = int(match.group(3))
        if first > 12 and second <= 12:
            self.day_first += 1
        elif second > 12 and first <= 12:
            self.month_first += 1

    def result(self) -> DateOrder:
        evidence = {"day_first": self.day_first, "month_first": self.month_first}
        if self.day_first and not self.month_first:
            return DateOrder("dmy", True, evidence)
        if self.month_first and not self.day_first:
            return DateOrder("mdy", True, evidence)
        return DateOrder("dmy", False, evidence)


def infer_date_order(cells: Iterable[str]) -> DateOrder:
    """Detect day-first versus month-first dates across one file."""

    votes = DateOrderVotes()
    for cell in cells:
        votes.add(cell)
    return votes.result()


def parse_date(text: str, order: Optional[DateOrder] = None) -> ParsedDate:
    """Parse one date cell."""

    order = order or DateOrder()
    raw = (text or "").strip()
    repairs: List[Repair] = []
    if not raw:
        return ParsedDate(raw, repairs=[Repair("empty_date", "no date value")])

    match = _ISO_DATE.match(raw)
    if match:
        year, month, day = (int(part) for part in match.groups())
        try:
            return ParsedDate(raw, day=date(year, month, day), repairs=repairs)
        except ValueError:
            return ParsedDate(
                raw, repairs=[Repair("invalid_calendar_date", "%r is not a real date" % raw)]
            )

    match = _COMPACT_DATE.match(raw)
    if match:
        year, month, day = (int(part) for part in match.groups())
        try:
            return ParsedDate(raw, day=date(year, month, day), repairs=repairs)
        except ValueError:
            return ParsedDate(
                raw, repairs=[Repair("invalid_calendar_date", "%r is not a real date" % raw)]
            )

    match = _ISO_TIMESTAMP.match(raw)
    if match:
        year, month, day, hour, minute = (int(match.group(i)) for i in range(1, 6))
        second = int(match.group(6) or 0)
        micro = int((match.group(7) or "0").ljust(6, "0")[:6])
        zone, rejected = _checked_offset(raw, match.group(8))
        if rejected is not None:
            return rejected
        try:
            moment = datetime(year, month, day, hour, minute, second, micro, tzinfo=zone)
        except ValueError:
            return ParsedDate(
                raw,
                repairs=[Repair("invalid_calendar_date", "%r is not a real timestamp" % raw)],
            )
        if zone is None:
            repairs.append(
                Repair("naive_timestamp", "%r has no UTC offset; read as UTC" % raw)
            )
        return ParsedDate(raw, moment=moment, aware=zone is not None, repairs=repairs)

    match = _NUMERIC_DATE.match(raw)
    if match:
        first = int(match.group(1))
        second = int(match.group(3))
        year = int(match.group(4))
        if year < 100:
            year = _two_digit_year(year)
            repairs.append(Repair("two_digit_year", "read %r as year %d" % (match.group(4), year)))
        hour = int(match.group(5) or 0)
        minute = int(match.group(6) or 0)
        second_value = int(match.group(7) or 0)
        zone, rejected = _checked_offset(raw, match.group(8))
        if rejected is not None:
            return rejected
        if first > 12 and second > 12:
            return ParsedDate(
                raw,
                repairs=[
                    Repair("invalid_calendar_date", "%r has two values above 12" % raw)
                ],
            )
        if first > 12:
            day, month = first, second
        elif second > 12:
            month, day = first, second
        elif order.order == "mdy":
            month, day = first, second
            if not order.confident:
                repairs.append(
                    Repair(
                        "ambiguous_date_order",
                        "%r read month first because the file has no other evidence" % raw,
                    )
                )
        else:
            day, month = first, second
            if not order.confident:
                repairs.append(
                    Repair(
                        "ambiguous_date_order",
                        "%r read day first because the file has no other evidence" % raw,
                    )
                )
        try:
            if match.group(5) is None:
                return ParsedDate(raw, day=date(year, month, day), repairs=repairs)
            moment = datetime(year, month, day, hour, minute, second_value, tzinfo=zone)
        except ValueError:
            return ParsedDate(
                raw, repairs=[Repair("invalid_calendar_date", "%r is not a real date" % raw)]
            )
        if zone is None:
            repairs.append(
                Repair("naive_timestamp", "%r has no UTC offset; read as UTC" % raw)
            )
        return ParsedDate(raw, moment=moment, aware=zone is not None, repairs=repairs)

    match = _NAMED_DATE.match(raw)
    if match:
        day = int(match.group(1))
        month = _MONTHS.get(match.group(2).lower())
        year = int(match.group(3))
        if month is None:
            return ParsedDate(
                raw, repairs=[Repair("unparseable_date", "unknown month in %r" % raw)]
            )
        if year < 100:
            year = _two_digit_year(year)
            repairs.append(Repair("two_digit_year", "read %r as year %d" % (match.group(3), year)))
        try:
            return ParsedDate(raw, day=date(year, month, day), repairs=repairs)
        except ValueError:
            return ParsedDate(
                raw, repairs=[Repair("invalid_calendar_date", "%r is not a real date" % raw)]
            )

    match = _NAMED_DATE_US.match(raw)
    if match:
        month = _MONTHS.get(match.group(1).lower())
        day = int(match.group(2))
        year = int(match.group(3))
        if month is None:
            return ParsedDate(
                raw, repairs=[Repair("unparseable_date", "unknown month in %r" % raw)]
            )
        if year < 100:
            year = _two_digit_year(year)
            repairs.append(Repair("two_digit_year", "read %r as year %d" % (match.group(3), year)))
        try:
            return ParsedDate(raw, day=date(year, month, day), repairs=repairs)
        except ValueError:
            return ParsedDate(
                raw, repairs=[Repair("invalid_calendar_date", "%r is not a real date" % raw)]
            )

    return ParsedDate(raw, repairs=[Repair("unparseable_date", "cannot read %r as a date" % raw)])


def compare_dates(
    left: Optional[ParsedDate],
    right: Optional[ParsedDate],
    granularity: str = "day",
) -> DateComparison:
    """Compare two dates and explain the outcome."""

    if left is None or right is None or not left.ok or not right.ok:
        return DateComparison(False, "missing_date", "one side has no usable date")

    left_day = left.utc_day()
    right_day = right.utc_day()
    if left_day is None or right_day is None:  # pragma: no cover - defensive
        return DateComparison(False, "missing_date", "one side has no usable date")

    if granularity == "instant" and left.moment is not None and right.moment is not None:
        left_moment = left.moment if left.aware else left.moment.replace(tzinfo=timezone.utc)
        right_moment = right.moment if right.aware else right.moment.replace(tzinfo=timezone.utc)
        if left_moment == right_moment:
            return DateComparison(True, "equal", "same instant")
        seconds = abs((left_moment - right_moment).total_seconds())
        return DateComparison(
            False,
            "date_mismatch",
            "instants differ by %d second(s)" % int(seconds),
        )

    if left_day == right_day:
        if left.moment is not None and right.moment is not None:
            if left.local_day() != right.local_day():
                return DateComparison(
                    True,
                    "date_timezone_conflict",
                    "same instant at UTC day granularity, local dates differ (%s vs %s)"
                    % (left.describe(), right.describe()),
                )
            if left.aware != right.aware:
                return DateComparison(
                    True,
                    "naive_assumed_utc",
                    "one timestamp has no UTC offset; read as UTC (%s vs %s)"
                    % (left.describe(), right.describe()),
                )
            return DateComparison(True, "equal", "same day")
        if (left.moment is None) != (right.moment is None):
            return DateComparison(
                True,
                "day_precision",
                "one side is a date and the other a timestamp; compared on the UTC day",
            )
        return DateComparison(True, "equal", "same day")

    delta = (right_day - left_day).days
    detail = "dates differ by %d day(s) (%s vs %s)" % (
        delta,
        left.describe(),
        right.describe(),
    )
    if left.moment is not None and right.moment is not None and left.aware != right.aware:
        detail += "; one timestamp has no UTC offset and was read as UTC"
    return DateComparison(False, "date_mismatch", detail, delta)
