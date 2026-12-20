"""Whether this machine can hold the pair before the work starts.

Both paths cost memory in proportion to the work they do, and the work is rows
as much as bytes: a ledger of very short rows costs far more than its size
suggests, and a ledger of long rows costs more per byte than per row. The
estimate is therefore a sum of three measured terms, the rows parsed, the bytes
read and the cells held, plus the floor every run pays for the interpreter.

Every peak below is one run of the tool on this machine, measured in a child
process of its own, and every line says which build it belongs to. The two sets
are not interchangeable: the first was measured before findings and decisions
moved to disk, and the second is the build that ships. A figure from the first
set is history and is labelled as such; the constants are fitted to the second.

Every row count is rows in one of the two files, so 200,000 means 400,000 rows
read in all. The input column says which files its figure covers: "both" is the
two files added together, "a side" is one file. Sizes are decimal megabytes,
10^6 bytes; the peaks are MiB, 2^20 bytes. A dash means that path was not run
for that shape; the single-account shapes were measured whole-file only, until
the partitioned path was measured on them for the largest-account cell term, in
the third table below.

Measured before findings and decisions moved to disk. These are the peaks the
earlier constants were fitted to, and they are not what this build reaches:

    shape (rows per side)                      input bytes          whole-file peak   partitioned peak
    16-byte rows, 60,000                       2.5 MB both             322.8 MiB                 -
    16-byte rows, 200,000                      8.4 MB both           1,042.3 MiB                 -
    16-byte rows, 40 accounts, 200,000         8.4 MB both           1,066.6 MiB         759.1 MiB
    28-byte rows, one account, 100,000         5.6 MB both             542.1 MiB                 -
    28-byte rows, 40 accounts, 100,000         5.6 MB both             542.1 MiB         389.6 MiB
    186-byte rows, one account, 100,000       37.2 MB both             647.0 MiB                 -
    186-byte rows, 40 accounts, 100,000       37.2 MB both             646.9 MiB         491.3 MiB
    70-byte rows, 40 accounts, 300,000        20.9 MB a side         1,588.9 MiB       1,160.9 MiB
    16-byte rows, 100,000, dates 20260101      3.2 MB both             527.0 MiB                 -
    16-byte rows, 100,000, dates 1/1/26        3.2 MB both         634.8-635.1 MiB                 -
    the example pair, 4 rows a side, 582 bytes in all                        19.3 MiB                 -
    50 columns, 20,000                       4.5 MB both           289.2 MiB                 -
    200 columns, 20,000                     16.5 MB both           838.4 MiB                 -
    5,000 columns, 600                      12.1 MB both           537.9 MiB                 -
    50,000 columns, 100                     20.7 MB both         1,031.2 MiB                 -
    500 columns, 5,000, 40 accounts         10.2 MB both                   -         372.6 MiB

Measured on this build, on 2026-12-20, and the shapes the current constants are
fitted to. The first eight are whole file, the last five partitioned; the row
count is rows a side, so the pair carries twice as many:

    shape                                      rows a side   input bytes      cells      peak
    16-byte rows, 60,000                           60,000    2.5 MB both     360,000    274.1 MiB
    179-byte rows with a 150-char note, 60,000     60,000   21.5 MB both     480,000    305.6 MiB
    322-byte rows with a 300-char note, 40,000     40,000   25.8 MB both     320,000    216.1 MiB
    400 columns, 2,000                              2,000    3.3 MB both   1,600,000    171.6 MiB
    50 columns, 20,000                             20,000    4.6 MB both   2,000,000    275.9 MiB
    200 columns, 20,000                            20,000   16.6 MB both   8,000,000    825.0 MiB
    5,000 columns, 600                                600   12.1 MB both   6,000,000    537.9 MiB
    50,000 columns, 100                               100   20.7 MB both  10,000,000  1,031.3 MiB
    300,000-char rows, 200                            200  120.0 MB both       1,600    149.9 MiB
    16-byte rows, 40 accounts, 60,000              60,000    3.4 MB both     480,000     71.2 MiB
    150-char note, 40 accounts, 60,000             60,000   22.3 MB both     600,000     71.1 MiB
    16-byte rows, 40 accounts, 200,000            200,000   11.2 MB both   1,600,000    198.6 MiB
    100 columns, 40 accounts, 20,000               20,000    8.8 MB both   4,000,000     44.2 MiB
    500 columns, 40 accounts, 5,000                 5,000   10.2 MB both   5,000,000     31.9 MiB
    300,000-char rows, 40 accounts, 200               200  120.0 MB both       2,000     31.9 MiB

Measured on this build on 2026-12-20, the partitioned path on the shapes that
forced the cell term onto the largest account rather than onto the whole file.
The row count is rows a side; the cell count is the largest single account's,
which is the part the split holds, and the estimate is what the constants below
produce for that pair:

    shape                                rows a side   input bytes   largest part cells      peak     estimate
    50 columns, one account                    20,000   4.6 MB both          2,000,000   272.7 MiB    281.4 MiB
    200 columns, two accounts                  20,000  16.6 MB both          4,000,000   420.7 MiB    512.6 MiB
    500 columns, one account                    5,000  10.2 MB both          5,000,000   409.4 MiB    611.1 MiB
    500 columns, forty accounts                 5,000  10.2 MB both            125,000    31.9 MiB     53.2 MiB

The 500-column single-account pair peaked at 358.2 MiB in the Linux CI job on
Python 3.12 at 20:19 UTC on 2026-12-20, where the estimate is the same 611.1
MiB: the estimate does not depend on the machine, the peak does.

The partitioned wide shape is the one line that appears in both sets, and the
two figures are not the same measurement: 372.6 MiB is what it peaked at before
the spool, and 31.9 MiB is what it peaks at now. `DECISIONS.md` entry 42 records
what the guard does with these figures, entry 46 the first fit, entry 52 the
refit that these constants come from, and entry 54 the largest-account cell
term.

"""

