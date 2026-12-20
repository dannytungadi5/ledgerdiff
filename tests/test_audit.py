"""The failures an independent read of the tool turned up, one test each.

Each test names the behaviour that was wrong before and the behaviour that has
to hold now, so a regression lands on a named test rather than on a reviewer.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff import budget  # noqa: E402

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


class TheEstimateCountsRows(unittest.TestCase):
    """Short rows cost memory in rows, not in bytes."""

    def test_a_dense_pair_of_short_rows_is_estimated_above_its_real_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            _short_rows(left, 60000)
            _short_rows(right, 60000)
            total_bytes, total_rows = budget.measure((str(left), str(right)))
            # These rows are about 16 bytes each: an estimate built from bytes
            # alone came to 188 MiB against a real peak of 386 MiB.
            self.assertLess(total_bytes / total_rows, 25)
            estimate = budget.estimate_peak_bytes(total_bytes, total_rows, False)
            self.assertGreaterEqual(estimate / MIB, 386)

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


class DirectoryRunsAreGuarded(unittest.TestCase):
    def test_two_directories_are_measured_and_refused(self):
        completed = _run(["examples", "examples"], available=1024)
        self.assertEqual(completed.returncode, 3)
        self.assertIn("--ignore-memory-guard", completed.stderr)


class AnEmptyAccountCell(unittest.TestCase):
    def test_identical_files_with_an_empty_account_reconcile(self):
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
            completed = _run(["--account-column", "account", str(left), str(right)])
            self.assertEqual(completed.returncode, 0)
            self.assertIn("empty_account", completed.stdout)

    def test_the_group_is_reported_once_not_once_per_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text(
                "id,account,amount,date\nK1,,10.00,2026-01-01\n", encoding="utf-8"
            )
            right.write_text(
                "id,account,amount,date\nK1,,10.00,2026-01-01\n", encoding="utf-8"
            )
            completed = _run(
                ["--account-column", "account", "--format", "json", str(left), str(right)]
            )
            payload = json.loads(completed.stdout)
            notes = [note for note in payload["notes"] if note["code"] == "empty_account"]
            self.assertEqual(len(notes), 1)


class MessagesCarryNoControlBytes(unittest.TestCase):
    def test_a_header_with_an_escape_sequence_is_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_bytes(b"id,am\x1b[2Jount,date\nK1,10,2026-01-01\n")
            right.write_bytes(b"id,amount,date\nK1,10,2026-01-01\n")
            completed = _run([str(left), str(right)])
            self.assertEqual(completed.returncode, 3)
            self.assertNotIn("\x1b", completed.stderr)
            self.assertIn("\\x1b", completed.stderr)

    def test_a_binary_file_does_not_print_its_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "book.xlsx"
            right = root / "b.csv"
            left.write_bytes(b"PK\x03\x04\x14\x00\x00\x00\x08\x00")
            right.write_bytes(b"id,amount,date\nK1,10,2026-01-01\n")
            completed = _run([str(left), str(right)])
            self.assertEqual(completed.returncode, 3)
            self.assertNotIn("PK\x03\x04", completed.stderr)


class TheMessageNamesTheFlag(unittest.TestCase):
    def test_a_missing_key_column_names_the_key_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text("ref,amount,date\nK1,10,2026-01-01\n", encoding="utf-8")
            right.write_text("ref,amount,date\nK1,10,2026-01-01\n", encoding="utf-8")
            completed = _run([str(left), str(right)])
            self.assertEqual(completed.returncode, 3)
            self.assertIn("--key", completed.stderr)


class MaxFindingsIsDocumentedAndNarrow(unittest.TestCase):
    def test_the_text_report_truncates_and_json_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text(
                "id,amount,date\n"
                + "".join("K%d,10,2026-01-01\n" % index for index in range(5)),
                encoding="utf-8",
            )
            right.write_text("id,amount,date\n", encoding="utf-8")
            text = _run(["--max-findings", "2", str(left), str(right)])
            payload = _run(["--max-findings", "2", "--format", "json", str(left), str(right)])
            self.assertIn("more difference(s) not shown", text.stdout)
            self.assertEqual(len(json.loads(payload.stdout)["differences"]), 5)


if __name__ == "__main__":
    unittest.main()
