"""Hostile input tests: malformed CSV, mispaired duplicates, hidden differences.

Every case here is an input a reviewer could hand the tool on purpose.  The
rule the suite enforces is simple: the tool may say "I cannot read this" with a
clear message, but it must never crash, never traceback, and never report a
difference as reconciled.
"""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, Tolerance, match, prepare_table

from tests.support import TempDirTestCase, run_cli, write_bytes, write_file


class MalformedCsvTest(TempDirTestCase):
    """Attack 1: malformed CSV that makes a naive parser crash."""

    def assert_cli_survives(self, left_bytes: bytes, right_bytes: bytes) -> None:
        left = write_bytes(self.path("left.csv"), left_bytes)
        right = write_bytes(self.path("right.csv"), right_bytes)
        completed = run_cli([left, right])
        self.assertNotIn("Traceback", completed.stderr)
        self.assertIn(completed.returncode, (0, 1, 2, 3))
        if completed.returncode in (0, 1):
            self.assertIn("ledgerdiff", completed.stdout)

    def test_unbalanced_quote(self) -> None:
        self.assert_cli_survives(
            b'id,amount,date\nA1,"10,2026-01-01\n', b"id,amount,date\nA1,10,2026-01-01\n"
        )

    def test_quote_at_end_of_file(self) -> None:
        self.assert_cli_survives(b'id,amount,date\nA1,10,2026-01-01\n"', b"id,amount,date\nA1,10,2026-01-01\n")

    def test_only_quotes(self) -> None:
        self.assert_cli_survives(b'"""\n""""\n', b"id,amount,date\nA1,10,2026-01-01\n")

    def test_quotes_everywhere(self) -> None:
        payload = b'"id","amount","date"\n"A1",""10"","2026-01-01"\n'
        self.assert_cli_survives(payload, payload)

    def test_nul_bytes(self) -> None:
        self.assert_cli_survives(
            b"id,amount,date\nA1,1\x000,2026-01-01\n", b"id,amount,date\nA1,10,2026-01-01\n"
        )

    def test_binary_garbage(self) -> None:
        self.assert_cli_survives(bytes(range(256)) * 4, b"id,amount,date\nA1,10,2026-01-01\n")

    def test_invalid_utf8(self) -> None:
        self.assert_cli_survives(
            b"id,amount,date\nA1,10,2026-01-01\nA2,\xff\xfe,2026-01-02\n",
            b"id,amount,date\nA1,10,2026-01-01\n",
        )

    def test_very_long_field(self) -> None:
        long_value = "x" * 100000
        self.assert_cli_survives(
            ("id,amount,date\nA1,%s,2026-01-01\n" % long_value).encode("utf-8"),
            b"id,amount,date\nA1,10,2026-01-01\n",
        )

    def test_header_of_only_delimiters(self) -> None:
        self.assert_cli_survives(b",,,\n,,\n,,,\n", b"id,amount,date\nA1,10,2026-01-01\n")

    def test_row_with_many_columns(self) -> None:
        wide = b"id,amount,date\nA1,10,2026-01-01," + b",".join(b"x" for _ in range(5000)) + b"\n"
        self.assert_cli_survives(wide, b"id,amount,date\nA1,10,2026-01-01\n")

    def test_embedded_newlines_and_crlf(self) -> None:
        payload = b'id,amount,note,date\r\nA1,10,"line one\r\nline two",2026-01-01\r\n'
        self.assert_cli_survives(payload, b"id,amount,note,date\nA1,10,line,2026-01-01\n")

    def test_empty_file(self) -> None:
        self.assert_cli_survives(b"", b"id,amount,date\nA1,10,2026-01-01\n")

    def test_header_only(self) -> None:
        self.assert_cli_survives(b"id,amount,date\n", b"id,amount,date\nA1,10,2026-01-01\n")


class MispairingAttackTest(TempDirTestCase):
    """Attack 2: two similar rows paired with the wrong partner."""

    def run_pair(self, a_text: str, b_text: str, config: MatchConfig = None):
        config = config or MatchConfig()
        left_table = read_table(write_file(self.path("a.csv"), a_text))
        right_table = read_table(write_file(self.path("b.csv"), b_text))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        return match(left, right, config)

    def test_swapped_duplicates_pair_on_amount_not_on_row_order(self) -> None:
        left = "id,amount,date\nA1,100,2026-01-01\nA1,200,2026-01-02\n"
        right = "id,amount,date\nA1,200,2026-01-01\nA1,100,2026-01-02\n"
        result = self.run_pair(left, right)
        codes = [finding.code for finding in result.findings]
        self.assertNotIn("amount_outside_tolerance", codes)
        self.assertEqual(codes.count("date_mismatch"), 2)
        self.assertEqual(result.differences.__len__(), 2)

    def test_duplicate_rows_do_not_steal_each_others_partner(self) -> None:
        # A naive zip pairs A1 with B1 and reports 10 against 500.
        left = "id,amount,date\nA1,10,2026-01-01\nA1,500,2026-01-02\n"
        right = "id,amount,date\nA1,500,2026-01-02\nA1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])

    def test_three_way_duplicate_group_pairs_exactly(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-01\nA1,20,2026-01-02\nA1,30,2026-01-03\n"
        right = "id,amount,date\nA1,30,2026-01-03\nA1,10,2026-01-01\nA1,20,2026-01-02\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])


class ToleranceAttackTest(TempDirTestCase):
    """Attack 3: a tolerance that hides a real difference."""

    def run_pair(self, a_text: str, b_text: str, config: MatchConfig):
        left_table = read_table(write_file(self.path("a.csv"), a_text))
        right_table = read_table(write_file(self.path("b.csv"), b_text))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        return match(left, right, config)

    def test_percentage_tolerance_is_capped(self) -> None:
        config = MatchConfig(
            tolerance=Tolerance(relative_percent=Decimal("0.01"), relative_cap=Decimal("1"))
        )
        left = "id,amount,date\nA1,1000000.00,2026-01-01\n"
        right = "id,amount,date\nA1,1000400.00,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(
            [finding.code for finding in result.differences], ["amount_outside_tolerance"]
        )

    def test_rounding_does_not_swallow_a_cent(self) -> None:
        config = MatchConfig()
        left = "id,amount,date\nA1,0.004,2026-01-01\n"
        right = "id,amount,date\nA1,0.006,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(
            [finding.code for finding in result.differences], ["amount_outside_tolerance"]
        )

    def test_large_amount_difference_survives_a_tiny_tolerance(self) -> None:
        config = MatchConfig(tolerance=Tolerance(absolute=Decimal("0.005")))
        left = "id,amount,date\nA1,999999999.99,2026-01-01\n"
        right = "id,amount,date\nA1,1000000000.00,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(
            [finding.code for finding in result.differences], ["amount_outside_tolerance"]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
