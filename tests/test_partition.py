"""The account partition against the whole-file path, and what it costs.

The partition is the path a run takes whenever it has an account column, so it
has to reach the same verdict as the path that holds both files. These tests
compare the two on the same input and then measure the shape of the cost: many
accounts must not cost accounts times rows.
"""

from __future__ import annotations

import json
import os
import resource
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff.csvio import read_table  # noqa: E402
from ledgerdiff.matching import MatchConfig, match, prepare_table  # noqa: E402
from ledgerdiff.partition import PartitionNotPossible, match_by_account  # noqa: E402
from ledgerdiff.report import SideView, render_json, render_text  # noqa: E402
from ledgerdiff.status import exit_code_for  # noqa: E402

LEFT = """id,account,amount,date,note
1,ACC-1,10.00,2026-01-01,rent
2,ACC-1,20.50,2026-01-02,fee
3,ACC-2,5.00,2026-01-03,tip
4,ACC-2,5.00,2026-01-03,tip
5,,7.25,2026-01-04,no account
6,ACC-3,100.00,2026-01-05,only here
7,ACC-4,1.00,2026-01-06,short
8,ACC-1,3.10,2026-01-07,third
"""

RIGHT = """id,account,amount,date,note
1,ACC-1,10.00,2026-01-01,rent
2,ACC-1,20.75,2026-01-02,fee
3,ACC-2,5.00,2026-01-03,tip
5,,7.25,2026-01-04,no account
8,ACC-5,2.00,2026-01-07,only there
9,ACC-1,3.10,2026-01-08,third moved
"""


def _write_pair(directory: Path, left_text: str = LEFT, right_text: str = RIGHT):
    left = directory / "a.csv"
    right = directory / "b.csv"
    left.write_text(left_text, encoding="utf-8")
    right.write_text(right_text, encoding="utf-8")
    return left, right


def _whole_file(left: Path, right: Path, config: MatchConfig):
    left_side = prepare_table(read_table(str(left)), "a", config)
    right_side = prepare_table(read_table(str(right)), "b", config)
    return match(left_side, right_side, config), left_side, right_side


_PEAK_WRAPPER = """import resource
import subprocess
import sys

completed = subprocess.run(sys.argv[1:])
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
sys.stderr.write("PEAK_MIB %.1f\\n" % (peak / 1024.0))
sys.exit(completed.returncode)
"""


def _peak_of(stderr: str) -> float:
    """The peak of the run itself, measured in a process of its own.

    ``RUSAGE_CHILDREN`` in the test process is a running maximum over every
    child it has ever waited for, so a heavier earlier test would otherwise
    raise the number this one reads.
    """

    for line in stderr.splitlines():
        if line.startswith("PEAK_MIB "):
            return float(line.split()[1])
    raise AssertionError("the run did not report its peak: %r" % stderr[-300:])


def _without_ordinals(text: str):
    """Report lines without the number the renderer puts in front of each."""

    lines = []
    for line in text.splitlines():
        stripped = line.lstrip()
        head, _dot, rest = stripped.partition(". ")
        if head.isdigit():
            line = rest
        lines.append(line)
    return lines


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


