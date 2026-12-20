# LedgerDiff

**Discipline: Precision. Event: Code Olympics Winter Championship 2026.**

LedgerDiff compares two transaction ledgers, such as two exports of the same account, and gives one plain reason per row that does not reconcile: the amount that moved outside the tolerance, the row present on one side only, the duplicate, the timestamp that is the same instant in another timezone. It reads delimited text only, so a spreadsheet, JSON or XML export has to be converted to CSV first.

## Where to look first

Three files answer a judge's questions faster than this one does. [HOW.md](HOW.md) has one runnable example for every finding code, generated from real runs. [DEMO.md](DEMO.md) is a text transcript of one session end to end, including `--explain-key` and the first lines of the JSON report. [RESULTS.md](RESULTS.md) is the recorded run: what was measured, on which commit, in which window. This README is the argument behind them, and it is long on purpose; the three are what to read first.

## What it cannot do

- Convert currency. Amounts are compared as numbers; a currency column is compared as text only if you ask for it with `--compare`.
- Read anything but delimited text. No XLSX, JSON or XML.
- Match fuzzy keys. `TX-1001` and `TX1001` are different keys.
- Resolve ambiguity on its own. It reports it and shows the alternative.
- Handle files larger than memory. Both files are read in full.

## Quickstart, two minutes, no account, no key, no cost

```
git clone https://github.com/dannytungadi5/ledgerdiff
cd ledgerdiff
python3 -m ledgerdiff examples/ledger_a.csv examples/ledger_b.csv
```

That run exits 1 on purpose. It is the example pair shipped with the tool, and its summary line is `5 row(s) matched, 4 difference(s), 1 note(s), exit code 1`: exit 1 means the two ledgers differ, which is the answer to the question, not a failure of the command. Exit 0 means the two sides reconciled, 2 means the command line was wrong, 3 means a file could not be read as a ledger or the pair does not fit on this machine, and 4 means the report or the run's own scratch file could not be written. The [exit codes](#exit-codes) table states all five.

Python 3.10 or newer, standard library only. There is nothing to install: no packages, no account, no key, no network access, no cost. `requires-python` in `pyproject.toml` states the versions the tool is meant to run on; the versions that are actually proven are the three the workflow runs, 3.10, 3.11 and 3.12, on every push.

Run the tests with one command:

```
python3 -m unittest discover -s tests -t .
```

That command is the judge: it runs anywhere Python runs, it needs no network, no
package and no key, and every figure it compares is stated in the test rather than
measured from the machine, so a red run means a broken contract and not a
different machine. The peak memory measurements and the margins fitted to them
need a Linux rusage and are kept out of it; run them with:

```
python3 -m unittest discover -s tests_heavy -t .
```

## Demo, one command

```
python3 demo.py
```

It writes two small ledgers to a temporary directory, runs the tool on them twice,
and prints each command with the output it really produced: once as a whole-file
read, once with `--account-column`, where the same pair is reconciled one account
at a time. [`DEMO.md`](DEMO.md) is that transcript, and `tests/test_demo.py`
re-runs the demo and fails when the page stops matching.

<!-- evidence:tests:start -->

389 tests, about 43 seconds.

<!-- evidence:tests:end -->

That is the only test command; it needs nothing but Python.

Self verification, also one command:

```
python3 verify.py
```

It prints seven lines and a pass, fail and skip count with the date. The seven are the suite, the example reconciliation, the hostile input, the README example output, the counts this run measured against the record, the checkout against the record, and the two documents against the record. Each line says whether it compares against the record or measures this checkout only: four compare, three measure. A check that cannot say anything here - no git, a shallow clone, a working tree with edits in it - prints skip with the reason rather than failing, and the summary counts it apart from both a pass and a fail.

## Verification and benchmark results

The table below is generated from `evidence.json`, which one run wrote, so it cannot drift from the run. The record also names the commit the numbers were measured on, whether that working tree was clean, the files that differed if it was not, and a fingerprint of the tree.

In plain terms, the fingerprint is a hash of the files that produce the numbers: every file git reports in the checkout except the three the record itself writes, which are `README.md` and `RESULTS.md`, rendered from the record, and `evidence.json`, which carries the fingerprint. It covers the code, the tests, the fixtures and the documentation those numbers are not rendered into; it does not cover the three files that publish them, and that is what lets the publishing commit carry the same fingerprint as the commit the numbers were measured on. It is not a hash of the whole checkout. `python3 record_evidence.py --fingerprint` prints the fingerprint of any checkout, and `python3 verify.py` fails when the recorded commit is not in the history of the tree it is run on, or when the fingerprint has moved.

What that does not prove, stated plainly. The fingerprint proves the covered content is equal, not that the three excluded files are identical. The `clean` flag is what the recorder observed about its own working tree, not an observation of the historical checkout. The number checks cover the generated result block only: a number typed elsewhere in this README is not checked by them. `verify.py` re-runs the suite, but the benchmark, the fuzz run and their timings are values from the record, not re-measured on the spot, and the CI workflow does not run the benchmark at all; its runs are linked in `RESULTS.md`. What the byte-identity evidence covers, stated as its boundary: 201 fixtures, 200 generated and the documented example, each compared in memory against spooled, for the text report, the text report truncated to two findings, and the JSON report, plus the documented command line in both formats. A partitioned run through the spool and a directory run are compared the same way, against the same run held in memory, for every fixture that can take them (`tests/test_spool_identity.py::TheOtherPathsMatchTheirSpooledTwin`). `--explain-key` is covered as well: `tests/test_spool_identity.py::TheExplanationReadsTheSameDecisionsEitherWay` explains the same keys through a spooled run and an in-memory one on the first 60 fixtures and requires the same lines. It does not cover an active `--double-post-hint`, a report longer than the truncation point, or an input large enough to matter. Those paths are covered by their own tests, not by the parity evidence, and no sentence here should be read as saying it reaches them. The Linux measurement job runs `tests_heavy` on Python 3.12 only: the peak measurements, the calibrated margins, the wide and one-key shapes, the limits and the two spool peak tests. The three-version suite on 3.10, 3.11 and 3.12 runs everything else, so a figure quoted from a heavy test is a 3.12 figure on Linux, not a figure the other two versions produced. A decision id proves the identity of a key group across runs, not that the contents of that group are unchanged. Row order does not change the decision on the one pair `tests/test_trail.py` uses: `TheTrail::test_the_trail_survives_a_different_row_order` reverses the rows in both files of that pair and asserts the same reasons and the same decision ids, and that each line a finding names still holds that finding's key in the shuffled file. That is one pair, not every input, and the printed report is not byte-identical under a shuffle, because a line number moves with its row. The scope of the numbers above: one run, on this machine, over the tree the fingerprint names. The benchmark row describes the one generated pair `benchmark.py` builds, not a general claim about speed or memory, and the fuzz row describes the corpus files that run drew from.

<!-- evidence:table:start -->

