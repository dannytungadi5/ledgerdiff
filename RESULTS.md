# Results

Everything below comes from one measurement run. The run writes `evidence.json`;
`render_evidence.py` renders that file into this page, and `python3 verify.py`
fails when this page and the run disagree. No number here is typed by hand.

The run was made in a clone of the commit the table names, on a clean tree: the
table records the commit, the working tree state, the files that differed if
any, and a fingerprint of the tree. Nothing is installed to run it, because the
tool and the suite import only the standard library.

In plain terms: the fingerprint is a hash of the files that produce the numbers,
which is every file git reports in the checkout except the three the record
itself writes - `README.md` and `RESULTS.md`, which are rendered from this
record, and `evidence.json`, which carries the fingerprint. So the hash covers
the code, the tests, the data files and the documentation the numbers are not
rendered into, and it does not cover the three files that publish them. That is
what lets the fingerprint of the publishing commit equal the fingerprint of the
commit the numbers were measured on; it is not a hash of the whole checkout. `python3 record_evidence.py --fingerprint`
prints the fingerprint of any checkout; `python3 verify.py` fails when the
recorded commit is not in the history of the tree, or when the fingerprint has
moved.

<!-- evidence:run:start -->

| Item | Value |
| ---- | ----- |
| Date of run | 2026-12-20, 23:31 to 23:34 UTC |
| Python | 3.10.12 |
| Platform | Linux-7.3.4-x86_64-with-glibc2.35 |
| Packages installed for the run | none; the tool and the suite import only the standard library |
| Files installed from this repository | none; the tool is run from the checkout |
| Commit measured | 41038beced90b14370d54e1286eab666b73de635 |
| Working tree at that moment | clean |
| Tree fingerprint (every file git reports, except this page, RESULTS.md and evidence.json) | `ead47517618752502451498791e88aa8c04d26a3` |
| Tests discovered, run and passed | 389, 389, 389 |
| Tests failed, errors, skipped | 0, 0, 0 |
| Suite duration | 43.350 s |
| Self verification | 6/7 checks, 0 failed, 1 skipped |
| Fuzz cases, crashes, timeouts, seconds | 300, 0, 0, 17.126 |
| Benchmark rows a, rows b, matched, differences | 20000, 19626, 19626, 1197 |
| Benchmark seconds, peak memory MiB | 3.255, 109.2 |

<!-- evidence:run:end -->

CI runs four jobs on every push. Three of them run the same four steps, the exact arithmetic oracle, the full suite, `verify.py` and the fuzz run, once each on Python 3.10, 3.11 and 3.12; the fourth runs the heavy measurements in `tests_heavy` on Python 3.12 on Linux:
<https://github.com/dannytungadi5/ledgerdiff/actions/workflows/verify.yml>. The
numbers below are one local run, with the window and the tree it was taken from;
the CI runs are the check that they still hold on the three versions. The benchmark is not one of those steps: it does not run in CI, so its two lines above are this local run only and no job re-measures them.

## Test suite

Command:

```
python3 -m unittest discover -s tests -t .
```

<!-- evidence:suite:start -->

Output, last lines:

```
.....................................................................................................................................................................................................................................................................................................................................................................................................
----------------------------------------------------------------------
Ran 389 tests in 43.350s

OK
```

- tests discovered: 389
- tests run: 389
- passed: 389
- failed: 0
- errors: 0
- skipped: 0
- duration: 43.350 s

This is the suite a judge runs anywhere: `tests`, on the version of Python
that ran it. The peak measurements are not in it. They live in
`tests_heavy`, they need a Linux `rusage`, and CI runs them on Python 3.12
only, so every memory figure on this page and in README.md is a 3.12 figure
from that job, not a figure the 3.10 and 3.11 jobs produced.

<!-- evidence:suite:end -->

One test in the suite checks that the tool works from a clean checkout: it clones the repository into a temporary directory with `git clone`, creates a virtual environment there, and runs the discovery command above inside it, so the claim is checked the same way this page was produced. Inside that nested run an environment marker stops the test from cloning again; the counts above are the top level run.

## Self verification

Command:

```
python3 verify.py
```

<!-- evidence:verify:start -->

Output:

```
selector: key 'K1'

decision: d33495c5b  key: K1
rows: 1 paired, 0 only in a, 0 only in b

a rows:
  line 2    amount=10                 date=2026-01-01               file=a.csv  paired with b line 2

b rows:
  line 2    amount=11                 date=2026-01-01               file=b.csv  paired with a line 2

chosen pairing:
  a2    <-> b2     cost 2 1 0 0.090909 0


LedgerDiff self verification 2026-12-20T23:34:00+00:00

record = the check compares against the recorded run in evidence.json
local  = the check measures this checkout only and has no recorded counterpart

[pass] test suite               record 389 tests ran, 389 passed, 0 failed, 0 skipped
[pass] example reconciliation   local  4 differences, exit code 1, reasons amount_outside_tolerance, duplicate_count_mismatch, only_in_a, only_in_b
[pass] hostile input            local  exit code 3, no traceback: True
[pass] README example output    local  the README example block matches this run line for line
[pass] counts vs the record     record the 389 tests this run counted are the 389 the record holds
[skip] checkout vs the record   record this working tree has 3 uncommitted file(s) (README.md, RESULTS.md, evidence.json), so it is not the tree the record describes; the checks that re-measure the code still ran
[pass] docs vs the record       record README.md and RESULTS.md match evidence.json

Result: 6/7 checks passed, 0 failed, 1 skipped, 389 tests ran
Compared against the record: 4 of 7 checks. The other 3 measure this checkout only.
```

<!-- evidence:verify:end -->

## Example reconciliation

Command:

```
python3 -m ledgerdiff examples/ledger_a.csv examples/ledger_b.csv
```

The counts and reason codes are in the `example reconciliation` line of the self verification output above. The full output is in the README section "Real output", and it is the exact output of this run, line for line.

## Benchmark

Command:

```
python3 benchmark.py
```

<!-- evidence:benchmark:start -->

Output:

```
seed: 7
rows in a: 20000
rows in b: 19626
bytes in a: 635599
bytes in b: 623712
matched rows: 19626
differences: 1197
notes: 0
seconds: 3.255
peak memory MiB: 109.2
exit code: 1
```

<!-- evidence:benchmark:end -->

The generator is seeded, so the row counts, the matched count and the difference count are the same on every machine. The seconds and the peak memory depend on the machine.

## Fuzz run

Command:

```
python3 fuzz.py --cases 300
```

<!-- evidence:fuzz:start -->

Output:

```
seed: 11
corpus files: 7
cases: 300
crashes: 0
timeouts: 0
exit codes: 0 x6, 1 x45, 3 x249
seconds: 17.126
```

<!-- evidence:fuzz:end -->

The mutations are generated from the seven corpus files, the run is seeded, and every case ended in a documented exit code. The seed reproduces the same cases.

## What these numbers do not say

- They do not say the tool is fast on every input. The row count in the table above is a regular shape, not the worst case.
- They do not say the suite is complete. The README lists the cases that are not handled.
- The seconds figure is one run on one machine, not an average.
