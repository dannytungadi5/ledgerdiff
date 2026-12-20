"""Tests for date parsing and comparison, including timezone conflicts."""

from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta, timezone

from ledgerdiff.dates import compare_dates, infer_date_order, parse_date


class DateParsingTest(unittest.TestCase):
    def test_iso_date(self) -> None:
        parsed = parse_date("2026-01-31")
        self.assertEqual(parsed.day, date(2026, 1, 31))
        self.assertTrue(parsed.ok)

    def test_iso_timestamp_with_z(self) -> None:
        parsed = parse_date("2026-01-31T23:15:00Z")
        self.assertEqual(parsed.moment, datetime(2026, 1, 31, 23, 15, tzinfo=timezone.utc))
        self.assertTrue(parsed.aware)

    def test_timestamp_with_numeric_offset(self) -> None:
        parsed = parse_date("2026-01-31T23:15:00+07:00")
        self.assertTrue(parsed.aware)
        self.assertEqual(parsed.moment.utcoffset(), timedelta(hours=7))

    def test_naive_timestamp_is_flagged(self) -> None:
        parsed = parse_date("2026-01-31 23:15:00")
        self.assertFalse(parsed.aware)
        self.assertIn("naive_timestamp", [repair.code for repair in parsed.repairs])

    def test_day_first_numeric(self) -> None:
        order = infer_date_order(["13/02/2026"])
        self.assertEqual(order.order, "dmy")
        self.assertTrue(order.confident)
        self.assertEqual(parse_date("13/02/2026", order).day, date(2026, 2, 13))

    def test_month_first_numeric_when_the_file_says_so(self) -> None:
        order = infer_date_order(["02/13/2026"])
        self.assertEqual(order.order, "mdy")
        self.assertEqual(parse_date("02/13/2026", order).day, date(2026, 2, 13))

    def test_ambiguous_numeric_date_is_flagged(self) -> None:
        order = infer_date_order(["01/02/2026"])
        self.assertFalse(order.confident)
        parsed = parse_date("01/02/2026", order)
        self.assertEqual(parsed.day, date(2026, 2, 1))
        self.assertIn("ambiguous_date_order", [repair.code for repair in parsed.repairs])

    def test_named_month_forms(self) -> None:
        self.assertEqual(parse_date("15 Jan 2026").day, date(2026, 1, 15))
        self.assertEqual(parse_date("15-January-2026").day, date(2026, 1, 15))
        self.assertEqual(parse_date("Jan 15, 2026").day, date(2026, 1, 15))

    def test_compact_date(self) -> None:
        self.assertEqual(parse_date("20260115").day, date(2026, 1, 15))

    def test_two_digit_year(self) -> None:
        parsed = parse_date("31/12/26")
        self.assertEqual(parsed.day, date(2026, 12, 31))
        self.assertIn("two_digit_year", [repair.code for repair in parsed.repairs])

    def test_invalid_calendar_date(self) -> None:
        parsed = parse_date("2026-02-30")
        self.assertFalse(parsed.ok)
        self.assertIn("invalid_calendar_date", [repair.code for repair in parsed.repairs])

    def test_unparseable_date(self) -> None:
        parsed = parse_date("not a date")
        self.assertFalse(parsed.ok)
        self.assertIn("unparseable_date", [repair.code for repair in parsed.repairs])

    def test_empty_date(self) -> None:
        parsed = parse_date("   ")
        self.assertFalse(parsed.ok)
        self.assertIn("empty_date", [repair.code for repair in parsed.repairs])


class DateComparisonTest(unittest.TestCase):
    def test_same_day_is_equal(self) -> None:
        comparison = compare_dates(parse_date("2026-01-01"), parse_date("2026-01-01"))
        self.assertTrue(comparison.equal)
        self.assertEqual(comparison.code, "equal")

    def test_same_instant_different_offset_is_a_timezone_conflict(self) -> None:
        left = parse_date("2026-01-02T00:30:00+07:00")
        right = parse_date("2026-01-01T17:30:00Z")
        comparison = compare_dates(left, right)
        self.assertTrue(comparison.equal)
        self.assertEqual(comparison.code, "date_timezone_conflict")
        self.assertIn("local dates differ", comparison.detail)

    def test_naive_timestamp_is_compared_as_utc(self) -> None:
        left = parse_date("2026-01-01 00:30:00")
        right = parse_date("2026-01-01T00:30:00Z")
        comparison = compare_dates(left, right)
        self.assertTrue(comparison.equal)
        self.assertEqual(comparison.code, "naive_assumed_utc")

    def test_date_only_against_timestamp_same_day(self) -> None:
        comparison = compare_dates(parse_date("2026-01-01"), parse_date("2026-01-01T23:00:00Z"))
        self.assertTrue(comparison.equal)
        self.assertEqual(comparison.code, "day_precision")

    def test_day_granularity_ignores_time_of_day(self) -> None:
        left = parse_date("2026-01-01T01:00:00Z")
        right = parse_date("2026-01-01T22:00:00Z")
        self.assertTrue(compare_dates(left, right, "day").equal)
        self.assertFalse(compare_dates(left, right, "instant").equal)

    def test_different_days_are_a_mismatch_with_a_delta(self) -> None:
        comparison = compare_dates(parse_date("2026-01-01"), parse_date("2026-01-04"))
        self.assertFalse(comparison.equal)
        self.assertEqual(comparison.code, "date_mismatch")
        self.assertEqual(comparison.day_delta, 3)

    def test_missing_date_is_reported(self) -> None:
        comparison = compare_dates(parse_date(""), parse_date("2026-01-01"))
        self.assertFalse(comparison.equal)
        self.assertEqual(comparison.code, "missing_date")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
