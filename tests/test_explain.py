"""Tests for --explain-key: the pairing decision for one key must be visible."""

from __future__ import annotations

import unittest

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
        self.assertIn("pair costs", text)
        self.assertIn("chosen pairing:", text)
        # amount first: a line 2 pairs with b line 3, a line 3 with b line 2
        self.assertIn("a2    b3", text)
        self.assertIn("a3    b2", text)

    def test_explain_of_an_unknown_key_returns_nothing(self) -> None:
        config, left, right = self.pair()
        self.assertEqual(explain_key(left, right, config, "K9"), [])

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


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
