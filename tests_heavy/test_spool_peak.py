"""What the report costs at the peak, measured on the shapes that showed it.

The peak used to grow with the number of distinct keys, because every finding
and every decision was held until the report was written. These two tests pin
what is left: the key count no longer moves the peak, and what does move it is
the rows the reader holds, which the guard already estimates.

Both figures are MiB of child-process peak from ``resource.getrusage``, so
they are only comparable on one machine: the limits here are wide enough for
that and narrow enough to fail if the report starts holding decisions again.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests_heavy.support import LINUX, LINUX_REASON, peak_run

ROWS = 20000
MANY_KEYS = 20000
FEW_KEYS = 2000
# One key group holds rows/MANY_KEYS rows, which stays under the group cap that
# refuses a group too large to pair.
SMALL = 10000


def _pair(root: Path, rows: int, keys: int) -> tuple:
    """Two ledgers that share every key and differ in every amount."""

    paths = []
    for name, offset in (("a.csv", 0), ("b.csv", 1)):
        path = root / name
        with path.open("w", encoding="utf-8") as handle:
            handle.write("id,amount,date,ref\n")
            for index in range(rows):
                handle.write(
                    "K%07d,%d.00,2026-01-01,ref%07d\n"
                    % (index % keys, 100 + index + offset, index)
                )
        paths.append(str(path))
    return paths[0], paths[1]


def _peak(root: Path, rows: int, keys: int, as_json: bool) -> float:
    left, right = _pair(root, rows, keys)
    args = ["--ignore-memory-guard"]
    if as_json:
        args += ["--format", "json"]
    completed, peak = peak_run(args + [left, right])
    assert completed.returncode == 1, completed.stderr[-400:]
    return peak


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheKeyCountNoLongerMovesThePeak(unittest.TestCase):
    def test_the_same_rows_with_ten_times_the_keys_cost_the_same(self) -> None:
        for as_json in (False, True):
            with self.subTest(format="json" if as_json else "text"):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    many = _peak(root, ROWS, MANY_KEYS, as_json)
                    few = _peak(root, ROWS, FEW_KEYS, as_json)
                # Measured: 2.5 MiB between these two shapes. The published
                # build needed 58.0 MiB in JSON mode and 16.9 in text, because
                # it kept one finding and one decision per key.
                self.assertLess(
                    many - few,
                    8.0,
                    "%d keys peaked at %.1f MiB against %.1f for %d keys"
                    % (MANY_KEYS, many, few, FEW_KEYS),
                )


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheResidualIsTheReader(unittest.TestCase):
    def test_twice_the_rows_costs_the_records_and_not_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            small_text = _peak(root, SMALL, SMALL, False)
            large_text = _peak(root, ROWS, MANY_KEYS, False)
            small_json = _peak(root, SMALL, SMALL, True)
            large_json = _peak(root, ROWS, MANY_KEYS, True)
        # Measured on this shape: 46.4 MiB more for the second ten thousand
        # rows, against 60.5 before the change, and the JSON report no longer
        # costs anything the text report does not.
        self.assertLess(
            large_text - small_text,
            55.0,
            "text peaked at %.1f and %.1f MiB" % (small_text, large_text),
        )
        self.assertLess(
            large_json - large_text,
            5.0,
            "json peaked at %.1f against %.1f MiB of text" % (large_json, large_text),
        )
        self.assertLess(
            small_json - small_text,
            5.0,
            "json peaked at %.1f against %.1f MiB of text" % (small_json, small_text),
        )


class ThePartitionedEstimateSeesTheLargestAccount(unittest.TestCase):
    """A part that is nearly the whole file costs what the whole file costs.

    The partitioned path was estimated with no cell term at all, so with one or
    two accounts the guard accepted pairs that then needed five to fifteen times
    the memory it had assumed. The estimate is charged on the largest account
    now, and these are the shapes that showed it.
    """

    def _check(self, rows: int, columns: int, accounts: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = ",".join(["id", "account", "amount", "date"] + ["c%d" % i for i in range(4, columns)])
            body = "".join(
                ",".join(["K%06d" % i, "AC-%03d" % (i % accounts), "1", "2026-01-01"] + ["1"] * (columns - 4)) + "\n"
                for i in range(rows)
            )
            paths = []
            for name in ("a.csv", "b.csv"):
                path = root / name
                path.write_text(header + "\n" + body, encoding="utf-8")
                paths.append(str(path))
            from ledgerdiff import budget

            total_bytes, total_rows, total_cells = budget.measure_with_cells(tuple(paths))
            largest = budget.largest_account_cells(tuple(paths), "account")
            estimate = budget.estimate_peak_bytes(
                total_bytes, total_rows, True, total_cells=total_cells, largest_cells=largest
            ) / (1024 * 1024)
            completed, peak = peak_run(["--ignore-memory-guard", "--account-column", "account", *paths])
            # The two files are identical, so the pair reconciles: what this
            # measures is the peak, not the verdict.
            self.assertEqual(completed.returncode, 0, completed.stderr[-400:])
            self.assertGreaterEqual(
                estimate, peak, "%d by %d over %d accounts: estimated %.1f, needed %.1f"
                % (rows, columns, accounts, estimate, peak),
            )
            self.assertLess(
                estimate, 2.0 * peak,
                "%d by %d over %d accounts: estimated %.1f against %.1f"
                % (rows, columns, accounts, estimate, peak),
            )

    def test_a_wide_pair_in_one_account(self) -> None:
        self._check(20000, 50, 1)

    def test_a_wider_pair_over_two_accounts(self) -> None:
        self._check(20000, 200, 2)

    def test_a_very_wide_pair_in_one_account(self) -> None:
        self._check(5000, 500, 1)


class ThePartitionedByteTermSeesTheLargestPart(unittest.TestCase):
    """A part of a few very long rows is nearly the whole file, and is charged for it.

    The byte term was 0.2 of the whole file whatever the account count, so a
    pair of 200 rows of 300,000 characters in one account estimated 55.3 MiB
    against a peak of 134.5: the streaming argument held for forty accounts and
    not for one. The term is charged on the largest part's bytes now, at the
    same 1.2 the whole-file path uses.
    """

    def _check(self, accounts: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note = "x" * 300000
            header = "id,account,amount,date,note"
            body = "".join(
                "K%05d,AC-%d,1,2026-01-01,%s\n" % (index, index % accounts, note)
                for index in range(200)
            )
            paths = []
            for name in ("a.csv", "b.csv"):
                path = root / name
                path.write_text(header + "\n" + body, encoding="utf-8")
                paths.append(str(path))
            from ledgerdiff import budget

            total_bytes, total_rows, total_cells = budget.measure_with_cells(
                tuple(paths)
            )
            cells, part_bytes = budget.largest_account_part(tuple(paths), "account")
            estimate = budget.estimate_peak_bytes(
                total_bytes,
                total_rows,
                True,
                total_cells,
                largest_cells=cells,
                largest_bytes=part_bytes,
            ) / (1024 * 1024)
            completed, peak = peak_run(
                ["--ignore-memory-guard", "--account-column", "account", *paths]
            )
            self.assertEqual(completed.returncode, 0, completed.stderr[-400:])
            self.assertGreaterEqual(
                estimate,
                peak,
                "%d accounts: estimated %.1f, needed %.1f"
                % (accounts, estimate, peak),
            )
            self.assertLess(
                estimate,
                2.0 * peak,
                "%d accounts: estimated %.1f against %.1f"
                % (accounts, estimate, peak),
            )

    def test_one_account_of_long_rows(self) -> None:
        self._check(1)

    def test_two_accounts_of_long_rows(self) -> None:
        self._check(2)


def _peak_without_spool(args):
    """Run the CLI with its spool patched to fail, and return (completed, peak MiB).

    The peak wrapper in ``support`` runs ``python -m ledgerdiff``, which cannot
    be patched from outside the process. This one runs a small program that
    patches the spool out and then calls the same entry point, under the same
    rusage measurement.
    """

    import subprocess
    import sys

    from tests_heavy.support import ROOT, peak_of

    program = (
        "import sys\n"
        "from ledgerdiff import cli\n"
        "class Refusing:\n"
        "    def __init__(self):\n"
        "        raise OSError(13, 'Permission denied')\n"
        "cli.Spool = Refusing\n"
        "raise SystemExit(cli.main(sys.argv[1:]))\n"
    )
    wrapper = (
        "import resource, subprocess, sys\n"
        "completed = subprocess.run("
        "[sys.executable, '-c', sys.argv[1], *sys.argv[2:]],"
        " capture_output=True, text=True)\n"
        "usage = resource.getrusage(resource.RUSAGE_CHILDREN)\n"
        "units = 1024 * 1024 if sys.platform == 'darwin' else 1024\n"
        "sys.stderr.write('PEAK_MIB %.1f\\n' % (usage.ru_maxrss / units))\n"
        "sys.stderr.write(completed.stderr)\n"
        "sys.exit(completed.returncode)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", wrapper, program, *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    return completed, peak_of(completed.stderr)


class TheFallbackIsChargedForWhatItHolds(unittest.TestCase):
    """A run with no scratch file holds every part, so it is charged for every part.

    The largest-part figures belong to the spooled partitioned path, where one
    account is in memory at a time. Charged on the fallback, they understate a
    run with many accounts: at 40 accounts of 5,000 rows by 500 columns the
    estimate was 62.3 MiB against a real peak of 374.6. The run below is made
    to take the fallback for real, by pointing TMPDIR at a directory that does
    not exist, so the figure is the path's own peak and not a stand-in.
    """

    def test_forty_accounts_of_wide_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            header = ",".join(
                ["id", "account", "amount", "date"] + ["c%d" % i for i in range(4, 500)]
            )
            body = "".join(
                ",".join(
                    ["K%06d" % i, "AC-%03d" % (i % 40), "1", "2026-01-01"]
                    + ["1"] * 496
                )
                + "\n"
                for i in range(5000)
            )
            paths = []
            for name in ("a.csv", "b.csv"):
                path = root / name
                path.write_text(header + "\n" + body, encoding="utf-8")
                paths.append(str(path))
            from ledgerdiff import budget

            total_bytes, total_rows, total_cells = budget.measure_with_cells(
                tuple(paths)
            )
            cells, part_bytes = budget.largest_account_part(tuple(paths), "account")
            estimate = budget.estimate_without_spool(
                total_bytes,
                total_rows,
                True,
                total_cells,
                largest_cells=cells,
                largest_bytes=part_bytes,
            ) / (1024 * 1024)
            # The fallback is reached by patching the spool out, because a
            # TMPDIR that cannot be written is skipped by tempfile rather than
            # refused: the run has to be made to hold its report in memory.
            completed, peak = _peak_without_spool(
                ["--ignore-memory-guard", "--account-column", "account", *paths]
            )
            self.assertEqual(completed.returncode, 0, completed.stderr[-400:])
            self.assertGreaterEqual(
                estimate, peak, "estimated %.1f, needed %.1f" % (estimate, peak)
            )
            self.assertLess(
                estimate, 2.0 * peak, "estimated %.1f against %.1f" % (estimate, peak)
            )