| Item | Command | What the last run measured |
| ---- | ------- | -------------------------- |
| Test suite | `python3 -m unittest discover -s tests -t .` | 389 discovered, 389 ran, 389 passed, 0 failed, 0 errors, 0 skipped, 43.350 s |
| Self verification | `python3 verify.py` | 6/7 checks passed, 0 failed, 1 skipped, 389 tests ran |
| Benchmark | `python3 benchmark.py` | 20000 rows in a, 19626 rows in b, 1197 differences, 3.255 s, peak memory 109.2 MiB |
| Fuzz run | `python3 fuzz.py --cases 300` | 300 cases from 7 corpus files, 0 crashes, 0 timeouts, 17.126 s |

Measured on 2026-12-20, 23:31 to 23:34 UTC, Python 3.10.12, on the tree with fingerprint `ead47517618752502451498791e88aa8c04d26a3`, taken from commit `41038beced90` with a clean working tree.

<!-- evidence:table:end -->

The benchmark is deterministic: `python3 benchmark.py` with the default seed 7 always builds the same pair of files, so the row and difference counts can be reproduced exactly. The seconds depend on the machine and will move between runs.

## Judging criteria

| Criterion | What this repository claims | File that proves it | Command that checks it |
| --------- | --------------------------- | ------------------- | ---------------------- |
| Functionality (30) | Two ledgers are reconciled on a configurable key, and every mismatch carries a reason code in text or JSON output | `ledgerdiff/matching.py`, `ledgerdiff/report.py` | `python3 -m unittest tests.test_matching tests.test_cli` |
| Discipline Mastery (30) | Every edge case named in this README has a named test, three hostile input attacks are covered, 60 generated ledger pairs are checked against their known differences, and the cases that are not handled are listed | `tests/test_csv_reader.py`, `tests/test_numbers.py`, `tests/test_dates.py`, `tests/test_hostile.py`, `tests/test_properties.py` | `python3 -m unittest discover -s tests -t .` |
| Code Quality (20) | Standard library only, one module per concern, no shared state between runs, deterministic output, documented exit codes | `ledgerdiff/`, `verify.py` | `python3 verify.py` |
| Innovation (20) | The report states why a row does not reconcile: which field moved, by how much, whether a timezone shift or a duplicate pairing explains it, and whether an extra row looks like a second posting under another key | `ledgerdiff/matching.py`, `examples/ledger_a.csv`, `examples/ledger_b.csv` | `python3 -m ledgerdiff examples/ledger_a.csv examples/ledger_b.csv` |

## Known limits

Each of these either has a flag or appears in the report as a repair.

