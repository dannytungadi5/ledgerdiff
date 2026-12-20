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
        self.finished = False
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
            if not self._step():
                # A carriage return at the very end of the text may be the
                # first half of a CRLF whose second half is in the next chunk.
                # Nothing is decided about it until that chunk arrives, so a
                # terminator split across two reads counts once and keeps the
                # line numbers and the quoted values right.
                return

    def _finish(self) -> "_Scanner":
        # Nothing more is coming, so a carriage return left at the end is a bare
        # one rather than half of a pair.
        self.finished = True
        self._scan()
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

    def _terminator(self) -> bool:
        """Consume the line terminator at the cursor.

        Returns False when the cursor holds a carriage return with nothing after
        it yet and the file is not finished: the decision waits for the next
        chunk instead of guessing that it is a bare CR.
        """

        char = self.text[self.index]
        if char == "\r":
            if self.index + 1 >= self.length and not self.finished:
                return False
            if self.index + 1 < self.length and self.text[self.index + 1] == "\n":
                self.crlf += 1
                self.index += 2
                return True
            self.cr_only += 1
            self.index += 1
            return True
        self.index += 1
        return True

    def _step(self) -> bool:
        char = self.text[self.index]
        if self.in_quotes:
            if char == '"':
                if self.index + 1 < self.length and self.text[self.index + 1] == '"':
                    self.buffer.append('"')
                    self.index += 2
                    return True
                self.in_quotes = False
                self.quote_closed = True
                self.index += 1
                return True
            if char in "\r\n":
                if not self._terminator():
                    return False
                self.buffer.append("\n")
                self.line_number += 1
                self.embedded_newlines += 1
                return True
            if char == "\x00":
                self.nul += 1
                self.index += 1
                return True
            self.buffer.append(char)
            self.index += 1
            return True

        if char == '"':
            if not self.field_started and not self.buffer:
                self.in_quotes = True
                self.field_started = True
                self.index += 1
                return True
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
                return True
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
            return True

        if char == self.delimiter:
            self._end_field()
            self.index += 1
            return True

        if char in "\r\n":
            if not self._terminator():
                return False
            self._end_row()
            self.line_number += 1
            self.row_start = self.line_number
            return True

        if char == "\x00":
            self.nul += 1
            self.index += 1
            return True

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
        return True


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


def _decide_encoding(path: str, max_bytes: int) -> Tuple[str, bool]:
    """Which encoding the whole file decodes in, decided before any of it is parsed.

    The head of a file is not evidence about its tail. A file whose first
    quarter megabyte is valid UTF-8 and whose later bytes are not used to be
    refused with exit 3, which is not the fallback this tool documents. The
    file is decoded once from end to end for each candidate, and the first one
    that holds for every byte wins. The pass stops at the byte limit, because a
    file over the limit is refused by the reader a moment later anyway.

    Returns the encoding and whether the bytes are replaced rather than decoded.
    """

    for candidate in ("utf-8-sig", "cp1252"):
        decoder = codecs.getincrementaldecoder(candidate)()
        read = 0
        try:
            with open(path, "rb") as handle:
                while True:
                    chunk = handle.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    read += len(chunk)
                    decoder.decode(chunk)
                    if read > max_bytes:
                        return "utf-8-sig", False
                decoder.decode(b"", True)
            return candidate, False
        except UnicodeDecodeError:
            continue
        except OSError as error:
            raise InputError("%s: cannot be read (%s)" % (path, error.strerror))
    return "utf-8-sig", True


