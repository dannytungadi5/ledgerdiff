# Results

Everything below was produced on 2026-12-20 at 07:00 UTC from a fresh clone of this repository, in a newly created virtual environment, with no packages installed beyond the two that a new virtual environment already contains.

```
git clone https://github.com/dannytungadi5/ledgerdiff
cd ledgerdiff
python3 -m venv /tmp/venv
```

| Item | Value |
| ---- | ----- |
| Date of run | 2026-12-20, 07:00 UTC |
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
Ran 133 tests in 3.334s

OK
```

- tests discovered: 133
- tests run: 133
- passed: 133
- failed: 0
- errors: 0
- skipped: 0
- duration: 3.334 s

One test in the suite copies the checkout to a temporary directory and runs the suite again there, which is how the "runs from a clean checkout" claim is checked. Inside that nested run the copy is marked so it does not recurse; the count above is the top level run.

## Self verification

Command:

```
python3 verify.py
```

Output:

```
LedgerDiff self verification 2026-12-20T07:00:48+00:00

[pass] test suite               133 tests ran, 133 passed, 0 failed, 0 skipped
[pass] example reconciliation   4 differences, exit code 1, reasons amount_outside_tolerance, duplicate_count_mismatch, only_in_a, only_in_b
[pass] hostile input            exit code 3, no traceback: True
[pass] README test count        README states 133, this run counted 133

Result: 4/4 checks passed, 0 failed, 133 tests ran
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
seconds: 1.814
exit code: 1
```

The generator is seeded, so the row counts, the matched count and the difference count are the same on every machine. The seconds depend on the machine.

## What these numbers do not say

- They do not say the tool is fast on every input. 20000 rows of a regular shape is not the worst case.
- They do not say the suite is complete. The README lists the cases that are not handled.
- The 1.814 s figure is one run on one machine, not an average.