- **Currency conversion.** Amounts are compared as plain numbers. `--compare currency` compares a currency column as text.
- **Fuzzy keys.** Keys are compared after trimming and collapsing whitespace. There is no other normalisation.
- **Exact arithmetic has a stated domain.** Amounts are exact decimals below 1e30 with at most 30 decimal places, and totals are exact up to 80 significant digits, which covers a million rows of the largest amount. Inside that domain nothing is rounded, converted to float or normalised through a precision-limited operation; outside it an amount is refused as `amount_out_of_range` rather than rounded. The earlier build was exact only to 28 significant digits: beyond that a fingerprint or an account total could round silently. Every number in this README is inside the exact domain, so none of them moved when the policy was pinned.
- **Input size.** Each file is capped at 64 MiB, 1,000,000 data rows and 1 MiB per field by default; anything above exits 3 with the limit named, and `--max-bytes` / `--max-rows` move the caps. **Those are limits on what the tool accepts, not on the memory it needs.** With `--account-column` the two files are walked once each, split by account, and reconciled one account at a time, so peak memory no longer follows the size of both files at once. What it follows then is the merged result: one decision per key group, holding the rows that pair. That is the floor both paths share, and a pair whose keys are nearly all distinct still costs memory in proportion to its rows. On the pair measured for `DECISIONS.md`, 300,000 rows over 40 accounts, the partitioned path peaked at 1,160.9 MiB against 1,588.9 MiB for the whole-file path, 27% less, and adding accounts from there does not lower it further because the floor is the result and not the input. The 109.1 MiB figure in the results table is one recorded benchmark of a 0.64 MB pair on this build, not a ceiling; the same pair measured 123.2 MiB before findings and decisions moved to disk. The 1,160.9 and 1,588.9 MiB figures in this paragraph are the pre-spool build's, measured on 300,000 rows over 40 accounts, and they are quoted as that history: this build reaches 71.2 MiB on 60,000 short rows over 40 accounts and 198.6 on 200,000. What each mode holds, stated exactly: the whole-file path holds the records of both files, one key group at a time, and writes every finding and decision to a temporary file as it makes it instead of keeping the run's result in memory; the partitioned path holds one account's two parts and writes into the same file, and at most 16 parts open at once, which is a limit on handles and not on memory. The claim this section makes is exactly this and no more: the peak no longer follows the number of distinct keys, because findings and decisions are not held. It does not say memory is constant or independent of the input. The reader's records still grow with the rows, and on a pair whose keys are nearly all distinct that is the same thing as growing with the keys; the inputs, the index that places a finding which named no decision, and the aggregate findings that name every decision of an account are still held. Measured on one child process per run: holding the rows at 20,000 and raising the distinct keys from 2,000 to 20,000 costs 2.5 MiB, and doubling the rows costs 46.4 MiB. **What the spool costs and where it can fail.** A run writes its findings and decisions to one file under the system temporary directory, measured with the temporary directory on an empty ext4 directory: a pair of 10 rows a side writes nothing, 200 rows a side writes 116 KB, and 20,000 rows a side writes 11.7 MB. The decisions are written whether or not anything differs, so a pair that reconciles cleanly still writes about 11.7 MB at that size; only a pair small enough to fit in one buffer writes nothing at all. That directory is on disk on most systems but RAM-backed on many, where `/tmp` is a tmpfs, and there the file counts against memory rather than against the disk; point `TMPDIR` somewhere else if that matters. The directory is removed in a `finally`, which covers a normal exit, an error and a broken pipe, but not a process that is killed outright: a `SIGKILL` leaves the directory behind, and nothing in the tool can run after one. A spool that cannot be created is not an error: the run holds its result in memory instead and the answer is the same. What changes is what it costs, so that path is estimated on its own fit before it starts. The spooled constants describe a run that writes its findings and decisions out as it makes them; a run that cannot write holds them, which is the shape the build before the spool was measured on: 3,090 bytes a row, 4.18 times the bytes and 120 bytes a cell whole-file, and 2,136 / 4.05 / 75 partitioned. That model is charged on the whole input, every cell and every byte, and not on the largest account's part: with no scratch file every part is held at once, so the part is the wrong quantity there. At 40 accounts of 5,000 rows by 500 columns the run holds 5,000,000 cells and 10,204,802 bytes and peaks at 374.3 MiB; the whole-input estimate is 449.4 MiB, and charging the largest part instead would have said 62.3. `budget.check_without_spool` is that fit, and a pair whose in-memory estimate does not fit here is refused with exit 3, naming the scratch file, the estimate and `--ignore-memory-guard`. It is a fallback for a machine with no writable temporary directory, not a mode anyone chooses. A spool that fails while writing is a different thing and has its own message and exit code 4, naming the directory and saying the ledgers were not the problem, so a full disk is never reported as an unreadable input. The report is read back from that file: the text report takes the first findings and decisions it prints, and the JSON report is written out a piece at a time, so the report itself no longer adds to the peak. What is left in memory is the reader's rows, the digest of each decision, and the index that places a finding which did not name its decision when it was made. Measured on pairs whose keys are nearly all distinct, one child process per run, peak of the child: at 10,000 rows, 63.4 MiB for the text report and 63.3 for JSON, against 78.4 and 186.1 before; at 20,000 rows, 109.8 and 109.7, against 138.9 and 354.6. Holding the rows fixed at 20,000 and raising the distinct keys from 2,000 to 20,000 costs 2.5 MiB, where the earlier build needed 58.0 MiB in JSON mode and 16.9 in text; what still grows is the rows the reader holds, 46.4 MiB more for the second ten thousand rows, and that is the term the guard estimates. `tests_heavy/test_spool_peak.py` measures both, and `tests/test_spool_identity.py` holds the report to the bytes the earlier build printed on 200 generated pairs and the documented example.
- **One key with many rows.** Above 7 rows on a side a group is paired greedily rather than exactly, and that pass builds every candidate pair, which is the product of the two sides. A group of 1,000 by 1,000 reached 835 MiB from a 100 KB file; 2,000 by 2,000 was killed by the kernel, which printed no message and exited 247, a code outside the table above. A group above 400 rows on either side is therefore refused with exit 3 before anything is allocated, naming the key, both counts and the reason. **The 400 is a per-group cutoff, not a budget for the run:** forty groups of 400 rows each are all allowed, and what the run then needs is the estimate's business, not the cap's. It is a limit on one group's cost, and it does not bound the run. Below that limit the quadratic cost is still there: 400 by 400 builds 160,000 candidate pairs, which the cell term now covers. A Python level MemoryError inside the run is caught and reported as exit 3, which is what a 2,000 by 2,000 group did under a 1.2 GB address space limit; the kernel kill is the case that produced no message, and the cap is what keeps a run from reaching it.
- **Stating the memory yourself.** The guard reads what the machine reports as free. When that number is wrong or absent, for a container with its own limit or a machine where the platform cannot be asked, `LEDGERDIFF_AVAILABLE_BYTES` states it in bytes and the guard uses that instead. `--ignore-memory-guard` skips the check altogether.
- **The memory guard.** Before any file is read, the tool estimates the peak from the actual size of the input, compares it with the memory the machine reports as free, and refuses with exit 3 when the estimate does not fit. The estimate is the floor every run pays plus three measured terms added together: the cells, the bytes read and the rows parsed. The constants the code uses, margin included: 2,200 bytes per row, 1.2 times the bytes and 105 bytes per cell on the whole-file path, and 515 bytes per row, 1.2 times the largest account's bytes and 120 bytes per cell on the partitioned path, the byte and cell terms charged on the largest single account's part rather than on the whole file, on top of a 32 MiB floor. Those are the fitted figures of 1,830 bytes per row, 1.0 times the bytes and 87 bytes a cell on the whole-file path, and 428 bytes a row and 100 bytes a cell on the partitioned path, each multiplied by 1.2; the partitioned byte term takes the whole-file factor because a part of a few very long rows is nearly the whole file, and the fit could not see a byte term at all on the forty-account shapes it was made from. The partitioned byte and cell terms are charged on the largest account's part, not on the total, because that path holds one part: with forty accounts a part is small and both terms nearly disappear, and with one or two the part is nearly the whole file and both come back. A pair of 200 rows of 300,000 characters in one account estimated 55.3 MiB against a peak of 134.5 when the byte term was 0.2 of the whole file, 2.43 times under, and it estimates 169.8 against 134.7 now. `budget.largest_account_part` reads the account column to find that part, and `tests_heavy/test_spool_peak.py::ThePartitionedEstimateSeesTheLargestAccount` measures a wide pair in one account, a wider one over two, and a very wide one in one. They were refitted when findings and decisions moved to disk, because that took the peaks down: on seven measured shapes the fit sits between 1.15 and 1.21 times the peak whole-file and between 1.01 and 1.28 partitioned, and the figures this paragraph used to carry, 3,090 / 4.18 / 120 and 2,136 / 4.05 / 75, are not dead: they are this build's in-memory coefficients, the ones that run on the single path where the scratch file cannot be opened, and they were fitted to the peaks of the build before the spool. A reader should tell the two models apart rather than read one as history: the spooled model is the three terms above, and the in-memory model is those three figures, charged differently, as the next section says. The cell term is there because a wide ledger costs memory neither of the other two sees, and the figures here are this build's: a 20,000 row by 50 column pair is 4.5 MB and peaks at 275.9 MiB, and a 100 row by 50,000 column pair is 20.7 MB and peaks at 1,031.3 MiB, so a model fitted on four column rows under-estimated those two before the term was added. With it, and with the constants refitted, those shapes estimate 1.17 and 1.03 times their peaks, a 20,000 by 200 pair estimates 1.13 times its 825.0 MiB, a 600 by 5,000 pair 1.21 times its 537.9 MiB, and the partitioned wide shape, 5,000 rows of 500 columns over 40 accounts, peaks at 31.9 MiB against an estimate of 53.2, 1.67 times the peak, which is the price of the largest-account cell term: a shape whose parts are tiny is over-estimated. On the three partitioned shapes `tests_heavy/test_spool_peak.py::ThePartitionedEstimateSeesTheLargestAccount` measures, the estimate sits at 1.03, 1.22 and 1.49 times the peak on the machine the figures here come from, and the very wide single-account shape reached 1.71 in the Linux CI job on Python 3.12 at 20:19 UTC on 2026-12-20, where it peaked at 358.2 MiB against the same estimate of 611.1. The constants are fitted to those shapes on two machines, and what holds them is the band the heavy tests assert, one to two times the peak, not a bound: a shape outside them can land outside the band. The 40-account shape above is the case where the estimate sits furthest above its peak, 1.67 times, which is inside that band but above the 1.03 to 1.49 the single- and two-account shapes reach. Both terms are in the sum because neither one alone covers the shapes a ledger takes: a ledger of very short rows costs about 6.6 KiB per row and only 16 bytes of file, where an estimate built from bytes alone was 2.1 times too low, and a ledger of long rows costs more per byte than per row. **What the guard does not cover**, stated exactly: the free memory it compares against is what the machine reports as available, which is the host's view, so inside a container or under an address space limit the real ceiling can be lower than that number and a pair the guard accepts can still fail there; it does not count open handles, and it models the partition's parts as one heaviest part rather than as the number of accounts, so a run whose accounts are uneven in a way no shape here measured can still be under-estimated; and it is not a promise that a large input succeeds, because a pair whose keys are nearly all distinct still pays for its result however it is read. Rows are counted the way the reader reads them, so a bare carriage return ends a line and a line of nothing but spaces is not a row. A device, a pipe or a socket is never opened by the count; the reader refuses it a moment later with its own message. Two directories are measured as the sum of the files in them. The message carries the pair's size, its rows, the cost per row, the estimate and the free memory, and names `--ignore-memory-guard`, which is the only way past it. If the run still runs out of memory, it stops with exit 3 and a message instead of a traceback, and prints no partial report. The costs are measured, not guessed, and are stated in `ledgerdiff/budget.py` with the runs they came from. **What the row and byte terms rest on, kept apart from the cell term.** Those two were fitted before the cell term existed, on four column shapes, and the figures below describe that two-term fit, not the three-term estimate this build computes. On the shapes `tests_heavy/test_calibration.py` measures, and on the other four column shapes measured without a per-row repair, the two-term estimate sat between 1.15 and 1.23 times the peak, and none of those sat below it. The floor was the exception in the safe direction: on a small pair the 32 MiB floor outweighs both terms, which is what the 582-byte example pair shows at 19.3 MiB of peak. One measured shape sat below the two-term estimate: 200,000 rows of 16 bytes a side whose dates are written `1/1/26` peaked at 634.8 to 635.1 MiB against an estimate of 634.1 MiB, 0.1 per cent under, while the same row count and width with dates written `20260101` peaked at 527.0 MiB; which side of the peak a repaired pair falls on depends on the machine, and the same rows peaked at 548.3 MiB in a CI job on Python 3.12 at 15:58 UTC on 2026-12-20. Two shapes of the same size do not cost the same, which is why the row term is a fit and not a bound. With the cell term added, every one of those four column shapes estimates higher than it did, so those ratios no longer describe this build and are quoted here as the record of the fit, not as its calibration. `--ignore-memory-guard` is how a user takes that decision back. A machine that cannot report its free memory is not guarded at all.
- **Non CSV input.** Delimited text only.
- **Timezone names.** `UTC`, `GMT` and numeric offsets are understood. A named zone, meaning a region name instead of an offset, makes the date unparseable and the row is reported.
- **Numeric dates with no evidence.** If every numeric date in a file has both parts at 12 or below, the file cannot say whether it is day first or month first. LedgerDiff assumes day first and flags every such cell with `ambiguous_date_order`. `--date-order mdy` changes the assumption.
- **Ambiguous thousands separators.** A value like `1.234` is a decimal point in one convention and a thousands separator in another. The file convention decides; when the file gives no evidence the value is read as a decimal point and flagged `ambiguous_separator`. `--decimal-separator` and `--thousands-separator` force a convention.
- **Large duplicate groups.** More than 7 rows for the same key remain on either side after identical rows are paired: those switch to greedy pairing and are flagged `large_group_greedy`. Eight identical rows therefore do not raise the note, because identical rows pair first.
- **Ambiguity is reported, not resolved.** When two pairings explain a key equally well, `ambiguous_pairing` shows the alternative and the tool does not choose further.
- **A row the reader could not use is not evidence that a key is absent.** A row whose amount or date cannot be parsed is listed in `bad_rows` and never paired, and a row whose key cell is blank is reported as `missing_key`. In both cases that row's key does not count as present on its side, so an `only_in_a` or `only_in_b` can name a key the file does carry in a row the reader could not read. The unreadable rows are listed with their file, line and problem, so the two lists can be checked against each other.

