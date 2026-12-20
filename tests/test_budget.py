"""The memory guard: what it refuses, what it lets through, and why.

Every figure here is stated rather than measured. The free memory the guard is
told about is passed in through ``LEDGERDIFF_AVAILABLE_BYTES``, so the decision
logic is checked the same way on a busy laptop, in a container and in CI, and a
red run means a broken contract rather than a different machine.

The measurements behind the constants, and the peak a real run needs, live in
``tests_heavy/``: they read rusage and are calibrated on Linux.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff import budget  # noqa: E402
from tests.support import TempDirTestCase, run_cli  # noqa: E402

MIB = 1024 * 1024
EXAMPLES = ["examples/ledger_a.csv", "examples/ledger_b.csv"]


def _stated(available: int) -> dict:
    """The environment that tells the guard how much memory the machine has."""

    return {budget.AVAILABLE_ENV: str(available)}


class TheEstimate(unittest.TestCase):
    def test_the_estimate_grows_with_the_bytes(self) -> None:
        small = budget.estimate_peak_bytes(1 * MIB, 100, partitioned=True)
        large = budget.estimate_peak_bytes(10 * MIB, 100, partitioned=True)
        self.assertLess(small, large)

    def test_the_estimate_grows_with_the_rows(self) -> None:
        few = budget.estimate_peak_bytes(1 * MIB, 100, partitioned=True)
        many = budget.estimate_peak_bytes(1 * MIB, 100000, partitioned=True)
        self.assertLess(few, many)

    def test_the_partitioned_path_is_estimated_below_the_whole_file_path(self) -> None:
        self.assertLess(
            budget.estimate_peak_bytes(10 * MIB, 100, partitioned=True),
            budget.estimate_peak_bytes(10 * MIB, 100, partitioned=False),
        )

    def test_an_unknown_machine_is_not_a_refusal(self) -> None:
        self.assertIsNone(budget.check(10 * MIB, 100, True, available=None))

    def test_the_flag_is_the_way_past_it(self) -> None:
        self.assertIsNone(
            budget.check(10 * MIB, 100, True, available=64 * MIB, allow=True)
        )


class TheRefusal(unittest.TestCase):
    def test_a_pair_that_cannot_fit_is_refused_with_its_numbers(self) -> None:
        done = run_cli(EXAMPLES, env=_stated(1))
        self.assertEqual(done.returncode, 3)
        self.assertEqual(done.stdout, "")
        self.assertIn("--ignore-memory-guard", done.stderr)
        self.assertIn("free here", done.stderr)
        self.assertIn("bytes per row", done.stderr)

    def test_the_flag_runs_the_same_pair_anyway(self) -> None:
        done = run_cli(["--ignore-memory-guard", *EXAMPLES], env=_stated(1))
        self.assertEqual(done.returncode, 1)
        self.assertIn("Differences:", done.stdout)

    def test_a_pair_with_room_is_not_refused(self) -> None:
        done = run_cli(EXAMPLES)
        self.assertEqual(done.returncode, 1)
        self.assertIn("Differences:", done.stdout)

    def test_a_directory_pair_is_guarded_too(self) -> None:
        done = run_cli(["examples", "examples"], env=_stated(1))
        self.assertEqual(done.returncode, 3)
        self.assertIn("--ignore-memory-guard", done.stderr)

    def test_a_directory_pair_with_room_is_not_refused(self) -> None:
        done = run_cli(["examples", "examples"])
        self.assertNotEqual(done.returncode, 3)

    def test_the_explain_path_is_estimated_as_the_whole_file_read_it_is(self) -> None:
        """An explain run with an account column reads both files whole.

        So the estimate it is refused by has to be the whole-file one. The
        budget below sits between the two estimates: it leaves room for the
        partitioned run and not for the whole-file one, and the two runs must
        disagree about it.
        """

        with tempfile.TemporaryDirectory() as tmp:
            left = str(Path(tmp) / "left.csv")
            right = str(Path(tmp) / "right.csv")
            body = (
                "id,account,amount,date\n"
                "K1,AC-1,10.00,2026-01-01\n"
                "K2,AC-1,20.00,2026-01-02\n"
                "K3,AC-2,30.00,2026-01-03\n"
            )
            Path(left).write_text(body, encoding="utf-8")
            Path(right).write_text(body, encoding="utf-8")

            total_bytes, total_rows, cells = budget.measure_with_cells((left, right))
            whole = budget.estimate_peak_bytes(
                total_bytes, total_rows, partitioned=False, total_cells=cells
            )
            parted = budget.estimate_peak_bytes(
                total_bytes, total_rows, partitioned=True, total_cells=cells
            )
            self.assertLess(parted, whole)
            available = (whole + parted) // 2

            partitioned_run = run_cli(
                ["--account-column", "account", left, right], env=_stated(available)
            )
            self.assertNotEqual(partitioned_run.returncode, 3)

            explain_run = run_cli(
                ["--account-column", "account", "--explain-key", "K1", left, right],
                env=_stated(available),
            )
            self.assertEqual(explain_run.returncode, 3)
            self.assertIn("--ignore-memory-guard", explain_run.stderr)


if __name__ == "__main__":
    unittest.main()


class TheCellsOfADirectory(unittest.TestCase):
    """A directory run has to be estimated on the files it will read."""

    def _pair(self, root: Path, rows: int, columns: int) -> tuple:
        header = ",".join(["id", "account", "amount", "date"] + ["c%d" % i for i in range(4, columns)])
        made = []
        for side in ("left", "right"):
            directory = root / side
            directory.mkdir()
            for account in ("AC-1", "AC-2"):
                path = directory / ("%s.csv" % account)
                with path.open("w", encoding="utf-8") as handle:
                    handle.write(header + "\n")
                    for index in range(rows):
                        handle.write(
                            ",".join(
                                ["K%d" % index, account, "1", "2026-01-01"]
                                + ["1"] * (columns - 4)
                            )
                            + "\n"
                        )
                made.append(path)
        return root / "left", root / "right", made

    def test_the_cells_of_a_directory_are_the_cells_of_its_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            left, right, files = self._pair(Path(tmp), 5, 6)
            expected = sum(budget.count_cells((str(path),)) for path in files)
            self.assertEqual(budget.count_cells((str(left), str(right))), expected)
            self.assertEqual(expected, 4 * 5 * 6)

    def test_a_directory_run_is_estimated_with_its_cells(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            left, right, _files = self._pair(Path(tmp), 200, 40)
            total_bytes, total_rows, cells = budget.measure_with_cells((str(left), str(right)))
            without = budget.estimate_peak_bytes(total_bytes, total_rows, partitioned=False)
            with_cells = budget.estimate_peak_bytes(
                total_bytes, total_rows, partitioned=False, total_cells=cells
            )
            self.assertGreater(with_cells, without, "the cells have to change the estimate")
            available = (without + with_cells) // 2
            done = run_cli([str(left), str(right)], env=_stated(available))
            self.assertEqual(done.returncode, 3, done.stderr[-400:])
            self.assertIn("cell(s)", done.stderr)
            self.assertIn("bytes per cell", done.stderr)


class TheRefusalExplainsItsArithmetic(unittest.TestCase):
    """A refusal has to be recomputable from its own text."""

    def test_every_term_the_total_was_built_from_is_named(self) -> None:
        total_bytes, total_rows, total_cells = 582, 8, 32
        available = 1 * MIB
        message = budget.check(
            total_bytes, total_rows, False, available, total_cells=total_cells
        )
        self.assertIsNotNone(message)
        rows_term = budget.WHOLE_FILE_BYTES_PER_ROW * total_rows
        bytes_term = int(budget.WHOLE_FILE_PER_BYTE * total_bytes)
        cells_term = budget.WHOLE_FILE_CELL_BYTES * total_cells
        estimate = budget.estimate_peak_bytes(
            total_bytes, total_rows, False, total_cells=total_cells
        )
        self.assertEqual(
            estimate, budget.FLOOR_BYTES + rows_term + bytes_term + cells_term
        )
        for piece in (
            budget._size(budget.FLOOR_BYTES),
            budget._size(rows_term),
            budget._size(bytes_term),
            budget._size(cells_term),
            budget._size(estimate),
            budget._size(available),
            "%d bytes per row" % budget.WHOLE_FILE_BYTES_PER_ROW,
            "%.2f times the bytes" % budget.WHOLE_FILE_PER_BYTE,
            "%d bytes per cell" % budget.WHOLE_FILE_CELL_BYTES,
        ):
            self.assertIn(piece, message)
        self.assertIn("582 B", message)


class TheLargestAccountScanReadsWhatTheReaderReads(TempDirTestCase):
    """The scan that finds the largest part uses the reader's delimiter and encoding.

    It used to split every line on a comma, whatever the reader had resolved, so
    on a semicolon or a tab file the whole row counted as one cell: the account
    column was never found, the largest part came back as one cell a row, and
    the estimate was low on exactly the path the term was added to protect.
    """

    def _read(self, path, delimiter):
        from ledgerdiff.csvio import read_table

        return read_table(path, delimiter=delimiter)

    def _from_reader(self, path, delimiter, account_column):
        """Cells per account, counted from the rows the reader parsed."""

        table = self._read(path, delimiter)
        index = table.header.index(account_column)
        per_account = {}
        for row in table.rows:
            values = row.values
            account = values[index] if index < len(values) else ""
            per_account[account] = per_account.get(account, 0) + max(
                len(values), len(table.header)
            )
        return per_account

    def _check(self, delimiter, header, rows):
        from ledgerdiff import budget

        paths = []
        for name in ("a.csv", "b.csv"):
            path = self.dir / name
            path.write_text(header + "\n" + rows, encoding="utf-8", newline="")
            paths.append(str(path))
        per_account = {}
        for path in paths:
            for account, cells in self._from_reader(
                path, delimiter, "account"
            ).items():
                per_account[account] = per_account.get(account, 0) + cells
        expected = max(per_account.values())
        self.assertEqual(
            budget.largest_account_cells(
                tuple(paths), "account", delimiter=delimiter
            ),
            expected,
        )
        # And with the delimiter left to the scan, which must resolve the same
        # one the reader would.
        self.assertEqual(
            budget.largest_account_cells(tuple(paths), "account"), expected
        )

    def test_a_semicolon_file(self) -> None:
        self._check(
            ";",
            "id;account;amount;date",
            "".join(
                "K%03d;AC-%d;1;2026-01-01\n" % (i, i % 3) for i in range(30)
            ),
        )

    def test_a_tab_file(self) -> None:
        self._check(
            "\t",
            "id\taccount\tamount\tdate",
            "".join(
                "K%03d\tAC-%d\t1\t2026-01-01\n" % (i, i % 3) for i in range(30)
            ),
        )

    def test_a_quoted_comma_in_a_cell_is_one_cell(self) -> None:
        self._check(
            ",",
            "id,account,amount,date",
            "".join(
                'K%03d,"AC-%d, ltd",1,2026-01-01\n' % (i, i % 3) for i in range(30)
            ),
        )

    def test_a_semicolon_file_reports_its_own_cell_count_in_the_refusal(self) -> None:
        """The wired estimate is the one the scan measured, at the command line."""

        from tests.support import run_cli, write_file

        left = write_file(
            str(self.dir / "a.csv"),
            "id;account;amount;date\n"
            + "".join("K%03d;AC-%d;1;2026-01-01\n" % (i, i % 3) for i in range(30)),
        )
        right = write_file(
            str(self.dir / "b.csv"),
            "id;account;amount;date\n"
            + "".join("K%03d;AC-%d;1;2026-01-01\n" % (i, i % 3) for i in range(30)),
        )
        completed = run_cli(
            ["--account-column", "account", left, right],
            env={"LEDGERDIFF_AVAILABLE_BYTES": str(1)},
        )
        self.assertEqual(completed.returncode, 3, completed.stderr[-300:])
        # 30 rows a side over three accounts is 10 rows a part, four cells a
        # row, two files: 80 cells in the largest account against 240 in all.
        self.assertIn("80 cell(s), counted on the largest account's part", completed.stderr)
        self.assertNotIn("240 cell(s)", completed.stderr)


class TheRefusalAddsUpToItsOwnTotal(unittest.TestCase):
    """Every term the message prints is a term the estimate charged.

    The partitioned message used to print the cost of every cell while the
    estimate charged only the largest account's, so its own numbers did not add
    up to the total it stated.
    """

    def test_the_partitioned_terms_sum_to_the_estimate(self) -> None:
        from ledgerdiff import budget

        measured = budget.terms(
            4_600_392, 40_000, True, total_cells=2_000_000, largest_cells=500_000
        )
        self.assertEqual(
            measured["floor"]
            + measured["rows"]
            + measured["bytes"]
            + measured["cells"],
            measured["estimate"],
        )
        self.assertEqual(measured["cells_count"], 500_000)
        self.assertEqual(
            measured["estimate"],
            budget.estimate_peak_bytes(
                4_600_392, 40_000, True, 2_000_000, largest_cells=500_000
            ),
        )

    def test_the_message_prints_the_count_the_estimate_charged(self) -> None:
        from ledgerdiff import budget

        message = budget.check(
            4_600_392,
            40_000,
            True,
            available=1,
            total_cells=2_000_000,
            largest_cells=500_000,
        )
        self.assertIn("500000 cell(s)", message)
        self.assertIn("counted on the largest account's part", message)
        measured = budget.terms(
            4_600_392, 40_000, True, total_cells=2_000_000, largest_cells=500_000
        )
        self.assertIn(budget._size(measured["cells"]), message)
        self.assertIn(budget._size(measured["estimate"]), message)
        self.assertNotIn("2000000 cell(s)", message)


class ASpoollessRunIsEstimatedOnItsOwnFit(unittest.TestCase):
    """A run that cannot open its scratch file holds its report, and is charged for it."""

    def test_the_in_memory_estimate_is_higher_than_the_spooled_one(self) -> None:
        from ledgerdiff import budget

        spooled = budget.estimate_peak_bytes(4_600_392, 40_000, False, 2_000_000)
        in_memory = budget.estimate_without_spool(4_600_392, 40_000, False, 2_000_000)
        self.assertGreater(in_memory, spooled)

    def test_a_pair_that_fits_spooled_and_not_in_memory_is_refused(self) -> None:
        from ledgerdiff import budget

        available = budget.estimate_peak_bytes(4_600_392, 40_000, False, 2_000_000) + 1
        self.assertIsNone(
            budget.check(
                4_600_392, 40_000, False, available=available, total_cells=2_000_000
            )
        )
        refusal = budget.check_without_spool(
            4_600_392, 40_000, False, available=available, total_cells=2_000_000
        )
        self.assertIsNotNone(refusal)
        self.assertIn("scratch file could not be opened", refusal)
        self.assertIn("--ignore-memory-guard", refusal)


class ThePartitionedByteTermIsChargedOnThePart(unittest.TestCase):
    """The byte term follows the part, not the whole file, on the partitioned path."""

    def test_the_byte_term_uses_the_largest_part(self) -> None:
        from ledgerdiff import budget

        whole = budget.terms(10_000_000, 400, True, total_cells=2_000)
        part = budget.terms(
            10_000_000, 400, True, total_cells=2_000, largest_bytes=250_000
        )
        self.assertEqual(whole["bytes"], int(budget.PARTITIONED_PER_BYTE * 10_000_000))
        self.assertEqual(part["bytes"], int(budget.PARTITIONED_PER_BYTE * 250_000))
        self.assertLess(part["estimate"], whole["estimate"])

    def test_a_long_row_pair_in_one_account_is_charged_for_its_bytes(self) -> None:
        from ledgerdiff import budget

        one = budget.terms(
            120_000_000, 400, True, total_cells=2_000,
            largest_cells=200, largest_bytes=120_000_000,
        )
        self.assertEqual(one["bytes_count"], 120_000_000)
        self.assertEqual(one["bytes"], int(budget.PARTITIONED_PER_BYTE * 120_000_000))
        # With one account the part is the whole file, which is the case that
        # was 2.43 times under when the term was 0.2 of it.
        self.assertGreater(one["bytes"], 100_000_000)
        # With two, half the file is in memory and half the term is charged.
        two = budget.terms(
            120_000_000, 400, True, total_cells=2_000,
            largest_cells=100, largest_bytes=60_000_000,
        )
        self.assertEqual(two["bytes"], int(budget.PARTITIONED_PER_BYTE * 60_000_000))
        self.assertLess(two["estimate"], one["estimate"])

    def test_the_part_is_the_heaviest_account(self) -> None:
        import tempfile
        from pathlib import Path

        from ledgerdiff import budget

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = []
            for name in ("a.csv", "b.csv"):
                path = root / name
                path.write_text(
                    "id,account,amount,date,note\n"
                    "K1,AC-0,1,2026-01-01,short\n"
                    "K2,AC-1,1,2026-01-01,%s\n" % ("y" * 5000),
                    encoding="utf-8",
                )
                paths.append(str(path))
            cells, part_bytes = budget.largest_account_part(tuple(paths), "account")
        # Both accounts hold one row of five cells a file; AC-1's row carries
        # 5,000 bytes and AC-0's does not, so the part charged is AC-1's.
        self.assertEqual(cells, 10)
        self.assertEqual(part_bytes, 2 * (len("K2,AC-1,1,2026-01-01,") + 5000 + 1))


class TheFallbackChargesTheWholeInput(unittest.TestCase):
    """The in-memory path holds every part, so it is charged on the whole input.

    The largest-part figures belong to the spooled partitioned path, where one
    account is in memory at a time. Charging them on the fallback path would
    understate a run with many accounts, so the two paths are pinned apart here.
    """

    def test_the_two_paths_charge_different_quantities(self) -> None:
        from ledgerdiff import budget

        spooled = budget.terms(
            10_000_000, 400, True, total_cells=40_000,
            largest_cells=1_000, largest_bytes=250_000,
        )
        fallback = budget.terms(
            10_000_000, 400, True, total_cells=40_000,
            largest_cells=1_000, largest_bytes=250_000, in_memory=True,
        )
        self.assertEqual(spooled["cells_count"], 1_000)
        self.assertEqual(spooled["bytes_count"], 250_000)
        self.assertEqual(fallback["cells_count"], 40_000)
        self.assertEqual(fallback["bytes_count"], 10_000_000)
        self.assertGreater(fallback["estimate"], spooled["estimate"])
        # And the public entry points agree with those two readings.
        self.assertEqual(
            fallback["estimate"],
            budget.estimate_without_spool(
                10_000_000, 400, True, 40_000, largest_cells=1_000, largest_bytes=250_000
            ),
        )
        self.assertEqual(
            spooled["estimate"],
            budget.estimate_peak_bytes(
                10_000_000, 400, True, 40_000, largest_cells=1_000, largest_bytes=250_000
            ),
        )

    def test_the_fallback_message_shows_its_terms(self) -> None:
        from ledgerdiff import budget

        message = budget.check_without_spool(
            10_000_000, 400, True, available=1, total_cells=40_000,
            largest_cells=1_000, largest_bytes=250_000,
        )
        measured = budget.terms(
            10_000_000, 400, True, 40_000, 1_000, in_memory=True, largest_bytes=250_000
        )
        for key in ("floor", "rows", "bytes", "cells"):
            self.assertIn(budget._size(measured[key]), message)
        self.assertIn(budget._size(measured["estimate"]), message)
        self.assertEqual(
            measured["floor"]
            + measured["rows"]
            + measured["bytes"]
            + measured["cells"],
            measured["estimate"],
        )
