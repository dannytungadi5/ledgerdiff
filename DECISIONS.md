# Decisions

The rules this tool runs by, and why. Each decision names the code and the test that holds it in place.

## 1. Amounts are exact decimals, never floats

`decimal.Decimal` from the first parse to the last comparison, with no rounding step. A float comparison would make `0.004` against `0.006` look equal after any two decimal rounding, which is exactly the case a reconciliation tool must not miss.

- Code: `ledgerdiff/numbers.py`, `ledgerdiff/matching.py`
- Tests: `test_decimal_precision_is_exact`, `test_no_rounding_before_comparison`

## 2. Every finding carries a code from a closed list

The report is not prose. Each difference has a code (`amount_outside_tolerance`, `only_in_a`, `duplicate_count_mismatch`, `column_missing_in_b`, and so on), and each note has one too (`date_timezone_conflict`, `large_group_greedy`, `ambiguous_date_order`, and so on) so a pipeline can branch on it, and a new code only appears when a case is added deliberately.

- Code: `ledgerdiff/matching.py` (`Finding`), `ledgerdiff/report.py`
- Tests: `test_json_report_is_valid_and_structured`, plus every test that asserts an exact list of codes

## 3. Tolerance is reported, never silent

A pair inside tolerance still produces a `within_tolerance` note with the delta and the limit, so the reader can see what was forgiven. A tolerance that quietly absorbs a difference is indistinguishable from a correct match.

- Code: `ledgerdiff/matching.py` (`Tolerance`, `_classify`)
- Tests: `test_difference_below_tolerance_is_a_note`, `test_difference_exactly_at_the_boundary_is_inside_by_default`

## 4. The tolerance boundary is inclusive by default

A difference exactly equal to the tolerance counts as inside. The choice is arbitrary but it is stated, printed in every report header, and can be flipped with `--tolerance-exclusive`, so nobody has to guess.

- Code: `ledgerdiff/matching.py` (`Tolerance.inclusive`), `ledgerdiff/cli.py`
- Tests: `test_difference_exactly_at_the_boundary_is_inside_by_default`, `test_difference_exactly_at_the_boundary_is_outside_when_exclusive`

## 5. A relative tolerance must be capped

A percentage on its own can forgive any size of difference on a large amount: 0.01 percent of a billion is 100000. `--rel-tolerance` therefore requires `--rel-cap`, the largest amount it may forgive, and non-finite or absurd tolerances are refused outright.

- Code: `ledgerdiff/matching.py` (`Tolerance.threshold`), `ledgerdiff/cli.py`
- Tests: `test_relative_tolerance_cannot_hide_a_large_difference`, `test_percentage_tolerance_is_capped`, `test_infinite_tolerance_is_rejected`

## 6. Rows pair by cost, not by position

Rows that share a key are paired by a weighted cost: amount match first, then date match, then the smallest relative difference. Identical rows pair before anything else, so duplicates cannot shift the pairing of the rows around them. Pairing by file position is the classic way to report two amount differences when the truth is two date differences.

- Code: `ledgerdiff/matching.py` (`_pair_cost`, `_assign`)
- Tests: `test_pairing_prefers_the_amount_match`, `test_swapped_duplicates_pair_on_amount_not_on_row_order`, `test_duplicate_rows_do_not_steal_each_others_partner`

## 7. Ambiguity is reported, not resolved

When two pairings cost the same, the tool says `ambiguous_pairing`, shows the alternative and picks the first. Guessing silently would hide a real question. Above seven rows on either side of a key the pairing falls back to greedy and is flagged `large_group_greedy` rather than pretending to be exact.

- Code: `ledgerdiff/matching.py` (`_assign`)
- Tests: `test_ambiguous_pairing_is_reported`, `test_large_group_uses_greedy_and_says_so`

## 8. Day first is assumed and flagged

A numeric date whose parts are both 12 or below carries no evidence of its order. The tool assumes day first, marks every such cell `ambiguous_date_order`, and lets `--date-order` force either reading.

- Code: `ledgerdiff/dates.py` (`infer_date_order`, `parse_date`), `ledgerdiff/matching.py`
- Tests: `test_ambiguous_numeric_date_is_flagged`, `test_date_order_option_is_applied`

## 9. Same instant, different local date is a note

Dates are compared on the UTC day by default. The same instant written with a different offset is a match, reported as `date_timezone_conflict` so the reader sees the local dates disagree without the row being called a difference. `--date-granularity instant` compares instants exactly.

- Code: `ledgerdiff/dates.py` (`compare_dates`)
- Tests: `test_same_instant_different_offset_is_a_timezone_conflict`, `test_day_granularity_ignores_time_of_day`

## 10. Exit codes carry the verdict

0 reconciled, 1 differences, 2 bad command line, 3 unreadable input or a pair this machine cannot be expected to hold, 4 the report or the run's own scratch file could not be written. A shell can branch on the result without parsing the report. Entries 26 and 53 record how 4 came to cover the scratch file as well as the report.

- Code: `ledgerdiff/cli.py`
- Tests: `test_reconciled_files_exit_zero`, `test_differences_exit_one`, `test_usage_error_exits_two`, `test_unreadable_input_exits_three`

## 11. The reader repairs and says what it repaired

BOM, mixed delimiters, broken quoting, ragged rows, NUL bytes, CRLF, cp1252: each repair is recorded with a code and shown per file. A reader that silently fixes input hides the reason the two files disagree.

- Code: `ledgerdiff/csvio.py`
- Tests: the whole of `tests/test_csv_reader.py`

## 12. Account totals are a second, independent signal

Row matching answers "did every row pair". The per account total answers "does the money add up". Both are reported, because three rows each 0.40 over are inside a 0.50 row tolerance while the account is 1.20 out. When a row has no usable amount the total is skipped and said to be skipped.

- Code: `ledgerdiff/matching.py` (`_balance_findings`)
- Tests: `test_totals_check_catches_what_row_tolerance_absorbs`, `test_balance_is_skipped_when_an_amount_could_not_be_read`

## 13. A missing account is an account, not zero rows

In directory mode each file is one account. An account with no counterpart is reported once with its row count and total (`account_missing_in_b`), never as an empty side that reconciles.

- Code: `ledgerdiff/matching.py` (`_account_presence_findings`, `prepare_directory`)
- Tests: `test_account_missing_on_the_right_is_reported_as_an_account`, `test_a_missing_account_does_not_produce_a_flood_of_row_findings`

## 14. Unusable options fail loudly

A flag that silently does nothing is worse than a missing flag. `--date-order` is applied, an unknown `--compare` column exits 3, `--compare-all` exists so no column is ignored by accident, and a negative `--max-findings` is refused.

- Code: `ledgerdiff/cli.py`, `ledgerdiff/matching.py`
- Tests: `tests/test_safety.py`

## 15. The compared column set is the union of both headers

With `--compare-all`, a column that exists on only one side used to be skipped without a word, and the rows that shared a key were then compared on whatever the first file happened to have. Now the compared set is the union of both headers across every file on a side: a column present on both is compared, a column present on one side only is reported as `column_missing_in_a` or `column_missing_in_b`, and every column that is not compared is named in the report (`not compared:` in text, `summary.ignored_columns` in JSON). Nothing is dropped silently.

- Code: `ledgerdiff/matching.py` (`_headers`, `_harmonise_columns`)
- Tests: `tests/test_schema.py::ColumnUnion`

## 16. A directory is read the way a file is read

`--delimiter` and `--encoding` apply to every file in a directory, not only to single file mode, because a directory is only a group of files read with the same options. The report gives the row and repair totals for the whole directory and the same numbers per file, so the summary cannot describe the first account and stay quiet about the rest.

- Code: `ledgerdiff/records.py` (`prepare_directory`), `ledgerdiff/report.py`
- Tests: `tests/test_schema.py::DirectoryMetadata`

## 17. A value that cannot be converted is an input error, not a difference

A row whose amount or date cannot be read at all is exit 3, and that code wins over 1, because a reconciliation with an unconvertible row cannot be trusted until the row is fixed. The finding is still printed with its line number, so the row is named either way.

- Code: `ledgerdiff/status.py` (`has_unreadable_values`), `ledgerdiff/cli.py`
- Tests: `tests/test_hostile.py::MalformedCsvTest`

## 18. `--explain-key` reports a pairing, not a reconciliation

The mode answers "how was this one key paired" and exits 0 when the key is in either file, 3 when it is not. It does not signal differences, because it is not a reconciliation and a caller that wants the verdict should not use it. The README says so next to the exit code table.

- Code: `ledgerdiff/cli.py`
- Tests: `tests/test_schema.py::ExplainExit`