## How it is laid out

```
ledgerdiff/   the tool: csvio, numbers, dates, matching, partition, budget, report, cli
tests/        one test file per concern, plus hostile inputs and CLI checks
tests/corpus/ seven malformed ledgers used as fuzz seeds
examples/     the two ledgers used in the output below
verify.py     one command that runs the suite and the example checks
benchmark.py  one command that builds a pair of ledgers and times a run
demo.py       one command that runs the tool twice and prints what it printed
DEMO.md       that transcript, regenerated from the run
tests_heavy/  the peak memory tests, which need a Linux rusage
fuzz.py       one command that mutates the corpus and counts crashes
record_evidence.py  runs the four commands above and writes evidence.json
render_evidence.py  renders evidence.json into README.md and RESULTS.md
evidence.json       the numbers one run measured, and the output it printed
HOW.md        one runnable example for each of the 27 reasons, generated from real output
make_how.py   the command that writes HOW.md from real runs
```

Inside `ledgerdiff/`, one module per concern: `csvio.py` reads bytes into rows and records every repair, `numbers.py` parses amounts into exact decimals, `dates.py` parses and compares dates, `matching.py` normalises records and pairs them, `partition.py` splits a pair by account and reconciles one account at a time, `budget.py` decides whether this machine can hold the pair, `report.py` renders text or JSON, `cli.py` parses the command line and sets the exit code.

## Main decisions

The full list with the code and the test behind each one is in `DECISIONS.md`.

- **Exact decimals, never float.** Amounts are parsed into `decimal.Decimal` and compared as decimals, so a one cent difference is a one cent difference and `0.004` against `0.006` is not zero.
- **A fixed vocabulary of reasons.** Every finding carries a code from a closed list, so a pipeline can act on `amount_outside_tolerance` without parsing prose, and an unknown code means a new case was added deliberately.
- **Tolerance is reported, not silent.** A pair inside tolerance still produces a `within_tolerance` note with the delta and the limit, so an operator can see what was forgiven.
- **Exit codes carry the verdict.** 0 reconciled, 1 differences, 2 bad command line, 3 unreadable input, 4 the report or the run's own scratch file could not be written, so a shell can branch on the result without reading the report. A full disk is 4 and never 3: a scratch file this machine could not write says nothing about the ledgers.
- **Rows pair by cost, not by position.** Amount match first, then date, then the smallest relative difference, and identical rows pair before anything else. Groups larger than 7 rows per side use greedy pairing and say so.
- **Ambiguity is reported, not resolved.** When two pairings explain a key equally well the report shows the alternative, because guessing would hide the ambiguity. `--explain-key K1` prints the rows for that key, the cost of every pair, the chosen pairing and any equally good alternative, so the decision can be checked without reading the code.
- **Ambiguous numeric dates are flagged.** When a file gives no evidence of day-first or month-first, day-first is assumed and every such cell is marked `ambiguous_date_order` rather than quietly interpreted.
- **Account totals are a second signal.** Row matching and the per account sum answer different questions, so both are reported. When a row has no usable amount the total is skipped and said to be skipped (`balance_skipped`), not compared as if the row were zero.
- **Control characters are escaped.** A key or value that carries a control byte is shown as `\x07`, so a report cannot move a terminal cursor.

## Matching rules

1. Rows are matched on the key: `--key id` by default, `--key id,currency` for a composite key.
2. Columns are matched by name, so two files may order their columns differently.
3. Rows that share a key are paired by cost, never by their position in the file: an exact match on amount and date first, then an amount match, then a date match, then the smallest relative difference. Identical rows pair before anything else, so duplicates cannot shift the pairing of the rows around them.
4. When two pairings explain a key equally well, the report says `ambiguous_pairing` and shows the alternative.
5. Only the key, amount and date columns decide the result by default. Any other column is ignored unless it is named with `--compare` or every column is taken with `--compare-all`; a `--compare` column that does not exist in both files exits with code 3.
6. A key group with more than 7 rows still unpaired on either side, after identical rows have been paired, uses greedy pairing and is flagged `large_group_greedy`.
7. `--date-order dmy` or `--date-order mdy` forces the reading of ambiguous numeric dates, and the report says which order was used.

