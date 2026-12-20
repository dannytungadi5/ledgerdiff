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


if __name__ == "__main__":
    unittest.main()