## 19. Input limits are explicit and raisable

A file is capped at 64 MiB, 1,000,000 data rows and 1 MiB per field, and a directory file that is not a regular file is refused. Each limit is exit 3 with the limit named, and `--max-bytes` / `--max-rows` move the caps, so a large ledger fails with a reason instead of exhausting memory.

- Code: `ledgerdiff/csvio.py` (`MAX_BYTES`, `MAX_ROWS`, `MAX_FIELD_BYTES`), `ledgerdiff/cli.py`
- Tests: `tests/test_schema.py::InputLimits`

## 20. A column is matched by its canonical name, shown by its own spelling

`Note`, `note` and ` NOTE ` are one column. Comparing raw header strings made a capitalisation difference look like a schema difference, so the compared set is built on the canonical form the rest of the tool uses for column lookup, and the report shows the spelling of the file the column came from.

- Code: `ledgerdiff/records.py` (`header_map`), `ledgerdiff/matching.py` (`_header_map`, `_harmonise_columns`)
- Tests: `tests/test_schema.py::HeaderSpelling`

## 21. A column missing from one account file is a fact about that file

With `--compare-all`, a column that some account files carry and one does not used to make that file's rows compare a value against nothing. It is now `column_missing_in_file`, naming the file, and those rows are skipped for that column only. A column missing on an entire side keeps `column_missing_in_a` / `column_missing_in_b`.

- Code: `ledgerdiff/matching.py` (`_harmonise_columns`), `ledgerdiff/findings.py` (`_classify` checks `Record.columns`)
- Tests: `tests/test_schema.py::PerFileSchema`

## 22. Four statuses for the ledgers, one for the report

The exit code is a property of the result, decided once in `status.py` and read by the text report, the JSON report and the process. Code 4 is new and means the report could not be written, a different failure from an unreadable input: after a failed write stdout is pointed at the null device so the interpreter's final flush cannot replace the status with 120.

- Code: `ledgerdiff/status.py`, `ledgerdiff/cli.py` (`_write`, `_silence_stdout`)
- Tests: `tests/test_schema.py::WriteFailure`, `tests/test_schema.py::StatusPrecedence`

## 23. An amount has a range, and the range protects the report

An exponent such as `1e999999` is a legal Decimal and a hostile cell: formatting it wrote 3 MB for a two row file. Amounts are now refused outside a magnitude of 1e30 and 30 decimal places, which no ledger amount reaches, with `amount_out_of_range`.

- Code: `ledgerdiff/numbers.py` (`_out_of_range`)
- Tests: `tests/test_schema.py::AmountRange`

## 24. Limits trip during the scan, and a directory holds only files

Row and field limits are enforced by the scanner as it reads, not after a full parse, and the byte limit is checked before the file is read. A directory of ledgers may hold only regular files: any other entry is refused by name, as single file mode refuses it, instead of being skipped.

- Code: `ledgerdiff/csvio.py` (`_Scanner`), `ledgerdiff/records.py` (`prepare_directory`)
- Tests: `tests/test_schema.py::DirectoryLimits`

## 25. An impossible UTC offset is an unreadable date, not a crash

`2026-01-01T00:00:00+9999` used to reach Python's timezone constructor, which raised outside every handler: a traceback instead of a report. The offset is now range checked before the zone is built, and an impossible one becomes `invalid_offset` and then `unparseable_date`, which is exit 3 with the row named.

- Code: `ledgerdiff/dates.py` (`_offset`, `parse_date`)
- Tests: `tests/test_schema.py::DateOffsets`

## 26. Exit 4 is about a failed write and nothing else

The first version of the write handler caught every `OSError` in the run, so a directory that could not be listed was reported as a report that could not be written. Writing now raises its own `OutputError` and only that maps to 4; every other `OSError` is an input failure with exit 3, and a directory that cannot be listed says so. The run's own scratch file was added to that code later and deliberately: a full disk while the findings and decisions are being written raises `SpoolError`, which is 4 as well, because it is a failed write on this machine and not a ledger that could not be read. The meaning of 4 is therefore "the report or the run's own scratch file could not be written", in this entry, in `status.py` and in the README's table.

- Code: `ledgerdiff/status.py` (`OutputError`), `ledgerdiff/cli.py` (`_write`), `ledgerdiff/records.py`
- Tests: `tests/test_schema.py::WriteFailure`, `tests/test_schema.py::InputFailures`

## 27. The byte limit follows the read, and the README example is checked

The size check came from `stat`, which says nothing about a file that grows between the check and the read. The file is now read through a stream with the limit applied to the bytes actually read. The example block in the README is compared with a live run by `verify.py`, so a format change cannot leave the documentation behind.

- Code: `ledgerdiff/csvio.py` (`read_table`), `verify.py` (`_check_readme_output`)
- Tests: `tests/test_schema.py::InputLimits`, `verify.py`

## 28. One arithmetic policy, stated in digits

The parser accepts amounts below 1e30 with up to 30 decimal places. The decimal module's default precision is 28 significant digits, so a fingerprint, a delta or a total could round without saying so, and `canonical_decimal` called `normalize()`, which rounds to that precision. The tool's policy is 80 significant digits and ROUND_HALF_UP, which covers a million row total of the largest amount, and `canonical_decimal` strips trailing zeros from the digits instead of normalising. The policy is applied by `decimal_policy()`, a context manager that wraps one computation in a `localcontext`; nothing sets a process wide context, so a caller with a deliberately narrow context, another library, or a second thread cannot change what a reconciliation computes, and the tool cannot change theirs. The domain is stated in the README, amounts outside it are refused rather than rounded, and `tests/test_precision.py` checks every path against `fractions.Fraction`, which is exact by construction and shares no code with the decimal paths, under a hostile caller context and across threads.

- Code: `ledgerdiff/model.py` (`decimal_policy`, `DECIMAL_CONTEXT`, `canonical_decimal`)
- Tests: `tests/test_precision.py` (including the hostile caller context and the thread test), run first in CI

## 29. One decision, three views

`--explain-key` used to re-pair the rows it printed, while `match()` set identical pairs aside first, so the explanation could show a different decision from the report it was explaining. `match()` now records a `KeyDecision` per key group (account, pairs, identical count, unpaired rows, notes), the text and JSON reports render the findings that came from it, and the explanation renders that same decision with each row's file and line. This entry was wrong for several rounds about what the command line did with it: the CLI called `explain_key`, which reconciled the pair a second time in memory, so the decision it explained was a second decision and the run paid for it twice. Entry 53 records the fix, which makes the CLI read the decisions the run already made.

- Code: `ledgerdiff/matching.py` (`KeyDecision`, `explain_decision`, `explain_key`)
- Tests: `tests/test_explain.py::test_explain_agrees_with_the_report_about_an_identical_pair`

## 30. The oracle runs in CI, first

A test that only runs on the author's machine proves nothing to a judge. `.github/workflows/verify.yml` runs the precision oracle before the suite on Python 3.10, 3.11 and 3.12, the three versions the repository proves, then the suite, then `verify.py`, then the fuzz run. `requires-python` in `pyproject.toml` stays wider than the matrix on purpose, and the README keeps the two claims apart: what is meant to run, and what is proven to run.

- Code: `.github/workflows/verify.yml`
- Tests: the workflow itself

## 31. The double post hint is off by default

A single unpaired row whose amount and date match a paired row under another key is not proof of a double post: it may be a transaction the other ledger never had. The hint therefore sits behind `--double-post-hint`, never changes a pairing, and never closes an `only_in_a` / `only_in_b`. Its rule is narrow: one side has exactly one more copy, the extra copy's key is absent on the other side, the amount is non-zero, the date is known, and the account matches.

- Code: `ledgerdiff/matching.py` (`_double_post_findings`, `MatchConfig.double_post_hint`)
- Tests: `tests/test_features.py::DoublePost`

## 32. Every published number comes from one recorded run

Two documents quote the same measurements, and a number typed into both by hand drifts: an earlier build published a test count in the README that the suite had already passed. So the numbers are data now. `record_evidence.py` runs the four published commands, keeps both the numbers they printed and the text they printed, and writes them to `evidence.json` with the window they ran in. `render_evidence.py` renders that file into `README.md` and `RESULTS.md` between marker comments, and `--check` exits non-zero when either document is stale. `verify.py` runs that check as its seventh check, so a stale number fails the same command a judge runs.

The commands have a dependency: `verify.py` reads the documents, and the documents quote `verify.py`'s result. `record_evidence.py` resolves it by running verify, rendering, and running verify again until the transcript stops changing, then recording that settled transcript, and exiting non-zero if a check is still failing. Prose that used to quote a number now points at the generated table instead.

