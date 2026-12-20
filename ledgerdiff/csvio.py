"""Tolerant CSV reading.

The reader is deliberately forgiving, because real ledgers exported by real
systems are messy.  Every adjustment it makes is recorded as a
:class:`~ledgerdiff.model.Repair` so the reconciliation report can explain it.

Handled here: UTF-8 BOM, semicolon/tab/pipe delimited files, a single row
written with a different delimiter than the rest of the file, broken quoting,
blank lines, CRLF and bare CR line endings, NUL bytes, ragged rows (missing or
extra columns), duplicate header names and header whitespace.
"""

from __future__ import annotations

import codecs
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .model import InputError, RawRow, Repair, Table, normalize_header

CANDIDATE_DELIMITERS: Tuple[str, ...] = (",", ";", "\t", "|")
_DELIMITER_NAMES = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}


def delimiter_name(delimiter: str) -> str:
    """Human readable name for a delimiter, used in reports."""

    return _DELIMITER_NAMES.get(delimiter, repr(delimiter))


def _decode(raw: bytes, path: str) -> Tuple[str, str, List[Repair]]:
    """Decode file bytes, recording how the text was recovered."""

    repairs: List[Repair] = []
    had_bom = raw.startswith(codecs.BOM_UTF8)
    try:
        text = raw.decode("utf-8-sig")
        encoding = "utf-8"
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1252")
            encoding = "cp1252"
            repairs.append(
                Repair("encoding_cp1252", "file is not valid UTF-8; decoded as cp1252")
            )
        except UnicodeDecodeError:  # pragma: no cover - cp1252 maps every byte
            text = raw.decode("utf-8", "replace")
            encoding = "utf-8"
            repairs.append(
                Repair("encoding_replaced", "invalid byte sequences were replaced")
            )
    if had_bom:
        repairs.append(Repair("bom", "stripped a UTF-8 byte order mark"))
    text = text.replace("\ufeff", "")
    return text, encoding, repairs


def _count_outside_quotes(line: str, delimiter: str) -> int:
    count = 0
    in_quotes = False
    index = 0
    length = len(line)
    while index < length:
        char = line[index]
        if char == '"':
            if in_quotes and index + 1 < length and line[index + 1] == '"':
                index += 2
                continue
            in_quotes = not in_quotes
        elif char == delimiter and not in_quotes:
            count += 1
        index += 1
    return count


def detect_delimiter(text: str) -> Tuple[str, bool]:
    """Pick the delimiter that splits the file most consistently.

    Returns the delimiter and whether more than one candidate splits the file
    into a usable table (which the caller reports as a mixed-delimiter file).
    """

    lines = [line for line in text.splitlines() if line.strip()][:60]
    if not lines:
        return ",", False
    scores: Dict[str, Tuple[float, int]] = {}
    for delimiter in CANDIDATE_DELIMITERS:
        counts = [_count_outside_quotes(line, delimiter) for line in lines]
        modal_count, modal_hits = Counter(counts).most_common(1)[0]
        if modal_count == 0:
            continue
        scores[delimiter] = (modal_hits / len(counts), modal_count)
    if not scores:
        return ",", False
    best = max(scores.items(), key=lambda item: (item[1][0], item[1][1]))
    usable = [d for d, score in scores.items() if score[0] >= 0.6 and score[1] >= 2]
    mixed = len(usable) > 1
    return best[0], mixed


