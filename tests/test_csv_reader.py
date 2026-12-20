"""Tests for the tolerant CSV reader: BOM, delimiters, quoting, ragged rows."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ledgerdiff.csvio import read_table
from ledgerdiff.model import InputError

from ledgerdiff import csvio  # noqa: E402
from tests.support import TempDirTestCase, write_bytes, write_file


class CsvReaderTest(TempDirTestCase):
    def test_utf8_bom_header_is_clean(self) -> None:
        path = write_file(self.path(), "\ufeffid,amount,date\n1,10,2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.header, ["id", "amount", "date"])
        self.assertEqual(table.rows[0].values[0], "1")
        self.assertIn("bom", [repair.code for repair in table.file_repairs])

    def test_crlf_line_endings(self) -> None:
        path = write_file(self.path(), "id,amount\r\n1,10\r\n2,20\r\n")
        table = read_table(path)
        self.assertEqual([row.values for row in table.rows], [["1", "10"], ["2", "20"]])
        self.assertIn("crlf", [repair.code for repair in table.file_repairs])

    def test_bare_cr_line_endings(self) -> None:
        path = write_file(self.path(), "id,amount\r1,10\r2,20\r")
        table = read_table(path)
        self.assertEqual([row.values for row in table.rows], [["1", "10"], ["2", "20"]])
        self.assertIn("cr", [repair.code for repair in table.file_repairs])

    def test_blank_lines_skipped(self) -> None:
        path = write_file(self.path(), "id,amount\n\n1,10\n   \n2,20\n")
        table = read_table(path)
        self.assertEqual(len(table.rows), 2)
        self.assertIn("blank_line", [repair.code for repair in table.file_repairs])

    def test_semicolon_delimiter_detected(self) -> None:
        path = write_file(self.path(), "id;amount;date\n1;10;2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.delimiter, ";")
        self.assertEqual(table.header, ["id", "amount", "date"])

    def test_tab_delimiter_detected(self) -> None:
        path = write_file(self.path(), "id\tamount\tdate\n1\t10\t2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.delimiter, "\t")
        self.assertEqual(len(table.rows[0].values), 3)

    def test_pipe_delimiter_detected(self) -> None:
        path = write_file(self.path(), "id|amount|date\n1|10|2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.delimiter, "|")
        self.assertEqual(table.header, ["id", "amount", "date"])

    def test_mixed_delimiter_row_is_resplit(self) -> None:
        path = write_file(
            self.path(),
            "id;amount;date\n1;10;2026-01-01\n2,20,2026-01-02\n3;30;2026-01-03\n",
        )
        table = read_table(path)
        self.assertEqual(len(table.rows), 3)
        self.assertEqual(table.rows[1].values, ["2", "20", "2026-01-02"])
        codes = [repair.code for repair in table.rows[1].repairs]
        self.assertIn("row_delimiter_override", codes)

    def test_quoted_field_may_contain_the_delimiter(self) -> None:
        path = write_file(self.path(), 'id,amount,note\n1,"1,250.00","a, b"\n')
        table = read_table(path)
        self.assertEqual(table.rows[0].values, ["1", "1,250.00", "a, b"])

    def test_unterminated_quote_is_kept_as_data(self) -> None:
        path = write_file(self.path(), 'id,amount,date\n1,"10,2026-01-01\n')
        table = read_table(path)
        self.assertEqual(len(table.rows), 1)
        codes = [repair.code for repair in table.file_repairs]
        self.assertIn("unterminated_quote", codes)
        self.assertIn("10,2026-01-01", table.rows[0].values[1])

    def test_stray_quote_inside_unquoted_field(self) -> None:
        path = write_file(self.path(), 'id,amount,date\n1,1"0,2026-01-01\n')
        table = read_table(path)
        self.assertEqual(table.rows[0].values[1], '1"0')
        codes = [repair.code for repair in table.file_repairs]
        self.assertIn("stray_quote", codes)

    def test_text_after_closing_quote_is_kept(self) -> None:
        path = write_file(self.path(), 'id,amount,date\n1,"10"x,2026-01-01\n')
        table = read_table(path)
        self.assertEqual(table.rows[0].values[1], "10x")
        codes = [repair.code for repair in table.file_repairs]
        self.assertIn("text_after_quote", codes)

    def test_embedded_newline_inside_quotes(self) -> None:
        path = write_file(self.path(), 'id,amount,note,date\n1,10,"multi\nline",2026-01-01\n')
        table = read_table(path)
        self.assertEqual(len(table.rows), 1)
        self.assertEqual(table.rows[0].values[2], "multi\nline")
        self.assertIn("embedded_newline", [repair.code for repair in table.file_repairs])

    def test_short_row_is_padded(self) -> None:
        path = write_file(self.path(), "id,amount,date\n1,10\n")
        table = read_table(path)
        self.assertEqual(table.rows[0].values, ["1", "10", ""])
        self.assertIn("short_row", [repair.code for repair in table.rows[0].repairs])

    def test_long_row_is_truncated(self) -> None:
        path = write_file(self.path(), "id,amount,date\n1,10,2026-01-01,extra,more\n")
        table = read_table(path)
        self.assertEqual(table.rows[0].values, ["1", "10", "2026-01-01"])
        self.assertIn("long_row", [repair.code for repair in table.rows[0].repairs])

    def test_duplicate_header_is_renamed(self) -> None:
        path = write_file(self.path(), "id,amount,amount,date\n1,10,11,2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.header, ["id", "amount", "amount_2", "date"])
        self.assertIn("duplicate_header", [repair.code for repair in table.file_repairs])

    def test_unnamed_column_is_named(self) -> None:
        path = write_file(self.path(), "id,,date\n1,10,2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.header, ["id", "column_2", "date"])

    def test_nul_byte_is_removed(self) -> None:
        path = write_file(self.path(), "id,amount,date\n1,1\x000,2026-01-01\n")
        table = read_table(path)
        self.assertEqual(table.rows[0].values[1], "10")
        self.assertIn("nul_byte", [repair.code for repair in table.file_repairs])

    def test_cp1252_file_is_decoded(self) -> None:
        path = write_bytes(self.path(), b"id,note\n1,caf\xe9\n")
        table = read_table(path)
        self.assertEqual(table.rows[0].values[1], "caf\u00e9")
        self.assertEqual(table.encoding, "cp1252")

    def test_empty_file_is_an_input_error(self) -> None:
        path = write_bytes(self.path(), b"")
        with self.assertRaises(InputError):
            read_table(path)

    def test_whitespace_only_file_is_an_input_error(self) -> None:
        path = write_file(self.path(), "\n\n   \n")
        with self.assertRaises(InputError):
            read_table(path)

    def test_header_without_rows_is_a_table_with_no_rows(self) -> None:
        path = write_file(self.path(), "id,amount,date\n")
        table = read_table(path)
        self.assertEqual(table.header, ["id", "amount", "date"])
        self.assertEqual(table.rows, [])

    def test_missing_file_is_an_input_error(self) -> None:
        with self.assertRaises(InputError):
            read_table(str(self.dir / "nope.csv"))

    def test_directory_is_an_input_error(self) -> None:
        with self.assertRaises(InputError):
            read_table(str(self.dir))

    def test_bom_crlf_semicolon_together(self) -> None:
        path = write_file(self.path(), "\ufeffid;amount;date\r\n1;10;2026-01-01\r\n")
        table = read_table(path)
        self.assertEqual(table.header, ["id", "amount", "date"])
        self.assertEqual(table.delimiter, ";")
        self.assertEqual(table.rows[0].values, ["1", "10", "2026-01-01"])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

class TerminatorsAcrossChunks(TempDirTestCase):
    """A CRLF split between two reads is one terminator, not two.

    The scanner used to decide what a carriage return meant from the text it
    had at that moment, so a CR at the end of one chunk was counted as a bare
    CR and the LF at the start of the next began a new line. Line numbers moved
    by one and a quoted field that held a CRLF gained a second line break. The
    reads here are eight bytes long, which puts a boundary inside the first
    terminator and inside the one in the quoted value.
    """

    def test_a_crlf_split_across_reads_counts_once(self) -> None:
        text = 'id,note\r\nA1,"one\r\ntwo"\r\nA2,plain\r\n'
        path = write_file(self.path("split.csv"), text)
        with mock.patch.object(csvio, "PROBE_BYTES", 8), mock.patch.object(
            csvio, "CHUNK_BYTES", 8
        ):
            table = csvio.read_table(path)
        self.assertEqual(table.header, ["id", "note"])
        self.assertEqual([row.line for row in table.rows], [2, 4])
        self.assertEqual(table.rows[0].values, ["A1", "one\ntwo"])
        self.assertEqual(table.rows[1].values, ["A2", "plain"])
        codes = {repair.code: repair for repair in table.file_repairs}
        self.assertIn("crlf", codes)
        self.assertNotIn("cr", codes, "a split CRLF must not be read as a bare CR")
        self.assertIn("4 line ending(s) used CRLF", codes["crlf"].message)


class TheEncodingIsDecidedOverTheWholeFile(unittest.TestCase):
    """A byte that arrives late is still this file's byte.

    The encoding used to be decided from the first 256 KiB, so a file whose head
    was valid UTF-8 and whose tail was not exited 3 instead of taking the cp1252
    fallback the README promises.
    """

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "late.csv"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write(self, tail: bytes) -> None:
        head = "id,amount,date,note\n" + "".join(
            "K%d,1,2026-01-01,%s\n" % (index, "x" * 50) for index in range(8000)
        )
        self.path.write_bytes(head.encode("utf-8") + tail)

    def test_a_byte_past_the_probe_still_takes_the_fallback(self) -> None:
        self._write("K9,1,2026-01-01,caf\u00e9\n".encode("cp1252"))
        self.assertGreater(self.path.stat().st_size, 256 * 1024, "the probe window must be passed")
        table = read_table(str(self.path))
        self.assertEqual(table.encoding, "cp1252")
        self.assertIn("encoding_cp1252", [repair.code for repair in table.file_repairs])
        self.assertEqual(len(table.rows), 8001)

    def test_a_file_valid_throughout_is_still_utf8(self) -> None:
        self._write("K9,1,2026-01-01,caf\u00e9\n".encode("utf-8"))
        table = read_table(str(self.path))
        self.assertEqual(table.encoding, "utf-8")
        self.assertEqual(table.file_repairs, [])