class SameVerdict(unittest.TestCase):
    """The partition must reach the verdict the whole-file path reaches."""

    def test_every_finding_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp))
            config = MatchConfig(account_column="account")
            whole, _left_side, _right_side = _whole_file(left, right, config)
            part, _facts_left, _facts_right = match_by_account(
                str(left), str(right), config
            )
            self.assertEqual(_finding_counter(whole), _finding_counter(part))
            self.assertEqual(exit_code_for(whole), exit_code_for(part))
            self.assertEqual(whole.matched, part.matched)

    def test_every_decision_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp))
            config = MatchConfig(account_column="account")
            whole, _l, _r = _whole_file(left, right, config)
            part, _fl, _fr = match_by_account(str(left), str(right), config)
            self.assertEqual(
                Counter(decision.decision_id for decision in whole.decisions),
                Counter(decision.decision_id for decision in part.decisions),
            )

    def test_line_numbers_name_the_users_own_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp))
            config = MatchConfig(account_column="account")
            part, _fl, _fr = match_by_account(str(left), str(right), config)
            lines = {finding.line_a for finding in part.findings if finding.line_a}
            self.assertTrue(lines)
            for line in lines:
                self.assertGreater(line, 1)
            messages = " ".join(finding.message for finding in part.findings)
            self.assertNotIn("_a_", messages)
            self.assertNotIn("_b_", messages)
            self.assertIn(str(left), messages)

    def test_the_side_summaries_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp))
            config = MatchConfig(account_column="account")
            whole, left_side, right_side = _whole_file(left, right, config)
            part, facts_left, facts_right = match_by_account(
                str(left), str(right), config
            )
            whole_json = json.loads(render_json(whole, config, left_side, right_side))
            part_json = json.loads(
                render_json(
                    part,
                    config,
                    SideView.from_facts(facts_left),
                    SideView.from_facts(facts_right),
                )
            )
            self.assertEqual(whole_json["files"], part_json["files"])
            self.assertEqual(whole_json["summary"], part_json["summary"])

    def test_the_rendered_text_carries_the_same_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp))
            config = MatchConfig(account_column="account")
            whole, left_side, right_side = _whole_file(left, right, config)
            part, facts_left, facts_right = match_by_account(
                str(left), str(right), config
            )
            whole_text = render_text(whole, config, left_side, right_side)
            part_text = render_text(
                part,
                config,
                SideView.from_facts(facts_left),
                SideView.from_facts(facts_right),
            )
            # The findings are the same; only their order differs, because the
            # partition walks the accounts one at a time. The ordinal in front
            # of each finding follows that order, so it is stripped before the
            # two reports are compared line for line.
            self.assertEqual(
                Counter(_without_ordinals(whole_text)),
                Counter(_without_ordinals(part_text)),
            )

    def test_a_file_with_no_data_rows_takes_the_whole_file_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp), right_text="id,account,amount,date,note\n")
            config = MatchConfig(account_column="account")
            with self.assertRaises(PartitionNotPossible):
                match_by_account(str(left), str(right), config)

    def test_the_cli_answers_a_header_only_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = _write_pair(Path(tmp), right_text="id,account,amount,date,note\n")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "ledgerdiff",
                    "--account-column",
                    "account",
                    str(left),
                    str(right),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 1)
            self.assertIn("only_in_a", completed.stdout)
            self.assertIn("account_missing_in_b", completed.stdout)


class CostOfManyAccounts(unittest.TestCase):
    """Many accounts must not cost accounts times rows.

    The ceiling is a shape, not a stopwatch: the same rows split over forty
    accounts has to stay close to the same rows in one account. A balance check
    that walks every record once per account multiplies the run by the account
    count and fails here whatever the machine is doing.
    """

    ROWS = 20000
    ACCOUNTS = 40
    RATIO = 4.0
    PEAK_MIB = 260.0

    def _fixture(self, directory: Path, accounts: int):
        left = directory / ("left_%d.csv" % accounts)
        right = directory / ("right_%d.csv" % accounts)
        with left.open("w", encoding="utf-8") as left_handle, right.open(
            "w", encoding="utf-8"
        ) as right_handle:
            left_handle.write("id,account,amount,date\n")
            right_handle.write("id,account,amount,date\n")
            for index in range(self.ROWS):
                account = "AC-%03d" % (index % accounts)
                day = 1 + (index % 28)
                left_handle.write(
                    "TX-%06d,%s,%d.%02d,2026-01-%02d\n"
                    % (index, account, 100 + index % 900, index % 100, day)
                )
                if index % 50:
                    right_handle.write(
                        "TX-%06d,%s,%d.%02d,2026-01-%02d\n"
                        % (index, account, 100 + index % 900, index % 100, day)
                    )
        return left, right

    def _run(self, left: Path, right: Path):
        started = time.time()
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                _PEAK_WRAPPER,
                sys.executable,
                "-m",
                "ledgerdiff",
                "--account-column",
                "account",
                str(left),
                str(right),
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        seconds = time.time() - started
        return completed, seconds, _peak_of(completed.stderr)

    def test_forty_accounts_stay_close_to_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            one_left, one_right = self._fixture(directory, 1)
            many_left, many_right = self._fixture(directory, self.ACCOUNTS)
            one, one_seconds, _ = self._run(one_left, one_right)
            many, many_seconds, many_peak = self._run(many_left, many_right)
            self.assertEqual(one.returncode, 1)
            self.assertEqual(many.returncode, 1)
            self.assertLess(
                many_seconds,
                one_seconds * self.RATIO,
                "forty accounts took %.2f s against %.2f s for one account"
                % (many_seconds, one_seconds),
            )
            self.assertLess(
                many_peak,
                self.PEAK_MIB,
                "peak memory was %.1f MiB on %d rows over %d accounts"
                % (many_peak, self.ROWS, self.ACCOUNTS),
            )


if __name__ == "__main__":
    unittest.main()
