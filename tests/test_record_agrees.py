"""The record's own numbers have to agree with the transcript it stores.

`evidence.json` holds both the counts a recording measured and the text the
verification printed. They are two views of one run, so a field that disagrees
with the transcript is a recording defect, not a rounding difference: a skip
count of 0 next to a transcript that says "1 skipped" is exactly that, and it
happened because the parser read the suite's line instead of the summary line.

This test reads the committed record and checks the two views against each other.
It needs no run and no network, so it costs the suite almost nothing.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = re.compile(
    r"Result: (\d+)/(\d+) checks passed, (\d+) failed, (\d+) skipped, (\d+) tests ran"
)


class TheRecordAgreesWithItself(unittest.TestCase):
    def setUp(self) -> None:
        self.record = json.loads((ROOT / "evidence.json").read_text(encoding="utf-8"))

    def test_the_verify_counts_are_the_ones_its_transcript_prints(self) -> None:
        verify = self.record["verify"]
        found = SUMMARY.search(verify["output"])
        self.assertIsNotNone(found, "the stored transcript has no summary line")
        passed, checks, failed, skipped, ran = (int(group) for group in found.groups())
        self.assertEqual(verify["passed"], passed, "passed")
        self.assertEqual(verify["checks"], checks, "checks")
        self.assertEqual(verify["failed"], failed, "failed")
        self.assertEqual(verify["skipped"], skipped, "skipped")
        self.assertEqual(verify["passed"] + verify["failed"] + verify["skipped"], verify["checks"])

    def test_the_suite_counts_are_the_ones_the_record_reports(self) -> None:
        tests = self.record["tests"]
        tail = tests["tail"]
        found = re.search(r"Ran (\d+) tests", tail)
        self.assertIsNotNone(found)
        self.assertEqual(int(found.group(1)), tests["run"])
        self.assertEqual(
            tests["passed"] + tests["failed"] + tests["errors"] + tests["skipped"],
            tests["run"],
            "every test that ran is counted once",
        )
        self.assertIn("%d tests ran" % tests["run"], self.record["verify"]["output"])


if __name__ == "__main__":
    unittest.main()
