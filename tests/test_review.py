"""The fixes from the second independent read, one test per finding.

Each class here is one finding: the account rule, the account column, the
number of open parts, the part format, a reference that could cross accounts,
and the order of a sign and a currency wrapper. The last class keeps the
documents honest about what they claim.
"""

from __future__ import annotations

import json
import pathlib
import unittest
from unittest import mock

from ledgerdiff import partition
from ledgerdiff.csvio import read_table
from ledgerdiff.matching import MatchConfig, match, prepare_table
from ledgerdiff.numbers import parse_amount
from ledgerdiff.partition import match_by_account
from ledgerdiff.report import SideView, render_json

from tests.support import ROOT, TempDirTestCase, run_cli, write_file

HEADER = "id,account,amount,date\n"


def _shape(text: str) -> dict:
    """The part of the JSON report both paths have to agree on."""

    payload = json.loads(text)

    def rows(items) -> list:
        return sorted(
            (
                item["code"],
                item.get("key"),
                item.get("line_a"),
                item.get("line_b"),
                item.get("decision_id"),
                tuple(item.get("decision_ids") or ()),
            )
            for item in items
        )

    return {
        "summary": payload["summary"],
        "differences": rows(payload["differences"]),
        "notes": rows(payload["notes"]),
        "decisions": sorted(
            (
                decision["decision_id"],
                decision["account"],
                decision["key"],
                decision["matched"],
                len(decision["pairs"]),
            )
            for decision in payload["decisions"]
        ),
        "bad_rows": [(row.get("side"), row.get("line")) for row in payload["bad_rows"]],
    }


def _whole(left: str, right: str, config: MatchConfig, read_options=None) -> str:
    read_options = dict(read_options or {})
    left_table = read_table(left, **read_options)
    right_table = read_table(right, **read_options)
    left_prepared = prepare_table(left_table, "a", config)
    right_prepared = prepare_table(right_table, "b", config)
    return render_json(
        match(left_prepared, right_prepared, config),
        config,
        SideView.from_prepared(left_prepared),
        SideView.from_prepared(right_prepared),
    )


def _parted(left: str, right: str, config: MatchConfig, read_options=None) -> str:
    result, facts_left, facts_right = match_by_account(
        left, right, config, read_options=dict(read_options or {})
    )
    return render_json(
        result, config, SideView.from_facts(facts_left), SideView.from_facts(facts_right)
    )


class OneAccountRule(TempDirTestCase):
    """A name with doubled internal spaces is one account in both paths."""

    def test_both_paths_treat_internal_spaces_as_one_account(self) -> None:
        left = write_file(self.path("left.csv"), HEADER + "K1,ACME  CORP,10.00,2026-01-01\n")
        right = write_file(self.path("right.csv"), HEADER + "K1,ACME CORP,10.00,2026-01-01\n")
        config = MatchConfig(account_column="account")
        whole = _shape(_whole(left, right, config))
        parted = _shape(_parted(left, right, config))
        self.assertEqual(whole, parted)
        self.assertEqual(whole["summary"]["exit_code"], 0)
        self.assertEqual(whole["summary"]["differences"], 0)
        self.assertNotIn("account_missing_in_b", whole["summary"]["codes"])
        self.assertNotIn("account_missing_in_a", whole["summary"]["codes"])

    def test_an_empty_cell_is_no_account_in_both_paths(self) -> None:
        left = write_file(self.path("left.csv"), HEADER + "K1,,10.00,2026-01-01\n")
        right = write_file(self.path("right.csv"), HEADER + "K1,   ,10.00,2026-01-01\n")
        config = MatchConfig(account_column="account")
        whole = _shape(_whole(left, right, config))
        parted = _shape(_parted(left, right, config))
        self.assertEqual(whole, parted)
        self.assertEqual(whole["summary"]["exit_code"], 0)