from __future__ import annotations

import csv
import os
import sys
from pathlib import Path
from typing import Dict, Iterable, Optional, Tuple

from . import csvio
from .model import InputError, normalize_header

# Measured, then multiplied by 1.2: see the table above. The floor covers the
# 19.3 MiB a run on the 582-byte example pair really uses.
#
# Refitted when findings and decisions moved to disk, which took the peaks down
# by roughly half: the figures below are the least squares fit to seven measured
# shapes, scaled by 1.2. Whole file: 1,830 bytes a row, 1.0 times the bytes and
# 87 bytes a cell, giving 2,200 / 1.2 / 105. Partitioned: 428 bytes a row and
# 100 bytes a cell, giving 515 and 120. Its byte term is 1.2 times the largest
# account's bytes rather than the whole file's: the fit could not see one on
# forty-account shapes, where a part is small, but a part of a few very long rows
# is nearly the whole file and costs what the whole file costs. Measured at one
# account, 200 rows of 300,000 characters a side estimated 55.3 MiB against a
# peak of 134.5 when that term was 0.2 of the whole file, 2.43 times under.
PARTITIONED_BYTES_PER_ROW = 515
PARTITIONED_PER_BYTE = 1.2
WHOLE_FILE_BYTES_PER_ROW = 2200
WHOLE_FILE_PER_BYTE = 1.2
# A wide ledger costs memory per cell that neither of the two terms above sees:
# a 20,000 by 50 pair is 4.6 MB and peaks at 275.9 MiB on this build, and a 100
# by 50,000 pair is 20.7 MB and peaks at 1,031.3 MiB. The cell term is the
# third term of the same fit as the other two, not a margin bolted on: the least
# squares fit leaves 87 bytes a cell whole-file and 100 partitioned, and
# multiplied by the same 1.2 as the other terms that is 105 and 120.
#
# The partitioned cell term is charged on the cells of the largest single
# account, not on the whole file. That path holds one part at a time, so on the shapes
# the fit measured, forty accounts to a pair, a part is small and the cell cost
# nearly vanishes; with one account, or two, the part is nearly the whole file
# and the width comes back. Measured on this build on 2026-12-20, one child
# process per run: 20,000 rows by 50 columns in one account is 2,000,000 cells
# and peaks at 272.7 MiB, estimated at 281.4; the same rows by 200 columns over
# two accounts is 4,000,000 cells in the largest part and peaks at 420.7,
# estimated at 512.6; 5,000 rows by 500 columns in one account is 5,000,000
# cells and peaks at 409.4 here and 358.2 in a Linux CI job on Python 3.12,
# estimated at 611.1 on either machine. The same 5,000 by 500 pair over forty accounts has 125,000
# cells in its largest part and is estimated at 53.2 against a peak of 31.9.
#
# The constant is fitted to those shapes and it is a band, not a bound: the
# heavy tests hold the estimate at one to two times the peak on the shapes they
# measure, and a shape outside them can land outside that band. The 75 and the
# 160 this comment used to carry belong to earlier fits and are quoted only as
# that history.
WHOLE_FILE_CELL_BYTES = 105
PARTITIONED_CELL_BYTES = 120
# The fit for a run that has no scratch file and holds its report in memory:
# 3,090 bytes a row, 4.18 times the bytes and 120 bytes a cell whole-file, and
# 2,136 / 4.05 / 75 partitioned. These are the peaks of the build before the
# spool, measured on the same shapes, and they are much higher than the spooled
# figures above because that run holds what the spool would have written. They
# are used on exactly one path: a machine with no writable temporary directory,
# where the run would otherwise be admitted against an estimate that does not
# describe it.
IN_MEMORY_WHOLE_FILE = (3090, 4.18, 120)
IN_MEMORY_PARTITIONED = (2136, 4.05, 75)
FLOOR_BYTES = 32 * 1024 * 1024