## Cross-key duplicates

A double post is the same transaction written twice under two different keys. This is a hint, not a finding, and it is off unless you ask for it with `--double-post-hint`, because a single row with the same amount and date is not proof of anything. When it is on, it speaks only when the evidence is narrow enough:

- one side carries exactly one more copy of an amount and day pair than the other,
- the extra copy's key does not exist on the other side at all,
- the amount is not zero and the date is known,
- both rows sit in the same account.

When all of that holds, the extra row gets a `possible_double_post` note naming the key it repeats, next to its `only_in_a` or `only_in_b` difference, so the difference is never counted twice. Two identical charges are common, so anything wider stays silent: three copies, several candidates, a zero amount, a different date or a different account produce no note. The note never changes a pairing and never closes an `only_in_a` or `only_in_b`: the difference stays exactly as it would be without the flag, and the note is added beside it. It is a hint about what to look at, not a verdict about what happened, and that is why it is not on by default.

## Per account mode

A ledger often holds several accounts, and the comparison can take that into account in two ways. With two single files, `--account-column account` matches rows only inside the same account value. With two directories, each file is one account and the account id is the file name without its extension, so `left/ACC-1.csv` is compared with `right/ACC-1.csv`. An account with no counterpart on the other side is reported once as `account_missing_in_b` or `account_missing_in_a`, with its row count and total, instead of being treated as zero rows; its rows are not listed one by one. A directory on one side and a file on the other is a usage error. Every file in a directory is read with the same `--delimiter` and `--encoding`, and the report gives the row and repair totals for the whole directory plus the same numbers per file, so the summary cannot describe only the first account.

With `--account-column`, the tool also compares the total of each account value on both sides: `balance_mismatch` is a difference, `balance_ok` is a note. The totals check is the second signal, and it catches what row level tolerance can absorb: three rows each 0.40 above the other side are each inside a 0.50 tolerance, while their account total is 1.20 out. `--no-balance-check` turns it off. That illustration is one hand-made case, `tests/test_accounts.py::AccountTest::test_totals_check_catches_what_row_tolerance_absorbs`; it shows the totals check finding something row tolerance does not, and it says nothing about how the aggregate finding is referenced, which is a separate claim checked by its own test below.

A row whose account cell is empty is not an account: it forms its own group, printed as `<no account>`, and it is never merged with a named account, not even one literally called `unknown`. Its money still counts in that group's total, and the row keeps its file and line in the unreadable rows list.

## Tolerance

- `--tolerance 0.50` is an absolute tolerance. The default is 0, which means exact.
- The boundary is inclusive: a difference exactly equal to the tolerance is inside. `--tolerance-exclusive` flips that.
- `--rel-tolerance 0.5` is a percentage and must be paired with `--rel-cap 5`, the largest amount a percentage may forgive. A percentage alone cannot forgive an unbounded difference on a large amount.
- A non-finite or absurd tolerance is refused: `Infinity`, `NaN`, an absolute tolerance above 1000000000000 or a percentage above 1000 exit with code 2 instead of quietly forgiving everything.
- Comparison uses exact decimals. Nothing is converted to float and nothing is rounded before comparing, so `0.004` against `0.006` is a difference of `0.002`.

## Number formats, per file

Each file's number convention is detected from its own cells, so a comma decimal file and a point decimal file compare in one run without a flag. When a value is genuinely ambiguous, such as `1.234`, the file's other rows decide, and a file with no evidence reads it as a decimal point and flags `ambiguous_separator`.

When the evidence is wrong or absent, force the convention per side: `--decimal-separator-a`, `--thousands-separator-a`, `--decimal-separator-b`, `--thousands-separator-b`. A side flag applies to every file on that side, including directory mode, and `--decimal-separator` / `--thousands-separator` still set both sides at once. The flags exist because a `1.234` in a statement exported by one bank is 1234 and in another is 1.234, and only the person holding both files knows which is which.

## Settings file

A run that is repeated weekly should not need the same eight flags every time.

```
python3 -m ledgerdiff left.csv right.csv --tolerance 0.05 --compare note --write-config ledgerdiff.json
python3 -m ledgerdiff left.csv right.csv --config-file ledgerdiff.json
```

`--write-config` writes every option that can change what the tool reads or what it decides; `--config-file` reads them back. A flag given on the command line beats the file, so a one-off change does not need a new file.

The file is JSON with a `schema_version` and these keys, all optional when you write one by hand: `key`, `amount`, `date`, `account_column`, `compare`, `compare_all`, `tolerance`, `rel_tolerance`, `rel_cap`, `tolerance_exclusive`, `date_granularity`, `date_order`, `decimal_separator`, `thousands_separator`, `decimal_separator_a`, `decimal_separator_b`, `thousands_separator_a`, `thousands_separator_b`, `delimiter`, `encoding`, `balance_check`, `double_post_hint`, `max_findings`, `max_bytes`, `max_rows`. A list is written for `key` and `compare`; either a list or a comma separated string is accepted. An unknown key is refused by name with exit 2 rather than ignored, and so is a file that is not valid JSON, because a typo that silently does nothing is worse than an error. A `schema_version` this build does not read is refused by name too, rather than guessed at.

Two guarantees come with it. The export carries the per-side number conventions, the encoding, the balance check and the double post hint, not only the tolerance, so a replay reads the files the same way instead of producing a false difference or hiding a real one. And before writing, the tool reads its own snapshot back through the parser and compares the effective configuration; if any setting would come back different, it refuses to write the file and names the setting. `tests/test_features.py::SettingsReplay` checks eleven option combinations for an identical replay, and checks that a snapshot the parser could not reproduce is refused.

## Exit codes

| Code | Meaning |
| ---- | ------- |
| 0 | the two files reconcile, no difference outside tolerance; a row whose account cell is empty is grouped with the other empty cells and reported as a note, not as a difference |
| 1 | at least one difference was found |
| 2 | the command line was wrong (bad option, missing `--rel-cap`) |
| 3 | an input file could not be read as a ledger (missing, empty, no amount column, larger than the read limits, or a row whose amount or date cannot be converted at all, including a blank amount cell, which is reported as `empty_amount`), or the pair is larger than this machine can be expected to hold and `--ignore-memory-guard` was not passed, or the run itself ran out of memory and stopped rather than print a partial report |
| 4 | the report or the run's own scratch file could not be written (a closed pipe, a full disk, any failed write or flush). A full disk during the run's scratch file is this code, not 3: the ledgers were not the problem |

Code 4 is about a failed write, never about the ledgers: the report stream or the run's own scratch file could not be written, the reconciliation may have succeeded, and nothing about the input is implied.

Code 3 wins over code 1: a file with a row that cannot be converted is reported as an unreadable input even when other differences were found, because the reconciliation cannot be trusted until that row is fixed. `--explain-key` explains the decision the run already made, so it cannot show a different pairing from the report and nothing is reconciled twice: the pairing, the rows and the cost of each pair are written with the decisions and read back from there. It is one decision with three views (text, JSON, explain), and the memory the guard planned for is the memory the whole run needs. It is the one mode that does not signal differences: it prints how one key was paired and exits 0 when the key exists in either file, 3 when it does not.

