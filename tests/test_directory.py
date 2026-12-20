"""Tests for directory input: one file per account, accounts paired by name."""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, match, prepare_directory
from ledgerdiff.model import InputError

from tests.support import TempDirTestCase, run_cli, write_file


class DirectoryTest(TempDirTestCase):
    def build(self, name: str, files: dict) -> str:
        root = self.dir / name
        root.mkdir()
        for file_name, text in files.items():
            write_file(str(root / file_name), text)
        return str(root)

    def reconcile(self, left_files: dict, right_files: dict, config: MatchConfig = None):
        config = config or MatchConfig()
        left = prepare_directory(self.build("left", left_files), "a", config)
        right = prepare_directory(self.build("right", right_files), "b", config)
        return match(left, right, config)

    def codes(self, result) -> list:
        return [finding.code for finding in result.findings]

    def test_accounts_present_on_both_sides_reconcile(self) -> None:
        text = "id,amount,date\nK1,10,2026-01-01\n"
        result = self.reconcile({"ACC-1.csv": text}, {"ACC-1.csv": text})
        self.assertEqual(result.differences, [])
        self.assertIn("balance_ok", self.codes(result))

    def test_account_missing_on_the_right_is_reported_as_an_account(self) -> None:
        text = "id,amount,date\nK1,10,2026-01-01\nK2,20,2026-01-01\n"
        other = "id,amount,date\nK1,1,2026-01-01\n"
        result = self.reconcile({"ACC-1.csv": text}, {"ACC-9.csv": other})
        codes = self.codes(result)
        self.assertIn("account_missing_in_b", codes)
        finding = [f for f in result.differences if f.code == "account_missing_in_b"][0]
        self.assertEqual(finding.key, "ACC-1")
        self.assertEqual(finding.detail["rows_a"], "2")
        self.assertEqual(finding.detail["sum_a"], "30")

    def test_account_missing_on_the_left_is_reported_as_an_account(self) -> None:
        text = "id,amount,date\nK1,10,2026-01-01\n"
        other = "id,amount,date\nK1,1,2026-01-01\n"
        result = self.reconcile({"ACC-9.csv": other}, {"ACC-2.csv": text})
        codes = self.codes(result)
        self.assertIn("account_missing_in_a", codes)
        finding = [f for f in result.differences if f.code == "account_missing_in_a"][0]
        self.assertEqual(finding.key, "ACC-2")
        self.assertEqual(finding.detail["rows_b"], "1")

    def test_a_missing_account_does_not_produce_a_flood_of_row_findings(self) -> None:
        text = "id,amount,date\n" + "".join("K%d,10,2026-01-01\n" % index for index in range(1, 6))
        result = self.reconcile({"ACC-1.csv": text}, {"ACC-9.csv": text})
        codes = self.codes(result)
        self.assertEqual(codes.count("account_missing_in_b"), 1)
        self.assertEqual(codes.count("account_missing_in_a"), 1)
        self.assertNotIn("only_in_a", codes)
        self.assertNotIn("only_in_b", codes)

    def test_same_key_in_two_accounts_is_not_cross_matched(self) -> None:
        left = {
            "ACC-1.csv": "id,amount,date\nK1,10,2026-01-01\n",
            "ACC-2.csv": "id,amount,date\nK1,20,2026-01-01\n",
        }
        right = {
            "ACC-1.csv": "id,amount,date\nK1,20,2026-01-01\n",
            "ACC-2.csv": "id,amount,date\nK1,10,2026-01-01\n",
        }
        result = self.reconcile(left, right)
        codes = self.codes(result)
        self.assertEqual(codes.count("amount_outside_tolerance"), 2)
        self.assertNotIn("only_in_a", codes)

    def test_one_account_can_differ_while_the_other_reconciles(self) -> None:
        left = {
            "ACC-1.csv": "id,amount,date\nK1,10,2026-01-01\n",
            "ACC-2.csv": "id,amount,date\nK1,20,2026-01-01\n",
        }
        right = {
            "ACC-1.csv": "id,amount,date\nK1,10,2026-01-01\n",
            "ACC-2.csv": "id,amount,date\nK1,25,2026-01-01\n",
        }
        result = self.reconcile(left, right)
        self.assertEqual(len(result.differences), 2)
        self.assertEqual([f.code for f in result.differences], ["amount_outside_tolerance", "balance_mismatch"])
        self.assertEqual(result.differences[0].detail["account"], "ACC-2")
        self.assertEqual(result.differences[1].key, "ACC-2")

    def test_empty_directory_is_an_input_error(self) -> None:
        root = self.dir / "empty"
        root.mkdir()
        with self.assertRaises(InputError):
            prepare_directory(str(root), "a", MatchConfig())

    def test_cli_compares_two_directories(self) -> None:
        left = self.build("cli-left", {"ACC-1.csv": "id,amount,date\nK1,10,2026-01-01\n"})
        right = self.build("cli-right", {"ACC-2.csv": "id,amount,date\nK1,10,2026-01-01\n"})
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertIn("account_missing_in_b", completed.stdout)
        self.assertIn("account_missing_in_a", completed.stdout)

    def test_cli_rejects_a_directory_on_one_side_only(self) -> None:
        left = self.build("mix-left", {"ACC-1.csv": "id,amount,date\nK1,10,2026-01-01\n"})
        right = write_file(self.path("single.csv"), "id,amount,date\nK1,10,2026-01-01\n")
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("not one of each", completed.stderr)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
