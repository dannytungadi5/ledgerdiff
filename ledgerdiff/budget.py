"""Whether this machine can hold the pair before the work starts.

Both paths cost memory in proportion to the work they do, and the work is rows
as much as bytes: a ledger of very short rows costs far more than its size
suggests, and a ledger of long rows costs more per byte than per row. The
estimate is therefore a sum of two measured terms, the rows parsed and the bytes
read, plus the floor every run pays for the interpreter.

Each line below is one run of the tool on this machine, and every peak in it is
that run's own, measured in a child process of its own.

Every row count is rows in one of the two files, so 200,000 means 400,000 rows
read in all. The input column says which files its figure covers: "both" is the
two files added together, "a side" is one file, and the last line is the whole
example pair. Sizes are decimal megabytes, 10^6 bytes, which is how the files were
reported when the runs were made; the peaks are MiB, 2^20 bytes, which is what the
measuring wrapper prints. The shape name says how wide the rows were written, so
the input figure is not the product of that width and the row count. A dash means
that path was not run for that shape, because a single-account pair has nothing to
split.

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

The row counts differ between lines because the first set of runs used 100,000
rows a side and the shapes added when the row term was fitted used 200,000 and
300,000. `DECISIONS.md` entry 42 records what the guard does with these figures
and entry 46 records the fit.

"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional, Tuple

# Measured, then multiplied by 1.2: see the table above. The floor covers the
# 19.3 MiB a run on the 582-byte example pair really uses.
PARTITIONED_BYTES_PER_ROW = 2136
PARTITIONED_PER_BYTE = 4.05
WHOLE_FILE_BYTES_PER_ROW = 3090
WHOLE_FILE_PER_BYTE = 4.18
# The two terms above were fitted on four column rows, and a wide ledger costs
# memory per cell that neither of them sees: a 20,000 by 50 pair is 4.5 MB and
# 289.2 MiB of peak, a 100 by 50,000 pair is 20.7 MB and 1,031.2 MiB. After the
# row and byte terms, the whole-file residual on the four wide shapes is 64, 82,
# 80 and 96 bytes a cell, so the whole-file term is 120. The partitioned path
# holds less: on 5,000 rows of 500 columns over 40 accounts its residual is 60
# bytes a cell, so its term is 75. Both carry a margin of about 1.25, and both
# are measured runs, named in the table below.
WHOLE_FILE_CELL_BYTES = 120
PARTITIONED_CELL_BYTES = 75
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


def _file_cells(path: str, max_bytes: Optional[int] = None) -> int:
    """One file's cells: its header width times its data rows."""

    rows = count_rows(path, max_bytes)
    if rows <= 0:
        return 0
    try:
        with open(path, "rb") as handle:
            head = handle.readline(1 << 20)
    except OSError:
        return 0
    text = head.decode("utf-8", "replace").rstrip("\r\n")
    width = max(text.count(mark) for mark in (",", ";", "\t", "|")) + 1
    return width * rows


def count_cells(paths: Iterable[str], max_bytes: Optional[int] = None) -> int:
    """The cells of every ledger file a run was asked about.

    A directory is walked the way :func:`directory_files` walks it, over the same
    files and with the same filter, so a directory run is measured on the files it
    will actually read rather than on the directory entry, which has no header and
    no rows. A file that cannot be opened contributes nothing, which is what the
    byte and row counts do too.
    """

    total_cells = 0
    for path in paths:
        if Path(path).is_dir():
            try:
                entries = sorted(Path(path).iterdir())
            except OSError:
                continue
            for child in entries:
                if child.name.startswith(".") or not child.is_file():
                    continue
                total_cells += _file_cells(str(child), max_bytes)
            continue
        if not Path(path).is_file():
            continue
        total_cells += _file_cells(path, max_bytes)
    return total_cells


def measure(
    paths: Iterable[str], max_bytes: Optional[int] = None
) -> Tuple[int, int]:
    """The bytes and the rows of every file a run was asked about."""

    total_bytes = 0
    total_rows = 0
    for path in paths:
        if not Path(path).is_file():
            continue
        try:
            total_bytes += Path(path).stat().st_size
        except OSError:
            continue
        total_rows += count_rows(path, max_bytes)
    return total_bytes, total_rows


def directory_files(
    paths: Iterable[str], max_bytes: Optional[int] = None
) -> Tuple[int, int]:
    """The bytes and rows of every ledger file inside the given directories."""

    total_bytes = 0
    total_rows = 0
    for path in paths:
        try:
            entries = sorted(Path(path).iterdir())
        except OSError:
            continue
        for child in entries:
            if child.name.startswith(".") or not child.is_file():
                continue
            try:
                total_bytes += child.stat().st_size
            except OSError:
                continue
            total_rows += count_rows(str(child), max_bytes)
    return total_bytes, total_rows


def estimate_peak_bytes(
    total_bytes: int, total_rows: int, partitioned: bool, total_cells: int = 0
) -> int:
    """The peak this pair is expected to need, from its cells, rows and bytes."""

    if partitioned:
        per_row, per_byte = PARTITIONED_BYTES_PER_ROW, PARTITIONED_PER_BYTE
        per_cell = PARTITIONED_CELL_BYTES
    else:
        per_row, per_byte = WHOLE_FILE_BYTES_PER_ROW, WHOLE_FILE_PER_BYTE
        per_cell = WHOLE_FILE_CELL_BYTES
    by_rows = per_row * max(total_rows, 0)
    by_bytes = per_byte * max(total_bytes, 0)
    by_cells = per_cell * max(total_cells, 0)
    return FLOOR_BYTES + int(by_rows + by_bytes + by_cells)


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
    if count >= GIB:
        return "%.1f GiB" % (count / GIB)
    return "%.0f MiB" % (count / MIB)


def check(
    total_bytes: int,
    total_rows: int,
    partitioned: bool,
    available: Optional[int] = None,
    allow: bool = False,
    total_cells: int = 0,
) -> Optional[str]:
    """The refusal message for a pair that cannot fit, or None when it can.

    ``allow`` is the explicit way past the check: the user asked for the run
    knowing what it costs, so nothing here silently decides for them.
    """

    if allow:
        return None
    if available is None:
        return None
    estimate = estimate_peak_bytes(total_bytes, total_rows, partitioned, total_cells)
    if estimate <= available:
        return None
    if partitioned:
        per_row, per_byte = PARTITIONED_BYTES_PER_ROW, PARTITIONED_PER_BYTE
        per_cell = PARTITIONED_CELL_BYTES
    else:
        per_row, per_byte = WHOLE_FILE_BYTES_PER_ROW, WHOLE_FILE_PER_BYTE
        per_cell = WHOLE_FILE_CELL_BYTES
    return (
        "this pair is %s over %d row(s) and %d cell(s); at the measured cost of "
        "%d bytes per row, %.2f times the bytes and %d bytes per cell, the run needs "
        "about %s of memory and %s is free here. Free some memory, compare a smaller "
        "pair, or pass --ignore-memory-guard to run it anyway"
        % (
            _size(total_bytes),
            total_rows,
            total_cells,
            per_row,
            per_byte,
            per_cell,
            _size(estimate),
            _size(available),
        )
    )