class _Scanner:
    """Character level CSV scanner that repairs quoting instead of failing."""

    def __init__(
        self,
        text: str,
        delimiter: str,
        max_rows: Optional[int] = None,
        max_field_bytes: Optional[int] = None,
        path: str = "",
    ) -> None:
        self.text = text
        self.delimiter = delimiter
        self.max_rows = max_rows
        self.max_field_bytes = max_field_bytes
        self.path = path
        self.index = 0
        self.length = len(text)
        self.line_number = 1
        self.row_start = 1
        self.fields: List[str] = []
        self.buffer: List[str] = []
        self.in_quotes = False
        self.field_started = False
        self.quote_closed = False
        self.rows: List[Tuple[int, List[str]]] = []
        # When a sink is set, data rows go to it instead of being kept, so a
        # file can be walked without holding it. The header is still kept here.
        self.sink = None
        self.rows_seen = 0
        self.repairs: List[Repair] = []
        self.crlf = 0
        self.cr_only = 0
        self.blank = 0
        self.embedded_newlines = 0
        self.nul = 0

    def run(self) -> "_Scanner":
        self._scan()
        return self._finish()

    def feed(self, chunk: str) -> None:
        """Append a decoded chunk and scan everything available.

        The consumed prefix is dropped, so the text held at any moment is the
        unread part of the current row plus the chunk being scanned, not the
        whole file.
        """

        if self.index:
            self.text = self.text[self.index :]
            self.index = 0
            self.length = len(self.text)
        if chunk:
            self.text += chunk
            self.length = len(self.text)
        self._scan()

    def _scan(self) -> None:
        while self.index < self.length:
            self._step()

    def _finish(self) -> "_Scanner":
        if self.in_quotes:
            self.repairs.append(
                Repair(
                    "unterminated_quote",
                    "a quoted field never closed before the end of the file; "
                    "its text was kept as data",
                    self.row_start,
                )
            )
        if self.fields or self.buffer or self.field_started:
            self._end_row(force=True)
        return self

    def _end_field(self) -> None:
        value = "".join(self.buffer)
        if (
            self.max_field_bytes is not None
            and len(value.encode("utf-8", "ignore")) > self.max_field_bytes
        ):
            raise InputError(
                "%s: a field on line %d is above the %d byte field limit"
                % (self.path, self.row_start, self.max_field_bytes)
            )
        self.fields.append(value)
        self.buffer = []
        self.field_started = False
        self.quote_closed = False

    def _end_row(self, force: bool = False) -> None:
        if not force and not self.fields and not self.buffer and not self.field_started:
            return
        self._end_field()
        if len(self.fields) == 1 and self.fields[0].strip() == "":
            self.blank += 1
        else:
            self.rows_seen += 1
            if self.sink is not None and self.rows_seen > 1:
                self.sink(self.row_start, self.fields)
            else:
                self.rows.append((self.row_start, self.fields))
            if self.max_rows is not None and self.rows_seen - 1 > self.max_rows:
                raise InputError(
                    "%s: more than %d data rows; raise it with --max-rows"
                    % (self.path, self.max_rows)
                )
        self.fields = []

    def _step(self) -> None:
        char = self.text[self.index]
        if self.in_quotes:
            if char == '"':
                if self.index + 1 < self.length and self.text[self.index + 1] == '"':
                    self.buffer.append('"')
                    self.index += 2
                    return
                self.in_quotes = False
                self.quote_closed = True
                self.index += 1
                return
            if char in "\r\n":
                if char == "\r":
                    if self.index + 1 < self.length and self.text[self.index + 1] == "\n":
                        self.crlf += 1
                        self.index += 2
                    else:
                        self.cr_only += 1
                        self.index += 1
                else:
                    self.index += 1
                self.buffer.append("\n")
                self.line_number += 1
                self.embedded_newlines += 1
                return
            if char == "\x00":
                self.nul += 1
                self.index += 1
                return
            self.buffer.append(char)
            self.index += 1
            return

        if char == '"':
            if not self.field_started and not self.buffer:
                self.in_quotes = True
                self.field_started = True
                self.index += 1
                return
            if self.quote_closed:
                self.repairs.append(
                    Repair(
                        "text_after_quote",
                        "characters after a closing quote were kept as data",
                        self.line_number,
                    )
                )
                self.buffer.append(char)
                self.quote_closed = False
                self.index += 1
                return
            self.repairs.append(
                Repair(
                    "stray_quote",
                    "a quote inside an unquoted field was kept as data",
                    self.line_number,
                )
            )
            self.buffer.append(char)
            self.field_started = True
            self.index += 1
            return

        if char == self.delimiter:
            self._end_field()
            self.index += 1
            return

        if char in "\r\n":
            if char == "\r":
                if self.index + 1 < self.length and self.text[self.index + 1] == "\n":
                    self.crlf += 1
                    self.index += 2
                else:
                    self.cr_only += 1
                    self.index += 1
            else:
                self.index += 1
            self._end_row()
            self.line_number += 1
            self.row_start = self.line_number
            return

        if char == "\x00":
            self.nul += 1
            self.index += 1
            return

        if self.quote_closed:
            self.repairs.append(
                Repair(
                    "text_after_quote",
                    "characters after a closing quote were kept as data",
                    self.line_number,
                )
            )
            self.quote_closed = False

        self.buffer.append(char)
        self.field_started = True
        self.index += 1


