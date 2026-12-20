"""Hostile input tests: malformed CSV, mispaired duplicates, hidden differences.

Every case here is an input someone could hand the tool on purpose. Each test
asserts what the tool decided, not just that it stayed alive: the exit code and
the reason that must appear in the report or on the error stream.
"""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, Tolerance, match, prepare_table

from tests.support import TempDirTestCase, run_cli, write_bytes, write_file


class MalformedCsvTest(TempDirTestCase):
    """Attack 1: malformed CSV that makes a naive parser crash."""

    def assert_cli_decides(
        self,
        left_bytes: bytes,
        right_bytes: bytes,
        exit_code: int,
        in_stdout: str = None,
        in_stderr: str = None,
    ) -> None:
        left = write_bytes(self.path("left.csv"), left_bytes)
        right = write_bytes(self.path("right.csv"), right_bytes)
        completed = run_cli([left, right])
        self.assertNotIn("Traceback", completed.stderr)
        self.assertEqual(
            completed.returncode,
            exit_code,
            "stdout:\n%s\nstderr:\n%s" % (completed.stdout, completed.stderr),
        )
        if in_stdout:
            self.assertIn(in_stdout, completed.stdout)
        if in_stderr:
            self.assertIn(in_stderr, completed.stderr)

    def test_unbalanced_quote_is_read_as_an_unparseable_amount(self) -> None:
        self.assert_cli_decides(
            b'id,amount,date\nA1,"10,2026-01-01\n',
            b"id,amount,date\nA1,10,2026-01-01\n",
            1,
            in_stdout="unparseable_amount",
        )

    def test_quote_at_end_of_file_is_reported_as_a_repair(self) -> None:
        self.assert_cli_decides(
            b'id,amount,date\nA1,10,2026-01-01\n"',
            b"id,amount,date\nA1,10,2026-01-01\n",
            0,
            in_stdout="unterminated_quote",
        )

    def test_only_quotes_is_rejected_as_a_header_without_rows(self) -> None:
        self.assert_cli_decides(
            b'"""\n""""\n',
            b"id,amount,date\nA1,10,2026-01-01\n",
            3,
            in_stderr="header found but no data rows",
        )

    def test_quotes_everywhere_are_read_as_broken_numbers(self) -> None:
        payload = b'"id","amount","date"\n"A1",""10"","2026-01-01"\n'
        self.assert_cli_decides(payload, payload, 1, in_stdout="unparseable_amount")

    def test_nul_bytes_are_removed_and_reported(self) -> None:
        self.assert_cli_decides(
            b"id,amount,date\nA1,1\x000,2026-01-01\n",
            b"id,amount,date\nA1,10,2026-01-01\n",
            0,
            in_stdout="nul_byte",
        )

    def test_binary_garbage_is_rejected_for_a_missing_key_column(self) -> None:
        self.assert_cli_decides(
            bytes(range(256)) * 4,
            b"id,amount,date\nA1,10,2026-01-01\n",
            3,
            in_stderr="key column 'id' not found",
        )

    def test_invalid_utf8_does_not_crash(self) -> None:
        self.assert_cli_decides(
            b"id,amount,date\nA1,10,2026-01-01\nA2,\xff\xfe,2026-01-02\n",
            b"id,amount,date\nA1,10,2026-01-01\n",
            1,
            in_stdout="unparseable_amount",
        )

    def test_very_long_field_is_reported(self) -> None:
        long_value = "x" * 100000
        self.assert_cli_decides(
            ("id,amount,date\nA1,%s,2026-01-01\n" % long_value).encode("utf-8"),
            b"id,amount,date\nA1,10,2026-01-01\n",
            1,
            in_stdout="unparseable_amount",
        )

    def test_header_of_only_delimiters_is_rejected(self) -> None:
        self.assert_cli_decides(
            b",,,\n,,\n,,,\n",
            b"id,amount,date\nA1,10,2026-01-01\n",
            3,
            in_stderr="key column 'id' not found",
        )

    def test_row_with_many_columns_is_truncated_and_reported(self) -> None:
        wide = b"id,amount,date\nA1,10,2026-01-01," + b",".join(b"x" for _ in range(5000)) + b"\n"
        self.assert_cli_decides(
            wide, b"id,amount,date\nA1,10,2026-01-01\n", 0, in_stdout="long_row"
        )

    def test_embedded_newlines_and_crlf_are_read(self) -> None:
        payload = b'id,amount,note,date\r\nA1,10,"line one\r\nline two",2026-01-01\r\n'
        self.assert_cli_decides(
            payload,
            b"id,amount,note,date\nA1,10,line,2026-01-01\n",
            0,
            in_stdout="embedded_newline",
        )

    def test_empty_file_is_rejected(self) -> None:
        self.assert_cli_decides(b"", b"id,amount,date\nA1,10,2026-01-01\n", 3, in_stderr="file is empty")

    def test_header_only_is_rejected(self) -> None:
        self.assert_cli_decides(
            b"id,amount,date\n",
            b"id,amount,date\nA1,10,2026-01-01\n",
            3,
            in_stderr="header found but no data rows",
        )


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
        self.assertEqual(
            [(finding.code, finding.detail.get("amount_a"), finding.detail.get("amount_b")) for finding in result.differences],
            [("date_mismatch", None, None), ("date_mismatch", None, None)],
        )
        self.assertEqual(
            [finding.detail["date_a"] for finding in result.differences],
            ["2026-01-01", "2026-01-02"],
        )

    def test_duplicate_rows_do_not_steal_each_others_partner(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-01\nA1,500,2026-01-02\n"
        right = "id,amount,date\nA1,500,2026-01-02\nA1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])
        self.assertEqual(result.notes, [])

    def test_three_way_duplicate_group_pairs_exactly(self) -> None:
        left = "id,amount,date\nA1,10,2026-01-01\nA1,20,2026-01-02\nA1,30,2026-01-03\n"
        right = "id,amount,date\nA1,30,2026-01-03\nA1,10,2026-01-01\nA1,20,2026-01-02\n"
        result = self.run_pair(left, right)
        self.assertEqual(result.differences, [])
        self.assertEqual(result.matched, 3)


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
            [(finding.code, finding.detail["delta"]) for finding in result.differences],
            [("amount_outside_tolerance", "400.00")],
        )

    def test_rounding_does_not_swallow_a_cent(self) -> None:
        config = MatchConfig()
        left = "id,amount,date\nA1,0.004,2026-01-01\n"
        right = "id,amount,date\nA1,0.006,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(
            [(finding.code, finding.detail["delta"]) for finding in result.differences],
            [("amount_outside_tolerance", "0.002")],
        )

    def test_large_amount_difference_survives_a_tiny_tolerance(self) -> None:
        config = MatchConfig(tolerance=Tolerance(absolute=Decimal("0.005")))
        left = "id,amount,date\nA1,999999999.99,2026-01-01\n"
        right = "id,amount,date\nA1,1000000000.00,2026-01-01\n"
        result = self.run_pair(left, right, config)
        self.assertEqual(
            [(finding.code, finding.detail["delta"]) for finding in result.differences],
            [("amount_outside_tolerance", "0.01")],
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
