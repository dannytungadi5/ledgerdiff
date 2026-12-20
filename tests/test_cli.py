"""End to end tests for the command line: exit codes, formats, clean checkout."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from tests.support import ROOT, TempDirTestCase, run_cli, write_file

CLEAN_A = "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n"
CLEAN_B = "id;amount;date\nA1;10,00;01/01/2026\nA2;20,00;02/01/2026\n"


class CliTest(TempDirTestCase):
    def pair(self, a_text: str = CLEAN_A, b_text: str = CLEAN_B):
        return (
            write_file(self.path("a.csv"), a_text),
            write_file(self.path("b.csv"), b_text),
        )

    def test_version(self) -> None:
        completed = run_cli(["--version"])
        self.assertEqual(completed.returncode, 0)
        self.assertIn("ledgerdiff", completed.stdout)

    def test_help_lists_the_single_command(self) -> None:
        completed = run_cli(["--help"])
        self.assertEqual(completed.returncode, 0)
        self.assertIn("FILE_A", completed.stdout)

    def test_reconciled_files_exit_zero(self) -> None:
        left, right = self.pair()
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("exit code 0", completed.stdout)

    def test_differences_exit_one(self) -> None:
        left, right = self.pair(CLEAN_A, "id,amount,date\nA1,10.00,2026-01-01\n")
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 1)
        self.assertIn("only_in_a", completed.stdout)

    def test_unreadable_input_exits_three(self) -> None:
        left, right = self.pair("", CLEAN_B)
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 3)
        self.assertIn("empty", completed.stderr)

    def test_missing_column_exits_three(self) -> None:
        left, right = self.pair("id,total,date\nA1,10,2026-01-01\n", CLEAN_B)
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 3)
        self.assertIn("amount", completed.stderr)

    def test_usage_error_exits_two(self) -> None:
        left, right = self.pair()
        completed = run_cli([left, right, "--tolerance", "abc"])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("number", completed.stderr)

    def test_relative_tolerance_without_cap_exits_two(self) -> None:
        left, right = self.pair()
        completed = run_cli([left, right, "--rel-tolerance", "0.5"])
        self.assertEqual(completed.returncode, 2)
        self.assertIn("--rel-cap", completed.stderr)

    def test_json_report_is_valid_and_structured(self) -> None:
        left, right = self.pair(
            "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n",
            "id,amount,date\nA1,10.50,2026-01-01\nA3,20.00,2026-01-02\n",
        )
        completed = run_cli([left, right, "--format", "json"])
        self.assertEqual(completed.returncode, 1, completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["tool"], "ledgerdiff")
        self.assertEqual(payload["summary"]["exit_code"], 1)
        self.assertEqual(payload["summary"]["differences"], 3)
        codes = {finding["code"] for finding in payload["differences"]}
        self.assertEqual(
            codes, {"amount_outside_tolerance", "only_in_a", "only_in_b"}
        )
        self.assertIn("repairs", payload["files"]["a"])

    def test_no_notes_flag_hides_the_notes_section(self) -> None:
        left, right = self.pair(
            "id,amount,date\nA1,10.00,2026-01-01\n",
            "id,amount,date\nA1,10.40,2026-01-01\n",
        )
        completed = run_cli([left, right, "--tolerance", "0.5", "--no-notes"])
        self.assertEqual(completed.returncode, 0)
        self.assertNotIn("within_tolerance", completed.stdout)

    def test_max_findings_truncates(self) -> None:
        rows = "".join("A%d,10,2026-01-01\n" % index for index in range(1, 11))
        left, right = self.pair("id,amount,date\n" + rows, "id,amount,date\nA1,10,2026-01-01\n")
        completed = run_cli([left, right, "--max-findings", "3"])
        self.assertEqual(completed.returncode, 1)
        self.assertIn("more difference(s) not shown", completed.stdout)

    def test_example_files_reconcile_with_expected_reasons(self) -> None:
        completed = run_cli(
            [
                str(ROOT / "examples" / "ledger_a.csv"),
                str(ROOT / "examples" / "ledger_b.csv"),
            ]
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        for expected in (
            "amount_outside_tolerance",
            "only_in_a",
            "only_in_b",
            "duplicate_count_mismatch",
        ):
            self.assertIn(expected, completed.stdout)

    def test_results_do_not_depend_on_file_names(self) -> None:
        a_text = "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n"
        b_text = "id,amount,date\nA1,10.50,2026-01-01\nA3,20.00,2026-01-02\n"
        named = run_cli(
            [write_file(self.path("a.csv"), a_text), write_file(self.path("b.csv"), b_text)]
        )
        neutral = run_cli(
            [
                write_file(self.path("left-01.dat"), a_text),
                write_file(self.path("right-01.dat"), b_text),
            ]
        )
        self.assertEqual(named.returncode, neutral.returncode)
        self.assertEqual(
            named.stdout.replace("a.csv", "X").replace("b.csv", "X"),
            neutral.stdout.replace("left-01.dat", "X").replace("right-01.dat", "X"),
        )

    def test_file_extension_is_ignored(self) -> None:
        left = write_file(self.path("ledger.json"), "id,amount,date\nA1,10,2026-01-01\n")
        right = write_file(self.path("ledger.xlsx"), "id,amount,date\nA1,10,2026-01-01\n")
        completed = run_cli([left, right])
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_output_is_deterministic_across_runs(self) -> None:
        left, right = self.pair(
            "id,amount,date\nA1,10.00,2026-01-01\nA2,20.00,2026-01-02\n",
            "id,amount,date\nA1,10.50,2026-01-01\nA3,20.00,2026-01-02\n",
        )
        first = run_cli([left, right])
        second = run_cli([left, right])
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(first.returncode, second.returncode)

    @unittest.skipIf(os.environ.get("LEDGERDIFF_NESTED") == "1", "nested clean checkout run")
    def test_runs_from_a_fresh_clone_in_a_fresh_venv(self) -> None:
        if not (ROOT / ".git").exists():
            self.skipTest("not running from a git checkout")
        target = self.dir / "clone"
        clone = subprocess.run(
            ["git", "clone", "--quiet", str(ROOT), str(target)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(clone.returncode, 0, clone.stderr)
        if not (target / "tests").is_dir():
            self.skipTest("the clone has no commits to test")
        venv_dir = self.dir / "venv"
        made = subprocess.run(
            [sys.executable, "-m", "venv", str(venv_dir)], capture_output=True, text=True
        )
        self.assertEqual(made.returncode, 0, made.stderr)
        python = venv_dir / "bin" / "python"
        if not python.exists():  # pragma: no cover - platform guard
            self.skipTest("this platform has no venv python")
        environment = dict(os.environ, LEDGERDIFF_NESTED="1", PYTHONDONTWRITEBYTECODE="1")
        completed = subprocess.run(
            [str(python), "-m", "unittest", "discover", "-s", "tests", "-t", "."],
            cwd=str(target),
            capture_output=True,
            text=True,
            env=environment,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr[-3000:])
        self.assertIn("OK", completed.stderr)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()


class TheScratchFileHasItsOwnExit(unittest.TestCase):
    """A failed scratch write is exit 4, and says the ledgers were not the problem.

    The contract is checked by raising the error the spool raises, not by
    filling a real disk: what a user sees is the mapping, and that is what this
    pins.
    """

    def test_a_failed_scratch_write_is_exit_four(self) -> None:
        import contextlib
        import io

        from ledgerdiff import cli
        from ledgerdiff.spool import SpoolError

        class Refusing:
            def __init__(self) -> None:
                pass

            def write(self, kind, line):
                raise SpoolError(
                    "the run's scratch file under /tmp/x could not be written "
                    "(No space left on device); the ledgers were not the problem"
                )

            def close(self) -> None:
                pass

        original = cli.Spool
        cli.Spool = Refusing
        errors = io.StringIO()
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                code = cli.main(
                    [
                        str(ROOT / "examples" / "ledger_a.csv"),
                        str(ROOT / "examples" / "ledger_b.csv"),
                    ]
                )
        finally:
            cli.Spool = original
        self.assertEqual(code, 4, errors.getvalue()[-400:])
        self.assertIn("scratch file", errors.getvalue())
        self.assertIn("the ledgers were not the problem", errors.getvalue())


class EveryScratchFailureWearsTheSameMask(unittest.TestCase):
    """A scratch failure is a spool error whatever the operation that failed.

    A write that fails after the buffer filled used to escape as an `OSError` and
    read as an unreadable input. Each operation is failed here with a stub, at
    the point the real code can fail, so the mapping is pinned without filling a
    disk.
    """

    def _spool_with(self, failing_handle):
        from ledgerdiff.spool import Spool

        spool = Spool()
        self.addCleanup(spool.close)
        spool._handles["finding"] = failing_handle
        return spool

    def test_a_failed_write_is_a_spool_error(self) -> None:
        from ledgerdiff.spool import SpoolError

        class Handle:
            def write(self, text):
                raise OSError(28, "No space left on device")

            def flush(self):
                pass

            def close(self):
                pass

        spool = self._spool_with(Handle())
        with self.assertRaises(SpoolError) as caught:
            spool.write("finding", {"code": "x"})
        self.assertIn("the ledgers were not the problem", str(caught.exception))

    def test_a_failed_flush_is_a_spool_error(self) -> None:
        from ledgerdiff.spool import SpoolError

        class Handle:
            def write(self, text):
                pass

            def flush(self):
                raise OSError(28, "No space left on device")

            def close(self):
                pass

        spool = self._spool_with(Handle())
        with self.assertRaises(SpoolError):
            spool._flush("finding")

    def test_a_failed_copy_is_a_spool_error(self) -> None:
        from unittest import mock

        from ledgerdiff.spool import Spool, SpoolError

        source = Spool()
        self.addCleanup(source.close)
        target = Spool()
        self.addCleanup(target.close)
        source.write("finding", {"code": "x"})
        with mock.patch.object(
            Spool, "_handle", side_effect=OSError(28, "No space left on device")
        ):
            with self.assertRaises(SpoolError) as caught:
                target.copy("finding", source)
        self.assertIn("the ledgers were not the problem", str(caught.exception))

    def test_a_failed_read_back_is_a_spool_error(self) -> None:
        from unittest import mock

        from ledgerdiff.spool import Spool, SpoolError

        spool = Spool()
        self.addCleanup(spool.close)
        spool.write("finding", {"code": "x"})
        from pathlib import Path as _Path

        with mock.patch.object(_Path, "open", side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(SpoolError):
                list(spool.read("finding"))


class ASpoollessRunIsEstimatedBeforeItStarts(unittest.TestCase):
    """A run with no scratch file holds its report, and is charged for it.

    The spooled estimate describes a run that writes as it goes. When the
    scratch file cannot be opened the run holds the same findings in memory, so
    the in-memory fit is what has to fit; before this check the run went ahead
    on an estimate that did not describe it.
    """

    def _run(self, available, spool):
        import contextlib
        import io
        import os
        from unittest import mock

        from ledgerdiff import cli

        errors = io.StringIO()
        original = cli.Spool
        cli.Spool = spool
        try:
            with mock.patch.dict(
                os.environ, {"LEDGERDIFF_AVAILABLE_BYTES": str(available)}
            ):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
                    code = cli.main(
                        [
                            str(ROOT / "examples" / "ledger_a.csv"),
                            str(ROOT / "examples" / "ledger_b.csv"),
                        ]
                    )
        finally:
            cli.Spool = original
        return code, errors.getvalue()

    def test_a_pair_that_fits_spooled_and_not_in_memory_is_refused(self) -> None:
        from ledgerdiff import budget

        class Refusing:
            def __init__(self) -> None:
                raise OSError(13, "Permission denied")

        left = str(ROOT / "examples" / "ledger_a.csv")
        right = str(ROOT / "examples" / "ledger_b.csv")
        total_bytes, total_rows, total_cells = budget.measure_with_cells((left, right))
        spooled = budget.estimate_peak_bytes(
            total_bytes, total_rows, False, total_cells
        )
        code, stderr = self._run(spooled + 1, Refusing)
        self.assertEqual(code, 3, stderr[-400:])
        self.assertIn("scratch file could not be opened", stderr)
        self.assertIn("--ignore-memory-guard", stderr)

    def test_a_small_pair_still_runs_without_a_scratch_file(self) -> None:
        class Refusing:
            def __init__(self) -> None:
                raise OSError(13, "Permission denied")

        code, stderr = self._run(64 * 1024 * 1024 * 1024, Refusing)
        self.assertEqual(code, 1, stderr[-400:])
        self.assertNotIn("scratch file could not be opened", stderr)