MIB = 1024 * 1024
GIB = 1024 * MIB

AVAILABLE_ENV = "LEDGERDIFF_AVAILABLE_BYTES"

CHUNK = 1024 * 1024


def count_rows(path: str, max_bytes: Optional[int] = None) -> int:
    """Count the data rows of one file without parsing them.

    The count follows the same lines the reader does: a line break is ``\r\n``,
    ``\r`` or ``\n``, and a line that holds nothing but spaces is skipped, because
    the reader skips it too. The header is not a data row, so it is not counted.
    A line break inside a quoted field counts as a row here, which can only make
    the estimate larger.

    Only a regular file is read. A device, a pipe or a socket is left alone: the
    reader refuses it a moment later with its own message, and counting it here
    would block on a stream that never ends.
    """

    try:
        info = Path(path).stat()
    except OSError:
        return 0
    if not Path(path).is_file():
        return 0
    if max_bytes is not None and info.st_size > max_bytes:
        return 0

    counted = 0
    carry = b""
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(CHUNK)
                if not block:
                    break
                data = carry + block
                carry = b""
                if data.endswith(b"\r"):
                    data = data[:-1]
                    carry = b"\r"
                normalised = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                parts = normalised.split(b"\n")
                carry = parts.pop() + carry
                for part in parts:
                    if part.strip():
                        counted += 1
    except OSError:
        return 0
    if carry.strip():
        counted += 1
    return max(0, counted - 1)


def _ledger_files(paths: Iterable[str]) -> Iterable[Path]:
    """Every regular file a run was asked about, in the order it was asked.

    One filter for the estimate: a path that is a file is measured; a directory
    contributes its entries that are regular files and whose names do not start
    with a dot; anything else contributes nothing. A device, a pipe or a socket
    is therefore left out of the estimate even though the reader will refuse it a
    moment later with its own message, because a stream that never ends has no
    size to estimate.
    """

    for path in paths:
        entry = Path(path)
        if entry.is_dir():
            try:
                entries = sorted(entry.iterdir())
            except OSError:
                continue
            for child in entries:
                if child.name.startswith(".") or not child.is_file():
                    continue
                yield child
            continue
        if entry.is_file():
            yield entry


def largest_account_part(
    paths: Iterable[str],
    account_column: str,
    max_bytes: Optional[int] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
) -> Tuple[int, int]:
    """The cells and the bytes of the heaviest single account: the part the split holds.

    One account is in memory at a time, so the part is what the path costs, not
    the file: with forty accounts a part is small, and with one or two it is
    nearly the whole file. The heaviest part is the one the estimate charges for,
    picked by what it costs rather than by its cells alone, because a part of a
    few very long rows is expensive in bytes and cheap in cells. The same
    delimiter and encoding the reader resolved are used, so a semicolon file is
    not read as one cell a row.
    """

    wanted = normalize_header(account_column)
    per_cells: Dict[str, int] = {}
    per_bytes: Dict[str, int] = {}
    for path in _ledger_files(paths):
        _scan_accounts(
            Path(path), wanted, per_cells, per_bytes, max_bytes, delimiter, encoding
        )
    if not per_cells:
        return 0, 0
    heaviest = max(
        per_cells,
        key=lambda name: PARTITIONED_PER_BYTE * per_bytes.get(name, 0)
        + PARTITIONED_CELL_BYTES * per_cells[name],
    )
    return per_cells[heaviest], per_bytes.get(heaviest, 0)


