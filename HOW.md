# How LedgerDiff decides, one example per reason

This page has 27 examples. That is the whole finding vocabulary: the 15 difference codes
and the 12 note codes listed under `Reasons in the report` in the README, one example
each. `tests/test_how.py` reads those two lists out of the README and fails if this page
covers a different set, so the count on this line and the set below cannot drift apart.

**Findings here, repairs there.** A finding is a verdict about a row, and the 27 codes
below are all of them. A repair is not a verdict: it says how a cell or a line was read,
it is recorded per file under `Files`, and it is listed in the README with the other
repairs rather than demonstrated here. Two codes are both, and only two: a cell the
reader could not parse is the repair `unparseable_amount` or `unparseable_date`, and the
row that carries it is the finding of the same name, which is why those two examples
show a run that also exits 3. The rest of the repair vocabulary - `crlf`, `bom`,
`two_digit_year`, `currency_marker`, `short_row` and the others - never appears as a
finding, and `tests/test_how.py` checks that the overlap is exactly those two.

Every block below quotes a run of the command above it, on the fixture shown: the lines
of that run that carry the reason, plus its counts and its summary line. It is a quote of
that output, not the whole of it, and the run is checked to have printed the reason it
demonstrates. `tests/test_how.py` re-runs every case and fails when a block stops matching,
so this page cannot drift from the tool.

The fixtures are two small ledgers. The column names are the defaults: `id` for the key,
`amount`, `date`, and `account` where the run uses one.

## `only_in_a`

The key exists on the left and nowhere on the right.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
   1. only_in_a                  key=K1  decision=d33495c5b  (a line 2)
Notes: 0
  only_in_a                difference 1 finding(s)  10.00
Summary: 0 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `only_in_b`

The same, from the other side.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
   1. only_in_b                  key=K1  decision=d33495c5b  (b line 2)
Notes: 0
  only_in_b                difference 1 finding(s)  10.00
Summary: 0 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `amount_outside_tolerance`

Both rows exist, the amounts differ by more than the tolerance.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
   1. amount_outside_tolerance   key=K1  decision=d33495c5b  (a line 2 b line 2)
Notes: 0
  amount_outside_tolerance difference 1 finding(s)  0.25
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `within_tolerance`

The same pair, with a tolerance wide enough to absorb the difference.

```
python3 -m ledgerdiff --tolerance 0.05 left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. within_tolerance           key=K1  decision=d33495c5b  (a line 2 b line 2)
  within_tolerance         note       1 finding(s)  0.01
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `date_mismatch`

The amounts agree and the dates do not.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
   1. date_mismatch              key=K1  decision=d33495c5b  (a line 2 b line 2)
Notes: 0
  date_mismatch            difference 1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `duplicate_count_mismatch`

One side posts the same row twice and the other posts it once.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
   1. duplicate_count_mismatch   key=K1  decision=d33495c5b
Notes: 0
  duplicate_count_mismatch difference 1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `duplicate_exact`

A duplicate that is identical on both sides is a note, not a difference.

```
python3 -m ledgerdiff left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. duplicate_exact            key=K1  decision=d33495c5b
  duplicate_exact          note       1 finding(s)  not money
Summary: 2 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `missing_key`

A row with no key cannot be paired with anything.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 2
   1. missing_key                key=<none>  (a line 2)
   2. missing_key                key=<none>  (b line 2)
Notes: 0
  missing_key              difference 2 finding(s)  not money
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 1
```

## `unparseable_amount`

The amount cell is not a number.

```
python3 -m ledgerdiff left.csv right.csv   # exit 3
```

```
Differences: 2
   1. unparseable_amount         key=K1  decision=d33495c5b  (a line 2)
Notes: 0
  unparseable_amount       difference 1 finding(s)  not money
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 3
```

## `unparseable_date`

The date cell is not a date.

```
python3 -m ledgerdiff left.csv right.csv   # exit 3
```

```
Differences: 2
   1. unparseable_date           key=K1  decision=d33495c5b  (a line 2)
Notes: 0
  unparseable_date         difference 1 finding(s)  not money
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 3
```

## `balance_mismatch`

The rows pair, but the account's total does not agree.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 1
```

```
Differences: 2
   2. balance_mismatch           key=AC-1  decisions=dd10ab027,de44b7740
Notes: 0
  balance_mismatch         difference 1 finding(s)  20.00
Summary: 1 row(s) matched, 2 difference(s), 0 note(s), exit code 1
```

## `balance_ok`

The same shape with nothing missing: the account agrees.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. balance_ok                 key=AC-1  decision=de44b7740
  balance_ok               note       1 finding(s)  0.00
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `account_missing_in_b`

