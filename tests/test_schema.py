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


if __name__ == "__main__":
    unittest.main()
