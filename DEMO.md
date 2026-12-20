# One command demo

Run this from a checkout:

```
python3 demo.py
```

`demo.py` writes the two ledgers below to a temporary directory, runs the tool on
them, and prints the command with the output it really produced. The transcript
on this page is the same run: `python3 demo.py --write` rewrites it, and
`tests/test_demo.py` re-runs the demo and fails when this page stops matching.

```
id,account,amount,date
TX-1001,AC-1,1250.00,2026-01-02
TX-1002,AC-1,340.50,2026-01-03
TX-1003,AC-1,90.00,2026-01-04
TX-1004,AC-2,75.25,2026-01-05
TX-1005,AC-2,10.00,2026-01-06
```

```
id,account,amount,date
TX-1001,AC-1,1250.00,2026-01-02
TX-1002,AC-1,340.55,2026-01-03
TX-1004,AC-2,75.25,2026-01-05
TX-1006,AC-3,15.00,2026-01-07
```

```
python3 -m ledgerdiff left.csv right.csv   # exit 1
```

```
ledgerdiff 0.1.0
comparing left.csv with right.csv
mode: whole file
key: id, amount: amount, date: date
tolerance: absolute 0, boundary included
date comparison: day granularity
compared columns: none beyond key, amount and date
not compared: account

Files
  a: left.csv
    rows: 5
    delimiter: ',', encoding: utf-8
    numbers: decimal '.', thousands None
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none
  b: right.csv
    rows: 4
    delimiter: ',', encoding: utf-8
    numbers: decimal '.', thousands None
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none

Differences: 4
   1. amount_outside_tolerance   key=TX-1002  decision=d24f36b50  (a line 3 b line 3)
      amounts differ by 0.05, outside the 0 tolerance
      amount_a=340.50 amount_b=340.55 delta=0.05 tolerance=0
   2. only_in_a                  key=TX-1003  decision=dceeb846b  (a line 4)
      present only in left.csv
      account= amount=90.00 date=2026-01-04
   3. only_in_a                  key=TX-1005  decision=d8366bf07  (a line 6)
      present only in left.csv
      account= amount=10.00 date=2026-01-06
   4. only_in_b                  key=TX-1006  decision=d1d0bc09a  (b line 5)
      present only in right.csv
      account= amount=15.00 date=2026-01-07

Notes: 0

Decisions: 6
  d0f00b8d2  key=TX-1001  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 2    <-> b line 2     identical
  d24f36b50  key=TX-1002  paired=1 identical=0 only_in_a=0 only_in_b=0
    a line 3    <-> b line 3   
  dceeb846b  key=TX-1003  paired=0 identical=0 only_in_a=1 only_in_b=0
    a line 4    only in a
  d54bfe9ef  key=TX-1004  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 5    <-> b line 4     identical
  d8366bf07  key=TX-1005  paired=0 identical=0 only_in_a=1 only_in_b=0
    a line 6    only in a
  d1d0bc09a  key=TX-1006  paired=0 identical=0 only_in_a=0 only_in_b=1
    b line 5    only in b

Summary: 3 row(s) matched, 4 difference(s), 0 note(s), exit code 1
```

```
python3 -m ledgerdiff --account-column account left.csv right.csv   # exit 1
```

```
ledgerdiff 0.1.0
comparing left.csv with right.csv
mode: account partition, one account at a time
account column: account
key: id, amount: amount, date: date
tolerance: absolute 0, boundary included
date comparison: day granularity
compared columns: none beyond key, amount and date
not compared: account

Files
  a: left.csv
    rows: 5
    delimiter: ',', encoding: utf-8
    numbers: decimal '.', thousands None
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none
  b: right.csv
    rows: 4
    delimiter: ',', encoding: utf-8
    numbers: decimal '.', thousands None
    dates: dmy order (no decisive evidence, day first assumed)
    repairs: none

Differences: 6
   1. amount_outside_tolerance   key=TX-1002  decision=d54cb7407  (a line 3 b line 3)
      amounts differ by 0.05, outside the 0 tolerance
      account=AC-1 amount_a=340.50 amount_b=340.55 delta=0.05 tolerance=0
   2. only_in_a                  key=TX-1003  decision=da35ee40e  (a line 4)
      present only in left.csv
      account=AC-1 amount=90.00 date=2026-01-04
   3. balance_mismatch           key=AC-1  decisions=df6479f71,d54cb7407,da35ee40e
      account AC-1 totals differ by 89.95, outside the 0 tolerance
      account=AC-1 sum_a=1680.50 sum_b=1590.55 rows_a=3 rows_b=2 delta=89.95 account_label=AC-1
   4. only_in_a                  key=TX-1005  decision=d6e36968a  (a line 6)
      present only in left.csv
      account=AC-2 amount=10.00 date=2026-01-06
   5. balance_mismatch           key=AC-2  decisions=db5ed34f7,d6e36968a
      account AC-2 totals differ by 10.00, outside the 0 tolerance
      account=AC-2 sum_a=85.25 sum_b=75.25 rows_a=2 rows_b=1 delta=10.00 account_label=AC-2
   6. account_missing_in_a       key=AC-3  decision=d72eb0b75
      account AC-3 has 1 row(s) in b and no rows in a; its rows are not listed one by one
      account=AC-3 sum_b=15.00 rows_b=1 account_label=AC-3

Notes: 0

Decisions: 6
  df6479f71  account=AC-1  key=TX-1001  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 2    <-> b line 2     identical
  d54cb7407  account=AC-1  key=TX-1002  paired=1 identical=0 only_in_a=0 only_in_b=0
    a line 3    <-> b line 3   
  da35ee40e  account=AC-1  key=TX-1003  paired=0 identical=0 only_in_a=1 only_in_b=0
    a line 4    only in a
  db5ed34f7  account=AC-2  key=TX-1004  paired=1 identical=1 only_in_a=0 only_in_b=0
    a line 5    <-> b line 4     identical
  d6e36968a  account=AC-2  key=TX-1005  paired=0 identical=0 only_in_a=1 only_in_b=0
    a line 6    only in a
  d72eb0b75  account=AC-3  key=TX-1006  account present on one side only  paired=0 identical=0 only_in_a=0 only_in_b=1
    b line 5    only in b

Summary: 3 row(s) matched, 6 difference(s), 0 note(s), exit code 1
```

The first run exits 1 because the two ledgers differ, which is the answer to the
question rather than a failure of the command. The second run reads the same pair
one account at a time and reports `account_missing_in_a` for `AC-3`, the account
that has rows on the right and none on the left, instead of leaving those rows to
be counted one by one.

