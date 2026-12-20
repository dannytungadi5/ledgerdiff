"""Deterministic benchmark for LedgerDiff.

Generates two synthetic ledgers from a fixed seed, reconciles them, and prints
what it measured. The same seed always produces the same files, so the numbers
can be reproduced exactly:

    python3 benchmark.py
    python3 benchmark.py --rows 50000

No network, no third party package, and nothing outside a temporary directory.
"""

from __future__ import annotations

import argparse
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from ledgerdiff.csvio import read_table  # noqa: E402
from ledgerdiff.matching import MatchConfig, match, prepare_table  # noqa: E402


def build_pair(rows: int, seed: int):
    rng = random.Random(seed)
    left_rows = []
    right_rows = []
    for index in range(rows):
        key = "TX-%06d" % index
        amount = round(rng.uniform(1, 5000), 2)
        day = 1 + index % 28
        date = "2026-01-%02d" % day
        left_rows.append("%s,%.2f,%s,ok" % (key, amount, date))
        roll = rng.random()
        if roll < 0.02:
            continue
        if roll < 0.04:
            right_rows.append("%s,%.2f,%s,ok" % (key, amount + 0.25, date))
        elif roll < 0.06:
            right_rows.append("%s,%.2f,%s,ok" % (key, amount, "2026-02-%02d" % day))
        else:
            right_rows.append("%s,%.2f,%s,ok" % (key, amount, date))
    header = "id,amount,date,note\n"
    return header + "\n".join(left_rows) + "\n", header + "\n".join(right_rows) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark LedgerDiff on a generated pair of ledgers.")
    parser.add_argument("--rows", type=int, default=20000, help="rows in the first ledger (default 20000)")
    parser.add_argument("--seed", type=int, default=7, help="generator seed (default 7)")
    args = parser.parse_args()

    left_text, right_text = build_pair(args.rows, args.seed)
    with tempfile.TemporaryDirectory() as tmp:
        left_path = Path(tmp) / "left.csv"
        right_path = Path(tmp) / "right.csv"
        left_path.write_text(left_text, encoding="utf-8")
        right_path.write_text(right_text, encoding="utf-8")

        started = time.perf_counter()
        config = MatchConfig()
        left_table = read_table(str(left_path))
        right_table = read_table(str(right_path))
        left = prepare_table(left_table, "a", config)
        right = prepare_table(right_table, "b", config)
        result = match(left, right, config)
        elapsed = time.perf_counter() - started

    print("seed: %d" % args.seed)
    print("rows in a: %d" % len(left_table.rows))
    print("rows in b: %d" % len(right_table.rows))
    print("matched rows: %d" % result.matched)
    print("differences: %d" % len(result.differences))
    print("notes: %d" % len(result.notes))
    print("seconds: %.3f" % elapsed)
    print("exit code: %d" % (1 if result.differences else 0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