class AccountColumn(TempDirTestCase):
    """A file without the account column is an input error, not a difference."""

    def test_a_missing_account_column_exits_three_and_names_the_file(self) -> None:
        left = write_file(self.path("left.csv"), "id,amount,date\nK1,10.00,2026-01-01\n")
        right = write_file(
            self.path("right.csv"), "id,account,amount,date\nK1,AC-1,10.00,2026-01-01\n"
        )
        done = run_cli(["--account-column", "account", left, right])
        self.assertEqual(done.returncode, 3)
        self.assertEqual(done.stdout.strip(), "")
        self.assertIn(left, done.stderr)
        self.assertIn("account", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_the_other_side_missing_the_column_is_named_too(self) -> None:
        left = write_file(
            self.path("left.csv"), "id,account,amount,date\nK1,AC-1,10.00,2026-01-01\n"
        )
        right = write_file(self.path("right.csv"), "id,amount,date\nK1,10.00,2026-01-01\n")
        done = run_cli(["--account-column", "account", left, right])
        self.assertEqual(done.returncode, 3)
        self.assertIn(right, done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class _Counted:
    """A part handle that reports when it is open and when it is closed."""

    def __init__(self, handle, counter: dict) -> None:
        self._handle = handle
        self._counter = counter
        self._closed = False

    def write(self, text: str) -> int:
        return self._handle.write(text)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._counter["now"] -= 1
        self._handle.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __getattr__(self, name):
        return getattr(self._handle, name)


class BoundedHandles(TempDirTestCase):
    """A pair with many accounts does not hold one handle per account."""

    def test_parts_stay_at_the_cap_and_every_row_still_lands(self) -> None:
        accounts = ["AC-%03d" % index for index in range(200)]
        rows = "".join("K1,%s,10.00,2026-01-01\n" % account for account in accounts)
        left = write_file(self.path("left.csv"), HEADER + rows)
        right = write_file(self.path("right.csv"), HEADER + rows)
        config = MatchConfig(account_column="account")

        counter = {"now": 0, "max": 0}
        original = pathlib.Path.open

        def counting(path_self, *args, **kwargs):
            handle = original(path_self, *args, **kwargs)
            mode = kwargs.get("mode")
            if mode is None and args:
                mode = args[0]
            writing = bool(mode) and ("w" in mode or "a" in mode)
            if path_self.suffix != partition.PART_SUFFIX or not writing:
                return handle
            counter["now"] += 1
            counter["max"] = max(counter["max"], counter["now"])
            return _Counted(handle, counter)

        with mock.patch.object(partition, "MAX_OPEN_PARTS", 4), mock.patch.object(
            pathlib.Path, "open", counting
        ):
            payload = json.loads(_parted(left, right, config))

        self.assertLessEqual(counter["max"], 4)
        self.assertEqual(counter["now"], 0, "every part was closed again")
        self.assertEqual(payload["summary"]["matched"], 200)
        self.assertEqual(payload["summary"]["exit_code"], 0)
        self.assertEqual(len(payload["decisions"]), 200)


class PartFormat(TempDirTestCase):
    """The part format is the partition's own, not the source file's CSV."""

    def test_a_semicolon_latin1_pair_reconciles_like_the_whole_file(self) -> None:
        header = "id;account;amount;date;note\n"
        body = (
            'K1;AC-1;10,00;2026-01-01;"a;b ""quoted"" c"\n'
            'K2;AC-1;20,00;2026-01-02;"two\nlines"\n'
            "K3;AC-2;30,00;2026-01-03;plain\n"
        )
        left = write_file(self.path("left.csv"), header + body, encoding="latin-1")
        right = write_file(self.path("right.csv"), header + body, encoding="latin-1")
        config = MatchConfig(account_column="account", compare_columns=["note"])
        read_options = {"delimiter": ";", "encoding": "latin-1"}
        whole = _shape(_whole(left, right, config, read_options))
        parted = _shape(_parted(left, right, config, read_options))
        self.assertEqual(whole, parted)
        self.assertEqual(whole["summary"]["exit_code"], 0)
        self.assertEqual(whole["summary"]["matched"], 3)

    def test_a_value_holding_the_delimiter_keeps_its_text(self) -> None:
        header = "id,account,amount,date,note\n"
        body = 'K1,AC-1,10.00,2026-01-01,"left, right, "and" more"\n'
        left = write_file(self.path("left.csv"), header + body)
        right = write_file(self.path("right.csv"), header + body)
        config = MatchConfig(account_column="account", compare_columns=["note"])
        whole = _shape(_whole(left, right, config))
        parted = _shape(_parted(left, right, config))
        self.assertEqual(whole, parted)
        self.assertEqual(whole["summary"]["exit_code"], 0)


class NoCrossAccountReference(TempDirTestCase):
    """A finding names a decision of its own account, never another account's."""

    def test_a_duplicate_finding_points_at_its_own_account(self) -> None:
        left = write_file(
            self.path("left.csv"),
            HEADER
            + "K1,AC-1,10.00,2026-01-01\n"
            + "K1,AC-1,10.00,2026-01-01\n"
            + "K1,AC-2,10.00,2026-01-01\n",
        )
        right = write_file(
            self.path("right.csv"),
            HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-2,10.00,2026-01-01\n",
        )
        config = MatchConfig(account_column="account")
        payload = json.loads(_parted(left, right, config))
        duplicate = [
            finding
            for finding in payload["differences"]
            if finding["code"] == "duplicate_count_mismatch"
        ]
        self.assertEqual(len(duplicate), 1)
        by_account = {decision["account"]: decision["decision_id"] for decision in payload["decisions"]}
        self.assertEqual(duplicate[0]["decision_id"], by_account["AC-1"])
        self.assertNotEqual(by_account["AC-1"], by_account["AC-2"])

    def test_the_same_key_in_two_accounts_is_two_decisions(self) -> None:
        left = write_file(
            self.path("left.csv"),
            HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-2,10.00,2026-01-01\n",
        )
        right = write_file(
            self.path("right.csv"),
            HEADER + "K1,AC-1,10.00,2026-01-01\nK1,AC-2,20.00,2026-01-01\n",
        )
        config = MatchConfig(account_column="account")
        whole = _shape(_whole(left, right, config))
        parted = _shape(_parted(left, right, config))
        self.assertEqual(whole, parted)
        identifiers = {decision[0] for decision in parted["decisions"]}
        self.assertEqual(len(identifiers), 2)


class SignAndWrapper(TempDirTestCase):
    """A sign and a currency wrapper are read in whatever order they appear."""

    def test_the_sign_before_the_code_is_read(self) -> None:
        for text in (
            "-USD 1,234.00",
            "USD -1,234.00",
            "-$1,234.00",
            "1,234.00 USD-",
            "($1,234.00)",
            "(USD 1,234.00)",
        ):
            parsed = parse_amount(text)
            self.assertIsNotNone(parsed.value, text)
            self.assertEqual(str(parsed.value), "-1234.00", text)

    def test_a_wrapped_positive_amount_stays_positive(self) -> None:
        for text in ("USD 1,234.00", "$1,234.00", "1,234.00 USD"):
            parsed = parse_amount(text)
            self.assertIsNotNone(parsed.value, text)
            self.assertEqual(str(parsed.value), "1234.00", text)


class Documents(TempDirTestCase):
    """The documents state what they do and do not claim."""

    def test_the_missing_key_limit_is_stated(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("is not evidence that a key is absent", readme)
        self.assertIn("in `bad_rows` and never paired", readme)

    def test_how_marks_its_blocks_as_quotes(self) -> None:
        how = (ROOT / "HOW.md").read_text(encoding="utf-8")
        self.assertIn("quotes a run of the command above it", how)
        self.assertIn("not the whole of it", how)

    def test_the_benchmark_is_not_described_as_a_ci_step(self) -> None:
        results = (ROOT / "RESULTS.md").read_text(encoding="utf-8")
        self.assertIn("The benchmark is not one of those steps", results)


if __name__ == "__main__":
    unittest.main()
