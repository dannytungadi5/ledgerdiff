# Results

Everything below comes from one measurement run. The run writes `evidence.json`;
`render_evidence.py` renders that file into this page, and `python3 verify.py`
fails when this page and the run disagree. No number here is typed by hand.

```
git clone https://github.com/dannytungadi5/ledgerdiff
cd ledgerdiff
python3 -m venv .venv
```

<!-- evidence:run:start -->

| Item | Value |
| ---- | ----- |
| Date of run | 2026-12-20, 08:25 to 08:26 UTC |
| Python | 3.10.12 |
| Platform | Linux-7.3.4-x86_64-with-glibc2.35 |
| Packages installed for the run | none (pip and setuptools only, as a new virtual environment has) |
| Files installed from this repository | none; the tool is run from the checkout |
| Tests discovered, run and passed | 239, 239, 239 |
| Tests failed and skipped | 0, 0 |
| Suite duration | 13.049 s |
| Self verification | 7/7 checks, 0 failed |
| Fuzz cases, crashes, timeouts, seconds | 300, 0, 0, 15.639 |
| Benchmark rows a, rows b, matched, differences | 20000, 19626, 19626, 1197 |
| Benchmark seconds, peak memory MiB | 2.383, 110.9 |

<!-- evidence:run:end -->

## Test suite

Command:

```
python3 -m unittest discover -s tests -t .
```

<!-- evidence:suite:start -->

Output, last lines:

```
...............................................................................................................................................................................................................................................
----------------------------------------------------------------------
Ran 239 tests in 13.049s

OK
```

- tests discovered: 239
- tests run: 239
- passed: 239
- failed: 0
- errors: 0
- skipped: 0
- duration: 13.049 s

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
LedgerDiff self verification 2026-12-20T08:26:27+00:00

[pass] test suite               239 tests ran, 239 passed, 0 failed, 0 skipped
[pass] example reconciliation   4 differences, exit code 1, reasons amount_outside_tolerance, duplicate_count_mismatch, only_in_a, only_in_b
[pass] hostile input            exit code 3, no traceback: True
[pass] README example output    the README example block matches this run line for line
[pass] RESULTS test count       RESULTS.md states 239 tests, this run counted 239
[pass] docs from evidence       README.md and RESULTS.md match evidence.json
[pass] README test count        README states 239, this run counted 239

Result: 7/7 checks passed, 0 failed, 239 tests ran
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
seconds: 2.383
peak memory MiB: 110.9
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
seconds: 15.639
```

<!-- evidence:fuzz:end -->

The mutations are generated from the seven corpus files, the run is seeded, and every case ended in a documented exit code. The seed reproduces the same cases.

## What these numbers do not say

- They do not say the tool is fast on every input. The row count in the table above is a regular shape, not the worst case.
- They do not say the suite is complete. The README lists the cases that are not handled.
- The seconds figure is one run on one machine, not an average.
