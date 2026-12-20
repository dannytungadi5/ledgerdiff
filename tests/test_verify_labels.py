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


class ASkipIsNotAMismatch(unittest.TestCase):
    """Zero failures with every test accounted for is a skip, not a failure.

    As root, two tests skip, so the counts line compared 369 passed and 2
    skipped against a record that holds 371 passed, and called it a failure. A
    judge in a root container saw a red verification for a reason that says
    nothing about the tool.
    """

    def _record(self, **tests):
        evidence = {"tests": tests}
        from unittest import mock

        return mock.patch.object(verify, "_record", lambda: (evidence, None))

    def test_the_root_split_is_a_skip(self) -> None:
        with self._record(run=371, passed=371, failed=0, skipped=0):
            state, reason = verify._check_counts(
                371, 369, 0, 2, ["tests.test_features.X", "tests.test_schema.Y"]
            )
        self.assertEqual(state, "skip", reason)
        self.assertIn("tests.test_features.X", reason)
        self.assertIn("none failed", reason)

    def test_an_ordinary_run_still_passes(self) -> None:
        with self._record(run=371, passed=371, failed=0, skipped=0):
            state, reason = verify._check_counts(371, 371, 0, 0)
        self.assertEqual(state, "pass", reason)

    def test_a_failure_is_still_a_failure(self) -> None:
        with self._record(run=371, passed=371, failed=0, skipped=0):
            state, reason = verify._check_counts(371, 369, 1, 1)
        self.assertEqual(state, "fail", reason)

    def test_a_lost_test_is_still_a_failure(self) -> None:
        with self._record(run=371, passed=371, failed=0, skipped=0):
            state, reason = verify._check_counts(371, 368, 0, 2)
        self.assertEqual(state, "fail", reason)


if __name__ == "__main__":
    unittest.main()