def _normalise_header(cells: Sequence[str]) -> Tuple[List[str], List[Repair]]:
    repairs: List[Repair] = []
    names: List[str] = []
    seen: Dict[str, int] = {}
    for position, cell in enumerate(cells, start=1):
        name = " ".join(cell.replace("\ufeff", "").split())
        if not name:
            name = "column_%d" % position
            repairs.append(
                Repair("empty_header", "an unnamed column became %r" % name)
            )
        key = normalize_header(name)
        if key in seen:
            seen[key] += 1
            new_name = "%s_%d" % (name, seen[key])
            repairs.append(
                Repair(
                    "duplicate_header",
                    "column name %r appeared again and became %r" % (name, new_name),
                )
            )
            name = new_name
        else:
            seen[key] = 1
        names.append(name)
    return names, repairs


def _resplit_mixed_row(
    row: RawRow, width: int, delimiter: str
) -> Optional[Tuple[List[str], Repair]]:
    """Re-split a row that used a different delimiter than the file."""

    if len(row.values) != 1 or width < 2:
        return None
    cell = row.values[0]
    for other in CANDIDATE_DELIMITERS:
        if other == delimiter or other not in cell:
            continue
        parts = cell.split(other)
        if len(parts) >= width - 1:
            return parts, Repair(
                "row_delimiter_override",
                "row used a %s instead of a %s; split on the %s"
                % (delimiter_name(other), delimiter_name(delimiter), delimiter_name(other)),
                row.line,
            )
    return None


PROBE_BYTES = 256 * 1024
CHUNK_BYTES = 1024 * 1024
MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 1000000
MAX_FIELD_BYTES = 1024 * 1024


def _repaired_row(
    line: int, values: List[str], width: int, detected: str
) -> Tuple[List[str], List[Repair]]:
    """Apply the per-row repairs that both readers share.

    A row can be split by the wrong delimiter, short of the header width, or
    longer than it. The repairs are what the report counts, so the streaming
    reader has to apply exactly the same ones as :func:`read_table`.
    """

    repairs: List[Repair] = []
    row = RawRow(line=line, values=list(values), repairs=repairs)
    resplit = _resplit_mixed_row(row, width, detected)
    if resplit is not None:
        values, repair = resplit
        row.values = list(values)
        repairs.append(repair)
    if len(row.values) < width:
        row.values = row.values + [""] * (width - len(row.values))
        repairs.append(
            Repair(
                "short_row",
                "%d column(s) missing; padded with empty values"
                % (width - len(row.values)),
                line,
            )
        )
    elif len(row.values) > width:
        repairs.append(
            Repair(
                "long_row",
                "%d extra column(s) beyond the header were ignored"
                % (len(row.values) - width),
                line,
            )
        )
        row.values = row.values[:width]
    return row.values, repairs


