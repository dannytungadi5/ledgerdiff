"""Self verification: one command, a pass or fail count, and the date.

Run it from a clean checkout:

    python3 verify.py

It runs the whole test suite, reconciles the example ledgers, throws a hostile
input at the CLI, and checks that the numbers stated in README.md match what
this run measured. Every check prints pass or fail with a one line reason.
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


def _readme_numbers() -> tuple:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    match_obj = re.search(r"(\d+)\s+tests", readme)
    if not match_obj:
        return None
    return int(match_obj.group(1))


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