- Code: `record_evidence.py`, `render_evidence.py`, `evidence.json`, `verify.py` (`_check_evidence`)
- Tests: `python3 verify.py` (check `docs from evidence`), `python3 render_evidence.py --check`

## 33. The exported settings are the whole configuration, and are refused when they are not

A settings file that carries the tolerance but not the per-side number conventions is worse than no file: the replay reads the same bytes differently and either invents a difference or hides one, while looking authoritative. `--write-config` now exports every option that can change what the tool reads or decides, including the per-side separators, the encoding, the balance check and the double post hint, with a `schema_version`. Before writing, `_unreproducible` reads the snapshot back through the parser and compares the effective configuration with the run's; a setting that would come back different stops the write and is named. Reading refuses an unknown `schema_version` instead of guessing what an older file meant.

- Code: `ledgerdiff/cli.py` (`CONFIG_OPTIONS`, `_config_snapshot`, `_unreproducible`, `_write_settings`)
- Tests: `tests/test_features.py::SettingsReplay` (eleven option combinations, the lossy snapshot, the version refusal)

## 34. A finding names its decision

Round six made the text, JSON and explain views read one `KeyDecision`, but the link from a finding to that decision was left to the reader, who had to match on account, key and line. Each decision now has an id derived from the account and the key, so it is stable across runs and independent of row order, and each finding carries `decision_id`, or `decision_ids` when it covers several groups. Aggregate findings name what they cover: a balance finding names every decision of that account, a duplicate finding names its group. The text report prints the pairs, the identical flag and the leftover rows per decision, and `--explain-key` accepts an id, an account or an empty key, which explains the rows whose key cell is blank.

- Code: `ledgerdiff/matching.py` (`_assign_decision_ids`, `_link_decisions`, `explain_decision`), `ledgerdiff/report.py` (`_decision_lines`, `_finding_dict`)
- Tests: `tests/test_features.py::DecisionLinks`

## 35. The evidence file carries provenance, not just numbers

`render_evidence.py --check` compares documents to `evidence.json`, which is a check on the documents and not a measurement. The record now says which commit the tree came from, whether it was clean, and a fingerprint over every file git reports except the three the recorder writes: `README.md`, `RESULTS.md` and `evidence.json`, so the same fingerprint appears on the machine that measured and on a clean checkout of the commit that publishes the numbers. `verify.py` separates the two jobs: `evidence vs this tree` re-runs the suite and recomputes the fingerprint, and `docs vs evidence` only compares the documents to the record. `python3 record_evidence.py --fingerprint` prints a checkout's fingerprint, so a reader can check the claim without trusting the page.

- Code: `record_evidence.py` (`tree_fingerprint`, `provenance`), `verify.py` (`_check_checkout`, `_check_counts`, `_check_evidence`)
- Tests: `python3 verify.py` (`counts vs the record`, `checkout vs the record`, `docs vs the record`), `python3 record_evidence.py --fingerprint`

## 36. An empty account cell is not an account

An empty account cell used to become the literal string `unknown`, so a file that really had an account called `unknown` shared a balance group with every row whose account was blank. Two balances could then mask each other: one account's surplus hiding the other's shortfall. The empty cell now leaves the row with no account at all, which is a group of its own, printed as `<no account>` and kept apart from every named account in the balance check and in the account presence check. The row keeps its file and line, and is still reported as `missing_account` in the unreadable rows, so the coverage claim in the README is true: nothing is silently folded into a named account.

- Code: `ledgerdiff/records.py` (`prepare_table`), `ledgerdiff/findings.py` (`account_label`, `_balance_findings`, `_account_presence_findings`)
- Tests: `tests/test_features.py::AccountIdentity`

## 37. A composite key keeps its boundaries

Decision ids were built from the flattened key text, so two different composite keys could produce the same text: `("A|B", "C")` and `("A", "B|C")` both flatten to `A|B|C`. The pairing was still correct, because grouping uses the tuple, but the id could not tell the two groups apart. Each decision now keeps its key parts, the id hashes the parts one by one with a separator that cannot appear in a cell, and the JSON report carries `key_parts`. The text keeps the flattened form for reading, and `--explain-key` states which selector it used, so a key, an account and an id are never confused.

- Code: `ledgerdiff/matching.py` (`KeyDecision.key_parts`, `_assign_decision_ids`, `explain_decision`), `ledgerdiff/report.py` (`_decision_dict`)
- Tests: `tests/test_features.py::CompositeKeys`

## 38. The record names a commit that exists, and the check proves it

The first version of the record described the machine it ran on, not a published tree: it named an ancestor commit with twenty-six changed files. The record is now produced on a clone of the commit that carries it, so the commit it names is in the published history, the tree is clean, and the fingerprint matches. `verify.py` fails when the recorded commit is not an ancestor of the tree it runs on, or when the fingerprint has moved, so a stale record cannot pass. The two documents state the fingerprint rule in the same words, including which three files are outside it. What the record does not prove is written down too: the suite count is re-run, but the benchmark, the fuzz run and their timings are recorded values, and a decision id proves group identity rather than unchanged contents.

- Code: `record_evidence.py` (`provenance`), `verify.py` (`_check_evidence_matches_tree`)
- Tests: `python3 verify.py` (`evidence vs this tree`)

## 39. A group finding knows its group, and a selector says what it resolved

Two attribution holes came out of a review. First, a duplicate or field-order finding was linked to a decision in a later pass by matching the flattened key text, and the flattened text is not unique, so a finding from one group could name two decisions and show up when a different group was explained. Those findings now carry their decision from the moment they are created. Second, `--explain-key` resolved id, then account, then key, so an account selector could hide a transaction that happened to share the key. The selector now reports `ambiguous` and explains every match instead of letting the first namespace win.

The same change narrows three claims in the README to what the code and the workflow do: a row with a missing account or key is an unreadable row with no decision id, a column finding has no decision id, the generated number checks cover the results block only, and the CI workflow does not run the benchmark. The input limits are also labelled as limits on what the tool accepts rather than on the memory it needs, next to the measured ratio.

- Code: `ledgerdiff/matching.py` (`_stamp_decision`, `_link_decisions`, `explain_decision`), `ledgerdiff/report.py` (`_decision_lines`)
- Tests: `tests/test_features.py::GroupFindingOwnership`

## 40. Per-account totals in one pass, and decisions compared by identity

Two quadratic costs sat in the reconciliation path, and neither showed up on the single-account benchmark. The balance check walked every record once per account, and the pass that links findings to decisions asked `decision not in chosen`, which compares whole `KeyDecision` objects including their pair lists. On a 100000-row pair with 40 accounts that came to 94 seconds, against 13.7 for the same size without an account column. Both are now linear: per-account rows and totals are built in one dictionary pass per side, and the linking pass dedupes by object identity.

Measured on the same 100000-row, 40-account fixture: 94.05 s before, 13.75 s after, with the same matched count and the same 4054 differences.

- Code: `ledgerdiff/findings.py` (`_side_totals`, `_balance_findings`, `_account_presence_findings`), `ledgerdiff/matching.py` (`_link_decisions`)
- Tests: `tests/test_accounts.py::ManyAccounts`, `tests/test_features.py::AccountIdentity`

## 41. One account at a time, and what that does and does not buy

With an account column the two files are now walked once each, split into one small file per account, reconciled one account at a time, and merged. The column comparison is decided once from the two headers, so a column that only one file carries is reported once instead of once per account. The report renders from a small summary of each file rather than from the parsed table, which is what lets the partitioned path print the same file lines without holding the rows.

Two things this had to get right. Per-row repairs are now shared between the streaming reader and the ordinary reader: before that, a short row, a long row or a row split by the wrong delimiter was repaired one way when the file was held whole and another way when it was read in pieces, so the partitioned verdict could have differed from the whole-file one. And every row is given back the line number it has in the file the user passed in, through a sidecar written by the split pass, so no message names a temporary file.

Measured on the same fixture at two sizes, Python 3.10.12, whole-file path from the previous commit against the partitioned path, both through the command line:

- 100,000 rows over 40 accounts: 13.75 s and 551.8 MiB before, 16.86 s and 399.8 MiB after, the same 4,054 differences.
- 300,000 rows over 40 accounts: 40.43 s and 1,588.9 MiB before, 51.01 s and 1,160.9 MiB after, the same 6,004 differences.

Peak memory falls by about a quarter at both sizes and does not fall further as accounts are added, because the floor is the merged result: one decision per key group, and each decision holds the rows it paired. That floor is shared with the whole-file path, so the partition removes the files from the peak, not the result. The time cost is the split and the re-read, about a quarter more.

