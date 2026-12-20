"""One command that shows the tool working, and the page that quotes it.

    python3 demo.py            # print the transcript
    python3 demo.py --write    # write DEMO.md from a real run

The demo builds two small ledgers in a temporary directory, runs the tool on
them twice, and prints each command with the output it really produced. Nothing
in the transcript is written by hand: `tests/test_demo.py` re-runs it and fails
when DEMO.md stops matching, the way `tests/test_how.py` holds HOW.md.

The first run compares two single files and exits 1 because the ledgers differ.
The second adds `--account-column`, so the same pair is reconciled one account
at a time; it also exits 1, and its summary shows the account that exists on one
side only, which the first run reports as rows.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "DEMO.md"

LEFT = (
    "id,account,amount,date\n"
    "TX-1001,AC-1,1250.00,2026-01-02\n"
    "TX-1002,AC-1,340.50,2026-01-03\n"
    "TX-1003,AC-1,90.00,2026-01-04\n"
    "TX-1004,AC-2,75.25,2026-01-05\n"
    "TX-1005,AC-2,10.00,2026-01-06\n"
)

RIGHT = (
    "id,account,amount,date\n"
    "TX-1001,AC-1,1250.00,2026-01-02\n"
    "TX-1002,AC-1,340.55,2026-01-03\n"
    "TX-1004,AC-2,75.25,2026-01-05\n"
    "TX-1006,AC-3,15.00,2026-01-07\n"
)

RUNS = [
    [],
    ["--account-column", "account"],
    ["--explain-key", "TX-1002"],
]

# The JSON report of this pair is about twenty kilobytes, which is not a page a
# person reads. The demo prints its first lines and says how many it did not
# print, and both numbers come from the run itself.
JSON_RUN = ["--format", "json", "--materiality"]
JSON_LINES = 30

INTRO = """# One command demo

Run this from a checkout:

```
python3 demo.py
```

`demo.py` writes the two ledgers below to a temporary directory, runs the tool on
them, and prints the command with the output it really produced. The transcript
on this page is the same run: `python3 demo.py --write` rewrites it, and
`tests/test_demo.py` re-runs the demo and fails when this page stops matching.

```
{left}
```

```
{right}
```
"""


def _run(args, root: Path):
    """Run the tool from the directory the ledgers are in.

    The paths in the report are then the ones a reader of this page sees, and
    the transcript does not carry the name of a temporary directory that changes
    on every run.
    """

    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(ROOT)
    return subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args, "left.csv", "right.csv"],
        cwd=str(root),
        capture_output=True,
        text=True,
        env=environment,
    )


def build() -> str:
    parts = [INTRO.format(left=LEFT.strip("\n"), right=RIGHT.strip("\n"))]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        left = root / "left.csv"
        right = root / "right.csv"
        left.write_text(LEFT, encoding="utf-8")
        right.write_text(RIGHT, encoding="utf-8")
        for args in RUNS:
            completed = _run(args, root)
            command = "python3 -m ledgerdiff %sleft.csv right.csv   # exit %d" % (
                " ".join(args) + " " if args else "",
                completed.returncode,
            )
            parts.append("```")
            parts.append(command)
            parts.append("```\n")
            parts.append("```")
            parts.append(completed.stdout.strip("\n"))
            parts.append("```\n")
        completed = _run(JSON_RUN, root)
        lines = completed.stdout.strip("\n").splitlines()
        parts.append("```")
        parts.append(
            "python3 -m ledgerdiff --format json left.csv right.csv   # exit %d, first %d of %d lines"
            % (completed.returncode, min(JSON_LINES, len(lines)), len(lines))
        )
        parts.append("```\n")
        parts.append("```")
        parts.extend(lines[:JSON_LINES])
        if len(lines) > JSON_LINES:
            parts.append("... %d more line(s) of the same report" % (len(lines) - JSON_LINES))
        parts.append("```\n")
    parts.append(
        "The first run exits 1 because the two ledgers differ, which is the answer to the\n"
        "question rather than a failure of the command. The second run reads the same pair\n"
        "one account at a time and reports `account_missing_in_a` for `AC-3`, the account\n"
        "that has rows on the right and none on the left, instead of leaving those rows to\n"
        "be counted one by one. The third asks what the run decided about one key and shows\n"
        "the group, its id and the rows it holds, so a reader can go from a line of the\n"
        "report to the decision behind it without running anything else. The fourth is the\n"
        "same reconciliation as JSON, which is what a script reads: the summary carries the\n"
        "exit code and the reason counts, and every finding and decision is an object with\n"
        "its own id. The JSON run also passes --materiality, which is off by\n"
        "default so that the report a reader already parses does not change shape:\n"
        "the `materiality` object lists one entry per reason code, how many findings\n"
        "carry it, and for the codes that carry money the total of their absolute\n"
        "amounts, so a reader sees at a glance which kind of difference is worth the\n"
        "most. The same block is printed in the text report when the flag is given.\n"
    )
    return "\n".join(parts)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    page = build()
    if "--write" in argv:
        PAGE.write_text(page + "\n", encoding="utf-8")
        print("DEMO.md written, %d runs" % len(RUNS))
        return 0
    print(page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
