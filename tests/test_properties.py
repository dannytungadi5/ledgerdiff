"""Generated ledgers with known differences.

Each case builds two files from the same base rows, applies a known mutation to
a random subset, and asserts the exact set of differences the tool reports. A
seed is printed on failure, so any case can be reproduced on its own.
"""

from __future__ import annotations

import random
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, match, prepare_table
from ledgerdiff.status import exit_code_for


def _base_rows(rng: random.Random, count: int) -> list:
    rows = []
    start = date(2026, 1, 1)
    for index in range(count):
        rows.append(
            {
                "key": "TX-%03d" % (index + 1),
                "date": (start + timedelta(days=index)).isoformat(),
                "amount": "%d.%02d" % (100 + index, rng.randrange(0, 100)),
                "note": "n-%d" % index,
            }
        )
    return rows


def _csv(rows) -> str:
    lines = ["id,date,amount,note"]
    for row in rows:
        lines.append("%s,%s,%s,%s" % (row["key"], row["date"], row["amount"], row["note"]))
    return "\n".join(lines) + "\n"


def _mutate(rng: random.Random, rows):
    """Return (left rows, right rows, expected differences as (code, key))."""

    left = [dict(row) for row in rows]
    right = [dict(row) for row in rows]
    expected = []
    actions = ("keep", "keep", "amount", "date", "note", "drop", "add")
    for index, row in enumerate(rows):
        action = rng.choice(actions)
        if action == "keep":
            continue
        if action == "amount":
            right[index]["amount"] = "%d.00" % (int(float(row["amount"])) + 500)
            expected.append(("amount_outside_tolerance", row["key"]))
        elif action == "date":
            shifted = date.fromisoformat(row["date"]) + timedelta(days=5)
            right[index]["date"] = shifted.isoformat()
            expected.append(("date_mismatch", row["key"]))
        elif action == "note":
            right[index]["note"] = row["note"] + "-changed"
            expected.append(("field_mismatch", row["key"]))
        elif action == "drop":
            right[index]["key"] = ""
            expected.append(("only_in_a", row["key"]))
        elif action == "add":
            extra = {
                "key": row["key"] + "-X",
                "date": row["date"],
                "amount": row["amount"],
                "note": row["note"],
            }
            right.append(extra)
            expected.append(("only_in_b", extra["key"]))
    right = [row for row in right if row["key"]]
    return left, right, expected


class GeneratedLedgers(unittest.TestCase):
    def _run_case(self, seed: int) -> None:
        rng = random.Random(seed)
        rows = _base_rows(rng, rng.randrange(3, 12))
        left_rows, right_rows, expected = _mutate(rng, rows)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = root / "a.csv"
            right = root / "b.csv"
            left.write_text(_csv(left_rows), encoding="utf-8")
            right.write_text(_csv(right_rows), encoding="utf-8")
            config = MatchConfig(compare_all=True)
            result = match(
                prepare_table(read_table(str(left)), "a", config),
                prepare_table(read_table(str(right)), "b", config),
                config,
            )
        actual = sorted((finding.code, finding.key) for finding in result.differences)
        self.assertEqual(
            actual,
            sorted(expected),
            "seed %d: expected %r, got %r" % (seed, sorted(expected), actual),
        )
        expected_status = 1 if expected else 0
        self.assertEqual(exit_code_for(result), expected_status, "seed %d" % seed)

    def test_generated_cases_report_exactly_their_differences(self):
        for seed in range(60):
            self._run_case(seed)

    def test_a_clean_pair_always_reconciles(self):
        for seed in range(1000, 1010):
            rng = random.Random(seed)
            rows = _base_rows(rng, 6)
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                left = root / "a.csv"
                right = root / "b.csv"
                left.write_text(_csv(rows), encoding="utf-8")
                right.write_text(_csv(rows), encoding="utf-8")
                config = MatchConfig(compare_all=True)
                result = match(
                    prepare_table(read_table(str(left)), "a", config),
                    prepare_table(read_table(str(right)), "b", config),
                    config,
                )
            self.assertEqual([f.code for f in result.differences], [], "seed %d" % seed)
            self.assertEqual(result.matched, 6)
            self.assertEqual(exit_code_for(result), 0)


if __name__ == "__main__":
    unittest.main()