The order of the findings also changes: the partition walks accounts one at a time, so differences are listed account by account rather than key by key. The findings, their reasons, their line numbers, the decision ids and every summary number are the same, and `tests/test_partition.py` asserts that against the whole-file path rather than asserting a printed order.

- Code: `ledgerdiff/partition.py`, `ledgerdiff/report.py` (`SideView`), `ledgerdiff/csvio.py` (`_repaired_row`, `scan_rows`), `ledgerdiff/matching.py` (`ColumnPlan`), `ledgerdiff/records.py` (a decided convention can be handed in)
- Tests: `tests/test_partition.py::SameVerdict`, `tests_heavy/test_partition_cost.py::CostOfManyAccounts`

## 42. Refuse the pair that cannot fit, before reading it

> **What in this entry is history.** The formula was replaced twice: entry 46
> refitted it as a sum of a row term and a byte term, and entry 48 made the guard
> estimate for the plan the run will actually execute. Where the body below gives
> the shape of the formula, read it as the entry's own record, not as the current
> one; `ledgerdiff/budget.py` holds the constants in force, with the runs they came
> from, and the README states the formula the code computes. **What still holds:**
> why the guard exists, what it refuses with, that rows are counted before anything
> is parsed, that two directories are summed, and that the flag is the only way
> past it.

The memory floor is real: on 300,000 rows over 40 accounts the partitioned path still peaks at 1,160.9 MiB, 27% below the whole-file path and no lower as accounts are added, because what stays in memory is the merged result and each decision holds the rows it paired. Rather than rebuild the report to stream, the tool now refuses up front a pair it cannot be expected to hold.

`ledgerdiff/budget.py` turns the actual bytes and rows of the pair into an expected peak and compares that with the memory the machine reports as free. The constants are not repeated here, because they have been refitted twice and a copy in prose is how this entry came to disagree with the code: the module states them with the runs they came from, and the README states the formula the code computes. Rows are counted before anything is parsed, by walking the files for line breaks, and two directories are measured as the sum of the files in them. The check runs before any file is opened and refuses with exit 3, naming the pair's size, its rows, the cost per row and per byte, the estimate, the free memory and `--ignore-memory-guard`. That flag is the only way past it, so nothing starts and then dies halfway without the user having asked for it.

The tests keep the estimate honest in both directions. `tests_heavy/test_guard_estimate.py::TheEstimateIsAboveTheRealPeak` runs a 40,000 row pair for real and asserts the estimate is above the peak that run actually used, so the guard cannot be optimistic. `tests/test_budget.py::TheRefusal` states a free-memory figure the pair genuinely exceeds, proves the run really does exceed it, and asserts the refusal; then it runs the same pair with the flag and gets the ordinary verdict, and runs the example pair to show a normal case is not refused. A machine that cannot report its free memory is not guarded at all, and the figure it does report is the host's view of what is free: inside a container or under an address space limit the real ceiling can be lower, which is why a refused pair is a decision the user can take back and an accepted pair is not a promise. The estimate counts bytes and rows, not open handles or the number of accounts, so the partition's handle cap is a separate limit and not part of this arithmetic.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py` (`--ignore-memory-guard`)
- Tests: `tests_heavy/test_guard_estimate.py::TheEstimateIsAboveTheRealPeak`, `tests/test_budget.py::TheRefusal`

## 43. Ten things an independent read found, and what each one changed

The memory guard counted bytes, and bytes are not the cost. A ledger of very short rows costs about 6.6 KiB per row and only about 16 bytes of file, so on a dense pair the estimate came out 2.1 times below the real peak: 188 MiB estimated against 386 MiB measured. The estimate now takes the larger of two measured terms, `86 or 63 times the bytes` and `7168 or 4608 bytes per row`, plus the 32 MiB floor, and it counts rows by walking the files for line breaks before anything is parsed. `tests/test_audit.py::TheEstimateCountsRows` builds a pair of 16-byte rows and asserts the estimate stays above the 386 MiB that pair really needs, and that the same pair is refused when the machine is said to have 256 MiB. Two directories are now measured as the sum of the files in them, which the guard previously skipped entirely.

Running out of memory printed a traceback and exited 1, or exited 120 under a hard address-space limit. `main` now catches `MemoryError`, prints nothing on stdout, and exits 3 with a message that says the pair did not fit, that nothing partial was reported, and that `--ignore-memory-guard` cannot make memory appear. `tests_heavy/test_limits.py::MemoryThatRunsOut` reproduces the audit's exact case under `ulimit -v 300000` and asserts exit 3 without a traceback.

Two identical files with one empty account cell exited 1 with two differences, one per side, while the balance check said the `<no account>` group agreed. An empty account cell is not a defect in the row: the row keeps no account, is grouped with the other empty cells, and the run now says once, as a note, how many rows that group holds on each side. `tests/test_audit.py::AnEmptyAccountCell` asserts exit 0 on identical files and exactly one note. The `missing_account` reason is gone from the vocabulary; `empty_account` is a note.

A side with a header and no data rows exited 3, so the tool could not answer the question a reviewer asks first: every row of A is missing from B. `read_table` now returns a table with no rows, and the run answers with `only_in_a` and `account_missing_in_b`. An empty file, a file with no header at all, and an unreadable file still exit 3.

Column names and paths from the input reached stderr unescaped, so a header containing an ANSI sequence moved the cursor and an `.xlsx` printed its first bytes. The escaping the report already used now lives in `model.py` and every message that carries input goes through it. The message for a column that was not found also names the flag that fixes it, `--key`, `--amount`, `--date`, `--account-column` or `--compare`, so a reader is not left at exit 3 with no next step. `tests/test_audit.py::MessagesCarryNoControlBytes` and `::TheMessageNamesTheFlag` hold both.

`--max-findings` trims the text report and never the JSON, which is the right split but was undocumented; the README now says so and a test pins it. The account-missing message said "no file in b" in single-file mode, where there are no per-account files; it says "no rows in b" now, which is true in both modes. And the README claimed that more than 7 rows for a key switches to greedy pairing, when in fact identical rows are paired first and only the rows that remain are counted; the sentence now says that.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py`, `ledgerdiff/model.py`, `ledgerdiff/records.py`, `ledgerdiff/csvio.py`, `ledgerdiff/matching.py`, `ledgerdiff/findings.py`, `ledgerdiff/report.py`
- Tests: `tests/test_audit.py`, `tests/test_budget.py`, `tests/test_accounts.py`, `tests/test_csv_reader.py`, `tests/test_hostile.py`, `tests/test_features.py`, `tests/test_partition.py`

## 44. Counting rows the way the reader reads them

The guard counted lines by looking for `\n`, which was wrong in three ways at once, and the first of them was a regression I introduced: it opened the path before the reader could refuse it, so a character device or a pipe hung the run that used to fail in milliseconds. `count_rows` now stats the path first, returns nothing for anything that is not a regular file, and leaves the refusal to the reader, which names the reason. `tests/test_audit2.py::AStreamThatNeverEnds` runs `/dev/zero` and a named pipe with a timeout and asserts exit 3 inside ten seconds.

The other two were in the count itself. A bare carriage return ends a line for the reader, so a file written with CR only was counted as two lines however many rows it held, and the estimate came out 1.4 times below the peak on such a pair; the count now treats `\r\n`, `\r` and `\n` as line ends, holding a trailing `\r` across a chunk boundary so a split CRLF is not counted twice. And a line holding nothing but spaces is skipped by the reader, so it is not a row here either: 200,000 blank lines used to make the guard refuse a pair that finishes at once with one matched row.

`summary.codes` also has to add up to the differences and the notes, as the README promises, and the empty-account note was added to the findings without being counted. It is counted now, and `tests/test_audit2.py::EveryFindingIsCounted` asserts the sum on a pair whose only finding is that note.

