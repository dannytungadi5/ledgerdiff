"""The two limits that need a Linux child process to observe.

One measures the peak a short row pair really needs; the other needs a POSIX
shell to set an address space limit with ulimit.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ledgerdiff import budget
from tests.support import ROOT
from tests_heavy.support import LINUX, LINUX_REASON

MIB = 1024 * 1024


def _run(args, available=None, env_extra=None):
    environment = dict(os.environ)
    environment.pop(budget.AVAILABLE_ENV, None)
    if available is not None:
        environment[budget.AVAILABLE_ENV] = str(available)
    if env_extra:
        environment.update(env_extra)
    return subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=environment,
    )


def _short_rows(path: Path, rows: int) -> None:
    with path.open("w", encoding="utf-8") as handle:
        handle.write("id,amount,date\n")
        for index in range(rows):
            handle.write("k%06d,1,2026-01-01\n" % index)


def _peak_of(stderr: str) -> float:
    for line in stderr.splitlines():
        if line.startswith("PEAK_MIB "):
            return float(line.split()[1])
    raise AssertionError("no peak reported: %r" % stderr[-300:])




@unittest.skipUnless(LINUX, LINUX_REASON)
class TheEstimateCountsRows(unittest.TestCase):
    """Short rows cost memory in rows, not in bytes."""

    def test_a_dense_pair_of_short_rows_is_estimated_above_its_real_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            _short_rows(left, 60000)
            _short_rows(right, 60000)
            total_bytes, total_rows, cells = budget.measure_with_cells((str(left), str(right)))
            # These rows are about 16 bytes each: an estimate built from bytes
            # alone comes to 35 MiB against a real peak of 274.1 MiB on this
            # shape, which was 386 MiB before findings and decisions moved to
            # disk. The row term is what carries it either way.
            self.assertLess(total_bytes / total_rows, 25)
            estimate = budget.estimate_peak_bytes(total_bytes, total_rows, False)
            self.assertGreaterEqual(estimate / MIB, 274)

    def test_the_rows_term_takes_over_when_rows_are_dense(self):
        dense = budget.estimate_peak_bytes(1 * MIB, 200000, partitioned=False)
        sparse = budget.estimate_peak_bytes(1 * MIB, 100, partitioned=False)
        self.assertGreater(dense, sparse)

    def test_a_dense_pair_is_refused_when_the_machine_cannot_hold_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            _short_rows(left, 60000)
            _short_rows(right, 60000)
            completed = _run([str(left), str(right)], available=256 * MIB)
            self.assertEqual(completed.returncode, 3)
            self.assertIn("--ignore-memory-guard", completed.stderr)


class MemoryThatRunsOut(unittest.TestCase):
    """A run that runs out of memory has to answer, not print a traceback."""

    def test_running_out_of_memory_exits_three(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            _short_rows(left, 120000)
            _short_rows(right, 120000)
            completed = subprocess.run(
                [
                    "bash",
                    "-c",
                    "ulimit -v 300000; exec %s -m ledgerdiff "
                    "--ignore-memory-guard %s %s"
                    % (sys.executable, left, right),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(
                completed.returncode,
                3,
                "exit %s, stderr: %s"
                % (completed.returncode, completed.stderr[-400:]),
            )
            self.assertNotIn("Traceback", completed.stderr)
            self.assertIn("did not fit", completed.stderr)


if __name__ == "__main__":
    unittest.main()
