"""Record one measurement run into evidence.json.

Runs the four published commands, keeps both the numbers they printed and the
text they printed, and writes them to `evidence.json` with the window they were
measured in. `render_evidence.py` then puts those numbers into README.md and
RESULTS.md, so the two documents cannot drift from the run or from each other.

    python3 record_evidence.py

`verify.py` reads README.md and RESULTS.md, and one of its checks runs
`render_evidence.py --check`, so the documents have to be current before verify
can pass. This script therefore runs verify, renders, and runs verify again
until the transcript stops changing, then records that stable transcript. If a
check is still failing at the end it exits 1 and the documents say so.
"""

from __future__ import annotations

import json
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_PASSES = 4


def _run(command: list) -> str:
    completed = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True)
    return completed.stdout + completed.stderr


def _first(pattern: str, text: str, cast=float, default=None):
    found = re.search(pattern, text)
    if not found:
        if default is None:
            raise SystemExit("could not read %r from the output" % pattern)
        return default
    return cast(found.group(1))


def _measure_tests() -> dict:
    output = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."])
    run = _first(r"Ran (\d+) tests", output, int)
    failed = _first(r"failures=(\d+)", output, int, default=0) + _first(
        r"errors=(\d+)", output, int, default=0
    )
    if "FAILED" in output and failed == 0:
        failed = 1
    skipped = _first(r"skipped=(\d+)", output, int, default=0)
    tail = "\n".join(output.strip("\n").splitlines()[-5:])
    return {
        "run": run,
        "seconds": _first(r"Ran \d+ tests in ([\d.]+)s", output),
        "failed": failed,
        "skipped": skipped,
        "discovered": run,
        "passed": run - failed - skipped,
        "tail": tail,
    }


def _measure_fuzz() -> dict:
    output = _run([sys.executable, "fuzz.py", "--cases", "300"])
    return {
        "cases": _first(r"cases: (\d+)", output, int),
        "corpus_files": _first(r"corpus files: (\d+)", output, int),
        "crashes": _first(r"crashes: (\d+)", output, int),
        "timeouts": _first(r"timeouts: (\d+)", output, int),
        "seconds": _first(r"seconds: ([\d.]+)", output),
        "output": output.strip("\n"),
    }


def _measure_benchmark() -> dict:
    output = _run([sys.executable, "benchmark.py"])
    return {
        "rows_a": _first(r"rows in a: (\d+)", output, int),
        "rows_b": _first(r"rows in b: (\d+)", output, int),
        "matched": _first(r"matched rows: (\d+)", output, int),
        "differences": _first(r"differences: (\d+)", output, int),
        "seconds": _first(r"seconds: ([\d.]+)", output),
        "peak_memory_mib": _first(r"peak memory MiB: ([\d.]+)", output),
        "output": output.strip("\n"),
    }


def _measure_verify() -> dict:
    output = _run([sys.executable, "verify.py"]).strip("\n")
    checks = _first(r"Result: (\d+)/", output, int)
    failed = _first(r"checks passed, (\d+) failed", output, int)
    return {
        "checks": checks,
        "passed": checks - failed,
        "failed": failed,
        "output": output,
    }


def _stable(transcript: str) -> str:
    """The transcript without its timestamp line, for comparing two runs."""

    return "\n".join(
        line for line in transcript.splitlines() if not line.startswith("LedgerDiff self verification")
    )


def _render(write: bool) -> str:
    flag = "--write" if write else "--check"
    return _run([sys.executable, "render_evidence.py", flag]).strip("\n")


def main() -> int:
    started = datetime.now(timezone.utc).replace(microsecond=0)

    tests = _measure_tests()
    fuzz = _measure_fuzz()
    benchmark = _measure_benchmark()

    verify = _measure_verify()
    evidence = {
        "run": {
            "date": started.strftime("%Y-%m-%d"),
            "window": "",
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "tests": tests,
        "verify": verify,
        "fuzz": fuzz,
        "benchmark": benchmark,
    }

    previous = None
    for _ in range(MAX_PASSES):
        evidence["verify"] = verify
        (ROOT / "evidence.json").write_text(
            json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
        )
        _render(write=True)
        fresh = _measure_verify()
        if _stable(fresh["output"]) == _stable(verify["output"]):
            verify = fresh
            evidence["verify"] = fresh
            break
        verify = fresh
    else:
        print("verify did not settle after %d passes" % MAX_PASSES, file=sys.stderr)

    finished = datetime.now(timezone.utc).replace(microsecond=0)
    evidence["run"]["window"] = "%s to %s UTC" % (
        started.strftime("%H:%M"),
        finished.strftime("%H:%M"),
    )
    evidence["verify"] = verify
    (ROOT / "evidence.json").write_text(
        json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
    )
    rendered = _render(write=True)
    checked = _render(write=False)

    print(json.dumps(evidence["run"], indent=2))
    print(json.dumps({key: evidence[key] for key in ("tests", "verify")}, indent=2))
    print("render --write: %s" % rendered)
    print("render --check: %s" % checked)
    return 0 if evidence["verify"]["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
