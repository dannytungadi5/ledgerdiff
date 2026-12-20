"""The partition against the whole-file path on 200 generated pairs.

One hand-written fixture can only prove so much. This test generates pairs with
the things that make two ledgers disagree - accounts, an empty account cell,
duplicate keys, short rows, two number conventions, two date orders, amounts
inside and outside tolerance - and requires the partitioned path to reach the
same verdict as the path that holds both files: the same findings with the same
reasons and line numbers, the same decision ids, the same exit code.

A failure here is a finding about the tool, not a reason to loosen the test.
"""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff.csvio import read_table  # noqa: E402
from ledgerdiff.matching import MatchConfig, match, prepare_table  # noqa: E402
from ledgerdiff.partition import PartitionNotPossible, match_by_account  # noqa: E402
from ledgerdiff.status import exit_code_for  # noqa: E402

CASES = 200
SEED = 7


def _amount(rng, style):
    whole = rng.randint(1, 4000)
    cents = rng.randint(0, 99)
    if style == "dot":
        return "%d.%02d" % (whole, cents)
    if style == "comma":
        return "%d,%02d" % (whole, cents)
    return str(whole)


def _date(rng, style):
    day = rng.randint(1, 28)
    month = rng.randint(1, 12)
    if style == "iso":
        return "2026-%02d-%02d" % (month, day)
    if style == "dmy":
        return "%02d/%02d/2026" % (day, month)
    return "%02d/%02d/2026" % (month, day)


def _rows(rng, style, accounts, date_style):
    rows = []
    for _ in range(rng.randint(3, 14)):
        account = rng.choice(accounts + [""] * 2)
        key = "K%d" % rng.randint(1, 8)
        amount = _amount(rng, style)
        date = _date(rng, date_style)
        rows.append([key, account, amount, date])
    # the same row posted twice, now and then
    if rows and rng.random() < 0.4:
        rows.append(list(rng.choice(rows)))
    # a short row now and then, with the date column missing
    if rng.random() < 0.1:
        rows.append(["K%d" % rng.randint(1, 8), rng.choice(accounts), _amount(rng, style)])
    return rows


def _write(path: Path, rows, style):
    # A file that writes 1234,56 cannot also use the comma as its delimiter.
    delimiter = ";" if style == "comma" else ","
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(delimiter.join(["id", "account", "amount", "date"]) + "\n")
        for row in rows:
            handle.write(delimiter.join(row) + "\n")


def _finding_counter(result):
    return Counter(
        (
            finding.code,
            finding.key,
            finding.message,
            tuple(sorted((finding.detail or {}).items())),
            finding.line_a,
            finding.line_b,
        )
        for finding in result.findings
    )


class TwoHundredGeneratedPairs(unittest.TestCase):
    def test_the_two_paths_reach_the_same_verdict(self):
        rng = random.Random(SEED)
        config = MatchConfig(account_column="account")
        failures = []
        fallbacks = 0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for case in range(CASES):
                accounts = ["AC-%d" % index for index in range(rng.randint(1, 5))]
                style_left = rng.choice(["dot", "comma", "plain"])
                style_right = rng.choice(["dot", "comma", "plain"])
                date_left = rng.choice(["iso", "dmy", "mdy"])
                date_right = rng.choice(["iso", "dmy", "mdy"])
                left_rows = _rows(rng, style_left, accounts, date_left)
                right_rows = [
                    list(row)
                    for row in left_rows
                    if rng.random() < 0.7
                ]
                if rng.random() < 0.5 and right_rows:
                    right_rows[0][2] = _amount(rng, style_right)
                if rng.random() < 0.3:
                    right_rows.append(
                        [
                            "K%d" % rng.randint(1, 8),
                            rng.choice(accounts),
                            _amount(rng, style_right),
                            _date(rng, date_right),
                        ]
                    )
                left = root / ("a%d.csv" % case)
                right = root / ("b%d.csv" % case)
                _write(left, left_rows, style_left)
                _write(right, right_rows, style_right)

                left_side = prepare_table(read_table(str(left)), "a", config)
                right_side = prepare_table(read_table(str(right)), "b", config)
                whole = match(left_side, right_side, config)
                try:
                    part, _fl, _fr = match_by_account(str(left), str(right), config)
                except PartitionNotPossible:
                    # One side carries no data rows, so the command line uses
                    # the whole-file path; there is nothing to compare here.
                    fallbacks += 1
                    continue

                if (
                    exit_code_for(whole) != exit_code_for(part)
                    or whole.matched != part.matched
                    or _finding_counter(whole) != _finding_counter(part)
                    or Counter(d.decision_id for d in whole.decisions)
                    != Counter(d.decision_id for d in part.decisions)
                ):
                    failures.append(
                        {
                            "case": case,
                            "left": left_rows,
                            "right": right_rows,
                            "styles": (style_left, style_right, date_left, date_right),
                            "whole": (exit_code_for(whole), whole.matched),
                            "part": (exit_code_for(part), part.matched),
                        }
                    )
        self.assertEqual(
            failures,
            [],
            "%d of %d generated pairs disagreed between the two paths: %r"
            % (len(failures), CASES, failures[:2]),
        )
        self.assertLess(
            fallbacks, 10, "%d pairs fell back to the whole-file path" % fallbacks
        )


if __name__ == "__main__":
    unittest.main()