def scan_rows(
    path: str,
    on_row,
    on_header=None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    max_bytes: int = MAX_BYTES,
    max_rows: int = MAX_ROWS,
    max_field_bytes: int = MAX_FIELD_BYTES,
) -> Tuple[List[str], str, str, List[Repair]]:
    """Walk one ledger file, handing each data row to ``on_row``.

    The same scanner, repairs, limits and encoding detection as :func:`read_table`,
    but the rows are not kept: each data row is passed to the callback as
    ``(line, values, repairs)``, already repaired the way :func:`read_table`
    repairs it, and then dropped. That is what lets the account partition walk a
    file without holding it.

    Returns the header cells, the delimiter, the encoding and the file repairs.
    """

    file_path = Path(path)
    if not file_path.exists():
        raise InputError("%s: no such file" % path)
    if file_path.is_dir():
        raise InputError("%s: is a directory, not a ledger file" % path)
    if not file_path.is_file():
        raise InputError("%s: is not a regular file" % path)
    try:
        size = file_path.stat().st_size
    except OSError as error:
        raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
    if size > max_bytes:
        raise InputError(
            "%s: %d bytes is above the %d byte limit; raise it with --max-bytes"
            % (path, size, max_bytes)
        )
    if size == 0:
        raise InputError("%s: file is empty" % path)

    file_repairs: List[Repair] = []
    try:
        handle = file_path.open("rb")
    except OSError as error:
        raise InputError("%s: cannot be read (%s)" % (path, error.strerror))

    with handle:
        try:
            first = handle.read(PROBE_BYTES)
        except OSError as error:
            raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
        if not first.strip():
            raise InputError("%s: file is empty" % path)

        if encoding:
            try:
                decoder = codecs.getincrementaldecoder(encoding)()
                text = decoder.decode(first)
            except (LookupError, UnicodeDecodeError) as error:
                raise InputError("%s: cannot decode as %s (%s)" % (path, encoding, error))
            used_encoding = encoding
        else:
            try:
                decoder = codecs.getincrementaldecoder("utf-8-sig")()
                text = decoder.decode(first)
                used_encoding = "utf-8"
                if first.startswith(codecs.BOM_UTF8):
                    file_repairs.append(Repair("bom", "stripped a UTF-8 byte order mark"))
            except UnicodeDecodeError:
                try:
                    decoder = codecs.getincrementaldecoder("cp1252")()
                    text = decoder.decode(first)
                    used_encoding = "cp1252"
                    file_repairs.append(
                        Repair("encoding_cp1252", "file is not valid UTF-8; decoded as cp1252")
                    )
                except UnicodeDecodeError:
                    decoder = codecs.getincrementaldecoder("utf-8")("replace")
                    text = decoder.decode(first)
                    used_encoding = "utf-8"
                    file_repairs.append(
                        Repair("encoding_replaced", "invalid byte sequences were replaced")
                    )
        text = text.replace("\ufeff", "")

        detected = delimiter
        mixed = False
        if detected is None:
            detected, mixed = detect_delimiter(text)
        if mixed:
            file_repairs.append(
                Repair(
                    "mixed_delimiters",
                    "more than one delimiter splits this file consistently; "
                    "read it as %s delimited" % delimiter_name(detected),
                )
            )

        scanner = _Scanner(
            "",
            detected,
            max_rows=max_rows,
            max_field_bytes=max_field_bytes,
            path=path,
        )
        def _sink(line, values):
            if state["header"] is None:
                state["header"] = _normalise_header(scanner.rows[0][1])[0]
                if on_header is not None:
                    on_header(state["header"])
            repaired, repairs = _repaired_row(line, values, len(state["header"]), detected)
            on_row(line, repaired, repairs)

        state = {"header": None}
        scanner.sink = _sink
        scanner.feed(text)
        total = len(first)
        while True:
            try:
                chunk = handle.read(CHUNK_BYTES)
            except OSError as error:
                raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise InputError(
                    "%s: more than the %d byte limit; raise it with --max-bytes"
                    % (path, max_bytes)
                )
            try:
                scanner.feed(decoder.decode(chunk))
            except UnicodeDecodeError as error:
                raise InputError(
                    "%s: bytes near offset %d are not valid %s (%s)"
                    % (path, total - len(chunk) + error.start, used_encoding, error.reason)
                )
        try:
            scanner.feed(decoder.decode(b"", True))
        except UnicodeDecodeError as error:
            raise InputError(
                "%s: the file ends inside a %s character (%s)"
                % (path, used_encoding, error.reason)
            )

    scanner._finish()
    if scanner.crlf:
        file_repairs.append(Repair("crlf", "%d line ending(s) used CRLF" % scanner.crlf))
    if scanner.cr_only:
        file_repairs.append(Repair("cr", "%d line ending(s) used a bare CR" % scanner.cr_only))
    if scanner.blank:
        file_repairs.append(Repair("blank_line", "%d blank line(s) skipped" % scanner.blank))
    if scanner.embedded_newlines:
        file_repairs.append(
            Repair(
                "embedded_newline",
                "%d line break(s) inside quoted fields were kept in the value"
                % scanner.embedded_newlines,
            )
        )
    if scanner.nul:
        file_repairs.append(Repair("nul_byte", "%d NUL byte(s) removed" % scanner.nul))
    file_repairs.extend(scanner.repairs)

    if not scanner.rows:
        raise InputError("%s: no rows found after removing blank lines" % path)
    header_cells, header_repairs = _normalise_header(scanner.rows[0][1])
    file_repairs.extend(header_repairs)
    return header_cells, detected, used_encoding, file_repairs


