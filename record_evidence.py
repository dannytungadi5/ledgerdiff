"""Record one measurement run into evidence.json.

Runs the four published commands, keeps both the numbers they printed and the
text they printed, and writes them to `evidence.json` with the window they were
measured in, the commit the tree came from, whether that tree was clean, and a
fingerprint of the tree itself. `render_evidence.py` then puts those numbers into
README.md and RESULTS.md, so the two documents cannot drift from the run.

    python3 record_evidence.py                # measure and record
    python3 record_evidence.py --fingerprint  # print this checkout's fingerprint

`verify.py` reads README.md and RESULTS.md, and one of its checks runs
`render_evidence.py --check`, so the documents have to be current before verify
can pass. This script therefore runs verify, renders, and runs verify again
until the transcript stops changing, then records that stable transcript. If a
check is still failing at the end it exits 1 and the documents say so.

The fingerprint covers every file git reports except the two documents this
script renders and the record itself. That makes it the same on the machine that
measured the numbers and on a clean checkout of the commit that publishes them,
and different on any tree whose code, tests, examples or scripts have moved.
"""

from __future__ import annotations

import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_PASSES = 4
# The two documents are generated from this record and the record itself is
# rewritten by this script, so all three are left out of the fingerprint: it
# covers the code, the tests, the examples and the scripts the numbers came from.
EXCLUDED_FROM_FINGERPRINT = {"evidence.json", "README.md", "RESULTS.md"}
EXCLUDED_PREFIXES = ("__pycache__/", ".git/", ".pytest_cache/", "build/", "dist/")
CI_WORKFLOW = "https://github.com/dannytungadi5/ledgerdiff/actions/workflows/verify.yml"


def _run(command: list) -> str:
    completed = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True)
    return completed.stdout + completed.stderr


def _git(*args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=str(ROOT), capture_output=True, text=True
    )
    return completed.stdout.strip()


def _git_lines(*args: str) -> list:
    """Git output split into lines, without touching the leading status column."""

    completed = subprocess.run(
        ["git", *args], cwd=str(ROOT), capture_output=True, text=True
    )
    return [line for line in completed.stdout.split("\n") if line.strip()]


def tree_fingerprint() -> str:
    """One hash over every file git reports, except the evidence file itself."""

    listed = _git("ls-files", "--cached", "--others", "--exclude-standard")
    paths = sorted(
        path
        for path in listed.splitlines()
        if path
        and path not in EXCLUDED_FROM_FINGERPRINT
        and not path.startswith(EXCLUDED_PREFIXES)
        and not path.endswith((".pyc", ".pyo"))
    )
    digest = hashlib.sha1()
    for path in paths:
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha1((ROOT / path).read_bytes()).hexdigest().encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def provenance() -> dict:
    """Where this tree came from, or an explicit statement that it is unknown.

    A tree unpacked from a tarball has no commit and no status. Recording that as
    a clean checkout with an empty commit would be a claim the recorder cannot
    make, so the state is named instead, and `verify.py` reads it as a skip.
    """

    if shutil.which("git") is None:
        return {
            "commit": None,
            "clean": None,
            "changed_files": [],
            "provenance": "unavailable: git is not installed",
            "tree_fingerprint": tree_fingerprint(),
            "ci_workflow": CI_WORKFLOW,
        }
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(ROOT), capture_output=True, text=True
    )
    if head.returncode != 0:
        return {
            "commit": None,
            "clean": None,
            "changed_files": [],
            "provenance": "unavailable: this checkout has no commit",
            "tree_fingerprint": tree_fingerprint(),
            "ci_workflow": CI_WORKFLOW,
        }
    changed = [line[3:] for line in _git_lines("status", "--porcelain", "-uall")]
    return {
        "commit": head.stdout.strip(),
        "clean": not changed,
        "changed_files": changed,
        "provenance": "recorded",
        "tree_fingerprint": tree_fingerprint(),
        "ci_workflow": CI_WORKFLOW,
    }


def _first(pattern: str, text: str, cast=float, default=None):
    found = re.search(pattern, text)
    if not found:
        if default is None:
            raise SystemExit("could not read %r from the output" % pattern)
        return default
    return cast(found.group(1))


def _count_tests() -> int:
    output = _run(
        [
            sys.executable,
            "-c",
            "import unittest; suite = unittest.TestLoader().discover('tests', top_level_dir='.');"
            " print(suite.countTestCases())",
        ]
    )
    return _first(r"(\d+)", output, int)


def _measure_tests() -> dict:
    discovered = _count_tests()
    output = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."])
    ran = _first(r"Ran (\d+) tests", output, int)
    failures = _first(r"failures=(\d+)", output, int, default=0)
    errors = _first(r"errors=(\d+)", output, int, default=0)
    skipped = _first(r"skipped=(\d+)", output, int, default=0)
    tail = "\n".join(output.strip("\n").splitlines()[-5:])
    return {
        "discovered": discovered,
        "run": ran,
        "passed": ran - failures - errors - skipped,
        "failed": failures,
        "errors": errors,
        "skipped": skipped,
        "seconds": _first(r"Ran \d+ tests in ([\d.]+)s", output),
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


SUMMARY = re.compile(
    r"Result: (\d+)/(\d+) checks passed, (\d+) failed, (\d+) skipped, (\d+) tests ran"
)


def _measure_verify() -> dict:
    """The counts verify printed, read from its own summary line.

    The transcript also holds the suite's line, "N tests ran, N passed, 0 failed,
    0 skipped", so a search over the whole transcript can read the suite's skip
    count where the verification's own count was meant. The summary line is
    matched as a whole, which is the only place the verification's numbers are.
    """

    output = _run([sys.executable, "verify.py"]).strip("\n")
    found = SUMMARY.search(output)
    if not found:
        raise SystemExit("verify.py printed no summary line:\n%s" % output[-400:])
    passed, checks, failed, skipped, ran = (int(group) for group in found.groups())
    return {
        "checks": checks,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "tests_ran": ran,
        "output": output,
    }


def _stable(transcript: str) -> str:
    """The transcript without its timestamp line, for comparing two runs."""

    return "\n".join(
        line
        for line in transcript.splitlines()
        if not line.startswith("LedgerDiff self verification")
    )


def _render(write: bool) -> str:
    flag = "--write" if write else "--check"
    return _run([sys.executable, "render_evidence.py", flag]).strip("\n")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--fingerprint" in argv:
        print(tree_fingerprint())
        return 0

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
            **provenance(),
        },
        "tests": tests,
        "verify": verify,
        "fuzz": fuzz,
        "benchmark": benchmark,
    }

    for _ in range(MAX_PASSES):
        evidence["verify"] = verify
        (ROOT / "evidence.json").write_text(
            json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
        )
        _render(write=True)
        fresh = _measure_verify()
        if _stable(fresh["output"]) == _stable(verify["output"]):
            verify = fresh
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
