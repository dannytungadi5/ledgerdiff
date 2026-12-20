"""The one measured shape where the estimate sits below the peak.

Two shapes of the same size do not cost the same: the same 200,000 rows of 16
bytes cost 527.0 MiB with one date spelling and 634.8 to 635.1 MiB with another,
and the estimate for the second is 634.1 MiB. The test pins the measured
relationship rather than a bound, so the documents cannot drift back to claiming
one, and it requires the run itself to finish with an ordinary verdict.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ledgerdiff import budget
from tests_heavy.support import LINUX, LINUX_REASON, peak_run

MIB = 1024 * 1024
ROWS = 100000


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheEstimateOnRepairedRows(unittest.TestCase):
    def test_a_repaired_row_costs_more_than_the_row_term_covers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            body = "id,amount,date\n" + "".join(
                "k%05d,1,1/1/26\n" % index for index in range(ROWS)
            )
            left.write_text(body, encoding="utf-8")
            right.write_text(body, encoding="utf-8")
            total_bytes = left.stat().st_size + right.stat().st_size
            rows = ROWS * 2
            completed, peak = peak_run(
                ["--ignore-memory-guard", str(left), str(right)]
            )
            self.assertEqual(completed.returncode, 0, "identical files reconcile")
            estimate = budget.estimate_peak_bytes(total_bytes, rows, partitioned=False) / MIB
            ratio = estimate / peak
            self.assertGreater(ratio, 0.95, "estimated %.1f against %.1f" % (estimate, peak))
            self.assertLess(ratio, 1.05, "estimated %.1f against %.1f" % (estimate, peak))


if __name__ == "__main__":
    unittest.main()
