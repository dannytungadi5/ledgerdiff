"""The fuzz run is part of the suite: a bounded number of cases, zero crashes."""

from __future__ import annotations

import unittest

from fuzz import run


class FuzzTest(unittest.TestCase):
    def test_committed_corpus_survives_mutation(self) -> None:
        report = run(cases=60, seed=11)
        self.assertEqual(report["crashed"], 0, report["crashes"][:5])
        self.assertEqual(report["cases"], 60)
        self.assertGreaterEqual(report["corpus_files"], 6)
        self.assertTrue(set(report["exit_codes"]).issubset({0, 1, 2, 3}))
        self.assertIn(1, report["exit_codes"])
        self.assertIn(3, report["exit_codes"])

    def test_the_same_seed_produces_the_same_cases(self) -> None:
        first = run(cases=20, seed=5)
        second = run(cases=20, seed=5)
        self.assertEqual(first["exit_codes"], second["exit_codes"])
        self.assertEqual(first["crashed"], second["crashed"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
