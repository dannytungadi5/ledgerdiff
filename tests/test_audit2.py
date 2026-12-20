"""The second read: a stream that never ends, CR line endings, blank lines.

Each test names the case that was wrong and the behaviour that has to hold.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff import budget  # noqa: E402

MIB = 1024 * 1024


def _run(args, available=None, timeout=30):
    environment = dict(os.environ)
    environment.pop(budget.AVAILABLE_ENV, None)
    if available is not None:
        environment[budget.AVAILABLE_ENV] = str(available)
    return subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=environment,
        timeout=timeout,
    )


class AStreamThatNeverEnds(unittest.TestCase):
    """A device or a pipe is refused at once, not read until it ends."""

    def test_a_character_device_is_refused_quickly(self):
        started = time.time()
        completed = _run(["/dev/zero", "examples/ledger_b.csv"], timeout=20)
        self.assertEqual(completed.returncode, 3)
        self.assertLess(time.time() - started, 10.0)
        self.assertIn("not a regular file", completed.stderr)

    def test_a_fifo_is_refused_quickly(self):
        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp) / "pipe.csv"
            os.mkfifo(fifo)
            started = time.time()
            completed = _run([str(fifo), "examples/ledger_b.csv"], timeout=20)
            self.assertEqual(completed.returncode, 3)
            self.assertLess(time.time() - started, 10.0)
            self.assertIn("not a regular file", completed.stderr)

    def test_counting_does_not_open_a_device(self):
        self.assertEqual(budget.count_rows("/dev/zero"), 0)


class LineEndings(unittest.TestCase):
    """A bare CR ends a line for the reader, so it has to end one for the count."""

    def test_a_bare_cr_file_counts_every_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cr.csv"
            rows = 5000
            path.write_bytes(
                b"id,amount,date\r"
                + b"".join(b"k%05d,1,2026-01-01\r" % index for index in range(rows))
            )
            self.assertEqual(budget.count_rows(str(path)), rows)

    def test_a_mixed_file_counts_every_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mixed.csv"
            path.write_bytes(
                b"id,amount,date\r\n"
                b"k1,1,2026-01-01\r"
                b"k2,1,2026-01-01\n"
                b"k3,1,2026-01-01"
            )
            self.assertEqual(budget.count_rows(str(path)), 3)


class BlankLines(unittest.TestCase):
    """A line with nothing on it is skipped by the reader, so it is not a row."""

    def test_blank_lines_are_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank.csv"
            path.write_bytes(
                b"id,amount,date\n" + b"\n" * 2000 + b"k1,1,2026-01-01\n"
            )
            self.assertEqual(budget.count_rows(str(path)), 1)

    def test_a_pair_of_blank_heavy_files_is_not_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            text = b"id,amount,date\n" + b"\n" * 100000 + b"k1,1,2026-01-01\n"
            left.write_bytes(text)
            right.write_bytes(text)
            completed = _run(
                [str(left), str(right)], available=512 * MIB, timeout=60
            )
            self.assertEqual(completed.returncode, 0, completed.stderr[-300:])

    def test_the_estimate_still_covers_a_dense_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            rows = 60000
            text = b"id,amount,date\n" + b"".join(
                b"k%06d,1,2026-01-01\n" % index for index in range(rows)
            )
            left.write_bytes(text)
            right.write_bytes(text)
            total_bytes, total_rows, _cells = budget.measure_with_cells((str(left), str(right)))
            self.assertEqual(total_rows, 2 * rows)
            # The peak on this shape is 274.1 MiB since findings and decisions
            # moved to disk; it was 386 MiB when the guard was fitted.
            self.assertGreaterEqual(
                budget.estimate_peak_bytes(total_bytes, total_rows, False) / MIB, 274
            )


class EveryFindingIsCounted(unittest.TestCase):
    """summary.codes has to add up to the differences and the notes."""

    def test_the_note_appears_in_the_summary_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            text = (
                "id,account,amount,date\n"
                "K1,,10.00,2026-01-01\n"
                "K2,A,20.00,2026-01-02\n"
            )
            left.write_text(text, encoding="utf-8")
            right.write_text(text, encoding="utf-8")
            completed = _run(
                ["--account-column", "account", "--format", "json", str(left), str(right)]
            )
            summary = json.loads(completed.stdout)["summary"]
            self.assertIn("empty_account", summary["codes"])
            self.assertEqual(
                sum(summary["codes"].values()),
                summary["differences"] + summary["notes"],
            )


if __name__ == "__main__":
    unittest.main()
