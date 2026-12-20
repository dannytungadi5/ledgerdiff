"""Self verification: one command, a pass or fail count, and the date.

Run it from a clean checkout:

    python3 verify.py

It runs the whole test suite, reconciles the example ledgers, throws a hostile
input at the CLI, compares the example block in README.md with what the command
prints today, checks that the recorded run in evidence.json still describes this
tree, and checks that every generated number in both documents matches that
recorded run. The fourth and fifth checks measure; the sixth only compares
documents to the record. Every check prints pass or fail with a one line reason.
"""

from __future__ import annotations

import io
import json
import shutil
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
    return ("pass" if ok else "fail"), reason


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
        return ("pass" if ok else "fail"), reason


def _check_readme_output() -> tuple:
    """The example block in README.md must be what the command prints today."""

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    heading = readme.find("## Real output")
    if heading < 0:
        return "fail", "README has no 'Real output' section"
    fence = readme.find("```", heading)
    if fence < 0:
        return "fail", "README 'Real output' section has no code block"
    end = readme.find("```", fence + 3)
    if end < 0:
        return "fail", "README 'Real output' block is not closed"
    stated = readme[fence + 3 : end].strip("\n")
    completed = subprocess.run(
        [sys.executable, "-m", "ledgerdiff", "examples/ledger_a.csv", "examples/ledger_b.csv"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    actual = completed.stdout.strip("\n")
    if stated == actual:
        return "pass", "the README example block matches this run line for line"
    stated_lines = stated.splitlines()
    actual_lines = actual.splitlines()
    for index in range(min(len(stated_lines), len(actual_lines))):
        if stated_lines[index] != actual_lines[index]:
            return (
                "fail",
                "line %d of the README example differs: README %r, run %r"
                % (index + 1, stated_lines[index], actual_lines[index]),
            )
    return (
        False,
        "the README example has %d lines, the run printed %d"
        % (len(stated_lines), len(actual_lines)),
    )


def _check_evidence_matches_tree(ran: int, passed: int, failed: int, skipped: int) -> tuple:
    """The recorded run must still describe the tree this is running on."""

    path = ROOT / "evidence.json"
    try:
        evidence = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return "fail", "evidence.json is missing"
    except ValueError as error:
        return "fail", "evidence.json is not valid JSON (%s)" % error
    tests = evidence.get("tests", {})
    run = evidence.get("run", {})
    problems = []
    for name, measured in (
        ("run", ran),
        ("passed", passed),
        ("failed", failed),
        ("skipped", skipped),
    ):
        recorded = tests.get(name)
        if recorded != measured:
            problems.append("%s recorded %s, this run counted %d" % (name, recorded, measured))
    for field in ("commit", "tree_fingerprint", "clean"):
        if field not in run:
            problems.append("the record does not state %s" % field)
    if problems:
        return "fail", "; ".join(problems)
    recorded_commit = run["commit"]
    if shutil.which("git") is None:
        return (
            "skip",
            "git is not installed here, so the recorded commit %s and the fingerprint "
            "were not checked against a history; the counts above were checked"
            % recorded_commit[:12],
        )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True
    )
    if head.returncode != 0:
        return "fail", "this checkout has no git history, so the recorded commit cannot be checked"
    shallow = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if shallow.stdout.strip() == "true":
        return (
            "fail",
            "this checkout is shallow, so the recorded commit %s cannot be proved to be in its history; "
            "fetch the full history (fetch-depth: 0) to run this check" % recorded_commit[:12],
        )
    ancestry = subprocess.run(
        ["git", "merge-base", "--is-ancestor", recorded_commit, "HEAD"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if ancestry.returncode != 0:
        return (
            "fail",
            "the record names commit %s, which this checkout does not contain; it describes a tree that was never published"
            % recorded_commit[:12],
        )
    try:
        from record_evidence import tree_fingerprint
    except Exception as error:  # pragma: no cover - only if the file is missing
        return "fail", "the fingerprint cannot be recomputed (%s)" % error
    current = tree_fingerprint()
    if current != run["tree_fingerprint"]:
        return (
            "fail",
            "the tree has changed since the numbers were recorded: recorded %s, this tree %s"
            % (run["tree_fingerprint"][:12], current[:12]),
        )
    return "pass", "commit %s is in this history and the tree fingerprint still matches (%s)" % (
        recorded_commit[:12],
        current[:12],
    )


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
        return "pass", output or "the documents match evidence.json"
    return "fail", output or "render_evidence.py --check exited %d" % completed.returncode


def _state(value) -> str:
    """A check's outcome as one of pass, fail or skip.

    A check that returns a bare True or False is still counted correctly, so a
    new check cannot quietly turn every row into a failure by returning a bool
    where the summary expects a word.
    """

    if value is True:
        return "pass"
    if value is False:
        return "fail"
    return value if value in ("pass", "fail", "skip") else "fail"


def main() -> int:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    checks = []

    ran, passed, failed, skipped, result = _run_suite()
    reason = "%d tests ran, %d passed, %d failed, %d skipped" % (ran, passed, failed, skipped)
    if skipped:
        reason += " (" + "; ".join(name for name, why in result.skipped) + ")"
    checks.append(("test suite", "pass" if failed == 0 else "fail", reason))

    ok, reason = _check_example()
    checks.append(("example reconciliation", ok, reason))

    ok, reason = _check_hostile_input()
    checks.append(("hostile input", ok, reason))

    ok, reason = _check_readme_output()
    checks.append(("README example output", ok, reason))

    state, reason = _check_evidence_matches_tree(ran, passed, failed, skipped)
    checks.append(("evidence vs this tree", state, reason))

    ok, reason = _check_evidence()
    checks.append(("docs vs evidence", ok, reason))

    print("LedgerDiff self verification %s" % started.isoformat())
    print("")
    failures = 0
    skipped_checks = 0
    for name, state, reason in checks:
        state = _state(state)
        if state == "pass":
            label = "pass"
        elif state == "skip":
            label = "skip"
            skipped_checks += 1
        else:
            label = "FAIL"
            failures += 1
        print("[%s] %-24s %s" % (label, name, reason))
    print("")
    print(
        "Result: %d/%d checks passed, %d failed, %d skipped, %d tests ran"
        % (len(checks) - failures - skipped_checks, len(checks), failures, skipped_checks, ran)
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
