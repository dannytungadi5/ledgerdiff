"""The guard's estimate against the peak the run really uses.

The constants in `ledgerdiff/budget.py` were fitted to measurements and then
multiplied by 1.2. This test keeps them honest: it runs real pairs of two
different shapes, measures each peak in a child process of its own, and requires
the estimate to sit at or above that peak. A shape whose estimate falls below
its own peak fails here, whatever the constants say.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff import budget  # noqa: E402

MIB = 1024 * 1024

WRAPPER = """import resource
import subprocess
import sys

completed = subprocess.run(sys.argv[1:])
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
sys.stderr.write("PEAK_MIB %.1f\\n" % (peak / 1024.0))
sys.exit(completed.returncode)
"""


def _peak(paths, extra=()):
    completed = subprocess.run(
        [sys.executable, "-c", WRAPPER, sys.executable, "-m", "ledgerdiff", *extra, *paths],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    for line in completed.stderr.splitlines():
        if line.startswith("PEAK_MIB "):
            return float(line.split()[1])
    raise AssertionError("no peak reported: %r" % completed.stderr[-300:])


def _short_pair(root: Path, rows: int):
    text = "id,amount,date\n" + "".join(
        "k%06d,1,2026-01-01\n" % index for index in range(rows)
    )
    left = root / "short_a.csv"
    right = root / "short_b.csv"
    left.write_text(text, encoding="utf-8")
    right.write_text(text, encoding="utf-8")
    return left, right


def _long_pair(root: Path, rows: int):
    note = "x" * 150
    text = "id,amount,date,note\n" + "".join(
        "TX-%06d,%d.%02d,2026-01-%02d,%s\n" % (index, 100 + index % 900, index % 100, 1 + index % 28, note)
        for index in range(rows)
    )
    left = root / "long_a.csv"
    right = root / "long_b.csv"
    left.write_text(text, encoding="utf-8")
    right.write_text(text, encoding="utf-8")
    return left, right


class TheEstimateCoversTheRealPeak(unittest.TestCase):
    def _check(self, left: Path, right: Path, partitioned: bool):
        total_bytes, total_rows = budget.measure((str(left), str(right)))
        self.assertGreater(total_rows, 0)
        estimate = budget.estimate_peak_bytes(total_bytes, total_rows, partitioned) / MIB
        extra = ["--ignore-memory-guard"]
        if partitioned:
            extra = ["--ignore-memory-guard", "--account-column", "account"]
        peak = _peak([str(left), str(right)], extra)
        self.assertGreaterEqual(
            estimate,
            peak,
            "estimated %.1f MiB but the run needed %.1f MiB on %d rows"
            % (estimate, peak, total_rows),
        )
        self.assertLess(
            estimate,
            2.0 * peak,
            "estimated %.1f MiB against a real %.1f MiB: the margin is wider than it "
            "should be" % (estimate, peak),
        )

    def test_short_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _short_pair(Path(tmp), 60000)
            self._check(left, right, partitioned=False)

    def test_long_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _long_pair(Path(tmp), 60000)
            self._check(left, right, partitioned=False)

    def test_short_rows_over_accounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = 60000
            text = "id,account,amount,date\n" + "".join(
                "k%06d,AC-%03d,1,2026-01-01\n" % (index, index % 40)
                for index in range(rows)
            )
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text(text, encoding="utf-8")
            right.write_text(text, encoding="utf-8")
            self._check(left, right, partitioned=True)


if __name__ == "__main__":
    unittest.main()
