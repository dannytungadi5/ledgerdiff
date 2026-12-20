"""Tests for matching: keys, duplicates, pairing, composite keys, problems."""

from __future__ import annotations

import unittest

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, match, prepare_table
from ledgerdiff.model import InputError

from tests.support import TempDirTestCase, write_file


class MatchingTest(TempDirTestCase):
    def run_pair(self, a_text: str, b_text: str, config: MatchConfig = None):
        config = config or MatchConfig()
        left_table = read_table(write_file(self.path("a.csv"), a_text))
        right_table = read_table(write_file(self.path("b.csv"), b_text))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        return match(left, right, config)

    def codes(self, result) -> list:
        return [finding.code for finding in result.findings]

    def test_identical_files_reconcile(self) -> None:
        text = "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n"
        result = self.run_pair(text, text)
        self.assertEqual(result.differences, [])
        self.assertEqual(result.matched, 2)

    def test_only_in_a_and_only_in_b(self) -> None:
        left = "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n"
        right = "id,amount,date\nA1,10.00,2026-01-01\nA3,30.00,2026-01-03\n"
        result = self.run_pair(left, right)
        self.assertEqual(sorted(self.codes(result)), ["only_in_a", "only_in_b"])

    def test_column_order_between_files_does_not_create_differences(self) -> None:
        left = "id,amount,date,note\nA1,10.00,2026-01-01,opening\n"
        right = "date,note,id,amount\n2026-01-01,opening,A1,10.00\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])

    def test_row_order_inside_a_file_does_not_matter(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-01\nA2,20,2026-01-02\nA3,30,2026-01-03\n"
        right = "id,amount,date\nA3,30,2026-01-03\nA1,10,2026-01-01\nA2,20,2026-01-02\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])

    def test_key_whitespace_is_normalised(self) -> None:
        left = "id,amount,date\n  A1 ,10,2026-01-01\n"
        right = "id,amount,date\nA1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])

    def test_duplicate_exact_on_both_sides_is_a_note(self) -> None:
        text = "id,amount,date\nA1,10,2026-01-01\nA1,10,2026-01-01\n"
        result = self.run_pair(text, text)
        self.assertEqual(result.differences, [])
        self.assertIn("duplicate_exact", self.codes(result))

    def test_duplicate_count_mismatch_is_a_difference(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-01\nA1,10,2026-01-01\n"
        right = "id,amount,date\nA1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertIn("duplicate_count_mismatch", self.codes(result))

    def test_duplicate_with_shifted_columns_is_detected(self) -> None:
        text = (
            "id,amount,date,ref,note\n"
            "A1,10,2026-01-01,REF-9,ok\n"
            "A1,10,2026-01-01,ok,REF-9\n"
        )
        result = self.run_pair(text, "id,amount,date,ref,note\nA1,10,2026-01-01,REF-9,ok\n")
        self.assertEqual([finding.code for finding in result.differences], ["duplicate_count_mismatch"])
        self.assertEqual([finding.code for finding in result.notes], ["duplicate_field_order"])
        self.assertEqual(result.notes[0].detail["lines"], "2, 3")
        self.assertEqual(result.matched, 1)

    def test_pairing_prefers_the_amount_match(self) -> None:
        # The naive pairing (row 1 with row 1) would report two amount differences.
        # The real story is two date shifts, so amounts must pair first.
        left = "id,amount,date\nA1,100,2026-01-01\nA1,200,2026-01-02\n"
        right = "id,amount,date\nA1,200,2026-01-01\nA1,100,2026-01-02\n"
        result = self.run_pair(left, right)
        codes = self.codes(result)
        self.assertNotIn("amount_outside_tolerance", codes)
        self.assertEqual(codes.count("date_mismatch"), 2)

    def test_ambiguous_pairing_is_reported(self) -> None:
        from decimal import Decimal

        from ledgerdiff.matching import Tolerance

        config = MatchConfig(tolerance=Tolerance(absolute=Decimal("10")))
        left = "id,amount,date\nA1,100,2026-01-01\nA1,110,2026-01-01\n"
        right = "id,amount,date\nA1,105,2026-01-01\nA1,105,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertIn("ambiguous_pairing", self.codes(result))

    def test_large_group_uses_greedy_and_says_so(self) -> None:
        left_rows = "".join("A1,%d.00,2026-01-01\n" % (index * 10) for index in range(1, 9))
        right_rows = "".join("A1,%d.50,2026-01-01\n" % (index * 10) for index in range(1, 9))
        result = self.run_pair(
            "id,amount,date\n" + left_rows, "id,amount,date\n" + right_rows
        )
        self.assertIn("large_group_greedy", self.codes(result))

    def test_missing_key_row_is_reported(self) -> None:
        left = "id,amount,date\n,10,2026-01-01\n"
        right = "id,amount,date\nA1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertIn("missing_key", self.codes(result))

    def test_unparseable_amount_row_is_reported(self) -> None:
        left = "id,amount,date\nA1,twelve,2026-01-01\n"
        right = "id,amount,date\nA1,12,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertIn("unparseable_amount", self.codes(result))

    def test_unparseable_date_row_is_reported(self) -> None:
        left = "id,amount,date\nA1,12,not-a-date\n"
        right = "id,amount,date\nA1,12,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertIn("unparseable_date", self.codes(result))

    def test_compare_columns_report_field_mismatch(self) -> None:
        config = MatchConfig(compare_columns=("note",))
        left = "id,amount,date,note\nA1,10,2026-01-01,opening\n"
        right = "id,amount,date,note\nA1,10,2026-01-01,closing\n"
        result = self.run_pair(left, right, config)
        self.assertIn("field_mismatch", self.codes(result))

    def test_composite_key_separates_rows(self) -> None:
        config = MatchConfig(key_columns=("id", "currency"))
        left = "id,currency,amount,date\nA1,USD,10,2026-01-01\n"
        right = "id,currency,amount,date\nA1,EUR,10,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(sorted(self.codes(result)), ["only_in_a", "only_in_b"])

    def test_missing_amount_column_raises_input_error(self) -> None:
        config = MatchConfig(amount_column="total")
        left_table = read_table(write_file(self.path("a.csv"), "id,amount,date\nA1,10,2026-01-01\n"))
        with self.assertRaises(InputError):
            prepare_table(left_table, "a", config)

    def test_timezone_conflict_is_a_note_not_a_difference(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-02T00:30:00+07:00\n"
        right = "id,amount,date\nA1,10,2026-01-01T17:30:00Z\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])
        self.assertIn("date_timezone_conflict", self.codes(result))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