## Supported input

| Area | Handled |
| ---- | ------- |
| Encoding | UTF-8 with or without a byte order mark; a file that is not valid UTF-8 anywhere in it falls back to cp1252 and says so. The decision is made over the whole file before any row is parsed, so a byte past the first quarter megabyte is still this file's byte; a file that decodes in neither is read as UTF-8 with the invalid bytes replaced, and says that too |
| Line endings | LF, CRLF and bare CR |
| Delimiters | comma, semicolon, tab and pipe, detected per file; a single row written with a different delimiter is re-split and flagged |
| Quoting | doubled quotes, text after a closing quote, stray quotes inside an unquoted field, an unterminated quote at end of file (kept as data, flagged) |
| Rows | blank lines skipped, short rows padded, long rows truncated, NUL bytes removed |
| Header | trimmed, unnamed columns named, duplicate names suffixed (`amount_2`) |
| Amounts | thousands separators `.` `,` space and apostrophe, decimal comma or decimal point, parentheses for negatives, trailing minus, currency symbols and codes, exponent notation, arbitrary precision |
| Dates | ISO date, ISO timestamp with `Z`/`UTC`/`GMT`/numeric offset, day first and month first numeric dates with file level inference, `15 Jan 2026`, `Jan 15, 2026`, `20260115`, two digit years |

## Reasons in the report

Differences: `only_in_a`, `only_in_b`, `amount_outside_tolerance`, `date_mismatch`, `duplicate_count_mismatch`, `field_mismatch`, `missing_key`, `balance_mismatch`, `account_missing_in_a`, `account_missing_in_b`, `unparseable_amount`, `unparseable_date`, `column_missing_in_a`, `column_missing_in_b`, `column_missing_in_file`.

Columns that are not compared are named in the report under `not compared:`, and in JSON under `summary.ignored_columns`, so a column never disappears from the result without saying so. Columns are matched on a canonical form of the header, so `Note`, `note` and ` NOTE ` are the same column and the report shows the spelling of the file it came from.

With `--compare-all` the compared set is the union of both headers: a column that exists on only one side is a `column_missing_in_a` or `column_missing_in_b` difference rather than a silent skip. In directory mode the same rule is applied per file: a column that other files carry but one account file does not is `column_missing_in_file`, naming that file, and the rows of that file are left out of the value comparison for that column instead of being compared against an empty cell.

Notes, which explain something without changing the exit code: `within_tolerance`, `date_timezone_conflict`, `naive_assumed_utc`, `day_precision`, `duplicate_exact`, `duplicate_field_order`, `ambiguous_pairing`, `large_group_greedy`, `balance_ok`, `balance_skipped`, `possible_double_post`, `empty_account`.

Reader repairs, shown per file: `bom`, `crlf`, `cr`, `blank_line`, `mixed_delimiters`, `row_delimiter_override`, `unterminated_quote`, `stray_quote`, `text_after_quote`, `embedded_newline`, `nul_byte`, `short_row`, `long_row`, `duplicate_header`, `empty_header`, `encoding_cp1252`, `encoding_replaced`.

Amount repairs: `negative_parentheses`, `currency_marker`, `ambiguous_separator`, `trailing_separator`, `scientific_notation`, `empty_amount` (the cell was blank, so the row has no amount and the run exits 3), `irregular_grouping` (digit groups that do not follow a thousands pattern, such as `1,23,456`), `unparseable_amount` (the cell is not a number at all), `amount_out_of_range` (a magnitude of 1e30 or more, or more than 30 decimal places, which no ledger amount needs and which would otherwise expand into megabytes of digits in the report).

Date repairs: `two_digit_year`, `ambiguous_date_order`, `naive_timestamp`, `invalid_calendar_date`, `invalid_offset` (a UTC offset outside -23:59 to +23:59, which no real timestamp carries), `unparseable_date`, `empty_date`.

## Decisions, and the id that ties a finding to one

Every key group is one decision, and the report gives it an id such as `d36e78f8d`. The id is derived from the account and the key, so the same group carries the same id in every run over the same data, whatever order the rows arrive in.

- The text report prints each decision's pairs, its identical count and its leftover rows under `Decisions`, and every finding line carries `decision=<id>`.
- The JSON report gives each decision `decision_id`, each pair an `identical` flag, and each finding `decision_id` or, for a finding that covers several groups, `decision_ids`.
- A finding about a group carries that group's id from the moment it is created, so a duplicate or field-order finding cannot be attributed to another group whose flattened key text happens to match.
- An aggregate finding names what it covers: `balance_mismatch` and `balance_ok` carry the ids of every decision for that account. A finding about a column names the column and the side, because a column is not a key group. The reference is checked on the golden two-account pair by `tests/test_trail.py::TheTrail::test_an_aggregate_names_every_decision_of_its_account`, which requires each account total's ids to be exactly that account's decisions and its single `decision_id` to be empty; the arithmetic of a total is not part of that test, and is covered by the balance illustration above.
- What the references do not cover, stated exactly: a row with a missing account or a missing key is an unreadable row, reported in `bad_rows` with its file, line and problems, and it has no decision id because it was never paired; `explain` lists it under the key or account it names. A column finding has no decision id for the same reason. Those are the only findings that carry no reference. In per account mode the same rule holds account by account: a note or a finding is linked to a decision of its own account, a finding whose key text exists in more than one account and whose account it cannot name is left without an id rather than pointed at another account's group, and `--explain-key` shows an account level finding only under the account it names.
- `--explain-key` accepts a key, an account or a decision id, states which kind it resolved, and explains an account's total difference as well as its groups. When one token matches more than one kind, it says so and explains every match instead of letting the first namespace win. An empty key is a real query: it explains the rows whose key cell is blank, which are unreadable rows rather than a pairing.

## Edge cases, by name

Every row in this table is a named test, and the test name is the name of the case. One case can be run on its own:

```
python3 -m unittest tests.test_csv_reader.CsvReaderTest.test_mixed_delimiter_row_is_resplit
```

