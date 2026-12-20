"""Tests for per account reconciliation and the account totals check."""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, Tolerance, match, prepare_table

from tests.support import TempDirTestCase, write_file


class AccountTest(TempDirTestCase):
    def run_pair(self, a_text: str, b_text: str, config: MatchConfig = None):
        config = config or MatchConfig(account_column="account")
        left_table = read_table(write_file(self.path("a.csv"), a_text))
        right_table = read_table(write_file(self.path("b.csv"), b_text))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        return match(left, right, config)

    def codes(self, result) -> list:
        return [finding.code for finding in result.findings]

    def note_codes(self, result) -> list:
        return [finding.code for finding in result.notes]

    def test_rows_are_matched_only_inside_the_same_account(self) -> None:
        left = (
            "account,id,amount,date\n"
            "ACC-1,K1,10,2026-01-01\n"
            "ACC-2,K1,20,2026-01-01\n"
        )
        right = (
            "account,id,amount,date\n"
            "ACC-1,K1,20,2026-01-01\n"
            "ACC-2,K1,10,2026-01-01\n"
        )
        result = self.run_pair(left, right)
        codes = self.codes(result)
        self.assertEqual(codes.count("amount_outside_tolerance"), 2)
        self.assertNotIn("only_in_a", codes)
        self.assertNotIn("only_in_b", codes)

    def test_missing_row_in_one_account_is_caught_by_the_totals_check(self) -> None:
        left = (
            "account,id,amount,date\n"
            "ACC-1,K1,10,2026-01-01\n"
            "ACC-1,K2,20,2026-01-01\n"
            "ACC-2,K1,5,2026-01-01\n"
        )
        right = (
            "account,id,amount,date\n"
            "ACC-1,K1,10,2026-01-01\n"
            "ACC-2,K1,5,2026-01-01\n"
        )
        result = self.run_pair(left, right)
        codes = self.codes(result)
        self.assertIn("only_in_a", codes)
        self.assertIn("balance_mismatch", codes)
        balance = [f for f in result.differences if f.code == "balance_mismatch"][0]
        self.assertEqual(balance.key, "ACC-1")
        self.assertEqual(balance.detail["sum_a"], "30")
        self.assertEqual(balance.detail["sum_b"], "10")

    def test_totals_check_catches_what_row_tolerance_absorbs(self) -> None:
        config = MatchConfig(account_column="account", tolerance=Tolerance(absolute=Decimal("0.50")))
        left = (
            "account,id,amount,date\n"
            "ACC-1,K1,10.00,2026-01-01\n"
            "ACC-1,K2,10.00,2026-01-01\n"
            "ACC-1,K3,10.00,2026-01-01\n"
        )
        right = (
            "account,id,amount,date\n"
            "ACC-1,K1,10.40,2026-01-01\n"
            "ACC-1,K2,10.40,2026-01-01\n"
            "ACC-1,K3,10.40,2026-01-01\n"
        )
        result = self.run_pair(left, right, config)
        codes = self.codes(result)
        self.assertEqual(codes.count("within_tolerance"), 3)
        self.assertIn("balance_mismatch", codes)
        balance = [f for f in result.differences if f.code == "balance_mismatch"][0]
        self.assertEqual(balance.detail["delta"], "1.20")

    def test_balanced_account_gets_a_note(self) -> None:
        text = "account,id,amount,date\nACC-1,K1,10,2026-01-01\n"
        result = self.run_pair(text, text)
        self.assertEqual(result.differences, [])
        self.assertIn("balance_ok", self.codes(result))

    def test_an_empty_account_value_is_a_note_not_a_difference(self) -> None:
        left = "account,id,amount,date\n,K1,10,2026-01-01\n"
        right = "account,id,amount,date\nACC-1,K1,10,2026-01-01\n"
        result = self.run_pair(left, right)
        self.assertIn("empty_account", self.note_codes(result))
        self.assertNotIn(
            "empty_account", [finding.code for finding in result.differences]
        )

    def test_the_same_row_with_no_account_on_both_sides_reconciles(self) -> None:
        text = "account,id,amount,date\n,K1,10,2026-01-01\nACC-1,K2,20,2026-01-02\n"
        result = self.run_pair(text, text)
        self.assertEqual(result.differences, [])
        self.assertIn("empty_account", self.note_codes(result))

    def test_without_an_account_column_there_is_no_totals_check(self) -> None:
        text = "id,amount,date\nK1,10,2026-01-01\n"
        result = self.run_pair(text, text, MatchConfig())
        self.assertEqual(result.findings, [])

    def test_account_totals_use_exact_decimals(self) -> None:
        config = MatchConfig(account_column="account")
        left = "account,id,amount,date\nACC-1,K1,0.1,2026-01-01\nACC-1,K2,0.2,2026-01-01\n"
        right = "account,id,amount,date\nACC-1,K1,0.3,2026-01-01\n"
        result = self.run_pair(left, right, config)
        balance = [f for f in result.findings if f.code in ("balance_ok", "balance_mismatch")][0]
        self.assertEqual(balance.detail["sum_a"], "0.3")
        self.assertEqual(balance.code, "balance_ok")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class ManyAccounts(unittest.TestCase):
    """Per-account totals are one pass, and stay right with many accounts."""

    def test_every_account_is_totalled_once(self):
        import tempfile
        from pathlib import Path

        from ledgerdiff.cli import main
        from contextlib import redirect_stdout, redirect_stderr
        import io, json

        accounts = ["AC-%03d" % index for index in range(12)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left_lines = ["id,account,amount,date"]
            right_lines = ["id,account,amount,date"]
            for index in range(200):
                account = accounts[index % len(accounts)]
                key = "TX-%04d" % index
                amount = "%d.00" % (10 + index)
                left_lines.append("%s,%s,%s,2026-01-%02d" % (key, account, amount, 1 + index % 28))
                right_lines.append("%s,%s,%s,2026-01-%02d" % (key, account, amount, 1 + index % 28))
            right_lines[1] = right_lines[1].replace("10.00", "5.00")
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text("\n".join(left_lines) + "\n", encoding="utf-8")
            right.write_text("\n".join(right_lines) + "\n", encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                code = main(
                    [str(left), str(right), "--account-column", "account", "--format", "json"]
                )
            payload = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        balances = [
            finding
            for finding in payload["differences"] + payload["notes"]
            if finding["code"].startswith("balance_")
        ]
        self.assertEqual(len(balances), len(accounts), "one total per account, no repeats")
        mismatched = [finding for finding in balances if finding["code"] == "balance_mismatch"]
        self.assertEqual(len(mismatched), 1)
        self.assertEqual(mismatched[0]["detail"]["delta"], "5.00")
