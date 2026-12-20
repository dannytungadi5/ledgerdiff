"""Whether this machine can hold the pair before the work starts.

Both paths cost memory in proportion to the work they do, and the work is rows
as much as bytes: a ledger of very short rows costs far more than its size
suggests. The estimate therefore takes the larger of two terms, the bytes read
and the rows parsed, and adds the floor every run pays for the interpreter.

The numbers were measured, not guessed:

    100,000 rows over 40 accounts, 7.1 MB of input
        whole-file  551.8 MiB     partitioned  399.8 MiB
    300,000 rows over 40 accounts, 20.9 MB of input
        whole-file  1,588.9 MiB   partitioned  1,160.9 MiB
    60,000 rows of very short rows, 0.95 MB of input
        whole-file  386 MiB, which is 6.6 KiB per row and 406 times the bytes
    the example pair, 582 bytes
        19.3 MiB, which is the interpreter and the imports

Bytes alone would therefore have been optimistic by a factor of two on short
rows, so the per-row cost carries the estimate whenever rows are dense. The
factors and the per-row costs below sit above the highest measurement of each
path, so a pair that fits is not refused and a pair that does not fit is refused
before any work starts instead of dying halfway.

``LEDGERDIFF_AVAILABLE_BYTES`` states the memory this machine has when the
platform cannot be asked, and lets the check itself be tested.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional, Tuple

# Peak memory as a multiple of the bytes of both files together, and as a cost
# per data row, plus the floor every run pays for the interpreter. The measured
# values were 56 and 78 times the bytes, and 6.6 KiB and 4.0 KiB per row; both
# are rounded up with a margin.
PARTITIONED_FACTOR = 63.0
WHOLE_FILE_FACTOR = 86.0
PARTITIONED_BYTES_PER_ROW = 4608
WHOLE_FILE_BYTES_PER_ROW = 7168
FLOOR_BYTES = 32 * 1024 * 1024

MIB = 1024 * 1024
GIB = 1024 * MIB

AVAILABLE_ENV = "LEDGERDIFF_AVAILABLE_BYTES"

CHUNK = 1024 * 1024


def count_rows(path: str) -> int:
    """Count the lines of one file without parsing them.

    A line break inside a quoted field counts as a row here, which can only
    make the estimate larger, and a file that does not end in a line break
    still counts its last line.
    """

    count = 0
    last = b""
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(CHUNK)
                if not block:
                    break
                count += block.count(b"\n")
                last = block[-1:]
    except OSError:
        return 0
    if last and last != b"\n":
        count += 1
    return count


def measure(paths: Iterable[str]) -> Tuple[int, int]:
    """The bytes and the lines of every file a run was asked about."""

    total_bytes = 0
    total_rows = 0
    for path in paths:
        try:
            total_bytes += Path(path).stat().st_size
        except OSError:
            continue
        total_rows += count_rows(path)
    return total_bytes, total_rows


def directory_files(paths: Iterable[str]) -> Tuple[int, int]:
    """The bytes and lines of every ledger file inside the given directories."""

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
            total_rows += count_rows(str(child))
    return total_bytes, total_rows


def estimate_peak_bytes(total_bytes: int, total_rows: int, partitioned: bool) -> int:
    """The peak this pair is expected to need, from its size and its rows."""

    factor = PARTITIONED_FACTOR if partitioned else WHOLE_FILE_FACTOR
    per_row = PARTITIONED_BYTES_PER_ROW if partitioned else WHOLE_FILE_BYTES_PER_ROW
    by_bytes = int(factor * max(total_bytes, 0))
    by_rows = int(per_row * max(total_rows, 0))
    return FLOOR_BYTES + max(by_bytes, by_rows)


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
) -> Optional[str]:
    """The refusal message for a pair that cannot fit, or None when it can.

    ``allow`` is the explicit way past the check: the user asked for the run
    knowing what it costs, so nothing here silently decides for them.
    """

    if allow:
        return None
    if available is None:
        return None
    estimate = estimate_peak_bytes(total_bytes, total_rows, partitioned)
    if estimate <= available:
        return None
    return (
        "this pair is %s over %d row(s); at the measured cost of %d bytes per row "
        "and %d times the bytes, the run needs about %s of memory and %s is free "
        "here. Free some memory, compare a smaller pair, or pass "
        "--ignore-memory-guard to run it anyway"
        % (
            _size(total_bytes),
            total_rows,
            int(PARTITIONED_BYTES_PER_ROW if partitioned else WHOLE_FILE_BYTES_PER_ROW),
            int(PARTITIONED_FACTOR if partitioned else WHOLE_FILE_FACTOR),
            _size(estimate),
            _size(available),
        )
    )