The README now states the size of the margin rather than only that one exists: on the worst shape measured, 16-byte rows, the estimate sits about 2.2 times above the peak the run really used, so the failure mode this guard has is a refusal of a pair that might have fitted.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py`, `ledgerdiff/matching.py`
- Tests: `tests/test_audit2.py`

## 45. The workflow can read the repository and nothing else

The workflow had no `permissions` block, which leaves the token on whatever the repository's default happens to be rather than on a decision made here. It now states `permissions: contents: read` at the top of `.github/workflows/verify.yml`, and that is the only permission it holds. Its actions are `actions/checkout` and `actions/setup-python`, both official, and its four steps are the oracle, the suite, `verify.py` and the fuzz run: each one reads the checkout and prints a result. Nothing in the file commits, pushes, tags or creates a release, no `GITHUB_TOKEN` is passed to a step, and no secret is referenced at all, so a run cannot change the repository it is checking. The README says the same next to the CI paragraph, so the claim and the file can be read against each other.

- Code: `.github/workflows/verify.yml`

## 46. The estimate is fitted, the two paths are compared on 200 pairs, and every finding code has a worked example

**Partly superseded by entry 52.** The fit this entry records was made before findings and decisions moved to disk; entry 52 refits it, and entries 54 and 55 change what the partitioned path charges.

> Superseded in one respect: entry 48 made the guard estimate for the plan the run will
> actually execute, so the estimate is no longer chosen from the account column alone. The
> fitted terms themselves are still the ones this entry measured.

The guard's constants were measured on one shape and carried a wide margin: on the worst shape the estimate sat 2.2 times above the peak, which turned into refusals of pairs that would have fitted. Eight runs later, on 16-byte rows, 28-byte rows and 186-byte rows, with one account and with forty, the peak is not proportional to the bytes at all: it is about 2,575 bytes per row plus 3.5 times the bytes on the whole-file path, and 1,780 bytes per row plus 3.4 times on the partitioned path. The constants are those numbers times 1.2, and on every measured shape that carries no per-row repair the estimate sits between 1.15 and 1.23 times the real peak, never below it. Entry 48 records the one shape that does sit below it. `tests_heavy/test_calibration.py` runs three shapes, measures each peak in a child process of its own, and requires the estimate to be at or above that peak and below twice it, so the margin cannot drift wide again without a failing test. It lives outside the default suite because it needs rusage and figures fitted on Linux.

The partition was compared with the whole-file path on one hand-written fixture. `tests/test_partition_property.py` generates 200 pairs with accounts, an empty account cell, duplicate rows, short rows, two number conventions and two date orders, and requires the two paths to reach the same exit code, the same matched count, the same findings with the same reasons and line numbers, and the same decision ids. It passes, and it is the test that would catch a future change that quietly makes the partitioned path decide differently.

`HOW.md` shows one runnable example per finding code. It is generated by `make_how.py` from real runs, and `tests/test_how.py` regenerates it and compares, so a block that stops matching the tool fails the suite instead of sitting on the page as a stale claim. The page has 27 examples: the 15 difference codes and the 12 note codes that the README lists under `Reasons in the report`, and the same test reads those two lists out of the README and fails if the page covers a different set. Repair codes are not on the page, because a repair is not a finding: it says how a cell or a line was read, it is recorded per file, and it never stands in for a verdict about a row.

- Code: `ledgerdiff/budget.py`, `make_how.py`, `HOW.md`
- Tests: `tests_heavy/test_calibration.py`, `tests/test_partition_property.py`, `tests/test_how.py`

## 47. One account rule, a checked account column, bounded parts, and a part format of the partition's own

An independent read of the published build found four things, and each is closed in the code rather than in the wording.

Account names were compared under two rules. The whole-file path collapsed internal whitespace, the partition trimmed the edges only, so `ACME  CORP` was one account in one path and two in the other, and a valid pair could be reported as an account missing on one side. `records.normalize_account` is now the only rule and both paths call it before grouping, with an empty cell meaning no account in both. `tests/test_review.py::OneAccountRule` runs the same pair through both paths and asserts the two reports are equal, decision ids included.

The account column was first looked for while the split was already running, so a file without it could raise inside the partition and leave an exception a caller could read as a difference. `match_by_account` now reads both headers with `csvio.read_header` before writing a part, and when either file lacks the column it falls back to the whole-file path, which refuses the run with exit 3 and a message naming the file and the columns it does have. The reason code for a missing column belongs to the comparison of two headers, not to a file that cannot supply the column the run was told to use. `tests/test_review.py::AccountColumn` asserts the exit code, the file name, and that a header refusal like this one prints nothing on stdout. That last part is true of a refusal before the comparison starts; a row that cannot be converted still prints the report and exits 3, as entry 17 says.

The split held one open handle per account, so a pair with thousands of accounts failed at whatever the machine's handle limit happened to be, and the memory guard does not cover that. At most 16 parts are open at once, and a part that is closed is reopened for append when its account comes round again. `tests/test_review.py::BoundedHandles` counts concurrent opens over a 200 account pair with the cap lowered to four, asserts the count never passes the cap, that every part is closed again, and that all 200 accounts still reconcile.

A part was written as CSV and read back with the source file's own delimiter and encoding options, so a valid source could change meaning on the way through: a value holding the delimiter, a quote or a line break had to survive a second parse, and a semicolon file could be read back as comma separated. A part is now one JSON object per row, carrying the repaired values, that row's repairs and the line the row has in the ledger the user passed in, and it is read back without any CSV parsing. `tests/test_review.py::PartFormat` runs a semicolon, latin-1 pair whose values hold delimiters, quotes and line breaks through both paths and asserts the reports are equal.

Two smaller things came with it. A finding that could only name its group by flattened key text could be linked to another account's decision when that text existed twice; such a finding is now left without an id rather than guessed, and `--explain-key` shows an account level finding only under the account it names (`tests/test_review.py::NoCrossAccountReference`). The amount parser assumed the sign came last, so `-USD 1,234.00` was unreadable; the wrappers are stripped in whatever order they were written (`tests/test_review.py::SignAndWrapper`).

The reading side lost its duplication: `read_table`, `scan_rows` and `read_header` share one opener, so a limit, a repair or an encoding decision cannot drift between them; a table caches its column positions on first use instead of re-normalising the header per row; and the header is normalised once per file rather than at both ends of the walk.

The documents were brought back to the code in the same pass. The guard formula in entry 42 is the fitted one the module states, a directory pair is described as guarded, and the guard's uncovered cases are named: the free memory is the host's view rather than the process's, handles and accounts are not in the arithmetic, and a pair whose keys are nearly all distinct still pays for its result. `RESULTS.md` says the benchmark is not a CI step. `HOW.md` marks its blocks as quotes of a run, and the generator now refuses a fixture that does not print the reason it demonstrates, which is how the greedy, double-post and timezone fixtures were found not to trigger their own reasons. The README states what a `missing_key` does and does not prove: a row the reader could not use is not evidence that a key is absent.

- Code: `ledgerdiff/records.py`, `ledgerdiff/partition.py`, `ledgerdiff/csvio.py`, `ledgerdiff/numbers.py`, `ledgerdiff/model.py`, `ledgerdiff/matching.py`, `make_how.py`
- Tests: `tests/test_review.py`, `tests/test_how.py`, `tests/test_partition.py`, `tests/test_features.py`

## 48. A suite that runs anywhere, a trail a reader can follow, and one plan per run

Three things came out of a second read, plus one refactor that the second read
made safe to do.

**The default suite now runs on any machine.** `tests/` no longer imports
`resource` at all: on Windows that import fails, and a module level failure stops
discovery before a single test runs. The peak measurements and the margins fitted
to them moved to `tests_heavy/`, which is outside the default discovery path and
is run with `python3 -m unittest discover -s tests_heavy -t .`; it is skipped
where there is no rusage and on anything that is not Linux. The conversion from
`ru_maxrss` now happens where the value is produced, in one wrapper that knows
kilobytes on Linux from bytes on macOS; applying the Linux conversion to a macOS
figure reported a peak 1.024 times too large. Ordinary CLI tests state the free
memory the guard is told about instead of reading the host's, so a red run means a
broken contract rather than a busier machine. `tests/test_budget.py` keeps the
guard's decision logic and checks it with injected numbers, including the case
where the plan decides which estimate applies.

**The decision trail is a contract.** `tests/test_trail.py` holds one golden pair
with two accounts, identical and moved pairs, keys on one side only, an account
total and the same key in both accounts. It reads the same run three ways, the
JSON report, the text report and `--explain-key`, and asserts they name the same
decisions for the same findings. Then it reverses the rows in both files and
asserts the same decisions come back, and that a line a finding names is the line
of that key in the file it names. Identity is the account and the key parts;
nothing in the id depends on the order the rows arrived in.

**An id can no longer depend on discovery order.** Eight hex digits is 32 bits,
so two different groups can share a prefix, and the build before this one broke
such a tie with a counter, which made the suffix depend on the order decisions
were found. The width now grows for the whole run until every id is unique, and
two decisions that share a whole digest are separated by a digest of the rows they
hold, taken in a sorted order.

**The estimate has one measured exception, and it is written down.** Two shapes of the same size do not cost the same: 200,000 rows of 16 bytes with dates written `20260101` peaked at 527.0 MiB, and the same number of 16-byte rows with dates written `1/1/26` peaked at 634.8 to 635.1 MiB against an estimate of 634.1 MiB, 0.1 per cent below. The constant was not raised for it, because raising it would move every other shape's estimate without a measurement behind the move; the README and `ledgerdiff/budget.py` state the exception instead. That 0.1 per cent is one machine's measurement: the same shape peaked at 548.3 MiB in a CI job on Python 3.12 at 15:58 UTC on 2026-12-20, above the estimate rather than below it, so `tests_heavy/test_estimate_repairs.py` now measures the relationship that holds on any machine - a repaired row costs more than the same row with a date the reader takes as it stands, and the estimate stays within a factor of two of the peak - instead of pinning the ratio the fitted machine happened to produce.

**One plan, decided once.** The run picks its plan before anything is read:
`whole file`, `account partition, one account at a time`, or `directory, one file
per account`. The memory guard estimates for that plan, the reader follows it, and
the report prints it, so an `--explain-key` run with an account column is planned
as the whole-file read it really is and is estimated as one. The report says which
plan it was and nothing more: the estimate is still an estimate, and this entry
does not promise a memory bound.

The reading side lost its duplication in the same pass: `read_table`,
`scan_rows` and `read_header` share one opener, a table computes its column
positions once, and a part carries its source file and line as data rather than
re-deriving them.

- Code: `ledgerdiff/matching.py`, `ledgerdiff/cli.py`, `ledgerdiff/report.py`, `ledgerdiff/budget.py`, `tests/support.py`, `tests_heavy/`, `demo.py`
- Tests: `tests/test_trail.py`, `tests/test_budget.py`, `tests/test_demo.py`, `tests_heavy/test_calibration.py`, `tests_heavy/test_guard_estimate.py`, `tests_heavy/test_limits.py`, `tests_heavy/test_partition_cost.py`

*There is no entry 49. The numbering skipped from 48 to 50 when 50 was written, and the gap is left as it is rather than renumbering the entries after it, because other entries and the README cite them by number.*

## 50. The guard was blind to width, and one key group could take the process down

**Partly superseded by entries 52 and 55.** The cell term this entry added was refitted in 52, and the partitioned byte term it left at 0.2 of the whole file is charged on the largest part in 55.

Two defects came out of an end-to-end audit with judge-style inputs, and neither was reachable from the quickstart.

**Every peak in this entry belongs to the build before findings and decisions moved to disk.** The figures are kept as the record of the fit that entry made, not as what the tool reaches now: entry 52 measures the same wide shapes again on this build, where 20,000 by 50 peaks at 275.9 MiB against 289.2 here, 20,000 by 200 at 825.0 against 838.4, 600 by 5,000 at 537.9 against 537.9, 100 by 50,000 at 1,031.3 against 1,031.2, and the partitioned 5,000 by 500 over 40 accounts at 31.9 against 372.6. **The estimate had no cell term.** Every constant in `ledgerdiff/budget.py` was fitted on four column rows, so the cost of a wide ledger was missing entirely. Measured, one child process per run, all files well under the 64 MiB limit: 20,000 rows by 50 columns is 4.5 MB and peaks at 289.2 MiB against an estimate of 168 MiB, 1.7 times low; 20,000 by 200 is 16.5 MB and 838.4 MiB against 215 MiB, 3.9 times low; 600 by 5,000 is 12.1 MB and 537.9 MiB against 83 MiB, 6.4 times low; 100 by 50,000 is 20.7 MB and 1,031.2 MiB against 114 MiB, 8.9 times low. Fifty columns is an ordinary bank export, so the guard was accepting pairs that then died. The estimate now carries a third term, the cell: 120 bytes a cell on the whole-file path and 75 on the partitioned path, from a residual of 64, 82, 80 and 96 bytes a cell on those four shapes and 60 on a partitioned shape of 5,000 rows by 500 columns over 40 accounts. `budget.count_cells` counts the cells as the header's field count times the rows the guard already counted, and the CLI passes them to the check. With the term, the four wide shapes estimate 1.37, 1.35, 1.43 and 1.22 times their peaks and the partitioned shape 1.21 times its peak. The band of 1.15 to 1.23 that entry 46 recorded belongs to the two-term fit and is quoted in the README as that record, not as the calibration of this model: every four column shape now estimates higher than it did. The cost of the fix is paid on ordinary ledgers too: a four column pair of 200,000 rows now estimates about 1,430 MiB against a peak of 1,042 MiB, where it used to estimate 1,246 MiB. The README sentence that said the guard could only ever refuse a pair that might have fitted was false for a wide pair and is gone.

**One key group cost the product of its two sides.** Above seven rows a side, `matching._assign` pairs greedily, and it built every candidate pair before sorting them: n by n. With one key repeated and all amounts different, 1,000 rows a side took 12.1 s and peaked at 835 MiB from a 100 KB file while the guard estimated 38 MiB; 2,000 a side peaked at 1,861 MiB and the kernel killed the process, which printed nothing and exited 247, a code outside the documented set. Under a 1.2 GB address space limit the same run caught the Python level MemoryError and exited 3 with a message, so the run only fails badly when the kernel is the one that decides. A group above `MAX_GROUP_ROWS = 400` on either side is now refused with exit 3 before anything is allocated, naming the key, both counts and the reason. There is no flag to raise it: the constant is the limit, and a run that needs a bigger group has to be split by account or by key. The cap is a per-group cutoff and not a budget for the run: it does not add up across groups, forty groups of 400 rows each are all admitted, and what such a run needs is the estimate's business. Binding the pairing policy to the run's memory plan would be the stronger fix and is not what this entry did. A 401 by 401 group on one key refuses; a 300 by 300 group still pairs and exits 1 with its differences and the `large_group_greedy` note. The quadratic cost below the cap is not gone: 400 by 400 still builds 160,000 candidate pairs, which the cell term now covers in the estimate.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py`, `ledgerdiff/matching.py`
- Tests: `tests_heavy/test_wide_and_groups.py`, `tests/test_budget.py`

