"""The self-verification summary has to count what each check reported.

A check returns `pass`, `fail` or `skip`, and the summary line is built from
those words. A check that returns a bare boolean used to be counted as a
failure even when it passed, which made the summary disagree with the rows
above it. `_state` is the one place that decides, so it is tested on its own
rather than by running the whole verification.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import verify  # noqa: E402


class CheckStates(unittest.TestCase):
    def test_words_are_kept(self) -> None:
        for word in ("pass", "fail", "skip"):
            self.assertEqual(verify._state(word), word)

    def test_booleans_are_read_as_words(self) -> None:
        self.assertEqual(verify._state(True), "pass")
        self.assertEqual(verify._state(False), "fail")

    def test_anything_else_is_a_failure(self) -> None:
        self.assertEqual(verify._state(None), "fail")
        self.assertEqual(verify._state("ok"), "fail")


class SkippedTestsAreNamed(unittest.TestCase):
    """A skip names its test instead of killing the verification.

    `unittest` reports a skip as (test, reason) with the test case object in
    front, so the summary line joined an object and raised TypeError. It never
    showed up here because the suite has no skips on this machine, and it
    appeared the moment a judge ran it as root, where two tests skip.
    """

    class _Case:
        def id(self) -> str:
            return "tests.test_example.TheCase.test_one"

    def _result(self, entries):
        class Result:
            skipped = entries

        return Result()

    def test_a_test_case_is_named(self) -> None:
        names = verify._skipped_names(self._result([(self._Case(), "needs a non-root user")]))
        self.assertEqual(names, ["tests.test_example.TheCase.test_one"])

    def test_a_string_is_kept(self) -> None:
        names = verify._skipped_names(self._result([("setUpClass (tests.X)", "no rusage")]))
        self.assertEqual(names, ["setUpClass (tests.X)"])

    def test_the_summary_line_survives_a_skip(self) -> None:
        result = self._result([(self._Case(), "needs a non-root user")])
        reason = "3 tests ran, 2 passed, 0 failed, 1 skipped"
        if len(result.skipped):
            reason += " (" + "; ".join(verify._skipped_names(result)) + ")"
        self.assertIn("TheCase.test_one", reason)
        self.assertNotIn("SettingsFile", reason)


if __name__ == "__main__":
    unittest.main()
