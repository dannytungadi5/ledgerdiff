"""Columns, directory metadata, read options and input limits."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from ledgerdiff.cli import main


def _write(path: Path, text: str, encoding: str = "utf-8") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode(encoding))
    return path


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CompareAllAcrossAccounts(unittest.TestCase):
    def test_compare_all_reaches_every_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
            _write(root / "L" / "ACC-2.csv", "id,date,amount,ref\nB1,2026-01-02,20,r-1\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
            _write(root / "R" / "ACC-2.csv", "id,date,amount,ref\nB1,2026-01-02,25,r-1\n")
            code, out, _ = _run(
                [str(root / "L"), str(root / "R"), "--compare-all", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            codes = {finding["code"] for finding in payload["differences"]}
            self.assertIn("amount_outside_tolerance", codes)
            keys = {finding["key"] for finding in payload["differences"]}
            self.assertIn("B1", keys)


class ColumnUnion(unittest.TestCase):
    def test_column_on_one_side_is_a_schema_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
            right = _write(root / "b.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
            code, out, _ = _run(
                [str(left), str(right), "--compare-all", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            codes = {finding["code"] for finding in payload["differences"]}
            self.assertIn("column_missing_in_b", codes)
            self.assertIn("column_missing_in_a", codes)
            self.assertNotIn("field_mismatch", codes)
            self.assertEqual(payload["summary"]["compared_columns"], [])
            self.assertEqual(payload["summary"]["ignored_columns"], [])

    def test_ignored_columns_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
            right = _write(root / "b.csv", "id,date,amount,note\nA1,2026-01-01,10,beta\n")
            code, out, _ = _run([str(left), str(right)])
            self.assertEqual(code, 0)
            self.assertIn("not compared: note", out)
            code, out, _ = _run([str(left), str(right), "--format", "json"])
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["ignored_columns"], ["note"])


class DirectoryMetadata(unittest.TestCase):
    def test_json_reports_totals_and_every_part(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "L" / "ACC-2.csv", "id,date,amount\nB1,2026-01-02,20\nB2,2026-01-03,30\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "R" / "ACC-2.csv", "id,date,amount\nB1,2026-01-02,20\n")
            code, out, _ = _run([str(root / "L"), str(root / "R"), "--format", "json"])
            self.assertEqual(code, 1)
            payload = json.loads(out)
            self.assertEqual(payload["files"]["a"]["path"], str(root / "L"))
            self.assertEqual(payload["files"]["a"]["rows"], 3)
            self.assertEqual(payload["files"]["b"]["rows"], 2)
            parts = {part["path"]: part["rows"] for part in payload["files"]["a"]["parts"]}
            self.assertEqual(parts[str(root / "L" / "ACC-2.csv")], 2)

    def test_directory_honours_the_delimiter_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id;date;amount\nA1;2026-01-01;10\n")
            _write(root / "R" / "ACC-1.csv", "id;date;amount\nA1;2026-01-01;10\n")
            good, _, _ = _run([str(root / "L"), str(root / "R"), "--delimiter", ";"])
            self.assertEqual(good, 0)
            bad, _, err = _run([str(root / "L"), str(root / "R"), "--delimiter", ","])
            self.assertEqual(bad, 3)
            self.assertIn("id", err)

    def test_directory_honours_the_encoding_option(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount,note\nA1,2026-01-01,10,caf\u00e9\n", encoding="cp1252")
            _write(root / "R" / "ACC-1.csv", "id,date,amount,note\nA1,2026-01-01,10,caf\u00e9\n", encoding="cp1252")
            good, _, _ = _run([str(root / "L"), str(root / "R"), "--encoding", "cp1252"])
            self.assertEqual(good, 0)
            bad, _, _ = _run([str(root / "L"), str(root / "R"), "--encoding", "utf-8"])
            self.assertEqual(bad, 3)


class SummaryShape(unittest.TestCase):
    def test_codes_and_counters_are_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\nA2,2026-01-02,20\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\nA2,2026-01-02,25\n")
            code, out, _ = _run([str(left), str(right), "--format", "json"])
            self.assertEqual(code, 1)
            summary = json.loads(out)["summary"]
            self.assertNotIn("paired", summary["codes"])
            self.assertNotIn("identical_pairs", summary["codes"])
            self.assertEqual(summary["counters"]["paired"], 1)
            self.assertEqual(summary["matched"], 2)
            self.assertEqual(summary["counters"]["identical_pairs"], 1)


class InputLimits(unittest.TestCase):
    def test_max_bytes_refuses_a_large_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, err = _run([str(left), str(right), "--max-bytes", "8"])
            self.assertEqual(code, 3)
            self.assertIn("limit", err.lower())

    def test_max_rows_refuses_a_long_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\nA2,2026-01-02,20\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, err = _run([str(left), str(right), "--max-rows", "1"])
            self.assertEqual(code, 3)
            self.assertIn("rows", err.lower())

    def test_limits_must_be_positive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, _ = _run([str(left), str(right), "--max-rows", "0"])
            self.assertEqual(code, 2)


class ExplainExit(unittest.TestCase):
    def test_explain_exit_reflects_the_key_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\nA2,2026-01-02,20\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,15\n")
            found, out, _ = _run([str(left), str(right), "--explain-key", "A2"])
            self.assertEqual(found, 0)
            self.assertIn("A2", out)
            missing, _, _ = _run([str(left), str(right), "--explain-key", "ZZ"])
            self.assertEqual(missing, 3)




class HeaderSpelling(unittest.TestCase):
    """A column is the same column whatever case its header uses."""

    def test_case_difference_is_not_a_schema_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
            right = _write(root / "b.csv", "ID,DATE,AMOUNT,NOTE\nA1,2026-01-01,10,alpha\n")
            code, out, _ = _run([str(left), str(right), "--compare-all", "--format", "json"])
            self.assertEqual(code, 0)
            payload = json.loads(out)
            self.assertEqual(payload["differences"], [])
            self.assertEqual(payload["summary"]["compared_columns"], ["note"])

    def test_case_difference_does_not_hide_a_real_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount,Note\nA1,2026-01-01,10,alpha\n")
            right = _write(root / "b.csv", "id,date,amount,NOTE\nA1,2026-01-01,10,beta\n")
            code, out, _ = _run([str(left), str(right), "--compare-all", "--format", "json"])
            self.assertEqual(code, 1)
            payload = json.loads(out)
            codes = {finding["code"] for finding in payload["differences"]}
            self.assertEqual(codes, {"field_mismatch"})
            self.assertEqual(payload["differences"][0]["detail"]["column"], "Note")

    def test_compare_option_is_matched_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount,Note\nA1,2026-01-01,10,alpha\n")
            right = _write(root / "b.csv", "id,date,amount,note\nA1,2026-01-01,10,beta\n")
            code, out, _ = _run([str(left), str(right), "--compare", "NOTE", "--format", "json"])
            self.assertEqual(code, 1)
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["compared_columns"], ["Note"])


class PerFileSchema(unittest.TestCase):
    """A column one account file lacks is a fact about that file, not a blank cell."""

    def _tree(self, root: Path) -> None:
        _write(root / "L" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
        _write(root / "L" / "ACC-2.csv", "id,date,amount,ref\nB1,2026-01-02,20,r-2\n")
        _write(root / "R" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
        _write(root / "R" / "ACC-2.csv", "id,date,amount\nB1,2026-01-02,20\n")

    def test_missing_column_is_reported_against_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._tree(root)
            code, out, _ = _run(
                [str(root / "L"), str(root / "R"), "--compare-all", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            codes = {finding["code"] for finding in payload["differences"]}
            self.assertEqual(codes, {"column_missing_in_file"})
            finding = payload["differences"][0]
            self.assertEqual(finding["detail"]["column"], "ref")
            self.assertTrue(finding["detail"]["file"].endswith("ACC-2.csv"))

    def test_missing_column_does_not_become_a_field_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._tree(root)
            code, out, _ = _run([str(root / "L"), str(root / "R"), "--compare-all"])
            self.assertEqual(code, 1)
            self.assertNotIn("field_mismatch", out)
            self.assertIn("column_missing_in_file", out)

    def test_schema_finding_counts_as_one_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._tree(root)
            code, out, _ = _run(
                [str(root / "L"), str(root / "R"), "--compare-all", "--format", "json"]
            )
            payload = json.loads(out)
            self.assertEqual(payload["summary"]["differences"], 1)


class DirectoryLimits(unittest.TestCase):
    def test_byte_limit_reaches_directory_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, err = _run([str(root / "L"), str(root / "R"), "--max-bytes", "10"])
            self.assertEqual(code, 3)
            self.assertIn("byte limit", err)

    def test_row_limit_reaches_directory_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\nA2,2026-01-02,20\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, err = _run([str(root / "L"), str(root / "R"), "--max-rows", "1"])
            self.assertEqual(code, 3)
            self.assertIn("data rows", err)

    def test_entry_that_is_not_a_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            (root / "L" / "nested").mkdir()
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, _, err = _run([str(root / "L"), str(root / "R")])
            self.assertEqual(code, 3)
            self.assertIn("not a regular file", err)


class AmountRange(unittest.TestCase):
    def test_absurd_exponent_is_refused_without_a_huge_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,1e999999\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, out, _ = _run([str(left), str(right)])
            self.assertEqual(code, 3)
            self.assertIn("unparseable_amount", out)
            self.assertLess(len(out), 5000)

    def test_large_but_real_amount_still_parses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            amount = "123.456.789.012.345.678.901.234.567.890,12"
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,%s\n" % amount)
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,%s\n" % amount)
            code, _, _ = _run(
                [
                    str(left),
                    str(right),
                    "--decimal-separator",
                    ",",
                    "--thousands-separator",
                    ".",
                ]
            )
            self.assertEqual(code, 0)


class WriteFailure(unittest.TestCase):
    @unittest.skipUnless(os.path.exists("/dev/full"), "needs a full device to write to")
    def test_a_failed_report_write_has_its_own_status(self):
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,10\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            with open("/dev/full", "wb") as sink:
                completed = subprocess.run(
                    [os.environ.get("PYTHON", "python3"), "-m", "ledgerdiff", str(left), str(right)],
                    cwd=str(Path(__file__).resolve().parent.parent),
                    stdout=sink,
                    stderr=subprocess.PIPE,
                )
            self.assertEqual(
                completed.returncode, 4, completed.stderr.decode("utf-8", "replace")
            )
            self.assertIn(b"could not be written", completed.stderr)
            self.assertNotIn(b"Traceback", completed.stderr)


class Sanitisation(unittest.TestCase):
    def test_title_and_configuration_values_are_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "bidi_\u202e_a.csv", "id,date,amount,no\x07te\nA1,2026-01-01,10,x\n"
            )
            right = _write(root / "b.csv", "id,date,amount,no\x07te\nA1,2026-01-01,10,y\n")
            code, out, _ = _run([str(left), str(right), "--compare-all"])
            self.assertNotIn("\u202e", out)
            self.assertNotIn("\x07", out)
            self.assertIn("\\u202e", out)
            self.assertIn("\\x07", out)

    def test_part_names_are_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC_\u202e1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "R" / "ACC_1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, out, _ = _run([str(root / "L"), str(root / "R")])
            self.assertNotIn("\u202e", out)
            self.assertIn("\\u202e", out)


class StatusPrecedence(unittest.TestCase):
    def test_status_module_decides_once(self):
        from ledgerdiff.findings import Finding
        from ledgerdiff.status import EXIT_DIFFERENCES, EXIT_INPUT, EXIT_OK, exit_code_for

        class Result:
            def __init__(self, findings):
                self.findings = findings

            @property
            def differences(self):
                return [f for f in self.findings if f.severity == "difference"]

        clean = Result([])
        differing = Result(
            [Finding(code="only_in_a", severity="difference", key="A1", message="x")]
        )
        unreadable = Result(
            [
                Finding(code="unparseable_amount", severity="difference", key="A1", message="x"),
                Finding(code="only_in_b", severity="difference", key="A2", message="y"),
            ]
        )
        self.assertEqual(exit_code_for(clean), EXIT_OK)
        self.assertEqual(exit_code_for(differing), EXIT_DIFFERENCES)
        self.assertEqual(exit_code_for(unreadable), EXIT_INPUT)


class EmptyCellVersusMissingColumn(unittest.TestCase):
    """An empty cell and a column that is not there are different facts."""

    def test_empty_cell_in_a_file_that_has_the_column_is_a_field_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,\n")
            code, out, _ = _run(
                [str(root / "L"), str(root / "R"), "--compare-all", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            codes = {finding["code"] for finding in payload["differences"]}
            self.assertEqual(codes, {"field_mismatch"})
            self.assertEqual(payload["differences"][0]["detail"]["column"], "ref")

    def test_every_file_that_lacks_the_column_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
            _write(root / "L" / "ACC-2.csv", "id,date,amount\nB1,2026-01-02,20\n")
            _write(root / "L" / "ACC-3.csv", "id,date,amount\nC1,2026-01-03,30\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount,ref\nA1,2026-01-01,10,r-1\n")
            _write(root / "R" / "ACC-2.csv", "id,date,amount,ref\nB1,2026-01-02,20,r-2\n")
            _write(root / "R" / "ACC-3.csv", "id,date,amount,ref\nC1,2026-01-03,30,r-3\n")
            code, out, _ = _run(
                [str(root / "L"), str(root / "R"), "--compare-all", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            findings = [f for f in payload["differences"] if f["code"] == "column_missing_in_file"]
            named = sorted(f["detail"]["file"].rsplit("/", 1)[-1] for f in findings)
            self.assertEqual(named, ["ACC-2.csv", "ACC-3.csv"])
            self.assertNotIn("field_mismatch", {f["code"] for f in payload["differences"]})


class ExplainEscaping(unittest.TestCase):
    def test_explain_key_output_is_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA\x07Z,2026-01-01,10\n")
            right = _write(root / "b.csv", "id,date,amount\nA\x07Z,2026-01-01,10\n")
            code, out, _ = _run([str(left), str(right), "--explain-key", "A\x07Z"])
            self.assertEqual(code, 0)
            self.assertNotIn("\x07", out)
            self.assertIn("\\x07", out)


class DateOffsets(unittest.TestCase):
    def test_impossible_offset_is_an_unreadable_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for offset in ("+9999", "+2500", "-2400"):
                left = _write(
                    root / "a.csv", "id,date,amount\nA1,2026-01-01T00:00:00%s,10\n" % offset
                )
                right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
                code, out, err = _run([str(left), str(right)])
                self.assertEqual(code, 3, offset)
                self.assertIn("unparseable_date", out)
                self.assertNotIn("Traceback", err)

    def test_impossible_offset_is_refused_on_the_numeric_path_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for offset in ("+2500", "-2400"):
                left = _write(
                    root / "a.csv",
                    "id,date,amount\nA1,01/02/2026 10:00:00 %s,10\n" % offset,
                )
                right = _write(root / "b.csv", "id,date,amount\nA1,02/01/2026,10\n")
                code, out, err = _run([str(left), str(right)])
                self.assertEqual(code, 3, offset)
                self.assertIn("unparseable_date", out)
                self.assertNotIn("Traceback", err)

    def test_real_offset_still_compares(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv", "id,date,amount\nA1,2026-01-01T09:00:00+07:00,10\n"
            )
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, out, _ = _run([str(left), str(right)])
            self.assertEqual(code, 0)
            self.assertIn("day_precision", out)


class InputFailures(unittest.TestCase):
    @unittest.skipIf(os.geteuid() == 0, "root can list any directory")
    def test_unlistable_directory_is_an_input_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blocked = root / "L"
            blocked.mkdir()
            _write(blocked / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,10\n")
            os.chmod(blocked, 0o000)
            try:
                code, _, err = _run([str(blocked), str(root / "R")])
            finally:
                os.chmod(blocked, 0o755)
            self.assertEqual(code, 3)
            self.assertIn("cannot be listed", err)


if __name__ == "__main__":
    unittest.main()
