"""Build HOW.md from real runs: one fixture per reason code.

Every block in the generated page is the literal output of the command shown
above it, so the page cannot describe behaviour the tool does not have.
`tests/test_how.py` re-runs every case and fails when a block has gone stale.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

HEADER = """id,account,amount,date
"""

CASES = [
    {
        "code": "only_in_a",
        "why": "The key exists on the left and nowhere on the right.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER,
        "args": [],
    },
    {
        "code": "only_in_b",
        "why": "The same, from the other side.",
        "left": HEADER,
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "amount_outside_tolerance",
        "why": "Both rows exist, the amounts differ by more than the tolerance.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.25,2026-01-01\n",
        "args": [],
    },
    {
        "code": "within_tolerance",
        "why": "The same pair, with a tolerance wide enough to absorb the difference.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.01,2026-01-01\n",
        "args": ["--tolerance", "0.05"],
    },
    {
        "code": "date_mismatch",
        "why": "The amounts agree and the dates do not.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-02-01\n",
        "args": [],
    },
    {
        "code": "duplicate_count_mismatch",
        "why": "One side posts the same row twice and the other posts it once.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "duplicate_exact",
        "why": "A duplicate that is identical on both sides is a note, not a difference.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "missing_key",
        "why": "A row with no key cannot be paired with anything.",
        "left": HEADER + ",AC-1,10.00,2026-01-01\n",
        "right": HEADER + ",AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "unparseable_amount",
        "why": "The amount cell is not a number.",
        "left": HEADER + "K1,AC-1,ten,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "unparseable_date",
        "why": "The date cell is not a date.",
        "left": HEADER + "K1,AC-1,10.00,last tuesday\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "balance_mismatch",
        "why": "The rows pair, but the account's total does not agree.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK2,AC-1,20.00,2026-01-02\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "balance_ok",
        "why": "The same shape with nothing missing: the account agrees.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "account_missing_in_b",
        "why": "A whole account exists on one side only.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-2,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "account_missing_in_a",
        "why": "The same, from the other side: the account exists only on the right.",
        "left": HEADER + "K1,AC-2,10.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "empty_account",
        "why": "A row whose account cell is empty is grouped with the other empty cells, and said once.",
        "left": HEADER + "K1,,10.00,2026-01-01\n",
        "right": HEADER + "K1,,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "field_mismatch",
        "why": "A column outside the key, amount and date differs, when that column is compared.",
        "left": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,rent\n",
        "right": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,fee\n",
        "args": ["--compare", "note"],
    },
    {
        "code": "column_missing_in_b",
        "why": "One file carries a column the other does not.",
        "left": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,rent\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--compare-all"],
    },
    {
        "code": "large_group_greedy",
        "why": "More than seven rows for one key remain after identical rows pair, so pairing goes greedy.",
        "left": HEADER
        + "".join("K1,AC-1,%d.00,2026-01-01\n" % (index + 1) for index in range(9)),
        "right": HEADER
        + "".join("K1,AC-1,%d.00,2026-01-01\n" % (index + 2) for index in range(9)),
        "args": [],
    },
    {
        "code": "possible_double_post",
        "why": "A row on one side looks like a second posting of a row on the other.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK2,AC-1,10.00,2026-01-03\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--double-post-hint"],
    },
    {
        "code": "day_precision",
        "why": "The comparison is by day, and one side carries a time of day.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01T09:30:00Z\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": [],
    },
    {
        "code": "date_timezone_conflict",
        "why": "The two sides state the same instant in different zones.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01T09:00:00+07:00\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01T02:00:00Z\n",
        "args": ["--date-granularity", "instant"],
    },
]


def _run(args, left_text, right_text, root):
    left = root / "left.csv"
    right = root / "right.csv"
    left.write_text(left_text, encoding="utf-8")
    right.write_text(right_text, encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args, str(left), str(right)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    return completed


def _block(output, code):
    """The lines that carry this reason, plus the counts and the summary."""

    lines = []
    for line in output.splitlines():
        stripped = line.strip()
        if line.startswith(("Summary:", "Differences:", "Notes:")):
            lines.append(line)
            continue
        if code not in line:
            continue
        if re.match(r"^[0-9a-f]{9}\s", stripped):
            continue  # a decision line that happens to name the code
        lines.append(line)
    return "\n".join(lines)


def build():
    parts = [
        "# How LedgerDiff decides, one example per reason\n",
        "Every block below is the literal output of the command above it, run on the fixture",
        "shown. `tests/test_how.py` re-runs every case and fails when a block stops matching,",
        "so this page cannot drift from the tool.\n",
        "The fixtures are two small ledgers. The column names are the defaults: `id` for the key,",
        "`amount`, `date`, and `account` where the run uses one.\n",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for case in CASES:
            completed = _run(case["args"], case["left"], case["right"], root)
            block = _block(completed.stdout + completed.stderr, case["code"])
            if not block:
                raise SystemExit("no output carries %r" % case["code"])
            flags = " ".join(case["args"])
            parts.append("## `%s`\n" % case["code"])
            parts.append(case["why"] + "\n")
            parts.append("```")
            parts.append(
                "python3 -m ledgerdiff %sleft.csv right.csv   # exit %d"
                % (flags + " " if flags else "", completed.returncode)
            )
            parts.append("```\n")
            parts.append("```")
            parts.append(block)
            parts.append("```\n")
    return "\n".join(parts)


if __name__ == "__main__":
    page = build()
    (ROOT / "HOW.md").write_text(page + "\n", encoding="utf-8")
    print("HOW.md written, %d cases" % len(CASES))
