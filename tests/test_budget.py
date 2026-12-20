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
from tests.support import run_cli  # noqa: E402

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

            total_bytes, total_rows = budget.measure((left, right))
            cells = budget.count_cells((left, right))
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
            total_bytes, total_rows = budget.directory_files((str(left), str(right)))
            cells = budget.count_cells((str(left), str(right)))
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
