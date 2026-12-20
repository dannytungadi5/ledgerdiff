"""Tests for the tolerance rules, including the boundary and the relative cap."""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, Tolerance, match, prepare_table
from ledgerdiff.model import UsageError

from ledgerdiff.cli import _config_from_args, build_parser

from tests.support import TempDirTestCase, write_file


class ToleranceTest(TempDirTestCase):
    def run_pair(self, a_text: str, b_text: str, config: MatchConfig):
        left_table = read_table(write_file(self.path("a.csv"), a_text))
        right_table = read_table(write_file(self.path("b.csv"), b_text))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        return match(left, right, config)

    def pair(self, amount_a: str, amount_b: str, tolerance: Tolerance):
        left = "id,amount,date\nA1,%s,2026-01-01\n" % amount_a
        right = "id,amount,date\nA1,%s,2026-01-01\n" % amount_b
        return self.run_pair(left, right, MatchConfig(tolerance=tolerance))

    def test_zero_tolerance_requires_an_exact_match(self) -> None:
        result = self.pair("100.00", "100.01", Tolerance())
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance"])

    def test_difference_below_tolerance_is_a_note(self) -> None:
        result = self.pair("100.00", "100.40", Tolerance(absolute=Decimal("0.50")))
        self.assertEqual(result.differences, [])
        self.assertIn("within_tolerance", [f.code for f in result.notes])

    def test_difference_exactly_at_the_boundary_is_inside_by_default(self) -> None:
        result = self.pair("100.00", "100.50", Tolerance(absolute=Decimal("0.50")))
        self.assertEqual(result.differences, [])
        self.assertIn("within_tolerance", [f.code for f in result.notes])

    def test_difference_exactly_at_the_boundary_is_outside_when_exclusive(self) -> None:
        tolerance = Tolerance(absolute=Decimal("0.50"), inclusive=False)
        result = self.pair("100.00", "100.50", tolerance)
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance"])

    def test_difference_just_above_the_boundary_is_a_difference(self) -> None:
        result = self.pair("100.00", "100.51", Tolerance(absolute=Decimal("0.50")))
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance"])

    def test_relative_tolerance_cannot_hide_a_large_difference(self) -> None:
        # 0.01 percent of a billion is 100000; the cap of 5 keeps the tool honest.
        tolerance = Tolerance(
            relative_percent=Decimal("0.01"),
            relative_cap=Decimal("5"),
        )
        result = self.pair("1000000000.00", "1000000500.00", tolerance)
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance"])

    def test_relative_tolerance_inside_the_cap_matches(self) -> None:
        tolerance = Tolerance(
            relative_percent=Decimal("1"),
            relative_cap=Decimal("5"),
        )
        result = self.pair("100.00", "100.50", tolerance)
        self.assertEqual(result.differences, [])

    def test_no_rounding_before_comparison(self) -> None:
        # A comparison that rounded to two decimals would call these equal.
        result = self.pair("0.004", "0.006", Tolerance())
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance"])
        finding = result.differences[0]
        self.assertEqual(finding.detail["delta"], "0.002")

    def test_tolerance_does_not_apply_to_a_different_date(self) -> None:
        left = "id,amount,date\nA1,100.00,2026-01-01\n"
        right = "id,amount,date\nA1,100.40,2026-01-02\n"
        result = self.run_pair(left, right, MatchConfig(tolerance=Tolerance(absolute=Decimal("0.50"))))
        self.assertEqual([f.code for f in result.differences], ["date_mismatch"])

    def test_cli_requires_a_cap_for_relative_tolerance(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["a.csv", "b.csv", "--rel-tolerance", "0.5"])
        with self.assertRaises(UsageError):
            _config_from_args(args)

    def test_cli_rejects_a_negative_tolerance(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["a.csv", "b.csv", "--tolerance", "-1"])
        with self.assertRaises(UsageError):
            _config_from_args(args)

    def test_cli_reads_tolerance_options(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            ["a.csv", "b.csv", "--tolerance", "0.25", "--tolerance-exclusive"]
        )
        config = _config_from_args(args)
        self.assertEqual(config.tolerance.absolute, Decimal("0.25"))
        self.assertFalse(config.tolerance.inclusive)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