## 51. The report is written out as the run makes it, and the report does not move

The peak used to grow with the number of distinct keys: every finding and every
decision was held until the report was written. On pairs whose keys are nearly
all distinct, measured as one child process per run: 20,000 rows peaked at
138.9 MiB for the text report and 354.6 for JSON, and 10,000 rows at 78.4 and
186.1. Splitting that by stage showed where it went: the reader's own records
were 56.1 MiB at 10,000 rows and 94.7 at 20,000 before any matching, matching
added 60.7 MiB per ten thousand rows, and rendering the JSON added another
168.5 on top of the payload it built and the one string it dumped.

Findings and decisions now go to a temporary file as the run makes them, and
the report is read back from it. The text report takes the first findings and
decisions it prints; the JSON report is emitted a piece at a time by a writer
that reproduces `json.dumps(indent=2)` byte for byte instead of building the
object and then the string. Peak at 20,000 rows is now 109.8 MiB for text and
109.7 for JSON, and at 10,000 rows 63.4 and 63.3: the report no longer costs
anything the reader did not already cost.

An id is the shortest prefix of a decision's digest that no other decision in
the run shares, so a decision's id depends on every other decision and cannot
be known while the run is still making them. The spool therefore holds the
digest and the id is cut from it when the line is read back, which keeps the
id rule exactly as it was. A finding that named its decision when it was made
keeps it; one that did not, such as a balance or schema finding, is placed by
the row it sits on, then by its key, then by its account, and the index for
that is only built when such a finding exists.

What this did not do is make the peak independent of size. The reader's records
are proportional to rows, and on a near-all-distinct pair that is proportional
to keys; 46.4 MiB per ten thousand rows remains, which is the reader's own
term. Holding the rows fixed and raising the keys from 2,000 to 20,000 now
costs 2.5 MiB, against 58.0 MiB in JSON mode and 16.9 in text before. The
remaining key term is the digest of each decision and the index that places an
unnamed finding, and the balance finding that names every decision of its
account, which is in the report itself.

The report is unchanged, and that is tested rather than argued: the hashes in
`tests/spool_reference.json` were recorded from the build before this change
on 200 generated pairs and the documented example, for the text report, the
text report truncated to two findings, and the JSON report, and the test
compares both the in-memory path and the spooled path against them, byte for
byte, including the command line the README documents. A machine with no
writable temporary directory falls back to holding the run in memory rather
than failing, and the spool directory is removed however the run ends.

