"""The decision trail is a contract a reader can follow.

One golden pair with two accounts covers what the trail has to carry: identical
pairs, a pair whose amount moved, a key that exists on one side only, an account
level total, and the same key in two accounts. The same run is then read three
ways, the JSON report, the text report and `--explain-key`, and the three have to
agree on which decision each finding belongs to, on the file and line it came
from, and on the reason. Finally the rows are reversed, and the trail has to name
the same decisions: identity comes from the account and the key, never from the
order the rows were discovered in.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.support import TempDirTestCase, write_file

HEADER = "id,account,amount,date\n"

LEFT_ROWS = [
    "K1,AC-1,10.00,2026-01-01",
    "K2,AC-1,20.00,2026-01-02",
    "K3,AC-1,30.00,2026-01-03",
    "K4,AC-2,40.00,2026-01-04",
    "K5,AC-2,50.00,2026-01-05",
]

RIGHT_ROWS = [
    "K1,AC-1,10.00,2026-01-01",
    "K2,AC-1,20.25,2026-01-02",
    "K4,AC-2,40.00,2026-01-04",
    "K6,AC-2,60.00,2026-01-06",
]


def _run(args, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "LEDGERDIFF_AVAILABLE_BYTES": str(64 * 1024 * 1024 * 1024)},
    )


class TheTrail(TempDirTestCase):
    def _pair(self, left_rows, right_rows, suffix=""):
        left = write_file(
            self.path("left%s.csv" % suffix), HEADER + "\n".join(left_rows) + "\n"
        )
        right = write_file(
            self.path("right%s.csv" % suffix), HEADER + "\n".join(right_rows) + "\n"
        )
        return left, right

    def _json(self, left, right):
        done = _run(["--account-column", "account", "--format", "json", left, right])
        self.assertIn(done.returncode, (0, 1), done.stderr)
        return json.loads(done.stdout)

    def test_the_three_views_name_the_same_decisions(self) -> None:
        left, right = self._pair(LEFT_ROWS, RIGHT_ROWS)
        payload = self._json(left, right)

        decisions = {d["decision_id"]: d for d in payload["decisions"]}
        self.assertEqual(len(decisions), 6, "one decision per key group, per account")
        for finding in payload["differences"] + payload["notes"]:
            for identifier in finding["decision_ids"]:
                self.assertIn(identifier, decisions, finding["code"])

        text = _run(["--account-column", "account", left, right]).stdout
        for identifier in decisions:
            self.assertIn(identifier, text, "the text report names every decision")
        for finding in payload["differences"]:
            self.assertIn(
                "%s" % finding["decision_id"],
                text,
                "every difference line carries its decision",
            )

        explained = _run(
            ["--account-column", "account", "--explain-key", "K2", left, right]
        ).stdout
        target = [
            decision
            for decision in payload["decisions"]
            if decision["account"] == "AC-1" and decision["key"] == "K2"
        ][0]
        self.assertIn(target["decision_id"], explained)
        self.assertIn("chosen pairing", explained)
        self.assertIn("a%d" % target["pairs"][0]["a"]["line"], explained)
        self.assertIn("b%d" % target["pairs"][0]["b"]["line"], explained)

    def test_the_same_key_in_two_accounts_is_two_decisions(self) -> None:
        left, right = self._pair(
            ["K1,AC-1,10.00,2026-01-01", "K1,AC-2,10.00,2026-01-01"],
            ["K1,AC-1,10.00,2026-01-01", "K1,AC-2,20.00,2026-01-01"],
        )
        payload = self._json(left, right)
        identifiers = {
            (decision["account"], decision["key"]): decision["decision_id"]
            for decision in payload["decisions"]
        }
        self.assertEqual(len(set(identifiers.values())), 2)
        moved = [
            finding
            for finding in payload["differences"]
            if finding["code"] == "amount_outside_tolerance"
        ]
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0]["decision_id"], identifiers[("AC-2", "K1")])

    def test_the_trail_survives_a_different_row_order(self) -> None:
        left, right = self._pair(LEFT_ROWS, RIGHT_ROWS)
        first = self._json(left, right)

        left2, right2 = self._pair(
            list(reversed(LEFT_ROWS)), list(reversed(RIGHT_ROWS)), suffix="_rev"
        )
        second = self._json(left2, right2)

        def trail(payload):
            return sorted(
                (finding["code"], finding["key"], finding["decision_id"])
                for finding in payload["differences"] + payload["notes"]
            )

        self.assertEqual(trail(first), trail(second))
        self.assertEqual(
            sorted(d["decision_id"] for d in first["decisions"]),
            sorted(d["decision_id"] for d in second["decisions"]),
        )

        # The line a finding names is a line in the file it names, even after the
        # rows move: the trail points at data, not at a position.
        for finding in second["differences"]:
            if finding["line_a"]:
                line = Path(left2).read_text(encoding="utf-8").splitlines()[
                    finding["line_a"] - 1
                ]
                self.assertTrue(line.startswith(finding["key"] + ","), line)
            if finding["line_b"]:
                line = Path(right2).read_text(encoding="utf-8").splitlines()[
                    finding["line_b"] - 1
                ]
                self.assertTrue(line.startswith(finding["key"] + ","), line)

    def test_every_reference_holds_across_paths_and_order(self) -> None:
        """Two accounts, three views, and a shuffle: one set of ids, or a failure."""

        left, right = self._pair(LEFT_ROWS, RIGHT_ROWS)
        left2, right2 = self._pair(
            list(reversed(LEFT_ROWS)), list(reversed(RIGHT_ROWS)), suffix="_rev"
        )
        first = self._json(left, right)
        second = self._json(left2, right2)

        def by_group(payload):
            return {
                (decision["account"], decision["key"]): decision["decision_id"]
                for decision in payload["decisions"]
            }

        groups = by_group(first)
        self.assertEqual(groups, by_group(second), "a shuffle moved an id")
        self.assertEqual(len(set(groups.values())), len(groups), "two groups share an id")
        self.assertEqual(len({account for account, _ in groups}), 2)

        # Every reference in every finding of either run resolves inside that run,
        # and names a group of the account the finding itself reports.
        for payload in (first, second):
            for finding in payload["differences"] + payload["notes"]:
                account = finding["detail"].get("account")
                references = finding["decision_ids"] or (
                    [finding["decision_id"]] if finding["decision_id"] else []
                )
                self.assertTrue(references, finding["code"])
                for identifier in references:
                    holder = [
                        group
                        for group, value in groups.items()
                        if value == identifier
                    ]
                    self.assertEqual(len(holder), 1, identifier)
                    if account:
                        self.assertEqual(holder[0][0], account, finding["code"])
                    elif finding["key"] in {key for _, key in groups}:
                        self.assertEqual(holder[0][1], finding["key"], finding["code"])

        # The text view carries the same ids, and an account total names exactly
        # the decisions of its own account.
        text = _run(["--account-column", "account", left2, right2]).stdout
        for group, identifier in groups.items():
            self.assertIn(identifier, text, group)
        for account in {group[0] for group in groups}:
            own = {
                value for group, value in groups.items() if group[0] == account
            }
            totals = [
                finding
                for finding in first["differences"]
                if finding["code"] == "balance_mismatch"
                and finding["detail"]["account"] == account
            ]
            self.assertEqual(len(totals), 1, account)
            self.assertEqual(set(totals[0]["decision_ids"]), own)
            self.assertIn(",".join(totals[0]["decision_ids"]), text)

    def test_an_aggregate_names_every_decision_of_its_account(self) -> None:
        left, right = self._pair(LEFT_ROWS, RIGHT_ROWS)
        payload = self._json(left, right)
        by_account = {}
        for decision in payload["decisions"]:
            by_account.setdefault(decision["account"], set()).add(decision["decision_id"])
        totals = [
            finding
            for finding in payload["differences"]
            if finding["code"] == "balance_mismatch"
        ]
        self.assertTrue(totals)
        for finding in totals:
            account = finding["detail"]["account"]
            self.assertEqual(set(finding["decision_ids"]), by_account[account])
            self.assertEqual(finding["decision_id"], "", "an aggregate covers several")


class TheMode(TempDirTestCase):
    def test_the_report_says_which_plan_it_ran_under(self) -> None:
        left = write_file(self.path("left.csv"), HEADER + "K1,AC-1,1.00,2026-01-01\n")
        right = write_file(self.path("right.csv"), HEADER + "K1,AC-1,1.00,2026-01-01\n")

        whole = _run([left, right]).stdout
        self.assertIn("mode: whole file", whole)

        parted = _run(["--account-column", "account", left, right]).stdout
        self.assertIn("mode: account partition, one account at a time", parted)

        payload = json.loads(
            _run(["--account-column", "account", "--format", "json", left, right]).stdout
        )
        self.assertEqual(payload["config"]["mode"], "account partition, one account at a time")


if __name__ == "__main__":
    unittest.main()
