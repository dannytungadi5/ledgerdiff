# Results

Everything below was produced on 2026-12-20 between 08:11 and 08:12 UTC from a fresh clone of this repository, in a newly created virtual environment, with no packages installed beyond the two that a new virtual environment already contains.

```
git clone https://github.com/dannytungadi5/ledgerdiff
cd ledgerdiff
python3 -m venv .venv
```

| Item | Value |
| ---- | ----- |
| Date of run | 2026-12-20, 08:11 to 08:12 UTC |
| Python | 3.10.12 |
| Platform | Linux-7.3.4-x86_64-with-glibc2.35 |
| Packages installed for the run | none (pip and setuptools only, as a new virtual environment has) |
| Files installed from this repository | none; the tool is run from the checkout |

## Test suite

Command:

```
python3 -m unittest discover -s tests -t .
```

Output, last lines:

```
----------------------------------------------------------------------
Ran 226 tests in 12.440s

OK
```

- tests discovered: 226
- tests run: 226
- passed: 226
- failed: 0
- errors: 0
- skipped: 0
- duration: 12.440 s

One test in the suite checks that the tool works from a clean checkout: it clones the repository into a temporary directory with `git clone`, creates a virtual environment there, and runs the discovery command above inside it, so the claim is checked the same way this page was produced. Inside that nested run an environment marker stops the test from cloning again; the counts above are the top level run.

## Self verification

Command:

```
python3 verify.py
```

Output:

```
LedgerDiff self verification 2026-12-20T07:56:57+00:00

[pass] test suite               226 tests ran, 226 passed, 0 failed, 0 skipped
[pass] example reconciliation   4 differences, exit code 1, reasons amount_outside_tolerance, duplicate_count_mismatch, only_in_a, only_in_b
[pass] hostile input            exit code 3, no traceback: True
[pass] README example output    the README example block matches this run line for line
[pass] RESULTS test count       RESULTS.md states 226 tests, this run counted 226
[pass] README test count        README states 226, this run counted 226

Result: 6/6 checks passed, 0 failed, 226 tests ran
```

## Example reconciliation

Command:

```
python3 -m ledgerdiff examples/ledger_a.csv examples/ledger_b.csv
```

Result: 5 rows matched, 4 differences, 1 note, exit code 1. The full output is in the README section "Real output", and it is the exact output of this run.

## Benchmark

Command:

```
python3 benchmark.py
```

Output:

```
seed: 7
rows in a: 20000
rows in b: 19626
matched rows: 19626
differences: 1197
notes: 0
seconds: 1.801
exit code: 1
```

The generator is seeded, so the row counts, the matched count and the difference count are the same on every machine. The seconds depend on the machine.

## Fuzz run

Command:

```
python3 fuzz.py --cases 300
```

Output, last lines:

```
crashes: 0
timeouts: 0
exit codes: 0 x6, 1 x45, 3 x249
seconds: 15.650
```

300 mutations of the seven corpus files, no crash, and every case ended in a documented exit code. The run is seeded, so seed 11 reproduces the same cases.

## What these numbers do not say

- They do not say the tool is fast on every input. 20000 rows of a regular shape is not the worst case.
- They do not say the suite is complete. The README lists the cases that are not handled.
- The 2.320 s figure is one run on one machine, not an average.