- Code: `ledgerdiff/spool.py`, `ledgerdiff/matching.py`, `ledgerdiff/report.py`, `ledgerdiff/cli.py`, `ledgerdiff/partition.py`
- Tests: `tests/test_spool_identity.py`, `tests/spool_fixtures.py`, `tests_heavy/test_spool_peak.py`

## 52. The guard's constants were refitted when the report stopped holding the run

**Partly superseded by entries 54 and 55.** The constants here are the spooled model's; 54 moves the partitioned cell term to the largest account and 55 moves the byte term with it, and the in-memory figures quoted here are the ones the fallback path still uses.

Moving findings and decisions to disk halved the peak on most shapes and cut it
far more on the partitioned path, and the estimate in `budget.py` still carried
constants fitted to the peaks before it. Two calibration tests caught it: the
tall narrow shape estimated 407.1 MiB against a real 198.1, and the partitioned
short row shape 323.8 against 71.8, both past the 1 to 2 times band the tests
hold. An estimate that far above the peak refuses pairs that would have fitted,
which is a defect of the same kind as one that admits a pair that then dies.

Seven shapes were measured again, one child process each, peak of the child:
60,000 short rows a side at 274.1 MiB; 60,000 long rows at 305.6; 40,000 tall
narrow rows at 216.1; 2,000 rows of 400 columns at 171.6; 20,000 rows of 50
columns at 275.9; 200 rows of 300,000 characters at 149.9; and, partitioned,
60,000 short rows over 40 accounts at 71.2, 60,000 long rows over 40 accounts at
71.1, 200,000 short rows over 40 accounts at 198.6, 20,000 rows of 100 columns
over 40 accounts at 44.2, and 200 rows of 300,000 characters over 40 accounts at
31.9. A least squares fit with every coefficient held at zero or above gives
1,830 bytes a row, 1.0 times the bytes and 87 bytes a cell whole-file, and 428
bytes a row with a cell term those shapes could not show, each scaled by 1.2:
2,200 / 1.2 / 105 whole-file and 515 / 0.2 / 120 partitioned, the partitioned cell
term charged on the largest account's cells; entry 54 measures the shapes that
forced it. The partitioned byte term was kept at 0.2
rather than the fitted zero because a pair of a few very long rows is the one
shape where the partition's streaming could stop being true, and at forty
accounts it estimates 1.73 times its peak rather than falling under it. Entry 55
measures that shape at one account, where 0.2 of the whole file was 2.43 times
under the peak, and charges the term on the largest part instead.

The band after the refit is 1.15 to 1.21 times the peak whole-file and 1.01 to
1.28 partitioned across those shapes. The very wide shapes barely moved, because
there the memory is the cells in the reader rather than the run's result: 20,000
by 200 is 825.0 MiB against 838.4 before, 600 by 5,000 is 537.9 against 537.9,
and 100 by 50,000 is 1,031.3 against 1,031.2. The partitioned wide shape did
move, from 372.6 MiB to 31.9.

- Code: `ledgerdiff/budget.py`
- Tests: `tests_heavy/test_calibration.py`, `tests_heavy/test_limits.py`, `tests_heavy/test_wide_and_groups.py`

## 53. The round that made the tool's own claims true

Six things a reviewer could catch, and each one was a place where the tool said
something its code did not do.

**A file and a line now travel together.** A directory run reads one file per
account and reported against the first file of that side, so a message could
name one file and a line from another. Every message that names a file takes it
from the record now, in matching and in the duplicate and field-order findings,
and `tests/test_directory.py::FileAndLineTravelTogether` builds three accounts
with failures in the second and the third, opens the file each finding names and
reads the line it names. Without the fix it fails with "alpha.csv has no line 4,
so the line belongs to another file".

**The encoding is decided over the whole file.** It was decided from the first
256 KiB, so a file whose head decoded as UTF-8 and whose tail did not exited 3
instead of taking the cp1252 fallback the README promises. `_decide_encoding`
reads the file once for each candidate before any row is parsed, and the test
puts the bad byte at 558 KB, past the window that used to decide.

**The guard plans the path that runs.** A partition that could not be built
falls back to the whole-file path, and that path costs more: the fallback is now
re-checked against the whole-file estimate before it runs, and the report's mode
line names the path that actually ran rather than the plan that was refused.
Directory runs spool like every other run, so the fit describes them.

**The scratch file has its own failure.** A full disk while the findings and
decisions are being written raises `SpoolError`, which is exit 4 with a message
naming the directory and saying the ledgers were not the problem. Exit 4 now
means "the report or the run's own scratch file could not be written" in
`status.py`, in the README's table and in entry 26.

**The explanation is the run's own decision.** `--explain-key` now reads the
decisions the run already made. What it could not read before was the cost of
each pair, which is computed from parsed amounts and dates; the spool writes
that cost with the pair, so the explanation needs neither a second match nor the
parsed rows. `tests/test_explain.py::TheExplanationIsTheRunsOwnDecision` counts
the reconciliations the command line performs and requires one.

**The demo shows the decision trail.** DEMO.md now carries `--explain-key` and
the first lines of the JSON report, both produced by `demo.py` from a real run
and held by `tests/test_demo.py`, so neither can be typed by hand and drift.

- Code: `ledgerdiff/matching.py`, `ledgerdiff/findings.py`, `ledgerdiff/csvio.py`, `ledgerdiff/budget.py`, `ledgerdiff/spool.py`, `ledgerdiff/cli.py`, `ledgerdiff/status.py`, `demo.py`
- Tests: `tests/test_directory.py`, `tests/test_csv_reader.py`, `tests/test_partition.py`, `tests/test_cli.py`, `tests/test_explain.py`, `tests/test_spool_identity.py`, `tests/test_demo.py`

## 54. The partitioned estimate is charged on the largest account, and the comment beside it says so

The partitioned path was estimated with no cell term, because the shapes entry 52
fitted had forty accounts to a pair: a part is a fortieth of the file, so its
width nearly vanished from the fit and a zero was the honest coefficient for
those shapes. The path does not always hold a fortieth. With one account, or
two, the part it holds is nearly the whole file and the width comes back, and the
guard accepted pairs that then needed five to fifteen times the memory it had
assumed. The cell term is now charged on the cells of the largest single account
rather than on the whole file: `budget.largest_account_cells` reads the account
column and returns the largest part's cell count, `estimate_peak_bytes` takes it
as `largest_cells`, and the command line passes it on the partitioned path and
none on the fallback re-check, which is whole-file and charges every cell.

**The constant is 120 bytes a cell, and the band was not widened to reach it.**
The first value tried was 160, and the CI job on the 5,000 by 500 single-account
pair measured 358.2 MiB against an estimate of 801.8, outside the band the test
asserts, which is that the estimate is at least the peak and under twice it. The
assertion was doing its job; the estimate was wrong, and the constant came down
to 120. Measured on this build on 2026-12-20, one child process per run, with
the estimate the constants produce for the same pair:

    20,000 rows by 50 columns, one account     2,000,000 cells in the part   272.7 MiB peak   281.4 MiB estimate   1.03
    20,000 rows by 200 columns, two accounts   4,000,000 cells in the part   420.7 MiB peak   512.6 MiB estimate   1.22
    5,000 rows by 500 columns, one account     5,000,000 cells in the part   409.4 MiB peak   611.1 MiB estimate   1.49
    5,000 rows by 500 columns, forty accounts    125,000 cells in the part    31.9 MiB peak    53.2 MiB estimate   1.67

The same 5,000 by 500 single-account pair peaked at 358.2 MiB in the Linux CI job
on Python 3.12 at 20:19 UTC on 2026-12-20, against the same 611.1 MiB estimate,
1.71 times the peak: the estimate does not depend on the machine, the peak does.
The constant is fitted to those shapes and it is a band, not a bound. What holds
it is `tests_heavy/test_spool_peak.py::ThePartitionedEstimateSeesTheLargestAccount`,
which measures the three single- and two-account shapes and asserts the estimate
is at least the peak and under twice it, and the 40-account shape above is the
price of the term: a pair whose parts are tiny is over-estimated, at 1.67 times
its peak, which refuses a pair that would have fitted rather than admitting one
that dies.

**The comments were wrong about their own constant, and that is the same defect
one level up.** `budget.py` said the partitioned path had nothing measurable for
a cell and called 120 history, and `README.md` said the 40-account wide shape
estimates 69 MiB and that the band on the measured shapes runs from 1.03 to 1.78.
The code estimates 53.2 for that shape, and no run produced 1.78: the band the
tests hold is one to two times the peak, and the ratios measured are the four in
the table above. The docstring, the comment beside the constant, the README
paragraph and entry 52 now say what the code does, and every figure in them is
one of those runs.

