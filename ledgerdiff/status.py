"""Exit status for one reconciliation.

The status is a property of the result, not of the renderer, so the text
report, the JSON report and the process exit code all read it from here.
"""

from __future__ import annotations

from typing import Iterable

EXIT_OK = 0
EXIT_DIFFERENCES = 1
EXIT_USAGE = 2
EXIT_INPUT = 3
EXIT_OUTPUT = 4

UNREADABLE_CODES = ("unparseable_amount", "unparseable_date")


class OutputError(Exception):
    """The report could not be written.

    Kept separate from an input failure so a caller can tell a broken pipe or
    a full disk from a ledger it could not read.
    """

STATUS_MEANINGS = {
    EXIT_OK: "the two ledgers reconcile",
    EXIT_DIFFERENCES: "at least one difference was found",
    EXIT_USAGE: "the command line was wrong",
    EXIT_INPUT: "an input could not be read as a ledger",
    EXIT_OUTPUT: "the report, or the run's own scratch file, could not be written",
}


def has_unreadable_values(findings: Iterable) -> bool:
    """True when a row carried a value the tool could not convert at all."""

    return any(finding.code in UNREADABLE_CODES for finding in findings)


def exit_code_for(result) -> int:
    """The status one reconciliation deserves."""

    if has_unreadable_values(result.findings):
        return EXIT_INPUT
    return EXIT_DIFFERENCES if result.differences else EXIT_OK
