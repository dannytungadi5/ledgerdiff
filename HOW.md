# How LedgerDiff decides, one example per reason

Every block below is the literal output of the command above it, run on the fixture
shown. `tests/test_how.py` re-runs every case and fails when a block stops matching,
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
Summary: 0 row(s) matched, 2 difference(s), 0 note(s), exit code 3
```

## `balance_mismatch`

The rows pair, but the account's total does not agree.

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 1
```

```
Differences: 2
   2. balance_mismatch           key=AC-1  decisions=de44b7740,dd10ab027
Notes: 0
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
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `large_group_greedy`

More than seven rows for one key remain after identical rows pair, so pairing goes greedy.

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
Differences: 1
Notes: 0
Summary: 9 row(s) matched, 1 difference(s), 0 note(s), exit code 1
```

## `possible_double_post`

A row on one side looks like a second posting of a row on the other.

```
python3 -m ledgerdiff --double-post-hint left.csv right.csv   # exit 1
```

```
Differences: 1
Notes: 0
Summary: 1 row(s) matched, 1 difference(s), 0 note(s), exit code 1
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
Summary: 1 row(s) matched, 0 difference(s), 1 note(s), exit code 0
```

## `date_timezone_conflict`

The two sides state the same instant in different zones.

```
python3 -m ledgerdiff --date-granularity instant left.csv right.csv   # exit 0
```

```
Differences: 0
Notes: 0
Summary: 1 row(s) matched, 0 difference(s), 0 note(s), exit code 0
```

