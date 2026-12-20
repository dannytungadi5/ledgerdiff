"""The estimate stays above the peak a real run needs.

This measures a child process, so it needs rusage and figures fitted on Linux,
and it lives outside the default suite for that reason.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ledgerdiff import budget
from tests_heavy.support import LINUX, LINUX_REASON, peak_run

MIB = 1024 * 1024


def _fixture(directory: Path, rows: int, accounts: int):
    left = directory / "left.csv"
    right = directory / "right.csv"
    with left.open("w", encoding="utf-8") as left_handle, right.open(
        "w", encoding="utf-8"
    ) as right_handle:
        left_handle.write("id,account,amount,date\n")
        right_handle.write("id,account,amount,date\n")
        for index in range(rows):
            line = "TX-%06d,AC-%03d,%d.%02d,2026-01-%02d\n" % (
                index,
                index % accounts,
                100 + index % 900,
                index % 100,
                1 + index % 28,
            )
            left_handle.write(line)
            if index % 40:
                right_handle.write(line)
    return left, right


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheEstimateIsAboveTheRealPeak(unittest.TestCase):
    def test_the_estimate_is_above_what_a_real_run_needs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _fixture(Path(tmp), rows=40000, accounts=8)
            _completed, peak = peak_run(
                ["--account-column", "account", "--ignore-memory-guard", str(left), str(right)]
            )
            total_bytes = left.stat().st_size + right.stat().st_size
            estimate = (
                budget.estimate_peak_bytes(total_bytes, 40000 + 40000 - 1000, partitioned=True)
                / MIB
            )
            self.assertGreaterEqual(
                estimate,
                peak,
                "the guard estimated %.0f MiB but the run needed %.0f MiB" % (estimate, peak),
            )


if __name__ == "__main__":
    unittest.main()
