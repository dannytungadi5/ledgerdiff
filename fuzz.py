"""Deterministic fuzz run over the committed corpus in tests/corpus.

    python3 fuzz.py
    python3 fuzz.py --cases 500 --seed 11

Every case mutates one corpus file, feeds the result to the real command line
entry point, and records the exit code. A case counts as a crash when the tool
raises an exception or returns a code outside the documented set. The run is
seeded, so the same seed always produces the same cases.

Nothing is written outside a temporary directory and no network is used.
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

CORPUS = ROOT / "tests" / "corpus"
ALLOWED_EXIT_CODES = (0, 1, 2, 3, 4)
CASE_TIMEOUT_SECONDS = 5
NASTY_BYTES = b'"\',;\t|\x00\r\n\xff 0123456789-.'


def _mutate(data: bytes, rng: random.Random) -> bytes:
    """Apply one random mutation to a byte string."""

    if not data:
        return bytes(rng.choice(NASTY_BYTES) for _ in range(rng.randint(0, 40)))
    operation = rng.choice(
        ("truncate", "duplicate", "replace", "insert", "drop_line", "swap_lines", "quote")
    )
    if operation == "truncate":
        return data[: rng.randint(0, len(data))]
    if operation == "duplicate":
        start = rng.randint(0, len(data) - 1)
        end = min(len(data), start + rng.randint(1, 40))
        return data[:end] + data[start:end] + data[end:]
    if operation == "replace":
        position = rng.randint(0, len(data) - 1)
        return data[:position] + bytes([rng.choice(NASTY_BYTES)]) + data[position + 1 :]
    if operation == "insert":
        position = rng.randint(0, len(data))
        return data[:position] + bytes([rng.choice(NASTY_BYTES)]) + data[position:]
    if operation == "drop_line":
        lines = data.splitlines(keepends=True)
        if len(lines) > 1:
            del lines[rng.randrange(len(lines))]
        return b"".join(lines)
    if operation == "swap_lines":
        lines = data.splitlines(keepends=True)
        if len(lines) > 2:
            first, second = rng.sample(range(len(lines)), 2)
            lines[first], lines[second] = lines[second], lines[first]
        return b"".join(lines)
    position = rng.randint(0, len(data) - 1)
    return data[:position] + b'"' + data[position:]


def run(cases: int = 200, seed: int = 11, timeout: int = CASE_TIMEOUT_SECONDS) -> dict:
    """Run the fuzz cases and return the counts."""

    seeds = sorted(path for path in CORPUS.iterdir() if path.is_file())
    if not seeds:
        raise SystemExit("no corpus files in %s" % CORPUS)
    payloads = [path.read_bytes() for path in seeds]
    rng = random.Random(seed)
    crashed = 0
    timeouts = 0
    crashes = []
    codes = {}
    started = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        left = Path(tmp) / "left.csv"
        right = Path(tmp) / "right.csv"
        for index in range(cases):
            base = payloads[index % len(payloads)]
            other = payloads[(index + 1) % len(payloads)]
            mutated = _mutate(base, rng)
            if index % 2:
                left.write_bytes(other)
                right.write_bytes(mutated)
            else:
                left.write_bytes(mutated)
                right.write_bytes(other)
            command = [sys.executable, "-m", "ledgerdiff", str(left), str(right)]
            try:
                completed = subprocess.run(
                    command,
                    cwd=str(ROOT),
                    capture_output=True,
                    timeout=timeout if timeout > 0 else None,
                )
            except subprocess.TimeoutExpired:
                timeouts += 1
                crashed += 1
                crashes.append(
                    "case %d: exceeded the %d second budget" % (index, timeout)
                )
                continue
            code = completed.returncode
            codes[code] = codes.get(code, 0) + 1
            if b"Traceback" in completed.stderr:
                crashed += 1
                crashes.append("case %d: traceback on stderr" % index)
            elif code not in ALLOWED_EXIT_CODES:
                crashed += 1
                crashes.append("case %d: exit code %s" % (index, code))
    return {
        "cases": cases,
        "seed": seed,
        "timeouts": timeouts,
        "corpus_files": len(seeds),
        "crashed": crashed,
        "crashes": crashes,
        "exit_codes": dict(sorted(codes.items())),
        "seconds": time.perf_counter() - started,
    }


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Fuzz the LedgerDiff command line with a committed corpus.")
    parser.add_argument("--cases", type=int, default=200, help="number of mutations (default 200)")
    parser.add_argument("--seed", type=int, default=11, help="mutation seed (default 11)")
    args = parser.parse_args()
    if args.cases < 0:
        parser.error("--cases cannot be negative")
    report = run(args.cases, args.seed)
    print("seed: %d" % report["seed"])
    print("corpus files: %d" % report["corpus_files"])
    print("cases: %d" % report["cases"])
    print("crashes: %d" % report["crashed"])
    print("timeouts: %d" % report["timeouts"])
    print("exit codes: %s" % ", ".join("%s x%d" % item for item in report["exit_codes"].items()))
    print("seconds: %.3f" % report["seconds"])
    for line in report["crashes"][:10]:
        print("  " + line)
    return 0 if report["crashed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main_cli())
