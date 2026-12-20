"""Two shapes that used to get past the guard, one measured and one refused.

The guard was fitted on four column rows, so a wide ledger was under-estimated
by up to 8.9 times, and a single key repeated many times made the pairing pass
build every candidate pair until the kernel killed the process. These two tests
are the ones that fail if either comes back.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ledgerdiff import budget
from tests_heavy.support import LINUX, LINUX_REASON, peak_run

MIB = 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]


def _wide_pair(root: Path, rows: int, columns: int) -> tuple:
    header = ",".join(["id", "amount", "date"] + ["c%d" % i for i in range(3, columns)])
    paths = []
    for name in ("a.csv", "b.csv"):
        path = root / name
        with path.open("w", encoding="utf-8") as handle:
            handle.write(header + "\n")
            for index in range(rows):
                handle.write(
                    ",".join(["K%d" % index, "1", "2026-01-01"] + ["1"] * (columns - 3)) + "\n"
                )
        paths.append(str(path))
    return paths[0], paths[1]


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheGuardSeesWidth(unittest.TestCase):
    def test_a_wide_pair_is_estimated_above_its_own_peak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _wide_pair(Path(tmp), 10000, 50)
            total_bytes, total_rows, _cells = budget.measure_with_cells((left, right))
            cells = budget.count_cells((left, right))
            completed, peak = peak_run(["--ignore-memory-guard", left, right])
            self.assertEqual(completed.returncode, 0, "identical files reconcile")
            estimate = budget.estimate_peak_bytes(
                total_bytes, total_rows, partitioned=False, total_cells=cells
            ) / MIB
            # The cell term is what makes this true: without it the estimate was
            # about 1.7 times below the peak on a shape of this width.
            self.assertGreaterEqual(estimate, peak, "estimated %.1f against %.1f" % (estimate, peak))
            self.assertLess(estimate, peak * 2.0, "estimated %.1f against %.1f" % (estimate, peak))


class OneKeyManyRows(unittest.TestCase):
    def _run(self, root: Path, rows: int) -> subprocess.CompletedProcess:
        left = root / "left.csv"
        right = root / "right.csv"
        left.write_text(
            "id,amount,date\n" + "".join("SAME,%d.00,2026-01-01\n" % i for i in range(rows)),
            encoding="utf-8",
        )
        right.write_text(
            "id,amount,date\n" + "".join("SAME,%d.00,2026-01-02\n" % i for i in range(rows)),
            encoding="utf-8",
        )
        return subprocess.run(
            [sys.executable, "-m", "ledgerdiff", "--ignore-memory-guard", str(left), str(right)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "LEDGERDIFF_AVAILABLE_BYTES": str(64 * 1024 * 1024 * 1024)},
        )

    def test_a_group_above_the_limit_is_refused_before_it_allocates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = self._run(Path(tmp), 401)
        self.assertEqual(completed.returncode, 3)
        self.assertIn("400", completed.stderr)
        self.assertIn("SAME", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)

    def test_a_group_below_the_limit_still_reconciles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = self._run(Path(tmp), 300)
        self.assertEqual(completed.returncode, 1)
        self.assertIn("large_group_greedy", completed.stdout)


if __name__ == "__main__":
    unittest.main()