def largest_account_cells(
    paths: Iterable[str],
    account_column: str,
    max_bytes: Optional[int] = None,
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
) -> int:
    """The cells of the largest single account, which is the part the split holds.

    The partitioned path reconciles one account at a time, so what it holds is
    the biggest part rather than the whole file. With forty accounts a part is
    small and the cell cost nearly disappears; with one or two, the part is
    nearly the whole file and the width comes back. This pass reads the account
    column of every file and adds up the cells each account value carries.

    The count is made with the delimiter and the encoding the reader resolved,
    not with a guess of its own: a file of semicolons split on commas is one
    cell a row, which would under-count the part the run holds, and that is the
    direction the guard must never be wrong in. Both are resolved here when the
    caller does not know them yet, by the reader's own two functions.
    """

    return largest_account_part(
        paths, account_column, max_bytes, delimiter, encoding
    )[0]


def _scan_accounts(
    path: Path,
    wanted: str,
    per_account: Dict[str, int],
    per_bytes: Dict[str, int],
    max_bytes: Optional[int],
    delimiter: Optional[str] = None,
    encoding: Optional[str] = None,
) -> None:
    """Add this file's cells to the account each one belongs to.

    Parsed with the same delimiter and encoding the reader resolves, and with
    the standard csv reader, so a quoted cell holding a comma counts as one
    cell here as it does there.
    """

    try:
        info = path.stat()
    except OSError:
        return
    if not path.is_file():
        return
    if max_bytes is not None and info.st_size > max_bytes:
        return
    resolved_encoding = encoding
    if resolved_encoding is None:
        try:
            resolved_encoding, _ = csvio._decide_encoding(
                str(path), max_bytes if max_bytes is not None else sys.maxsize
            )
        except InputError:
            # The reader will refuse this file with its own message; the
            # estimate has nothing to say about a file it cannot decode.
            return
    resolved_delimiter = delimiter
    if resolved_delimiter is None:
        try:
            with open(str(path), "rb") as handle:
                head = handle.read(CHUNK).decode(resolved_encoding, "replace")
            resolved_delimiter, _ = csvio.detect_delimiter(head)
        except OSError:
            return
    index = None
    width = 1
    # The reader raises its own field limit, and a ledger of long rows is a
    # shape the guard exists for: a 300,000 character cell is legal here and
    # would otherwise make the csv module raise before a single row was counted.
    previous_limit = csv.field_size_limit()
    csv.field_size_limit(csvio.MAX_FIELD_BYTES)
    try:
        with open(
            str(path), "r", encoding=resolved_encoding, errors="replace", newline=""
        ) as handle:
            for cells in csv.reader(handle, delimiter=resolved_delimiter):
                if not cells or not any(cell.strip() for cell in cells):
                    continue
                if index is None:
                    names = [normalize_header(cell) for cell in cells]
                    width = len(cells)
                    index = names.index(wanted) if wanted in names else -1
                    continue
                value = cells[index] if 0 <= index < len(cells) else ""
                per_account[value] = per_account.get(value, 0) + max(len(cells), width)
                # The row's own bytes, as the file holds them: the cells plus a
                # delimiter between each. Quoting can add a byte or two, which
                # the 1.2 margin covers.
                per_bytes[value] = per_bytes.get(value, 0) + sum(
                    len(cell) + 1 for cell in cells
                )
    except (OSError, csv.Error):
        return
    finally:
        csv.field_size_limit(previous_limit)


def _scan_file(path: Path, max_bytes: Optional[int] = None) -> Tuple[int, int, int]:
    """One file in one pass: its bytes, its data rows and its cells."""

    try:
        info = path.stat()
    except OSError:
        return 0, 0, 0
    size = info.st_size
    if max_bytes is not None and size > max_bytes:
        return 0, 0, 0
    rows = 0
    width = 1
    seen_first = False
    carry = b""
    try:
        with open(str(path), "rb") as handle:
            while True:
                block = handle.read(CHUNK)
                if not block:
                    break
                data = carry + block
                carry = b""
                if data.endswith(b"\r"):
                    data = data[:-1]
                    carry = b"\r"
                normalised = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                parts = normalised.split(b"\n")
                carry = parts.pop() + carry
                for part in parts:
                    if not seen_first:
                        seen_first = True
                        text = part.decode("utf-8", "replace").strip()
                        width = max(text.count(mark) for mark in (",", ";", "\t", "|")) + 1
                        continue
                    if part.strip():
                        rows += 1
        if carry.strip():
            if seen_first:
                rows += 1
    except OSError:
        return 0, 0, 0
    return size, max(0, rows), max(0, rows) * width


