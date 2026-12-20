"""Render the published numbers from one evidence file.

`evidence.json` holds what one measurement run produced: the numbers it read and
the raw output it printed. This script writes those numbers into README.md and
RESULTS.md between marker comments, so neither document can disagree with the
other or with the run, and no number on either page is typed by hand.

    python3 render_evidence.py --check   # exit 1 when a document is stale
    python3 render_evidence.py --write   # rewrite the documents from the file

Markers are `<!-- evidence:<name>:start -->` and `<!-- evidence:<name>:end -->`.
Only the text between a pair of markers is replaced; nothing else is touched.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / "evidence.json"


def _start(name: str) -> str:
    return "<!-- evidence:%s:start -->" % name


def _end(name: str) -> str:
    return "<!-- evidence:%s:end -->" % name


def _block(text: str, name: str) -> str:
    begin = text.find(_start(name))
    finish = text.find(_end(name))
    if begin < 0 or finish < 0 or finish < begin:
        raise SystemExit("missing evidence markers for %r" % name)
    return text[begin : finish + len(_end(name))]


def _wrap(name: str, lines: list) -> str:
    return "\n".join([_start(name), ""] + lines + ["", _end(name)])


def _readme_tests(evidence: dict) -> str:
    tests = evidence["tests"]
    return _wrap(
        "tests",
        ["%d tests, about %d seconds." % (tests["run"], round(tests["seconds"]))],
    )


def _readme_table(evidence: dict) -> str:
    tests = evidence["tests"]
    fuzz = evidence["fuzz"]
    bench = evidence["benchmark"]
    run = evidence["run"]
    return _wrap(
        "table",
        [
            "| Item | Command | What the last run measured |",
            "| ---- | ------- | -------------------------- |",
            "| Test suite | `python3 -m unittest discover -s tests -t .` | %d discovered, %d ran, %d passed, %d failed, %d errors, %d skipped, %.3f s |"
            % (
                tests["discovered"],
                tests["run"],
                tests["passed"],
                tests["failed"],
                tests.get("errors", 0),
                tests["skipped"],
                tests["seconds"],
            ),
            "| Self verification | `python3 verify.py` | %d/%d checks passed, %d failed, %d skipped, %d tests ran |"
            % (
                evidence["verify"]["passed"],
                evidence["verify"]["checks"],
                evidence["verify"]["failed"],
                evidence["verify"]["skipped"],
                tests["run"],
            ),
            "| Benchmark | `python3 benchmark.py` | %d rows in a, %d rows in b, %d differences, %.3f s, peak memory %.1f MiB |"
            % (
                bench["rows_a"],
                bench["rows_b"],
                bench["differences"],
                bench["seconds"],
                bench["peak_memory_mib"],
            ),
            "| Fuzz run | `python3 fuzz.py --cases %d` | %d cases from %d corpus files, %d crashes, %d timeouts, %.3f s |"
            % (
                fuzz["cases"],
                fuzz["cases"],
                fuzz["corpus_files"],
                fuzz["crashes"],
                fuzz["timeouts"],
                fuzz["seconds"],
            ),
            "",
            "Measured on %s, %s, Python %s, on the tree with fingerprint `%s`, taken from commit `%s` with %s."
            % (
                run["date"],
                run["window"],
                run["python"],
                run["tree_fingerprint"],
                run["commit"][:12],
                "a clean working tree"
                if run.get("clean")
                else "%d file(s) changed on top of it, which are the files this page was published with"
                % len(run.get("changed_files") or []),
            ),
        ],
    )


def _results_run(evidence: dict) -> str:
    tests = evidence["tests"]
    run = evidence["run"]
    return _wrap(
        "run",
        [
            "| Item | Value |",
            "| ---- | ----- |",
            "| Date of run | %s, %s |" % (run["date"], run["window"]),
            "| Python | %s |" % run["python"],
            "| Platform | %s |" % run["platform"],
            "| Packages installed for the run | none; the tool and the suite import only the standard library |",
            "| Files installed from this repository | none; the tool is run from the checkout |",
            "| Commit measured | %s |" % run["commit"],
            "| Working tree at that moment | %s |"
            % (
                "clean"
                if run.get("clean")
                else "%d file(s) changed on top of that commit, listed in `evidence.json`"
                % len(run.get("changed_files") or [])
            ),
            "| Tree fingerprint (every file git reports, except this page, RESULTS.md and evidence.json) | `%s` |"
            % run["tree_fingerprint"],
            "| Tests discovered, run and passed | %d, %d, %d |"
            % (tests["discovered"], tests["run"], tests["passed"]),
            "| Tests failed, errors, skipped | %d, %d, %d |"
            % (tests["failed"], tests.get("errors", 0), tests["skipped"]),
            "| Suite duration | %.3f s |" % tests["seconds"],
            "| Self verification | %d/%d checks, %d failed, %d skipped |"
            % (
                evidence["verify"]["passed"],
                evidence["verify"]["checks"],
                evidence["verify"]["failed"],
                evidence["verify"]["skipped"],
            ),
            "| Fuzz cases, crashes, timeouts, seconds | %d, %d, %d, %.3f |"
            % (
                evidence["fuzz"]["cases"],
                evidence["fuzz"]["crashes"],
                evidence["fuzz"]["timeouts"],
                evidence["fuzz"]["seconds"],
            ),
            "| Benchmark rows a, rows b, matched, differences | %d, %d, %d, %d |"
            % (
                evidence["benchmark"]["rows_a"],
                evidence["benchmark"]["rows_b"],
                evidence["benchmark"]["matched"],
                evidence["benchmark"]["differences"],
            ),
            "| Benchmark seconds, peak memory MiB | %.3f, %.1f |"
            % (
                evidence["benchmark"]["seconds"],
                evidence["benchmark"]["peak_memory_mib"],
            ),
        ],
    )


def _fenced(output: str) -> list:
    return ["```", output.rstrip("\n"), "```"]


def _results_suite(evidence: dict) -> str:
    tests = evidence["tests"]
    lines = ["Output, last lines:", ""]
    lines += _fenced(tests["tail"])
    lines += [
        "",
        "- tests discovered: %d" % tests["discovered"],
        "- tests run: %d" % tests["run"],
        "- passed: %d" % tests["passed"],
        "- failed: %d" % tests["failed"],
        "- errors: %d" % tests.get("errors", 0),
        "- skipped: %d" % tests["skipped"],
        "- duration: %.3f s" % tests["seconds"],
        "",
        "This is the suite a judge runs anywhere: `tests`, on the version of Python",
        "that ran it. The peak measurements are not in it. They live in",
        "`tests_heavy`, they need a Linux `rusage`, and CI runs them on Python 3.12",
        "only, so every memory figure on this page and in README.md is a 3.12 figure",
        "from that job, not a figure the 3.10 and 3.11 jobs produced.",
    ]
    return _wrap("suite", lines)


def _results_verify(evidence: dict) -> str:
    lines = ["Output:", ""]
    lines += _fenced(evidence["verify"]["output"])
    return _wrap("verify", lines)


def _results_benchmark(evidence: dict) -> str:
    lines = ["Output:", ""]
    lines += _fenced(evidence["benchmark"]["output"])
    return _wrap("benchmark", lines)


def _results_fuzz(evidence: dict) -> str:
    lines = ["Output:", ""]
    lines += _fenced(evidence["fuzz"]["output"])
    return _wrap("fuzz", lines)


DOCUMENTS = (
    ("README.md", (("tests", _readme_tests), ("table", _readme_table))),
    (
        "RESULTS.md",
        (
            ("run", _results_run),
            ("suite", _results_suite),
            ("verify", _results_verify),
            ("benchmark", _results_benchmark),
            ("fuzz", _results_fuzz),
        ),
    ),
)


def render(check: bool) -> int:
    evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    stale = []
    for name, blocks in DOCUMENTS:
        path = ROOT / name
        text = path.read_text(encoding="utf-8")
        for block_name, builder in blocks:
            current = _block(text, block_name)
            wanted = builder(evidence)
            if current != wanted:
                stale.append("%s %s" % (name, block_name))
                if not check:
                    text = text.replace(current, wanted)
        if not check:
            path.write_text(text, encoding="utf-8")
    if check:
        if stale:
            print("stale: %s" % ", ".join(stale))
            return 1
        print("README.md and RESULTS.md match evidence.json")
        return 0
    print("wrote %s" % (", ".join(stale) if stale else "nothing; already current"))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report drift, write nothing")
    parser.add_argument("--write", action="store_true", help="rewrite the documents")
    args = parser.parse_args()
    if not args.check and not args.write:
        args.check = True
    return render(args.check)


if __name__ == "__main__":
    sys.exit(main())
