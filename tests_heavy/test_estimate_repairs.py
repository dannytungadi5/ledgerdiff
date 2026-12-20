"""The one shape the row term under-covers, measured against a plain one.

Two shapes of the same size do not cost the same: the same 200,000 rows of 16
bytes cost 527.0 MiB with a date spelling the parser takes as written and 634.8
to 635.1 MiB with `1/1/26`, which carries a per-row repair. The figures in
`ledgerdiff/budget.py` were fitted on those runs, and the estimate for the
repaired shape sits 0.1 per cent below the peak on the machine that measured it.

That last sentence is a measurement of one machine, not a law: the same shape
peaked at 548.3 MiB on a different runner, where the estimate sat above the peak
instead. So the test pins the relationship that holds wherever it runs - a
repaired row costs materially more than the same row with a date that needs no
repair, and the estimate for the repaired shape stays within a factor of two of
its own peak - and the documents quote the fitted numbers with the run they came
from rather than claiming the estimate is under the peak everywhere.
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
    def _peak(self, root: Path, name: str, date_text: str) -> tuple:
        left = root / ("a_%s.csv" % name)
        right = root / ("b_%s.csv" % name)
        body = "id,amount,date\n" + "".join(
            "k%05d,1,%s\n" % (index, date_text) for index in range(ROWS)
        )
        left.write_text(body, encoding="utf-8")
        right.write_text(body, encoding="utf-8")
        completed, peak = peak_run(["--ignore-memory-guard", str(left), str(right)])
        self.assertEqual(completed.returncode, 0, "identical files reconcile")
        total_bytes = left.stat().st_size + right.stat().st_size
        estimate = budget.estimate_peak_bytes(
            total_bytes, ROWS * 2, partitioned=False
        ) / MIB
        return peak, estimate

    def test_a_repaired_row_costs_more_than_the_row_term_covers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plain_peak, _ = self._peak(root, "plain", "20260101")
            repaired_peak, repaired_estimate = self._peak(root, "repaired", "1/1/26")

        # A row the reader has to repair costs more than the same row written in
        # a form it takes as it stands. This is the property the row term misses.
        self.assertGreater(
            repaired_peak,
            plain_peak * 1.05,
            "repaired %.1f against plain %.1f" % (repaired_peak, plain_peak),
        )
        # The estimate is a fit, not a bound, so it lands near the peak rather
        # than above it: within a factor of two on either side, whichever side
        # this machine falls on.
        ratio = repaired_estimate / repaired_peak
        self.assertGreater(
            ratio, 0.75, "estimated %.1f against %.1f" % (repaired_estimate, repaired_peak)
        )
        self.assertLess(
            ratio, 2.0, "estimated %.1f against %.1f" % (repaired_estimate, repaired_peak)
        )


if __name__ == "__main__":
    unittest.main()