def count_cells(paths: Iterable[str], max_bytes: Optional[int] = None) -> int:
    """The cells of every ledger file a run was asked about.

    A directory is walked by the same rule as the bytes and the rows, so a
    directory run is measured on the files it will read rather than on the
    directory entry, which has no header and no rows. A file's cells are its
    header width times its data rows, both from one pass over the file.
    """

    return sum(_scan_file(path, max_bytes)[2] for path in _ledger_files(paths))


def measure_with_cells(
    paths: Iterable[str], max_bytes: Optional[int] = None
) -> Tuple[int, int, int]:
    """The bytes, rows and cells of every ledger file, one pass per file."""

    total_bytes = total_rows = total_cells = 0
    for path in _ledger_files(paths):
        size, rows, cells = _scan_file(path, max_bytes)
        total_bytes += size
        total_rows += rows
        total_cells += cells
    return total_bytes, total_rows, total_cells


def estimate_peak_bytes(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    total_cells: int = 0,
    largest_cells: Optional[int] = None,
    largest_bytes: Optional[int] = None,
) -> int:
    """The peak this pair is expected to need, from its cells, rows and bytes.

    The partitioned path holds one account's part, so its cell term is charged
    on the largest part rather than on the whole file: forty small parts cost
    almost nothing in cells, and one part that is nearly the whole file costs
    what the whole file costs. ``largest_cells`` is that part's cell count,
    measured from the account column; without it the total is used, which can
    only over-estimate on that path.
    """

    return terms(
        total_bytes,
        total_rows,
        partitioned,
        total_cells,
        largest_cells,
        largest_bytes=largest_bytes,
    )["estimate"]


def terms(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    total_cells: int = 0,
    largest_cells: Optional[int] = None,
    in_memory: bool = False,
    largest_bytes: Optional[int] = None,
) -> Dict[str, int]:
    """The four numbers the estimate is made of, in bytes, and their sum.

    The message a refusal prints is built from these same numbers, so the terms
    it lists add up to the total it states instead of to a total the estimate
    never used. The cell count is the one the estimate charged: on the
    partitioned path that is the largest account's part when the caller
    measured it, not the whole file's cells.
    """

    if in_memory:
        if partitioned:
            per_row, per_byte, per_cell = IN_MEMORY_PARTITIONED
        else:
            per_row, per_byte, per_cell = IN_MEMORY_WHOLE_FILE
    elif partitioned:
        per_row, per_byte, per_cell = (
            PARTITIONED_BYTES_PER_ROW,
            PARTITIONED_PER_BYTE,
            PARTITIONED_CELL_BYTES,
        )
    else:
        per_row, per_byte, per_cell = (
            WHOLE_FILE_BYTES_PER_ROW,
            WHOLE_FILE_PER_BYTE,
            WHOLE_FILE_CELL_BYTES,
        )
    if in_memory:
        # Nothing is streamed on this path: every account's part is held at
        # once, so the part is not the quantity to charge. The coefficients
        # below were fitted on whole inputs and are charged on whole inputs.
        cells = total_cells
        charged_bytes = total_bytes
    else:
        if partitioned and largest_cells is not None:
            cells = largest_cells
        else:
            cells = total_cells
        if partitioned and largest_bytes is not None:
            charged_bytes = largest_bytes
        else:
            charged_bytes = total_bytes
    rows_term = per_row * max(total_rows, 0)
    bytes_term = int(per_byte * max(charged_bytes, 0))
    cells_term = per_cell * max(cells, 0)
    return {
        "floor": FLOOR_BYTES,
        "rows": rows_term,
        "bytes": bytes_term,
        "cells": cells_term,
        "cells_count": max(cells, 0),
        "bytes_count": max(charged_bytes, 0),
        "per_row": per_row,
        "per_byte": per_byte,
        "per_cell": per_cell,
        "estimate": FLOOR_BYTES + rows_term + bytes_term + cells_term,
    }


