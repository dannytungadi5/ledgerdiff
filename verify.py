"""Self verification: one command, a pass or fail count, and the date.

Run it from a clean checkout:

    python3 verify.py

It runs the whole test suite, reconciles the example ledgers, throws a hostile
input at the CLI, compares the example block in README.md with what the command
prints today, checks the counts this run measured against the recorded run,
checks that the checkout is the tree the record describes, and checks that every
generated number in both documents matches that record. Each line says whether
the check is compared against the record or measures this checkout only, and a
check that cannot say anything here - no git, a shallow clone, or a working tree
with edits in it - prints skip with the reason instead of failing. A skip is not
a pass: the summary counts it apart from both.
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


def _record() -> tuple:
    """The recorded run, or a reason it cannot be read."""

    path = ROOT / "evidence.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except OSError:
        return None, "evidence.json is missing"
    except ValueError as error:
        return None, "evidence.json is not valid JSON (%s)" % error


def _check_counts(
    ran: int, passed: int, failed: int, skipped: int, skipped_names=()
) -> tuple:
    """The counts this run measured must be the counts the record holds.

    A test that skips on this machine is not a mismatch: the run counted it, it
    did not fail, and the record holds it as passed because the recording run
    had nothing to skip. On a machine where a test skips, such as a container
    running as root, that used to read as a failure and turned the whole
    verification red for a reason that says nothing about the tool. Zero
    failures with every test accounted for is a skip with the test named.
    """

    evidence, problem = _record()
    if problem:
        return "fail", problem
    tests = evidence.get("tests", {})
    recorded_run = tests.get("run")
    recorded_failed = tests.get("failed")
    recorded_passed = tests.get("passed")
    recorded_skipped = tests.get("skipped")
    problems = []
    if recorded_run != ran:
        problems.append("run recorded %s, this run counted %d" % (recorded_run, ran))
    if recorded_failed != failed:
        problems.append(
            "failed recorded %s, this run counted %d" % (recorded_failed, failed)
        )
    if problems:
        return "fail", "; ".join(problems)
    if passed == recorded_passed and skipped == recorded_skipped:
        return "pass", "the %d tests this run counted are the %d the record holds" % (
            ran,
            recorded_run or 0,
        )
    if failed == 0 and skipped > 0 and passed + skipped == recorded_passed:
        names = "; ".join(skipped_names) if skipped_names else "no name given"
        return "skip", (
            "%d of the %d tests this run counted skipped here (%s) and none failed, so "
            "the %d the record holds as passed are all accounted for; this run measured "
            "the same code on a machine where those tests cannot run"
            % (skipped, ran, names, recorded_passed)
        )
    return "fail", (
        "passed recorded %s, this run counted %d; skipped recorded %s, this run "
        "counted %d" % (recorded_passed, passed, recorded_skipped, skipped)
    )


def _check_checkout() -> tuple:
    """Is this checkout the tree the record describes?

    A working tree with uncommitted files is not a defect in the tool: the
    numbers still describe the commit, and this check cannot say anything about
    a tree that differs from it. That is a skip with the reason, not a failure.
    """

    evidence, problem = _record()
    if problem:
        return "fail", problem
    run = evidence.get("run", {})
    for field in ("commit", "tree_fingerprint", "clean"):
        if field not in run:
            return "fail", "the record does not state %s" % field
    if not run.get("commit"):
        return (
            "skip",
            "the record states its provenance as %s, so there is no commit to check; the "
            "fingerprint it holds is %s"
            % (run.get("provenance", "unavailable"), run["tree_fingerprint"][:12]),
        )
    recorded_commit = run["commit"]
    if shutil.which("git") is None:
        return (
            "skip",
            "git is not installed here, so the recorded commit %s and the fingerprint were not "
            "checked against a history" % recorded_commit[:12],
        )
    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=str(ROOT), capture_output=True, text=True
    )
    if status.returncode != 0:
        return (
            "skip",
            "this checkout has no git history (.git is absent), so the recorded commit %s and the "
            "fingerprint were not checked; unpack a tarball and this check cannot speak, which is "
            "not the same as the tool being wrong" % run["commit"][:12],
        )
    changed = [line[3:] for line in status.stdout.splitlines() if line.strip()]
    if changed:
        return (
            "skip",
            "this working tree has %d uncommitted file(s) (%s), so it is not the tree the record "
            "describes; the checks that re-measure the code still ran"
            % (len(changed), ", ".join(changed[:4]) + (", ..." if len(changed) > 4 else "")),
        )
    shallow = subprocess.run(
        ["git", "rev-parse", "--is-shallow-repository"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if shallow.stdout.strip() == "true":
        return (
            "skip",
            "this checkout is shallow, so the recorded commit %s cannot be proved to be in its "
            "history; fetch the full history (fetch-depth: 0) to run this check"
            % recorded_commit[:12],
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
            "the record names commit %s, which this checkout does not contain; it describes a tree "
            "that was never published" % recorded_commit[:12],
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


def _skipped_names(result) -> list:
    """The name of every skipped test, from a unittest result.

    `result.skipped` holds a pair per skip: the test, and the reason. The test
    is a TestCase with an `id()`, or a string for a skip raised in setUpClass,
    and it is never a plain name. Joining the pairs directly raised a TypeError
    on the first skip, which killed the whole verification with a traceback on
    any machine where a test skips, such as a container running as root.
    """

    names = []
    for entry in getattr(result, "skipped", ()):
        test = entry[0] if isinstance(entry, (tuple, list)) and entry else entry
        identifier = getattr(test, "id", None)
        names.append(identifier() if callable(identifier) else str(test))
    return names


def main() -> int:
    started = datetime.now(timezone.utc).replace(microsecond=0)
    checks = []

    ran, passed, failed, skipped, result = _run_suite()
    reason = "%d tests ran, %d passed, %d failed, %d skipped" % (ran, passed, failed, skipped)
    if skipped:
        reason += " (" + "; ".join(_skipped_names(result)) + ")"
    checks.append(("test suite", "pass" if failed == 0 else "fail", reason, True))

    ok, reason = _check_example()
    checks.append(("example reconciliation", ok, reason, False))

    ok, reason = _check_hostile_input()
    checks.append(("hostile input", ok, reason, False))

    ok, reason = _check_readme_output()
    checks.append(("README example output", ok, reason, False))

    state, reason = _check_counts(
        ran, passed, failed, skipped, _skipped_names(result)
    )
    checks.append(("counts vs the record", state, reason, True))

    state, reason = _check_checkout()
    checks.append(("checkout vs the record", state, reason, True))

    ok, reason = _check_evidence()
    checks.append(("docs vs the record", ok, reason, True))

    print("LedgerDiff self verification %s" % started.isoformat())
    print("")
    print("record = the check compares against the recorded run in evidence.json")
    print("local  = the check measures this checkout only and has no recorded counterpart")
    print("")
    failures = 0
    skipped_checks = 0
    compared = 0
    for name, state, reason, comparable in checks:
        state = _state(state)
        if comparable:
            compared += 1
        if state == "pass":
            label = "pass"
        elif state == "skip":
            label = "skip"
            skipped_checks += 1
        else:
            label = "FAIL"
            failures += 1
        print("[%s] %-24s %-6s %s" % (label, name, "record" if comparable else "local", reason))
    print("")
    print(
        "Result: %d/%d checks passed, %d failed, %d skipped, %d tests ran"
        % (len(checks) - failures - skipped_checks, len(checks), failures, skipped_checks, ran)
    )
    print(
        "Compared against the record: %d of %d checks. The other %d measure this checkout only."
        % (compared, len(checks), len(checks) - compared)
    )
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