def _walk(
    path: str,
    on_row,
    on_header=None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
    max_bytes: int = MAX_BYTES,
    max_rows: int = MAX_ROWS,
    max_field_bytes: int = MAX_FIELD_BYTES,
) -> Tuple[List[str], str, str, List[Repair]]:
    """Walk one ledger file once, repairing rows the way every reader expects.

    This is the one opener: :func:`read_table`, :func:`scan_rows` and
    :func:`read_header` all come through here, so a limit, a repair or an
    encoding decision cannot drift between them. ``on_row(line, values,
    repairs)`` receives each data row after the header and may drop it;
    ``on_header(header)`` is called once, before the first row, and may raise to
    stop the walk.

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
            # Decided over the whole file, not over this first chunk: a byte
            # that only arrives later is still this file's byte.
            decided, replace = _decide_encoding(path, max_bytes)
            if replace:
                decoder = codecs.getincrementaldecoder("utf-8")("replace")
                text = decoder.decode(first)
                used_encoding = "utf-8"
                file_repairs.append(
                    Repair("encoding_replaced", "invalid byte sequences were replaced")
                )
            else:
                decoder = codecs.getincrementaldecoder(decided)()
                text = decoder.decode(first)
                used_encoding = "utf-8" if decided.startswith("utf-8") else decided
                if decided.startswith("utf-8") and first.startswith(codecs.BOM_UTF8):
                    file_repairs.append(Repair("bom", "stripped a UTF-8 byte order mark"))
                if decided == "cp1252":
                    file_repairs.append(
                        Repair("encoding_cp1252", "file is not valid UTF-8; decoded as cp1252")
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
        state = {"header": None, "header_repairs": []}

        def _sink(line, values):
            # The header is parsed once, here, and the same cells are used for
            # the width of every row and for the header repairs, so the header
            # is not normalised a second time at the end of the walk.
            if state["header"] is None:
                header_cells, header_repairs = _normalise_header(scanner.rows[0][1])
                state["header"] = header_cells
                state["header_repairs"] = header_repairs
                if on_header is not None:
                    on_header(header_cells)
            repaired, repairs = _repaired_row(line, values, len(state["header"]), detected)
            on_row(line, repaired, repairs)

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
    if state["header"] is None:
        # A file with a header and no data rows: the sink never ran, so the
        # header is parsed here, once.
        header_cells, header_repairs = _normalise_header(scanner.rows[0][1])
        state["header"] = header_cells
        state["header_repairs"] = header_repairs
        if on_header is not None:
            on_header(header_cells)
    file_repairs.extend(state["header_repairs"])
    return state["header"], detected, used_encoding, file_repairs


class _HeaderOnly(Exception):
    """Stop a walk once the header has been handed over."""

    def __init__(self, header: List[str]) -> None:
        super().__init__("header read")
        self.header = header


def read_header(path: str, **read_options) -> List[str]:
    """The header cells of one file, without keeping or reading its rows.

    Same opener, same limits and same repairs as :func:`read_table`, stopped at
    the first row. A caller that has to know whether a column exists before it
    starts work does not have to read the file twice to find out.
    """

    def stop(header: List[str]) -> None:
        raise _HeaderOnly(header)

    try:
        header, _delimiter, _encoding, _repairs = _walk(
            path, lambda line, values, repairs: None, on_header=stop, **read_options
        )
    except _HeaderOnly as signal:
        return signal.header
    return header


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

    return _walk(
        path,
        on_row,
        on_header=on_header,
        delimiter=delimiter,
        encoding=encoding,
        max_bytes=max_bytes,
        max_rows=max_rows,
        max_field_bytes=max_field_bytes,
    )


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

    rows: List[RawRow] = []

    def collect(line: int, values: List[str], repairs: List[Repair]) -> None:
        rows.append(RawRow(line=line, values=values, repairs=repairs))

    header_cells, detected, used_encoding, file_repairs = _walk(
        path,
        collect,
        delimiter=delimiter,
        encoding=encoding,
        max_bytes=max_bytes,
        max_rows=max_rows,
        max_field_bytes=max_field_bytes,
    )
    return Table(
        path=path,
        header=header_cells,
        rows=rows,
        delimiter=detected,
        encoding=used_encoding,
        file_repairs=file_repairs,
    )
