"""Deterministic benchmark for LedgerDiff.

Generates two synthetic ledgers from a fixed seed, reconciles them, and prints
what it measured: rows, differences, seconds, file sizes and peak memory. The
same seed always produces the same files, so the row and difference counts can
be reproduced exactly:

    python3 benchmark.py
    python3 benchmark.py --rows 50000
    python3 benchmark.py --rows 400000

The files are written a line at a time, so the generator itself is not what
holds memory; the peak reported is the whole process, interpreter included.

No network, no third party package, and nothing outside a temporary directory.
"""

from __future__ import annotations

import argparse
import random
import resource
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from ledgerdiff.csvio import read_table  # noqa: E402
from ledgerdiff.matching import MatchConfig, match, prepare_table  # noqa: E402
from ledgerdiff.spool import Spool  # noqa: E402

HEADER = "id,amount,date,note\n"


def write_pair(rows: int, seed: int, left_path: Path, right_path: Path) -> None:
    """Write the pair a line at a time, so generation adds no peak of its own."""

    rng = random.Random(seed)
    with left_path.open("w", encoding="utf-8") as left_handle, right_path.open(
        "w", encoding="utf-8"
    ) as right_handle:
        left_handle.write(HEADER)
        right_handle.write(HEADER)
        for index in range(rows):
            key = "TX-%06d" % index
            amount = round(rng.uniform(1, 5000), 2)
            day = 1 + index % 28
            date = "2026-01-%02d" % day
            left_handle.write("%s,%.2f,%s,ok\n" % (key, amount, date))
            roll = rng.random()
            if roll < 0.02:
                continue
            if roll < 0.04:
                right_handle.write("%s,%.2f,%s,ok\n" % (key, amount + 0.25, date))
            elif roll < 0.06:
                right_handle.write("%s,%.2f,%s,ok\n" % (key, amount, "2026-02-%02d" % day))
            else:
                right_handle.write("%s,%.2f,%s,ok\n" % (key, amount, date))


def peak_memory_mib() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":  # ru_maxrss is bytes on macOS
        return usage / (1024 * 1024)
    return usage / 1024


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark LedgerDiff on a generated pair of ledgers."
    )
    parser.add_argument(
        "--rows", type=int, default=20000, help="rows in the first ledger (default 20000)"
    )
    parser.add_argument("--seed", type=int, default=7, help="generator seed (default 7)")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        left_path = Path(tmp) / "left.csv"
        right_path = Path(tmp) / "right.csv"
        write_pair(args.rows, args.seed, left_path, right_path)
        left_size = left_path.stat().st_size
        right_size = right_path.stat().st_size

        started = time.perf_counter()
        config = MatchConfig()
        left_table = read_table(str(left_path))
        right_table = read_table(str(right_path))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        # The command line writes findings and decisions to disk as it makes
        # them, so the figure this records is measured the same way.
        with Spool() as spool:
            result = match(left, right, config, spool=spool)
        elapsed = time.perf_counter() - started
        peak = peak_memory_mib()

    print("seed: %d" % args.seed)
    print("rows in a: %d" % len(left_table.rows))
    print("rows in b: %d" % len(right_table.rows))
    print("bytes in a: %d" % left_size)
    print("bytes in b: %d" % right_size)
    print("matched rows: %d" % result.matched)
    print("differences: %d" % len(result.differences))
    print("notes: %d" % len(result.notes))
    print("seconds: %.3f" % elapsed)
    print("peak memory MiB: %.1f" % peak)
    print("exit code: %d" % (1 if result.differences else 0))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