A whole account exists on one side only.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 1
```

```
Differences: 2
   1. account_missing_in_b       key=AC-1  decision=de44b7740
Notes: 0
  account_missing_in_b     difference 1 finding(s)  not money
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 1
```

## `account_missing_in_a`

The same, from the other side: the account exists only on the right.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 1
```

```
Differences: 2
   1. account_missing_in_a       key=AC-1  decision=de44b7740
Notes: 0
  account_missing_in_a     difference 1 finding(s)  not money
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 1
```

## `empty_account`

A row whose account cell is empty is grouped with the other empty cells, and said once.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 2
   1. empty_account              key=<none>
  empty_account            note       1 finding(s)  not money
Summary: 1 row(s) matched, 0 difference(s), 2 note(s), exit code 0
```

## `field_mismatch`

A column outside the key, amount and date differs, when that column is compared.

```
python3 -m ledgerdiff --compare note left.csv right.csv   # exit 1
```

```
Differences: 1
   1. field_mismatch             key=K1  decision=d33495c5b  (a line 2 b line 2)
Notes: 0
  field_mismatch           difference 1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `column_missing_in_b`

One file carries a column the other does not.

```
python3 -m ledgerdiff --compare-all left.csv right.csv   # exit 1
```

```
Differences: 1
   1. column_missing_in_b        key=note
Notes: 0
  column_missing_in_b      difference 1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `large_group_greedy`

Twelve rows share a key on one side and three on the other, and no amount is equal, so more than seven rows are left after the best pairing and the rest are paired greedily.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 12
Notes: 1
   1. large_group_greedy         key=K1  decision=d33495c5b
  large_group_greedy       note       1 finding(s)  not money
Summary: 3 row(s) matched, 12 difference(s), 1 note(s), exit code 1
```

## `possible_double_post`

Two rows on the left carry the same account, amount and day under different keys, and the right has only one of them, so the extra one looks like a second posting.

```
python3 -m ledgerdiff --double-post-hint left.csv right.csv   # exit 1
```

```
Differences: 1
Notes: 1
   1. possible_double_post       key=K2  decision=decf1e0e8  (a line 3)
  possible_double_post     note       1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 1 note(s), exit code 1
```

## `day_precision`

The comparison is by day, and one side carries a time of day.

```
python3 -m ledgerdiff left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. day_precision              key=K1  decision=d33495c5b  (a line 2 b line 2)
  day_precision            note       1 finding(s)  not money
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `date_timezone_conflict`

The two timestamps fall on the same UTC day but on different local days, so the day comparison holds while the two ledgers disagree about the date.

```
python3 -m ledgerdiff left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. date_timezone_conflict     key=K1  decision=d33495c5b  (a line 2 b line 2)
  date_timezone_conflict   note       1 finding(s)  not money
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `ambiguous_pairing`

Two pairings explain the key equally well, so the report shows the alternative it did not take.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 3
Notes: 1
   1. ambiguous_pairing          key=K1  decision=d33495c5b
  ambiguous_pairing        note       1 finding(s)  not money
Summary: 2 row(s) matched, 3 difference(s), 1 note(s), exit code 1
```

## `duplicate_field_order`

Two rows on one side hold the same values assigned to different columns.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
Notes: 1
   1. duplicate_field_order      key=K1  decision=d33495c5b
  duplicate_field_order    note       1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 1 note(s), exit code 1
```

## `naive_assumed_utc`

One side carries no UTC offset and is read as UTC, so the two timestamps agree on the day.

```
python3 -m ledgerdiff left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 1
   1. naive_assumed_utc          key=K1  decision=d33495c5b  (a line 2 b line 2)
  naive_assumed_utc        note       1 finding(s)  not money
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `balance_skipped`

A row has no usable amount, so the account total is not compared and the run says why.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 3
```

```
Differences: 1
Notes: 1
   1. balance_skipped            key=AC-1  decision=de44b7740
  balance_skipped          note       1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 1 note(s), exit code 3
```

## `column_missing_in_a`

A column exists on one side only, and the comparison names the side that lacks it.

```
python3 -m ledgerdiff --compare-all left.csv right.csv   # exit 1
```

```
Differences: 1
   1. column_missing_in_a        key=note
Notes: 0
  column_missing_in_a      difference 1 finding(s)  not money
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `column_missing_in_file`

One file in a directory lacks a column the other files carry, and the file is named.

```
python3 -m ledgerdiff --compare-all left/ right/   # exit 1
```

```
Differences: 1
   1. column_missing_in_file     key=note
Notes: 2
  column_missing_in_file   difference 1 finding(s)  not money
Summary: 2 row(s) matched, 1 difference(s), 2 note(s), exit code 1
```

