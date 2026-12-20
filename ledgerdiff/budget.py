"""Whether this machine can hold the pair before the work starts.

Both paths cost memory in proportion to the bytes they read. Without an account
column both files are held as records; with one, the rows are split by account
and what stays in memory is the merged result. Either way the cost is a
multiple of the input size, and the multiple was measured rather than guessed:

    100,000 rows over 40 accounts, 7.1 MB of input
        whole-file  551.8 MiB     partitioned  399.8 MiB
    300,000 rows over 40 accounts, 20.9 MB of input
        whole-file  1,588.9 MiB   partitioned  1,160.9 MiB
    the example pair, 582 bytes
        whole-file   19.3 MiB, which is the interpreter and the imports

That gives about 56 times the input for the partitioned path and 78 times for
the whole-file path, on top of a fixed floor of roughly 20 MiB. The factors
below carry a margin over the highest measurement of each path, so a pair that
fits is not refused and a pair that does not fit is refused before any work
starts instead of dying halfway through.

``LEDGERDIFF_AVAILABLE_BYTES`` states the memory this machine has when the
platform cannot be asked, and lets the check itself be tested.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable, Optional

# Peak memory as a multiple of the bytes of both files together, plus the floor
# every run pays for the interpreter. See the module docstring for the runs
# these came from: 56 and 78 measured, rounded up with a margin.
PARTITIONED_FACTOR = 63.0
WHOLE_FILE_FACTOR = 86.0
FLOOR_BYTES = 32 * 1024 * 1024

MIB = 1024 * 1024
GIB = 1024 * MIB

AVAILABLE_ENV = "LEDGERDIFF_AVAILABLE_BYTES"


def input_bytes(paths: Iterable[str]) -> int:
    """The bytes of the files the run was asked about."""

    total = 0
    for path in paths:
        try:
            total += Path(path).stat().st_size
        except OSError:
            continue
    return total


def estimate_peak_bytes(total_bytes: int, partitioned: bool) -> int:
    """The peak this pair is expected to need, from its actual size."""

    factor = PARTITIONED_FACTOR if partitioned else WHOLE_FILE_FACTOR
    return int(FLOOR_BYTES + factor * max(total_bytes, 0))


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
    estimate = estimate_peak_bytes(total_bytes, partitioned)
    if estimate <= available:
        return None
    return (
        "this pair is %s; at the measured %d times the bytes the run needs about "
        "%s of memory and %s is free here. Free some memory, compare a smaller "
        "pair, or pass --ignore-memory-guard to run it anyway"
        % (
            _size(total_bytes),
            int(PARTITIONED_FACTOR if partitioned else WHOLE_FILE_FACTOR),
            _size(estimate),
            _size(available),
        )
    )