def available_bytes() -> Optional[int]:
    """What this machine has free, or None when it cannot be asked."""

    stated = os.environ.get(AVAILABLE_ENV)
    if stated:
        try:
            value = int(stated)
        except ValueError:
            return None
        return value if value > 0 else None
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except (OSError, IndexError, ValueError):
        pass
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        if pages > 0 and size > 0:
            return pages * size
    except (AttributeError, OSError, ValueError):
        pass
    return None


def _size(count: int) -> str:
    """A byte count in the unit that keeps it readable and re-addable."""

    if count >= GIB:
        return "%.1f GiB" % (count / GIB)
    if count >= MIB:
        return "%.2f MiB" % (count / MIB)
    if count >= 1024:
        return "%.2f KiB" % (count / 1024)
    return "%d B" % count


def check(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    available: Optional[int] = None,
    allow: bool = False,
    total_cells: int = 0,
    largest_cells: Optional[int] = None,
    largest_bytes: Optional[int] = None,
) -> Optional[str]:
    """The refusal message for a pair that cannot fit, or None when it can.

    ``allow`` is the explicit way past the check: the user asked for the run
    knowing what it costs, so nothing here silently decides for them.
    """

    if allow:
        return None
    if available is None:
        return None
    measured = terms(
        total_bytes,
        total_rows,
        partitioned,
        total_cells,
        largest_cells,
        largest_bytes=largest_bytes,
    )
    estimate = measured["estimate"]
    if estimate <= available:
        return None
    where = ""
    if partitioned and (largest_cells is not None or largest_bytes is not None):
        where = ", counted on the largest account's part"
    return (
        "this pair is %s over %d row(s) and %d cell(s)%s. The estimate is the %s "
        "floor, plus %d bytes per row for %s, plus %.2f times the bytes for %s, plus "
        "%d bytes per cell for %s: %s in all, against %s free here. Free some memory, "
        "compare a smaller pair, or pass --ignore-memory-guard to run it anyway"
        % (
            _size(total_bytes),
            total_rows,
            measured["cells_count"],
            where,
            _size(measured["floor"]),
            measured["per_row"],
            _size(measured["rows"]),
            measured["per_byte"],
            _size(measured["bytes"]),
            measured["per_cell"],
            _size(measured["cells"]),
            _size(estimate),
            _size(available),
        )
    )


def estimate_without_spool(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    total_cells: int = 0,
    largest_cells: Optional[int] = None,
    largest_bytes: Optional[int] = None,
) -> int:
    """The peak when the run has no scratch file and holds its report in memory."""

    return terms(
        total_bytes,
        total_rows,
        partitioned,
        total_cells,
        largest_cells,
        in_memory=True,
        largest_bytes=largest_bytes,
    )["estimate"]


def check_without_spool(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    available: Optional[int] = None,
    allow: bool = False,
    total_cells: int = 0,
    largest_cells: Optional[int] = None,
    largest_bytes: Optional[int] = None,
) -> Optional[str]:
    """The refusal message for a run that cannot open its scratch file.

    The spooled estimate describes a run that writes its findings and decisions
    out as it makes them. A run that cannot open the scratch file holds them
    instead, which is the fit these figures come from, so the path that will run
    is the path that has to fit.
    """

    if allow or available is None:
        return None
    measured = terms(
        total_bytes,
        total_rows,
        partitioned,
        total_cells,
        largest_cells,
        in_memory=True,
        largest_bytes=largest_bytes,
    )
    estimate = measured["estimate"]
    if estimate <= available:
        return None
    return (
        "the run's scratch file could not be opened on this machine, so the report "
        "would be held in memory instead. That path is estimated at %s: the %s "
        "floor, plus %d bytes per row for %s, plus %.2f times the bytes for %s, plus "
        "%d bytes per cell for %s, against %s free here. Point TMPDIR at a directory "
        "with room, or pass --ignore-memory-guard to run it anyway"
        % (
            _size(estimate),
            _size(measured["floor"]),
            measured["per_row"],
            _size(measured["rows"]),
            measured["per_byte"],
            _size(measured["bytes"]),
            measured["per_cell"],
            _size(measured["cells"]),
            _size(available),
        )
    )
