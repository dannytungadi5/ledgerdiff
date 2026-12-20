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


def _findings(left_text, right_text, config=None, decimal_separator=None):
    """Run a pair through the real matcher and return comparable finding dicts."""

    config = config or MatchConfig(compare_all=True)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        left = root / "a.csv"
        right = root / "b.csv"
        left.write_text(left_text, encoding="utf-8")
        right.write_text(right_text, encoding="utf-8")
        result = match(
            prepare_table(
                read_table(str(left)), "a", config, decimal_separator=decimal_separator
            ),
            prepare_table(
                read_table(str(right)), "b", config, decimal_separator=decimal_separator
            ),
            config,
        )
    out = []
    for finding in result.findings:
        out.append(
            {
                "code": finding.code,
                "severity": finding.severity,
                "key": finding.key,
                "delta": finding.detail.get("delta"),
                "amount_a": finding.detail.get("amount_a"),
                "amount_b": finding.detail.get("amount_b"),
                "account": finding.detail.get("account"),
                "line_a": finding.line_a,
                "line_b": finding.line_b,
            }
        )
    return out, result


class Invariance(unittest.TestCase):
    """The verdict must not depend on row order or on how the CSV is written."""

    LEFT = "id,date,amount,note\nTX-1,2026-01-01,100.00,alpha\nTX-2,2026-01-02,200.00,beta\nTX-3,2026-01-03,300.00,gamma\n"
    RIGHT = "id,date,amount,note\nTX-1,2026-01-01,100.05,alpha\nTX-3,2026-01-04,300.00,gamma\nTX-9,2026-01-05,400.00,delta\n"

    def test_row_order_does_not_change_the_verdict(self):
        baseline, _ = _findings(self.LEFT, self.RIGHT)
        shuffled_left = "id,date,amount,note\nTX-3,2026-01-03,300.00,gamma\nTX-1,2026-01-01,100.00,alpha\nTX-2,2026-01-02,200.00,beta\n"
        shuffled_right = "id,date,amount,note\nTX-9,2026-01-05,400.00,delta\nTX-1,2026-01-01,100.05,alpha\nTX-3,2026-01-04,300.00,gamma\n"
        after, _ = _findings(shuffled_left, shuffled_right)
        self.assertEqual(
            sorted((f["code"], f["key"]) for f in baseline),
            sorted((f["code"], f["key"]) for f in after),
        )
        deltas = {f["delta"] for f in baseline if f["code"] == "amount_outside_tolerance"}
        self.assertEqual(deltas, {"0.05"})

    def test_csv_formatting_does_not_change_the_verdict(self):
        baseline, _ = _findings(self.LEFT, self.RIGHT)
        reformatted = (
            "note;amount;id;date\r\n"
            '"alpha";"100,00";"TX-1";"2026-01-01"\r\n'
            '"beta";"200,00";"TX-2";"2026-01-02"\r\n'
            '"gamma";"300,00";"TX-3";"2026-01-03"\r\n'
        )
        after, _ = _findings(
            reformatted,
            self.RIGHT,
            config=MatchConfig(compare_all=True),
            decimal_separator=",",
        )
        self.assertEqual(
            sorted((f["code"], f["key"]) for f in baseline),
            sorted((f["code"], f["key"]) for f in after),
        )

    def test_delta_and_origin_are_carried_for_an_amount_difference(self):
        findings, _ = _findings(self.LEFT, self.RIGHT)
        changed = [f for f in findings if f["code"] == "amount_outside_tolerance"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["key"], "TX-1")
        self.assertEqual(changed[0]["delta"], "0.05")
        self.assertEqual(changed[0]["amount_a"], "100.00")
        self.assertEqual(changed[0]["amount_b"], "100.05")
        self.assertEqual(changed[0]["line_a"], 2)
        self.assertEqual(changed[0]["line_b"], 2)

    def test_account_is_carried_into_the_findings(self):
        left = "id,date,amount,account\nTX-1,2026-01-01,100,A\nTX-2,2026-01-02,200,B\n"
        right = "id,date,amount,account\nTX-1,2026-01-01,100,A\nTX-2,2026-01-02,250,B\n"
        findings, _ = _findings(
            left, right, config=MatchConfig(compare_all=True, account_column="account")
        )
        changed = [f for f in findings if f["code"] == "amount_outside_tolerance"]
        self.assertEqual(len(changed), 1)
        self.assertEqual(changed[0]["account"], "B")
        self.assertEqual(changed[0]["delta"], "50")


if __name__ == "__main__":
    unittest.main()
