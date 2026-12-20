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
        "why": "Twelve rows share a key on one side and three on the other, and no amount is equal, so more than seven rows are left after the best pairing and the rest are paired greedily.",
        "left": HEADER
        + "".join("K1,AC-1,%d.00,2026-01-01\n" % (index + 1) for index in range(12)),
        "right": HEADER
        + "".join("K1,AC-1,%d.00,2026-01-01\n" % (index + 101) for index in range(3)),
        "args": [],
    },
    {
        "code": "possible_double_post",
        "why": "Two rows on the left carry the same account, amount and day under different keys, and the right has only one of them, so the extra one looks like a second posting.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK2,AC-1,10.00,2026-01-01\n",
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
        "why": "The two timestamps fall on the same UTC day but on different local days, so the day comparison holds while the two ledgers disagree about the date.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01T23:30:00Z\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-02T06:30:00+07:00\n",
        "args": [],
    },
    {
        "code": "ambiguous_pairing",
        "why": "Two pairings explain the key equally well, so the report shows the alternative it did not take.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-1,20.00,2026-01-01\n",
        "right": HEADER + "K1,AC-1,15.00,2026-01-01\nK1,AC-1,15.00,2026-01-02\n",
        "args": [],
    },
    {
        "code": "duplicate_field_order",
        "why": "Two rows on one side hold the same values assigned to different columns.",
        "left": "id,amount,date,note,ref\n"
        + "K1,10.00,2026-01-01,rent,R1\nK1,10.00,2026-01-01,R1,rent\n",
        "right": "id,amount,date,note,ref\nK1,10.00,2026-01-01,rent,R1\n",
        "args": [],
    },
    {
        "code": "naive_assumed_utc",
        "why": "One side carries no UTC offset and is read as UTC, so the two timestamps agree on the day.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01T09:00:00\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01T09:00:00Z\n",
        "args": [],
    },
    {
        "code": "balance_skipped",
        "why": "A row has no usable amount, so the account total is not compared and the run says why.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\nK2,AC-1,oops,2026-01-02\n",
        "right": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "args": ["--account-column", "account"],
    },
    {
        "code": "column_missing_in_a",
        "why": "A column exists on one side only, and the comparison names the side that lacks it.",
        "left": HEADER + "K1,AC-1,10.00,2026-01-01\n",
        "right": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,rent\n",
        "args": ["--compare-all"],
    },
    {
        "code": "column_missing_in_file",
        "why": "One file in a directory lacks a column the other files carry, and the file is named.",
        "left_files": {
            "AC-1.csv": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,rent\n",
            "AC-2.csv": "id,account,amount,date\nK2,AC-2,20.00,2026-01-02\n",
        },
        "right_files": {
            "AC-1.csv": "id,account,amount,date,note\nK1,AC-1,10.00,2026-01-01,rent\n",
            "AC-2.csv": "id,account,amount,date,note\nK2,AC-2,20.00,2026-01-02,fee\n",
        },
        "args": ["--compare-all"],
    },
]


def _run(args, left_text, right_text, root, left_files=None, right_files=None):
    if left_files or right_files:
        left = root / "left"
        right = root / "right"
        for directory, files in ((left, left_files), (right, right_files)):
            directory.mkdir(parents=True, exist_ok=True)
            for name, text in (files or {}).items():
                (directory / name).write_text(text, encoding="utf-8")
    else:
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


def _reason_codes(output):
    """Every reason code the run actually printed as a reason or a note."""

    return re.findall(r"^\s*\d+\.\s+([a-z_]+)\s", output, re.M)


def _block(output, code):
    """The lines that carry this reason, plus the counts and the summary.

    The page prints this as a quotation, not as the whole output: the run also
    prints its settings, the two file descriptions and the decision list, and
    quoting those twenty times over would bury the one line that matters. What
    is quoted is exactly the lines of that run that name this reason, plus its
    counts and its summary line, taken from the run rather than written here.
    """

    lines = []
    for line in output.splitlines():
        stripped = line.strip()
        if line.startswith(("Summary:", "Differences:", "Notes:")):
            lines.append(line)
            continue
        if code not in line:
            continue
        if re.match(r"^[0-9a-f]{9,}\s", stripped):
            continue  # a decision line that happens to name the code
        lines.append(line)
    return "\n".join(lines)


def build():
    parts = [
        "# How LedgerDiff decides, one example per reason\n",
        "This page has 27 examples. That is the whole finding vocabulary: the 15 difference codes",
        "and the 12 note codes listed under `Reasons in the report` in the README, one example",
        "each. `tests/test_how.py` reads those two lists out of the README and fails if this page",
        "covers a different set, so the count on this line and the set below cannot drift apart.\n",
        "**Findings here, repairs there.** A finding is a verdict about a row, and the 27 codes",
        "below are all of them. A repair is not a verdict: it says how a cell or a line was read,",
        "it is recorded per file under `Files`, and it is listed in the README with the other",
        "repairs rather than demonstrated here. Two codes are both, and only two: a cell the",
        "reader could not parse is the repair `unparseable_amount` or `unparseable_date`, and the",
        "row that carries it is the finding of the same name, which is why those two examples",
        "show a run that also exits 3. The rest of the repair vocabulary - `crlf`, `bom`,",
        "`two_digit_year`, `currency_marker`, `short_row` and the others - never appears as a",
        "finding, and `tests/test_how.py` checks that the overlap is exactly those two.\n",
        "Every block below quotes a run of the command above it, on the fixture shown: the lines",
        "of that run that carry the reason, plus its counts and its summary line. It is a quote of",
        "that output, not the whole of it, and the run is checked to have printed the reason it",
        "demonstrates. `tests/test_how.py` re-runs every case and fails when a block stops matching,",
        "so this page cannot drift from the tool.\n",
        "The fixtures are two small ledgers. The column names are the defaults: `id` for the key,",
        "`amount`, `date`, and `account` where the run uses one.\n",
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for case in CASES:
            completed = _run(
                case["args"],
                case.get("left", ""),
                case.get("right", ""),
                root,
                case.get("left_files"),
                case.get("right_files"),
            )
            output = completed.stdout + completed.stderr
            printed = _reason_codes(output)
            if case["code"] not in printed:
                # The fixture has to trigger the reason it demonstrates. A
                # block that merely mentions the code somewhere would let this
                # page describe behaviour the run never showed.
                raise SystemExit(
                    "fixture for %r did not print it; the run printed %s"
                    % (case["code"], ", ".join(printed) or "nothing")
                )
            block = _block(output, case["code"])
            if not block:
                raise SystemExit("no output carries %r" % case["code"])
            flags = " ".join(case["args"])
            parts.append("## `%s`\n" % case["code"])
            parts.append(case["why"] + "\n")
            parts.append("```")
            inputs = "left/ right/" if case.get("left_files") or case.get("right_files") else "left.csv right.csv"
            parts.append(
                "python3 -m ledgerdiff %s%s   # exit %d"
                % (flags + " " if flags else "", inputs, completed.returncode)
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