| Edge case | What LedgerDiff does | Test |
| --------- | -------------------- | ---- |
| BOM | stripped before the header is read | `test_utf8_bom_header_is_clean` |
| BOM, CRLF and semicolons together | all three handled at once | `test_bom_crlf_semicolon_together` |
| Mixed delimiters | file delimiter detected, the odd row re-split and flagged | `test_mixed_delimiter_row_is_resplit` |
| Broken quoting, unterminated | the rest of the file is kept as data, flagged | `test_unterminated_quote_is_kept_as_data` |
| Broken quoting, stray quote | the quote is kept inside the value, flagged | `test_stray_quote_inside_unquoted_field` |
| Broken quoting, text after a close | the text is kept, flagged | `test_text_after_closing_quote_is_kept` |
| Blank lines | skipped and counted | `test_blank_lines_skipped` |
| Exact duplicates | paired one to one and reported | `test_duplicate_exact_on_both_sides_is_a_note` |
| Duplicates that differ in count | reported as `duplicate_count_mismatch` | `test_duplicate_count_mismatch_is_a_difference` |
| Duplicates with fields in a different order | detected from the value signature | `test_duplicate_with_shifted_columns_is_detected` |
| Negative amount in parentheses | read as negative | `test_negative_parentheses` |
| Decimal comma against decimal point | both read, convention detected per file | `test_comma_decimal_with_dot_thousands`, `test_dot_thousands_with_comma_decimal` |
| Tolerance exactly at the boundary | inside by default, outside with `--tolerance-exclusive` | `test_difference_exactly_at_the_boundary_is_inside_by_default`, `test_difference_exactly_at_the_boundary_is_outside_when_exclusive` |
| Dates that clash because of a timezone | matched, reported as `date_timezone_conflict` | `test_same_instant_different_offset_is_a_timezone_conflict`, `test_timezone_conflict_is_a_note_not_a_difference` |
| Empty file | exit 3 with a clear message | `test_empty_file_is_an_input_error` |
| Missing column in a row | padded, flagged `short_row` | `test_short_row_is_padded` |
| Missing amount column in the header | exit 3, the message lists the columns present | `test_missing_amount_column_raises_input_error` |
| Very large amounts | exact decimal, no float | `test_very_large_amount_is_exact` |
| Extra whitespace | trimmed in keys and values, allowed inside numbers | `test_key_whitespace_is_normalised`, `test_space_grouping` |
| CRLF | handled and reported | `test_crlf_line_endings` |
| Bare CR line endings | handled and reported | `test_bare_cr_line_endings` |
| NUL bytes | removed and reported | `test_nul_byte_is_removed` |
| cp1252 file | decoded and reported | `test_cp1252_file_is_decoded` |
| Line break inside a quoted field | kept inside the value | `test_embedded_newline_inside_quotes` |
| Duplicate header name | renamed `amount_2` | `test_duplicate_header_is_renamed` |
| Two digit year | read as 20xx, flagged | `test_two_digit_year` |
| Ambiguous numeric date | day first assumed, flagged per cell | `test_ambiguous_numeric_date_is_flagged` |
| Single separator with three digits (`1.234`) | read from the file convention, flagged when the file has no evidence | `test_ambiguous_single_separator_is_flagged`, `test_ambiguous_separator_resolved_by_file_format` |
| Sign in the middle of a number | rejected as unparseable, the row is reported | `test_sign_in_the_middle_is_rejected` |
| Currency symbols and codes | removed and flagged | `test_currency_prefix_and_suffix` |

## Continuous integration

`.github/workflows/verify.yml` runs on every push and pull request, on Python 3.10, 3.11 and 3.12. Every push to `main` in this repository is the merge of a pull request, and each of those merges was made only after that pull request's four jobs passed; a branch is checked by the pull request event, and the merge commit is checked again by the push event. The repository itself cannot show a reader an enforced protection rule, so this is a statement about how the merges were made and what the run links in `RESULTS.md` show, not a claim about a setting you can inspect here. `workflow_dispatch` lets a person re-run it by hand. Those three are the versions this repository proves. The workflow holds `permissions: contents: read` and no other permission, uses only `actions/checkout` and `actions/setup-python`, and every one of its steps is a read: it checks the repository out, installs a Python, and runs the oracle, the suite, `verify.py` and the fuzz run. No step commits, pushes, tags or releases, and no secret is given to it, so the workflow cannot change anything in the repository it is checking. `requires-python = ">=3.10"` in `pyproject.toml` is the wider claim that the tool is meant to run on anything newer; nothing above 3.12 is tested here, so nothing above 3.12 is claimed as proven. The steps are ordered: the exact arithmetic oracle first, then the full suite, then `verify.py`, then the fuzz run. The oracle goes first on purpose, because if arithmetic ever stops being exact it should fail before anything else reports success.

## Five ways to try to break it

Three classes of input are the reason these five exist. Input that cannot be read at all - broken quoting, NUL bytes, binary, a bad encoding - has to be refused with exit 3 and a message. Input that reads cleanly but differs has to be reported with a reason rather than mispaired or silently absorbed by a tolerance. Input that is hostile in size or shape - a field of 100000 characters, 5000 columns, a generator that never finishes - has to end in a bounded time with a verdict or a refusal. The five methods below are how those three are tested: a fixed hostile suite, a mispairing suite, a fuzz run with a per-case budget, a tolerance attack suite, and a property generator that knows the right answer. None of the five covers memory, which is measured separately by `tests_heavy` and by the benchmark; none of them is a proof, and each names the case it does not reach.

There is a test class per attack. The tool is expected to explain the case or refuse the input; it is never expected to crash.

1. **Malformed CSV that crashes a parser.** `tests/test_hostile.py::MalformedCsvTest` runs unbalanced quotes, a quote at end of file, files made only of quotes, NUL bytes, binary garbage, invalid UTF-8, a 100000 character field, a header made only of delimiters, a row with 5000 columns, embedded newlines, empty files and header only files. Each must end with exit 0, 1 or 3 and a message, never a traceback.
2. **Duplicates paired with the wrong partner.** `tests/test_hostile.py::MispairingAttackTest` swaps two rows that share a key between the files. A positional pairing would report two amount differences; LedgerDiff pairs on amount first, so it reports two date differences and no amount difference, and a three row duplicate group still pairs exactly.
3. **A file that never finishes.** `fuzz.py` runs every mutated case as its own process with a five second budget, so a case that hangs is a counted failure instead of a stuck run. A timeout is reported on its own line, next to the crash count.
4. **A tolerance that hides a real difference.** `tests/test_hostile.py::ToleranceAttackTest` checks that a percentage tolerance is capped (`0.01%` of a billion cannot forgive 400), that nothing is rounded before comparing (`0.004` against `0.006` is a difference), and that a large amount is not excused by a small tolerance.
5. **A generator that knows the answer.** `tests/test_properties.py` builds 60 pairs of ledgers from the same base rows, applies known mutations to a random subset (amount, date, note, a dropped row, an added row), and asserts the exact set of differences and the exit status for each case. A failure prints the seed, so the case can be replayed alone. This is the test that would catch a plausible but wrong reconciliation, which a fixed example cannot.

## Real output

`python3 -m ledgerdiff examples/ledger_a.csv examples/ledger_b.csv` on the two files in `examples/`:

