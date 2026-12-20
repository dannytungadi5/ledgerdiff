"""The memory guard: it refuses a pair that cannot fit, and only that pair.

The guard runs before any reading. It turns the actual size of the two files
into an expected peak, compares that with what the machine has free, and
refuses with the numbers and a way past it. These tests check the three things
that can go wrong: an estimate below what a run really needs, a refusal of a
pair that fits, and no way out for a user who knows what they are asking for.
"""

from __future__ import annotations

import os
import resource
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff import budget  # noqa: E402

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


_PEAK_WRAPPER = """import resource
import subprocess
import sys

completed = subprocess.run(sys.argv[1:])
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
sys.stderr.write("PEAK_MIB %.1f\\n" % (peak / 1024.0))
sys.exit(completed.returncode)
"""


def _peak_of(stderr: str) -> float:
    for line in stderr.splitlines():
        if line.startswith("PEAK_MIB "):
            return float(line.split()[1])
    raise AssertionError("the run did not report its peak: %r" % stderr[-300:])


def _run(args, available=None):
    environment = dict(os.environ)
    environment.pop(budget.AVAILABLE_ENV, None)
    if available is not None:
        environment[budget.AVAILABLE_ENV] = str(available)
    completed = subprocess.run(
        [sys.executable, "-c", _PEAK_WRAPPER, sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=environment,
    )
    return completed, _peak_of(completed.stderr)


class TheEstimate(unittest.TestCase):
    def test_the_estimate_is_above_what_a_real_run_needs(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _fixture(Path(tmp), rows=40000, accounts=8)
            completed, peak = _run(["--account-column", "account", str(left), str(right)])
            self.assertEqual(completed.returncode, 1)
            total_bytes, total_rows = budget.measure((str(left), str(right)))
            estimate = (
                budget.estimate_peak_bytes(total_bytes, total_rows, partitioned=True)
                / MIB
            )
            self.assertGreaterEqual(
                estimate,
                peak,
                "the guard estimated %.0f MiB but the run needed %.0f MiB"
                % (estimate, peak),
            )

    def test_the_estimate_grows_with_the_bytes(self):
        small = budget.estimate_peak_bytes(1 * MIB, 100, partitioned=True)
        large = budget.estimate_peak_bytes(10 * MIB, 100, partitioned=True)
        self.assertLess(small, large)

    def test_the_partitioned_path_is_estimated_below_the_whole_file_path(self):
        self.assertLess(
            budget.estimate_peak_bytes(10 * MIB, 100, partitioned=True),
            budget.estimate_peak_bytes(10 * MIB, 100, partitioned=False),
        )

    def test_an_unknown_machine_is_not_a_refusal(self):
        self.assertIsNone(budget.check(10 * MIB, 100, True, available=None))

    def test_the_flag_is_the_way_past_it(self):
        self.assertIsNone(
            budget.check(10 * MIB, 100, True, available=64 * MIB, allow=True)
        )


class TheRefusal(unittest.TestCase):
    def test_a_pair_that_cannot_fit_is_refused_with_its_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _fixture(Path(tmp), rows=40000, accounts=8)
            available = 64 * MIB
            completed, _refused_peak = _run(
                ["--account-column", "account", str(left), str(right)],
                available=available,
            )
            # The refusal is honest: the same pair, run with the flag, really
            # does need more than the memory the guard was told about.
            _ran, peak = _run(
                [
                    "--account-column",
                    "account",
                    "--ignore-memory-guard",
                    str(left),
                    str(right),
                ],
                available=available,
            )
            self.assertGreater(peak, available / MIB)
            self.assertEqual(completed.returncode, 3)
            self.assertEqual(completed.stdout, "")
            self.assertIn("--ignore-memory-guard", completed.stderr)
            self.assertIn("free here", completed.stderr)
            self.assertIn("about", completed.stderr)

    def test_the_flag_runs_the_same_pair_anyway(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _fixture(Path(tmp), rows=40000, accounts=8)
            completed, _peak = _run(
                [
                    "--account-column",
                    "account",
                    "--ignore-memory-guard",
                    str(left),
                    str(right),
                ],
                available=64 * MIB,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("Differences:", completed.stdout)

    def test_the_example_pair_is_not_refused(self):
        completed, _peak = _run(
            ["examples/ledger_a.csv", "examples/ledger_b.csv"],
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("Differences:", completed.stdout)

    def test_a_directory_run_is_not_guarded(self):
        completed, _peak = _run(
            ["examples", "examples"], available=64 * MIB
        )
        self.assertNotEqual(completed.returncode, 3)
        self.assertNotIn("--ignore-memory-guard", completed.stderr)


if __name__ == "__main__":
    unittest.main()