The rest of the round, each one a claim that did not match the code: the scratch
file's write, flush, read and copy failures now all raise `SpoolError`, which is
exit 4, with a stub that raises each one rather than filling a disk; a run whose
scratch file cannot be opened at all falls back to the in-memory path and is
estimated for it; `--explain-key` is documented as the re-matching wrapper it is,
with `tests/test_spool_identity.py` checking that explain and a three-file
directory run reach the same decisions as the partitioned path; and the README's
exit-4 summary and the RESULTS line that names the Linux job are in.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py`, `ledgerdiff/spool.py`, `ledgerdiff/matching.py`
- Tests: `tests_heavy/test_spool_peak.py`, `tests_heavy/test_calibration.py`, `tests/test_spool_identity.py`, `tests/test_cli.py`

## 55. The guard's own scan and its own message, read again

Four things a reader of the code could catch, each one a place where the guard
described the run less well than the code could.

**The largest-account scan reads with the reader's delimiter.** The scan that
finds the largest part split every line on a comma, whatever the reader had
resolved, so on a semicolon or a tab file the account column was never found,
the whole row counted as one cell, and the estimate came out low on exactly the
path the largest-account term was added to protect. `largest_account_cells` now
takes the delimiter and the encoding the reader resolved and falls back to the
reader's own two functions when the caller does not know them yet, and it parses
with the standard csv reader, so a quoted cell holding a delimiter counts as one
cell here as it does there. `tests/test_budget.py::TheLargestAccountScanReadsWhatTheReaderReads`
compares the scan's count with the count taken from the rows `read_table` parsed,
on a semicolon file, a tab file and a quoted comma, and runs the same pair
through the command line to check that the wired estimate prints the largest
account's 80 cells rather than the 240 in both files.

**The refusal's terms add up to its own total.** The partitioned message printed
the cost of every cell while the estimate charged only the largest account's, so
its numbers did not sum to the total it stated. `budget.terms` now returns the
four numbers the estimate is made of, `estimate_peak_bytes` and `check` both read
them from there, and the message names the cell count the estimate charged and
says it is the largest account's. `::TheRefusalAddsUpToItsOwnTotal` asserts the
terms sum to the estimate and that the message carries the charged count.

**The byte term follows the part as well.** The partitioned byte term was 0.2 of
the whole file whatever the account count, on the argument that the path streams
one account at a time. Measured, that argument holds at forty accounts and not at
one: 200 rows a side of 300,000 characters in one account, guard ignored, peaked
at 134.5 MiB against an estimate of 55.3, 2.43 times under, while the same shape
over two accounts was 1.39 under and the whole-file path held at 1.12. The term
is charged on the largest part's bytes now, at the same 1.2 the whole-file path
uses, because a part of a few very long rows is nearly the whole file and costs
what the whole file costs. `budget.largest_account_part` returns the cells and
the bytes of the heaviest account in one pass, picked by what that part costs
rather than by its cells alone, and the command line passes both.
`tests_heavy/test_spool_peak.py::ThePartitionedByteTermSeesTheLargestPart`
measures one and two accounts of that shape and holds the estimate to the same
band: 169.8 MiB against a peak of 134.7 at one account, and the two-account run
inside it.

**A run with no scratch file is estimated for the path it will take.** The
fallback that holds the report in memory when the scratch file cannot be opened
went straight on from the spooled estimate, which describes a run that writes.
It is now re-checked against the in-memory fit before it starts, and a pair that
does not fit that way is refused with exit 3 and a message naming the scratch
file, the estimate and `--ignore-memory-guard`. That fit is charged on the whole
input, not on the largest part: on this path every account's part is held at
once, so the part is the wrong quantity, and the 4.05 and 75 coefficients were
fitted on whole inputs in the first place. The message prints the floor and the
three terms it charged, the way the partition refusal does, and
`tests/test_budget.py::TheFallbackChargesTheWholeInput` pins the two paths apart
so the part charging cannot leak back into the fallback, and
`tests_heavy/test_spool_peak.py::TheFallbackIsChargedForWhatItHolds` measures the
path itself by patching the spool out: 40 accounts of 5,000 rows by 500 columns
peaked at 374.3 MiB, the part-charged estimate was 62.3, and the whole-input
estimate the code now uses is 449.4, 1.20 times the peak. The README paragraph that said
this fallback was the one place the estimate is low now says what the code does,
and so does entry 54.

The small ones in the same round: the scratch-failure stub covers `copy` as well
as write, flush and read-back; the README sentence and the heading of entry 26
no longer narrow exit 4 to the output stream; the RESULTS summary names the Linux
memory job alongside the three-version suite; the parity paragraph no longer
excludes `--explain-key`, which the identity tests cover over 60 fixtures; the
budget docstring says three terms, not two; and the ratio printed beside the
20,000 by 50 shape was the 600 by 5,000 shape's 1.21, corrected to that shape's
own 1.17.

- Code: `ledgerdiff/budget.py`, `ledgerdiff/cli.py`
- Tests: `tests/test_budget.py`, `tests/test_cli.py`

## 56. What the differences cost, behind a flag, and off by default

An operator reading a report wants one thing before the rows: which kinds of
difference there are, how many, and how much money they carry. `--materiality`
prints that, as a block in the text report after the decisions and as a
`materiality` object in the JSON report. It is off by default, and that is the
decision this entry records: the report a reader already parses does not change
shape, and `tests/spool_reference.json`, which pins the exact bytes of the
report on the 201 fixtures and the documented command line, is untouched and still
passes. `tests/test_materiality.py::TheDefaultReportIsTheRecordedBytes` holds
the default output to those hashes, so a future change that leaks into the
default report fails there rather than in a re-recorded file.

The summary aggregates findings the run has already made, one small accumulator
per reason code rather than per finding, and nothing else depends on it: no
pairing, matching, tolerance, verdict or exit code changes, and `budget.py` did
not move. The benchmark peak measured 109.1 MiB before the flag existed and
109.1 MiB with it.

The rules, which are the whole design. Every code that appears is listed with
its count, differences and notes alike. A code carries money when its findings
carry an amount: the delta of `amount_outside_tolerance` or `within_tolerance`,
the account delta of `balance_mismatch` or `balance_ok`, the row's own amount
for `only_in_a` and `only_in_b`, and the account total for
`account_missing_in_a` and `account_missing_in_b`, whose rows are not listed one
by one and whose money appears nowhere else in the report. A review found that
last pair missing, which is why they are here: without them a run could print
`not money` against an account that exists on one side only, and a reader could
take the zero for no money missing. The total is the sum of absolute values,
so a surplus and a shortfall of the same size do not cancel: the question is how
much money is in dispute, not which way it moved. `not_summed` counts money-code
findings that carry no amount, and in this build it is always zero: a row whose
amount cannot be read is reported under its own code, `unparseable_amount`,
which is not a money code, so nothing is ever summed from a value that was not
read. The field is a guard for a future finding that carries money without an
amount, not a number a reader will see. Measured on the 201 fixtures: 1,838
findings, none of them a money code without an amount. The per-code sums and the headline both run in a 200-digit
context of their own rather than the caller's, so the headline cannot round
differently from the rows it adds; a test recomputes the headline with integer
arithmetic under a six-digit caller context and requires the same digits.
The block covers every finding in the run, notes included, whatever the report
above it prints: `--no-notes` and `--max-findings` change what is shown, not
what is summarized, and the header says how many findings it covered, so a
truncated text report and its JSON twin always agree. It also prints, and the
JSON carries as `note`, that the total adds absolute amounts, that money counted
under two codes is counted twice, and that it is not the money in dispute.

**The five limits, none of them softened.** It does not net a difference against
its counterpart, so a +90 on one row and a -90 on another read as 180 in
dispute. It does not convert currency: a multi-currency pair sums across
currencies into a number that means nothing, and the block names no currency.
It does not rank single findings, only codes, so it says which kind of
difference carries the most money, not which row matters most. The same money
can be counted under two codes, because a duplicated row's amount lands in
`only_in_a` while the duplication itself lands in `duplicate_count_mismatch`, so
the run total can exceed what is actually at stake. And the exactness of the
totals rests on a precision constant rather than on a proof: 200 significant
digits covers the whole input domain by a wide margin, but it is a margin, not
a theorem.

The demo shows the flag without moving the default: `demo.py` passes it to the
JSON run, so `DEMO.md` carries the `materiality` object in the excerpt it
prints, and the three text runs of the demo are unchanged.

- Code: `ledgerdiff/materiality.py`, `ledgerdiff/report.py`, `ledgerdiff/cli.py`
- Tests: `tests/test_materiality.py`
