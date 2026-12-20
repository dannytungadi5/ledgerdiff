"""Self verification: one command, a pass or fail count, and the date.

Run it from a clean checkout:

    python3 verify.py

It runs the whole test suite, reconciles the example ledgers, throws a hostile
input at the CLI, compares the example block in README.md with what the command
prints today, checks that the test counts stated in README.md and RESULTS.md
match what this run measured, and checks that every generated number in both
documents still matches the recorded run in evidence.json. Every check prints
pass or fail with a one line reason.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from ledgerdiff.csvio import read_table  # noqa: E402
from ledgerdiff.matching import MatchConfig, match, prepare_table  # noqa: E402
from ledgerdiff.report import render_json  # noqa: E402


def _run_suite() -> tuple:
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
    ran = result.testsRun
    failed = len(result.failures) + len(result.errors)
    skipped = len(result.skipped)
    return ran, ran - failed - skipped, failed, skipped, result


def _check_example() -> tuple:
    left_table = read_table(str(ROOT / "examples" / "ledger_a.csv"))
    right_table = read_table(str(ROOT / "examples" / "ledger_b.csv"))
    config = MatchConfig()
    left = prepare_table(left_table, "a", config)
    right = prepare_table(right_table, "b", config)
    result = match(left, right, config)
    payload = json.loads(render_json(result, config, left, right))
    expected = {
        "amount_outside_tolerance",
        "only_in_a",
        "only_in_b",
        "duplicate_count_mismatch",
    }
    found = {finding["code"] for finding in payload["differences"]}
    ok = payload["summary"]["exit_code"] == 1 and expected.issubset(found)
    reason = "%d differences, exit code %s, reasons %s" % (
        payload["summary"]["differences"],
        payload["summary"]["exit_code"],
        ", ".join(sorted(found)),
    )
    return ok, reason


def _check_hostile_input() -> tuple:
    with tempfile.TemporaryDirectory() as tmp:
        left = Path(tmp) / "binary.dat"
        right = Path(tmp) / "right.csv"
        left.write_bytes(bytes(range(256)) * 8)
        right.write_text("id,amount,date\nA1,10,2026-01-01\n", encoding="utf-8")
        completed = subprocess.run(
            [sys.executable, "-m", "ledgerdiff", str(left), str(right)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        ok = (
            completed.returncode in (0, 1, 3)
            and "Traceback" not in completed.stderr
        )
        reason = "exit code %d, no traceback: %s" % (
            completed.returncode,
            "Traceback" not in completed.stderr,
        )
        return ok, reason


def _check_readme_output() -> tuple:
    """The example block in README.md must be what the command prints today."""

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    heading = readme.find("## Real output")
    if heading < 0:
        return False, "README has no 'Real output' section"
    fence = readme.find("```", heading)
    if fence < 0:
        return False, "README 'Real output' section has no code block"
    end = readme.find("```", fence + 3)
    if end < 0:
        return False, "README 'Real output' block is not closed"
    stated = readme[fence + 3 : end].strip("\n")
    completed = subprocess.run(
        [sys.executable, "-m", "ledgerdiff", "examples/ledger_a.csv", "examples/ledger_b.csv"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    actual = completed.stdout.strip("\n")
    if stated == actual:
        return True, "the README example block matches this run line for line"
    stated_lines = stated.splitlines()
    actual_lines = actual.splitlines()
    for index in range(min(len(stated_lines), len(actual_lines))):
        if stated_lines[index] != actual_lines[index]:
            return (
                False,
                "line %d of the README example differs: README %r, run %r"
                % (index + 1, stated_lines[index], actual_lines[index]),
            )
    return (
        False,
        "the README example has %d lines, the run printed %d"
        % (len(stated_lines), len(actual_lines)),
    )


def _check_results_numbers(ran: int) -> tuple:
    """RESULTS.md must quote the same test count this run measured."""

    results = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
    stated = re.findall(r"Ran (\d+) tests in", results)
    listed = re.findall(r"- tests run: (\d+)", results)
    if not stated or not listed:
        return False, "RESULTS.md does not state a test count"
    values = {int(value) for value in stated} | {int(value) for value in listed}
    if values == {ran}:
        return True, "RESULTS.md states %d tests, this run counted %d" % (ran, ran)
    return False, "RESULTS.md states %s, this run counted %d" % (
        ", ".join(str(value) for value in sorted(values)),
        ran,
    )


def _readme_numbers() -> tuple:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    match_obj = re.search(r"(\d+)\s+tests", readme)
    if not match_obj:
        return None
    return int(match_obj.group(1))


def _check_evidence() -> tuple:
    """Every generated number in README.md and RESULTS.md must match evidence.json."""

    completed = subprocess.run(
        [sys.executable, str(ROOT / "render_evidence.py"), "--check"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    output = (completed.stdout + completed.stderr).strip()
    ok = completed.returncode == 0
    if ok:
        return True, output or "the documents match evidence.json"
    return False, output or "render_evidence.py --check exited %d" % completed.returncode


def main() -> int:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    checks = []

    ran, passed, failed, skipped, result = _run_suite()
    reason = "%d tests ran, %d passed, %d failed, %d skipped" % (ran, passed, failed, skipped)
    if skipped:
        reason += " (" + "; ".join(name for name, why in result.skipped) + ")"
    checks.append(("test suite", failed == 0, reason))

    ok, reason = _check_example()
    checks.append(("example reconciliation", ok, reason))

    ok, reason = _check_hostile_input()
    checks.append(("hostile input", ok, reason))

    ok, reason = _check_readme_output()
    checks.append(("README example output", ok, reason))

    ok, reason = _check_results_numbers(ran)
    checks.append(("RESULTS test count", ok, reason))

    ok, reason = _check_evidence()
    checks.append(("docs from evidence", ok, reason))

    stated = _readme_numbers()
    ok = stated == ran
    checks.append(
        (
            "README test count",
            ok,
            "README states %s, this run counted %d" % (stated, ran),
        )
    )

    print("LedgerDiff self verification %s" % started.isoformat())
    print("")
    failures = 0
    for name, ok, reason in checks:
        print("[%s] %-24s %s" % ("pass" if ok else "FAIL", name, reason))
        if not ok:
            failures += 1
    print("")
    print(
        "Result: %d/%d checks passed, %d failed, %d tests ran"
        % (len(checks) - failures, len(checks), failures, ran)
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
