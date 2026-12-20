"""Tests for the guards that stop a wrong answer from looking right."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from ledgerdiff.cli import _config_from_args, build_parser
from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, match, prepare_table
from ledgerdiff.model import InputError, UsageError
from ledgerdiff.report import render_text

from tests.support import TempDirTestCase, run_cli, write_file


class SafetyTest(TempDirTestCase):
    def prepare(self, text: str, config: MatchConfig):
        table = read_table(write_file(self.path("one.csv"), text))
        return prepare_table(table, "a", config)

    def test_date_order_option_is_applied(self) -> None:
        text = "id,amount,date\nK1,10,03/04/2026\n"
        day_first = self.prepare(text, MatchConfig(date_order="dmy"))
        month_first = self.prepare(text, MatchConfig(date_order="mdy"))
        self.assertEqual(day_first.records[0].moment.day, date(2026, 4, 3))
        self.assertEqual(month_first.records[0].moment.day, date(2026, 3, 4))

    def test_date_order_option_reaches_the_config_from_the_command_line(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["a.csv", "b.csv", "--date-order", "mdy"])
        self.assertEqual(_config_from_args(args).date_order, "mdy")

    def test_unknown_compare_column_is_an_input_error(self) -> None:
        config = MatchConfig(compare_columns=("ghost",))
        with self.assertRaises(InputError):
            self.prepare("id,amount,date\nK1,10,2026-01-01\n", config)

    def test_compare_all_compares_every_other_column(self) -> None:
        config = MatchConfig(compare_all=True)
        left = prepare_table(
            read_table(write_file(self.path("a.csv"), "id,amount,date,note\nK1,10,2026-01-01,open\n")),
            "a",
            config,
        )
        right = prepare_table(
            read_table(write_file(self.path("b.csv"), "id,amount,date,note\nK1,10,2026-01-01,shut\n")),
            "b",
            config,
        )
        result = match(left, right, config)
        self.assertEqual([finding.code for finding in result.differences], ["field_mismatch"])
        self.assertEqual(result.differences[0].detail["column"], "note")

    def test_compare_all_does_not_compare_key_amount_or_date(self) -> None:
        config = MatchConfig(compare_all=True)
        text = "id,amount,date\nK1,10,2026-01-01\n"
        left = prepare_table(read_table(write_file(self.path("a.csv"), text)), "a", config)
        right = prepare_table(read_table(write_file(self.path("b.csv"), text)), "b", config)
        self.assertEqual(match(left, right, config).differences, [])

    def test_infinite_tolerance_is_rejected(self) -> None:
        parser = build_parser()
        for value in ("Infinity", "NaN", "1e13"):
            args = parser.parse_args(["a.csv", "b.csv", "--tolerance", value])
            with self.assertRaises(UsageError):
                _config_from_args(args)

    def test_absurd_relative_tolerance_is_rejected(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            ["a.csv", "b.csv", "--rel-tolerance", "5000", "--rel-cap", "10"]
        )
        with self.assertRaises(UsageError):
            _config_from_args(args)

    def test_negative_max_findings_is_rejected(self) -> None:
        left = write_file(self.path("a.csv"), "id,amount,date\nK1,10,2026-01-01\n")
        right = write_file(self.path("b.csv"), "id,amount,date\nK1,10,2026-01-01\n")
        completed = run_cli([left, right, "--max-findings", "-1"])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("max-findings", completed.stderr)

    def test_control_characters_are_escaped_in_the_text_report(self) -> None:
        config = MatchConfig()
        left = prepare_table(
            read_table(write_file(self.path("a.csv"), "id,amount,date\nK\x07X,10,2026-01-01\n")),
            "a",
            config,
        )
        right = prepare_table(
            read_table(write_file(self.path("b.csv"), "id,amount,date\nK1,10,2026-01-01\n")),
            "b",
            config,
        )
        result = match(left, right, config)
        text = render_text(result, config, left, right)
        self.assertNotIn("K\x07X", text)
        self.assertIn("K\\x07X", text)

    def test_balance_is_skipped_when_an_amount_could_not_be_read(self) -> None:
        config = MatchConfig(account_column="account")
        left = prepare_table(
            read_table(
                write_file(
                    self.path("a.csv"),
                    "account,id,amount,date\nACC-1,K1,10,2026-01-01\nACC-1,K2,oops,2026-01-01\n",
                )
            ),
            "a",
            config,
        )
        right = prepare_table(
            read_table(
                write_file(self.path("b.csv"), "account,id,amount,date\nACC-1,K1,10,2026-01-01\n")
            ),
            "b",
            config,
        )
        result = match(left, right, config)
        codes = [finding.code for finding in result.findings]
        self.assertIn("balance_skipped", codes)
        self.assertNotIn("balance_ok", codes)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
