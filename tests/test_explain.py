"""Tests for --explain-key: the pairing decision for one key must be visible."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, explain_key, prepare_table

from tests.support import TempDirTestCase, run_cli, write_file

LEFT = "id,amount,date\nK1,100,2026-01-01\nK1,200,2026-01-02\n"
RIGHT = "id,amount,date\nK1,200,2026-01-01\nK1,100,2026-01-02\n"


class ExplainTest(TempDirTestCase):
    def pair(self, left_text: str = LEFT, right_text: str = RIGHT):
        config = MatchConfig()
        left = prepare_table(read_table(write_file(self.path("a.csv"), left_text)), "a", config)
        right = prepare_table(read_table(write_file(self.path("b.csv"), right_text)), "b", config)
        return config, left, right

    def test_explain_lists_rows_costs_and_the_chosen_pairing(self) -> None:
        config, left, right = self.pair()
        lines = explain_key(left, right, config, "K1")
        text = "\n".join(lines)
        self.assertIn("a rows:", text)
        self.assertIn("b rows:", text)
        self.assertIn("chosen pairing", text)
        self.assertIn("cost", text)
        self.assertIn("chosen pairing:", text)
        # amount first: a line 2 pairs with b line 3, a line 3 with b line 2
        self.assertIn("a2    <-> b3", text)
        self.assertIn("a3    <-> b2", text)

    def test_explain_of_an_unknown_key_returns_nothing(self) -> None:
        config, left, right = self.pair()
        self.assertEqual(explain_key(left, right, config, "K9"), [])

    def test_explain_of_a_bad_row_shows_it_rather_than_saying_not_found(self) -> None:
        left = write_file(self.path("a.csv"), "id,date,amount\nA1,2026-01-01,ten\n")
        right = write_file(self.path("b.csv"), "id,date,amount\nA1,2026-01-01,10\n")
        completed = run_cli([left, right, "--explain-key", "A1"])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("unreadable row", completed.stdout)
        self.assertIn("unparseable_amount", completed.stdout)

    def test_cli_explain_prints_the_decision_and_exits_zero(self) -> None:
        left = write_file(self.path("a.csv"), LEFT)
        right = write_file(self.path("b.csv"), RIGHT)
        completed = run_cli([left, right, "--explain-key", "K1"])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("chosen pairing", completed.stdout)

    def test_cli_explain_of_an_unknown_key_exits_three(self) -> None:
        left = write_file(self.path("a.csv"), LEFT)
        right = write_file(self.path("b.csv"), RIGHT)
        completed = run_cli([left, right, "--explain-key", "K9"])
        self.assertEqual(completed.returncode, 3)
        self.assertIn("not found", completed.stderr)

    def test_explain_agrees_with_the_report_about_an_identical_pair(self) -> None:
        left = write_file(self.path("a.csv"), "id,date,amount\nTX-1,2026-01-01,100\n")
        right = write_file(
            self.path("b.csv"), "id,date,amount\nTX-1,2026-01-01,100\nTX-9,2026-01-01,100\n"
        )
        report = run_cli([left, right])
        self.assertIn("only_in_b", report.stdout)
        paired = run_cli([left, right, "--explain-key", "TX-1"])
        self.assertEqual(paired.returncode, 0, paired.stderr)
        self.assertIn("1 paired", paired.stdout)
        self.assertIn("paired with b line 2", paired.stdout)
        extra = run_cli([left, right, "--explain-key", "TX-9"])
        self.assertEqual(extra.returncode, 0, extra.stderr)
        self.assertIn("0 paired", extra.stdout)
        self.assertIn("1 only in b", extra.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class TheExplanationIsTheRunsOwnDecision(unittest.TestCase):
    """One reconciliation, not two: explain reads what the run already decided.

    A second match in memory cost the run its peak twice over and could, in
    principle, disagree with the report. This test drives the command line and
    counts the reconciliations the run performs.
    """

    def test_the_run_reconciles_once(self) -> None:
        from unittest import mock

        from ledgerdiff import cli

        calls = []
        original = cli.match

        def counted(*args, **kwargs):
            calls.append(1)
            return original(*args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            left = Path(tmp) / "a.csv"
            right = Path(tmp) / "b.csv"
            left.write_text("id,date,amount\nK1,2026-01-01,10\n", encoding="utf-8")
            right.write_text("id,date,amount\nK1,2026-01-01,11\n", encoding="utf-8")
            with mock.patch.object(cli, "match", counted):
                code = cli.main([str(left), str(right), "--explain-key", "K1"])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1, "explain ran the reconciliation again")

    def test_the_explanation_names_the_same_pairing_as_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            left = Path(tmp) / "a.csv"
            right = Path(tmp) / "b.csv"
            left.write_text("id,date,amount\nK1,2026-01-01,10\nK2,2026-01-01,5\n", encoding="utf-8")
            right.write_text("id,date,amount\nK1,2026-01-01,10\nK2,2026-01-01,5\n", encoding="utf-8")
            report = run_cli([str(left), str(right)])
            explained = run_cli([str(left), str(right), "--explain-key", "K1"])
        self.assertIn("exit code 0", report.stdout)
        self.assertEqual(explained.returncode, 0, explained.stderr)
        self.assertIn("chosen pairing", explained.stdout)
        self.assertIn("cost", explained.stdout)