```
ledgerdiff 0.1.0
comparing examples/ledger_a.csv with examples/ledger_b.csv
mode: whole file
key: id, amount: amount, date: date
tolerance: absolute 0, boundary included
date comparison: day granularity
compared columns: none beyond key, amount and date
not compared: note

Files
  a: examples/ledger_a.csv
    rows: 7
    delimiter: ',', encoding: utf-8
    numbers: decimal '.', thousands ','
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none
  b: examples/ledger_b.csv
    rows: 6
    delimiter: ';', encoding: utf-8
    numbers: decimal ',', thousands None
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none

Differences: 4
   1. amount_outside_tolerance   key=TX-1002  decision=d24f36b50  (a line 3 b line 3)
      amounts differ by 0.05, outside the 0 tolerance
      amount_a=340.50 amount_b=340.55 delta=0.05 tolerance=0
   2. only_in_a                  key=TX-1003  decision=dceeb846b  (a line 4)
      present only in examples/ledger_a.csv
      amount=90.00 date=2026-01-04
   3. duplicate_count_mismatch   key=TX-1006  decision=d1d0bc09a
      identical rows appear 2 time(s) in examples/ledger_a.csv but 1 time(s) in examples/ledger_b.csv
      count_a=2 count_b=1
   4. only_in_b                  key=TX-1004  decision=d54bfe9ef  (b line 4)
      present only in examples/ledger_b.csv
      amount=90.00 date=2026-01-04

Notes: 1
   1. day_precision              key=TX-1007  decision=de611b0f7  (a line 8 b line 7)
      one side is a date and the other a timestamp; compared on the UTC day
      date_a=2026-01-07 date_b=2026-01-07T09:00:00+07:00

Decisions: 7
  d0f00b8d2  key=TX-1001  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 2    <-> b line 2     identical
  d24f36b50  key=TX-1002  paired=1 identical=0 only_in_a=0 only_in_b=0
    a line 3    <-> b line 3   
  dceeb846b  key=TX-1003  paired=0 identical=0 only_in_a=1 only_in_b=0
    a line 4    only in a
  d8366bf07  key=TX-1005  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 5    <-> b line 5     identical
  d1d0bc09a  key=TX-1006  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 6    <-> b line 6     identical
  de611b0f7  key=TX-1007  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 8    <-> b line 7     identical
  d54bfe9ef  key=TX-1004  paired=0 identical=0 only_in_a=0 only_in_b=1
    b line 4    only in b

Summary: 5 row(s) matched, 4 difference(s), 1 note(s), exit code 1
```

**`--materiality`, which is what the differences cost.** The flag adds one line per reason code to the text report, after the decisions: how many findings carry it and, for the codes that carry money, the total of the absolute values of their amounts. On the example pair it prints:

```
Materiality by reason code: 5 code(s), 180.05 in all, 0 finding(s) without a usable amount
  amount_outside_tolerance difference 1 finding(s)  0.05
  day_precision            note       1 finding(s)  not money
  duplicate_count_mismatch difference 1 finding(s)  not money
  only_in_a                difference 1 finding(s)  90.00
  only_in_b                difference 1 finding(s)  90.00
```

With `--format json` the same flag adds a `materiality` object, holding `codes` with `code`, `severity`, `count`, `total` and `not_summed`, plus the run's own `total` and `not_summed`. It is off by default and the report without it is byte-identical to the report before the flag existed, which `tests/spool_reference.json` still proves on the 201 fixtures and the documented command line. The flag costs no measurable memory: on the 20,000 row pair it is 109.7 MiB against 110.1 without it, both on the spooled path, and it aggregates from the run's log as it is read rather than holding the findings. It aggregates findings the run has already made and decides nothing: no pairing, matching, tolerance, verdict or exit code depends on it, and the exit code is the same with or without the flag. The rules, stated exactly. Every code that appears is listed, differences and notes alike. A code carries money when its findings carry an amount: `amount_outside_tolerance` and `within_tolerance` carry the delta they measured, `balance_mismatch` and `balance_ok` the account's delta, `only_in_a` and `only_in_b` the row's own amount, and `account_missing_in_a` and `account_missing_in_b` the total of the account that exists on one side only, whose rows are not listed one by one and whose money appears nowhere else in the report. Codes that carry no amount, such as `date_mismatch` and `duplicate_count_mismatch`, print `not money`, so a zero against them means the code has no money rather than no problem. The total is the sum of absolute values, so a surplus and a shortfall of the same size do not cancel, and the block prints a second line saying exactly that the total adds absolute amounts, that money counted under two codes is counted twice, and that it is not the money in dispute; the JSON object carries the same sentence as `note`. `not_summed` counts money-code findings that carry no amount, and in this build it is always zero: a row whose amount cannot be read is reported under its own code, `unparseable_amount`, which is not a money code, and it never reaches one, so nothing is ever summed from a value that was not read. The field and the `not summed` line are a guard for a future finding that carries money without carrying an amount, not a number a reader should expect to see; if one ever appears it is counted rather than guessed at. The sums run in a 200-digit context, so a total is exact. The block covers every finding in the run, differences and notes alike, whatever the report above it shows: `--no-notes` and `--max-findings` change what is printed, not what is summarized, and the header says how many findings it covered, so a truncated text report and its JSON twin always summarize the same run. **What it does not do**, stated as plainly: it does not net a difference against its counterpart, so a +90 on one row and a -90 on another read as 180 in dispute; it does not convert currency, so a multi-currency pair sums into a number that means nothing and the block names no currency; it does not rank single findings, only codes; and the same money can be counted under two codes, because a duplicated row's amount lands in `only_in_a` while the duplication itself lands in `duplicate_count_mismatch`, so the run total can exceed what is actually at stake.

`--max-findings` limits the text report only: the count of rows printed under Differences and Notes. The JSON report always carries every finding, because a machine reading it should not have to know how the text was trimmed. `--format json` returns the same findings as structured data, including the reader repairs per file and the exit code the run would produce. Its `summary` keeps two different things apart: `summary.codes` counts finding codes, one key per reason that appeared, so its numbers add up to the differences and notes; `summary.counters` holds pairing counts that are not reasons at all, `paired` (rows paired after a cost comparison) and `identical_pairs` (rows that matched exactly). `summary.matched` is the total of both, and `summary.compared_columns` / `summary.ignored_columns` say which columns the verdict covered.

## AI tools

Development was assisted by AI tooling, in the terms the event asks for. What the assistant produced: the first draft of every source file, test file and document in this repository, and the measurements behind the figures, run on the author's machine and recorded in `evidence.json`. What the author did: set the requirements and the constraints the tool is judged on, decided every design question the entries in `DECISIONS.md` record, directed each round of work, reviewed every change before it was committed, and rejected or rewrote the parts that were wrong; the commit history is the record of that review, and the author can explain every part of the code. What neither did: the tool calls no external service, ships no model, and has no network code, so nothing in it depends on an assistant at run time.

### How the assisted output is reviewed

Nothing in this repository is published because it reads well. Every claim has to
survive a check that fails loudly:

- Each behaviour named in this README has a named test, and the test is the name
  of the case, so a claim without a test is a claim this README does not make.
- `verify.py` runs the suite, reconciles the example ledgers, throws a hostile
  input at the CLI, compares the example block above with what the command prints
  today, and checks the recorded run still describes this tree.
- The published numbers are not typed. `record_evidence.py` writes them from one
  run on a clean checkout of the commit that publishes them, and `verify.py`
  fails when the documents and the record disagree.
- Independent reads of the code have found real defects, and each one is fixed in
  the code with a test that fails without the fix. `DECISIONS.md` records what was
  found and what changed.
- What is not covered is written down rather than left out: the known limits, the
  cases the tool does not handle, and what the evidence does not prove.

## License

MIT, see `LICENSE`.