def read_table(
    path: str,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    max_bytes: int = MAX_BYTES,
    max_rows: int = MAX_ROWS,
    max_field_bytes: int = MAX_FIELD_BYTES,
) -> Table:
    """Read one ledger file, repairing what can be repaired.

    The file is decoded and scanned in chunks, so the text held at any moment is
    one chunk plus the part of the current row still being read, not the whole
    file. The delimiter and the encoding are decided from the first chunk, and
    the row and field limits are enforced while scanning.
    """

    file_path = Path(path)
    if not file_path.exists():
        raise InputError("%s: no such file" % path)
    if file_path.is_dir():
        raise InputError("%s: is a directory, not a ledger file" % path)
    if not file_path.is_file():
        raise InputError("%s: is not a regular file" % path)
    try:
        size = file_path.stat().st_size
    except OSError as error:
        raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
    if size > max_bytes:
        raise InputError(
            "%s: %d bytes is above the %d byte limit; raise it with --max-bytes"
            % (path, size, max_bytes)
        )
    if size == 0:
        raise InputError("%s: file is empty" % path)

    file_repairs: List[Repair] = []
    try:
        handle = file_path.open("rb")
    except OSError as error:
        raise InputError("%s: cannot be read (%s)" % (path, error.strerror))

    with handle:
        try:
            first = handle.read(PROBE_BYTES)
        except OSError as error:
            raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
        if not first.strip():
            raise InputError("%s: file is empty" % path)

        if encoding:
            try:
                decoder = codecs.getincrementaldecoder(encoding)()
                text = decoder.decode(first)
            except (LookupError, UnicodeDecodeError) as error:
                raise InputError("%s: cannot decode as %s (%s)" % (path, encoding, error))
            used_encoding = encoding
        else:
            try:
                decoder = codecs.getincrementaldecoder("utf-8-sig")()
                text = decoder.decode(first)
                used_encoding = "utf-8"
                if first.startswith(codecs.BOM_UTF8):
                    file_repairs.append(Repair("bom", "stripped a UTF-8 byte order mark"))
            except UnicodeDecodeError:
                try:
                    decoder = codecs.getincrementaldecoder("cp1252")()
                    text = decoder.decode(first)
                    used_encoding = "cp1252"
                    file_repairs.append(
                        Repair("encoding_cp1252", "file is not valid UTF-8; decoded as cp1252")
                    )
                except UnicodeDecodeError:
                    decoder = codecs.getincrementaldecoder("utf-8")("replace")
                    text = decoder.decode(first)
                    used_encoding = "utf-8"
                    file_repairs.append(
                        Repair("encoding_replaced", "invalid byte sequences were replaced")
                    )
        text = text.replace("\ufeff", "")

        detected = delimiter
        mixed = False
        if detected is None:
            detected, mixed = detect_delimiter(text)
        if mixed:
            file_repairs.append(
                Repair(
                    "mixed_delimiters",
                    "more than one delimiter splits this file consistently; "
                    "read it as %s delimited" % delimiter_name(detected),
                )
            )

        scanner = _Scanner(
            "",
            detected,
            max_rows=max_rows,
            max_field_bytes=max_field_bytes,
            path=path,
        )
        scanner.feed(text)
        total = len(first)
        while True:
            try:
                chunk = handle.read(CHUNK_BYTES)
            except OSError as error:
                raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise InputError(
                    "%s: more than the %d byte limit; raise it with --max-bytes"
                    % (path, max_bytes)
                )
            try:
                scanner.feed(decoder.decode(chunk))
            except UnicodeDecodeError as error:
                raise InputError(
                    "%s: bytes near offset %d are not valid %s (%s)"
                    % (path, total - len(chunk) + error.start, used_encoding, error.reason)
                )
        try:
            scanner.feed(decoder.decode(b"", True))
        except UnicodeDecodeError as error:
            raise InputError(
                "%s: the file ends inside a %s character (%s)"
                % (path, used_encoding, error.reason)
            )

    scanner._finish()
    if scanner.crlf:
        file_repairs.append(
            Repair("crlf", "%d line ending(s) used CRLF" % scanner.crlf)
        )
    if scanner.cr_only:
        file_repairs.append(
            Repair("cr", "%d line ending(s) used a bare CR" % scanner.cr_only)
        )
    if scanner.blank:
        file_repairs.append(
            Repair("blank_line", "%d blank line(s) skipped" % scanner.blank)
        )
    if scanner.embedded_newlines:
        file_repairs.append(
            Repair(
                "embedded_newline",
                "%d line break(s) inside quoted fields were kept in the value"
                % scanner.embedded_newlines,
            )
        )
    if scanner.nul:
        file_repairs.append(
            Repair("nul_byte", "%d NUL byte(s) removed" % scanner.nul)
        )
    file_repairs.extend(scanner.repairs)

    if not scanner.rows:
        raise InputError("%s: no rows found after removing blank lines" % path)

    header_cells, header_repairs = _normalise_header(scanner.rows[0][1])
    file_repairs.extend(header_repairs)
    width = len(header_cells)

    rows: List[RawRow] = []
    for line, values in scanner.rows[1:]:
        repaired, row_repairs = _repaired_row(line, values, width, detected)
        rows.append(RawRow(line=line, values=repaired, repairs=row_repairs))

    if not rows:
        raise InputError("%s: header found but no data rows" % path)

    return Table(
        path=path,
        header=header_cells,
        rows=rows,
        delimiter=detected,
        encoding=used_encoding,
        file_repairs=file_repairs,
    )
