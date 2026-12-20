"""Cross-key duplicates, per-side number formats, and the settings file."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from ledgerdiff.cli import main


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class DoublePost(unittest.TestCase):
    def _pair(self, root: Path, left: str, right: str):
        return (
            _write(root / "a.csv", "id,date,amount\n" + left),
            _write(root / "b.csv", "id,date,amount\n" + right),
        )

    def test_extra_copy_on_one_side_is_flagged_as_a_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root,
                "TX-1,2026-01-01,100\n",
                "TX-1,2026-01-01,100\nTX-9,2026-01-01,100\n",
            )
            code, out, _ = _run([str(left), str(right), "--double-post-hint"])
            self.assertEqual(code, 1)
            self.assertIn("only_in_b", out)
            self.assertIn("possible_double_post", out)
            self.assertIn("key=TX-9", out)

    def test_the_hint_is_off_unless_it_is_asked_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root,
                "TX-1,2026-01-01,100\n",
                "TX-1,2026-01-01,100\nTX-9,2026-01-01,100\n",
            )
            code, out, _ = _run([str(left), str(right)])
            self.assertEqual(code, 1)
            self.assertIn("only_in_b", out)
            self.assertNotIn("possible_double_post", out)

    def test_the_same_rows_on_both_sides_are_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root,
                "TX-1,2026-01-01,100\nTX-9,2026-01-01,100\n",
                "TX-1,2026-01-01,100\nTX-9,2026-01-01,100\n",
            )
            code, out, _ = _run([str(left), str(right)])
            self.assertEqual(code, 0)
            self.assertNotIn("possible_double_post", out)

    def test_a_zero_amount_is_not_a_double_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root, "TX-1,2026-01-01,0\n", "TX-1,2026-01-01,0\nTX-9,2026-01-01,0\n"
            )
            code, out, _ = _run([str(left), str(right), "--double-post-hint"])
            self.assertEqual(code, 1)
            self.assertNotIn("possible_double_post", out)

    def test_three_copies_are_too_many_to_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root,
                "TX-1,2026-01-01,100\n",
                "TX-1,2026-01-01,100\nTX-9,2026-01-01,100\nTX-8,2026-01-01,100\n",
            )
            code, out, _ = _run([str(left), str(right), "--double-post-hint"])
            self.assertEqual(code, 1)
            self.assertNotIn("possible_double_post", out)

    def test_a_different_date_is_not_a_double_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(
                root,
                "TX-1,2026-01-01,100\n",
                "TX-1,2026-01-01,100\nTX-9,2026-02-01,100\n",
            )
            code, out, _ = _run([str(left), str(right), "--double-post-hint"])
            self.assertEqual(code, 1)
            self.assertNotIn("possible_double_post", out)

    def test_accounts_are_kept_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv", "id,date,amount,account\nTX-1,2026-01-01,100,A\n"
            )
            right = _write(
                root / "b.csv",
                "id,date,amount,account\nTX-1,2026-01-01,100,A\nTX-9,2026-01-01,100,B\n",
            )
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--double-post-hint"]
            )
            self.assertEqual(code, 1)
            self.assertNotIn("possible_double_post", out)


class JsonDecisions(unittest.TestCase):
    """JSON must let a reader trace every pair, every one sided row and every bad row."""

    def _payload(self, root: Path, left: str, right: str, extra=()):
        left_path = _write(root / "a.csv", "id,date,amount,account\n" + left)
        right_path = _write(root / "b.csv", "id,date,amount,account\n" + right)
        code, out, _ = _run([str(left_path), str(right_path), "--format", "json", *extra])
        return code, json.loads(out)

    def test_a_pair_carries_account_file_and_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, payload = self._payload(
                root,
                "A1,2026-01-01,10,X\n",
                "A1,2026-01-01,10,X\n",
                extra=("--account-column", "account"),
            )
            self.assertEqual(code, 0)
            decision = payload["decisions"][0]
            self.assertEqual(decision["account"], "X")
            pair = decision["pairs"][0]
            self.assertTrue(pair["identical"])
            self.assertEqual(pair["a"]["file"], str(root / "a.csv"))
            self.assertEqual(pair["a"]["line"], 2)
            self.assertEqual(pair["b"]["line"], 2)
            self.assertEqual(pair["a"]["account"], "X")

    def test_a_one_sided_row_is_traceable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, payload = self._payload(
                root, "A1,2026-01-01,10,X\n", "B1,2026-01-02,20,X\n"
            )
            self.assertEqual(code, 1)
            keys = {decision["key"]: decision for decision in payload["decisions"]}
            self.assertEqual(len(keys["A1"]["only_in_a"]), 1)
            self.assertEqual(keys["A1"]["only_in_a"][0]["line"], 2)
            self.assertEqual(keys["A1"]["only_in_a"][0]["file"], str(root / "a.csv"))
            self.assertEqual(len(keys["B1"]["only_in_b"]), 1)

    def test_a_bad_row_is_traceable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code, payload = self._payload(
                root, "A1,2026-01-01,ten,X\n", "A1,2026-01-01,10,X\n"
            )
            self.assertEqual(code, 3)
            self.assertEqual(len(payload["bad_rows"]), 1)
            row = payload["bad_rows"][0]
            self.assertEqual(row["key"], "A1")
            self.assertEqual(row["line"], 2)
            self.assertEqual(row["file"], str(root / "a.csv"))
            self.assertIn("unparseable_amount", row["problems"])

    def test_an_account_missing_on_one_side_still_has_a_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ONLY.csv", "id,date,amount\nA1,2026-01-01,10\n")
            _write(root / "R" / "OTHER.csv", "id,date,amount\nA1,2026-01-01,10\n")
            code, out, _ = _run([str(root / "L"), str(root / "R"), "--format", "json"])
            payload = json.loads(out)
            missing = [
                decision
                for decision in payload["decisions"]
                if decision["account_missing_on_one_side"]
            ]
            self.assertEqual(len(missing), 2)
            self.assertTrue(all(d["only_in_a"] or d["only_in_b"] for d in missing))


class PerSideFormats(unittest.TestCase):
    def test_an_ambiguous_amount_is_read_per_side(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,1.234\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,1234\n")
            code, _, _ = _run([str(left), str(right)])
            self.assertEqual(code, 1)
            code, _, _ = _run([str(left), str(right), "--thousands-separator-a", "."])
            self.assertEqual(code, 0)

    def test_the_side_flag_does_not_leak_to_the_other_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,date,amount\nA1,2026-01-01,1.234\n")
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,1234\n")
            code, _, _ = _run([str(left), str(right), "--thousands-separator-b", "."])
            self.assertEqual(code, 1)

    def test_per_side_decimal_separators(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", 'id,date,amount\nA1,2026-01-01,"10,50"\n')
            right = _write(root / "b.csv", "id,date,amount\nA1,2026-01-01,10.50\n")
            code, _, _ = _run([str(left), str(right), "--decimal-separator-a", ","])
            self.assertEqual(code, 0)

    def test_per_side_options_reach_directory_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "L" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,1.234\n")
            _write(root / "R" / "ACC-1.csv", "id,date,amount\nA1,2026-01-01,1234\n")
            code, _, _ = _run(
                [str(root / "L"), str(root / "R"), "--thousands-separator-a", "."]
            )
            self.assertEqual(code, 0)


class SettingsFile(unittest.TestCase):
    def _files(self, root: Path):
        left = _write(root / "a.csv", "id,date,amount,note\nA1,2026-01-01,10,alpha\n")
        right = _write(root / "b.csv", "id,date,amount,note\nA1,2026-01-01,10.04,beta\n")
        return left, right

    def test_written_settings_reproduce_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            settings = root / "settings.json"
            first, out_first, _ = _run(
                [
                    str(left),
                    str(right),
                    "--tolerance",
                    "0.05",
                    "--compare",
                    "note",
                    "--write-config",
                    str(settings),
                ]
            )
            self.assertEqual(first, 1)
            payload = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(payload["tolerance"], "0.05")
            self.assertEqual(payload["compare"], ["note"])
            second, out_second, _ = _run(
                [str(left), str(right), "--config-file", str(settings)]
            )
            self.assertEqual(second, 1)
            self.assertEqual(out_first, out_second)

    def test_a_flag_beats_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            settings = root / "settings.json"
            settings.write_text(json.dumps({"tolerance": "0.05"}), encoding="utf-8")
            code, out, _ = _run(
                [str(left), str(right), "--config-file", str(settings), "--tolerance", "0"]
            )
            self.assertEqual(code, 1)
            self.assertIn("amount_outside_tolerance", out)

    def test_unknown_setting_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            settings = root / "settings.json"
            settings.write_text(json.dumps({"tolerence": "1"}), encoding="utf-8")
            code, _, err = _run([str(left), str(right), "--config-file", str(settings)])
            self.assertEqual(code, 2)
            self.assertIn("tolerence", err)

    def test_broken_json_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            settings = root / "settings.json"
            settings.write_text("{oops}", encoding="utf-8")
            code, _, err = _run([str(left), str(right), "--config-file", str(settings)])
            self.assertEqual(code, 2)
            self.assertIn("not valid JSON", err)

    @unittest.skipIf(os.geteuid() == 0, "root can write anywhere")
    def test_a_settings_file_that_cannot_be_written_is_an_output_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            blocked = root / "blocked"
            blocked.mkdir()
            os.chmod(blocked, 0o500)
            try:
                code, _, err = _run(
                    [str(left), str(right), "--write-config", str(blocked / "s.json")]
                )
            finally:
                os.chmod(blocked, 0o700)
            self.assertEqual(code, 4)
            self.assertIn("could not be written", err)

    def test_missing_settings_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            code, _, err = _run(
                [str(left), str(right), "--config-file", str(root / "nope.json")]
            )
            self.assertEqual(code, 2)
            self.assertIn("cannot be read", err)


if __name__ == "__main__":
    unittest.main()


class SettingsReplay(unittest.TestCase):
    """An exported settings file has to reach the same verdict, not a similar one."""

    def _pair(self, root: Path):
        left = _write(
            root / "a.csv",
            'id,amount,date,note\nK1,"1.234",2026-01-01,alpha\nK2,"2.500",2026-01-02,beta\n',
        )
        right = _write(
            root / "b.csv",
            "id,amount,date,note\nK1,1234,2026-01-01,alpha\nK2,2500,2026-01-02,beta\n",
        )
        return left, right

    def test_the_export_names_every_setting_and_its_schema(self):
        from ledgerdiff.cli import CONFIG_OPTIONS, SETTINGS_SCHEMA_VERSION

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(root)
            settings = root / "settings.json"
            _run([str(left), str(right), "--write-config", str(settings)])
            payload = json.loads(settings.read_text(encoding="utf-8"))
            self.assertEqual(payload["schema_version"], SETTINGS_SCHEMA_VERSION)
            self.assertEqual(set(payload) - {"schema_version"}, set(CONFIG_OPTIONS))

    def test_every_option_combination_replays_the_same_output(self):
        combinations = [
            ["--tolerance", "0.05"],
            ["--tolerance", "0.05", "--tolerance-exclusive"],
            ["--rel-tolerance", "1", "--rel-cap", "100"],
            ["--decimal-separator-a", ",", "--thousands-separator-a", "."],
            ["--decimal-separator-a", ",", "--thousands-separator-a", ".", "--no-balance-check"],
            ["--compare", "note", "--compare-all"],
            ["--double-post-hint", "--no-balance-check"],
            ["--date-granularity", "instant", "--date-order", "mdy"],
            ["--encoding", "utf-8", "--delimiter", ","],
            ["--max-findings", "1", "--max-rows", "100", "--max-bytes", "65536"],
            ["--no-balance-check", "--tolerance", "0.01", "--compare", "note"],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(root)
            for index, options in enumerate(combinations):
                with self.subTest(options=options):
                    settings = root / ("settings%d.json" % index)
                    first, out_first, err_first = _run(
                        [str(left), str(right), *options, "--write-config", str(settings)]
                    )
                    self.assertEqual(err_first, "")
                    second, out_second, err_second = _run(
                        [str(left), str(right), "--config-file", str(settings)]
                    )
                    self.assertEqual(err_second, "")
                    self.assertEqual(first, second)
                    self.assertEqual(out_first, out_second)

    def test_a_side_separator_changes_the_verdict_and_survives_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(root)
            blind, blind_out, _ = _run([str(left), str(right)])
            self.assertEqual(blind, 1, "without the side flag the comma decimal is misread")
            self.assertIn("amount_outside_tolerance", blind_out)

            settings = root / "settings.json"
            first, out_first, _ = _run(
                [
                    str(left),
                    str(right),
                    "--decimal-separator-a",
                    ",",
                    "--thousands-separator-a",
                    ".",
                    "--write-config",
                    str(settings),
                ]
            )
            self.assertEqual(first, 0)
            second, out_second, _ = _run(
                [str(left), str(right), "--config-file", str(settings)]
            )
            self.assertEqual(second, 0, "the replay must not invent the difference back")
            self.assertEqual(out_first, out_second)

    def test_a_missing_balance_check_survives_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,amount,date,account\nK1,10,2026-01-01,AC1\n")
            right = _write(root / "b.csv", "id,amount,date,account\nK1,10,2026-01-01,AC1\nK9,5,2026-01-02,AC1\n")
            settings = root / "settings.json"
            first, out_first, _ = _run(
                [
                    str(left),
                    str(right),
                    "--account-column",
                    "account",
                    "--no-balance-check",
                    "--write-config",
                    str(settings),
                ]
            )
            self.assertNotIn("balance", out_first)
            payload = json.loads(settings.read_text(encoding="utf-8"))
            self.assertFalse(payload["balance_check"])
            second, out_second, _ = _run([str(left), str(right), "--config-file", str(settings)])
            self.assertEqual(first, second)
            self.assertEqual(out_first, out_second)
            self.assertNotIn("balance", out_second)

    def test_a_newer_schema_version_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._pair(root)
            settings = root / "settings.json"
            settings.write_text(json.dumps({"schema_version": 99, "tolerance": "1"}), encoding="utf-8")
            code, _, err = _run([str(left), str(right), "--config-file", str(settings)])
            self.assertEqual(code, 2)
            self.assertIn("schema_version 99", err)

    def test_a_snapshot_that_cannot_be_reproduced_is_refused(self):
        from ledgerdiff.cli import _config_snapshot, _unreproducible, build_parser

        args = build_parser().parse_args(["a.csv", "b.csv", "--tolerance", "0.05"])
        self.assertEqual(_unreproducible(args, _config_snapshot(args)), [])
        lossy = _config_snapshot(args)
        lossy["balance_check"] = "yes please"
        self.assertIn("balance_check", _unreproducible(args, lossy))
        lossy = _config_snapshot(args)
        del lossy["tolerance"]
        self.assertIn("tolerance", _unreproducible(args, lossy))


class DecisionLinks(unittest.TestCase):
    """Every finding names the decision it comes from, in text and in JSON."""

    def _files(self, root: Path):
        left = _write(
            root / "a.csv",
            "id,amount,date,account\n"
            "K1,10,2026-01-01,AC1\n"
            "K2,20,2026-01-02,AC1\n"
            "K3,30,2026-01-03,AC1\n",
        )
        right = _write(
            root / "b.csv",
            "id,amount,date,account\n"
            "K1,10,2026-01-01,AC1\n"
            "K2,25,2026-01-02,AC1\n",
        )
        return left, right

    def _payload(self, root: Path):
        left, right = self._files(root)
        code, out, _ = _run(
            [str(left), str(right), "--account-column", "account", "--format", "json"]
        )
        return code, json.loads(out), left, right

    def test_every_decision_has_a_unique_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, payload, _, _ = self._payload(Path(tmp))
            ids = [decision["decision_id"] for decision in payload["decisions"]]
            self.assertTrue(ids)
            self.assertEqual(len(ids), len(set(ids)))
            for identifier in ids:
                self.assertRegex(identifier, r"^d[0-9a-f]{8}")

    def test_a_row_finding_names_its_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, payload, _, _ = self._payload(Path(tmp))
            by_key = {
                decision["key"]: decision["decision_id"] for decision in payload["decisions"]
            }
            row_findings = [
                finding
                for finding in payload["differences"]
                if finding["line_a"] is not None or finding["line_b"] is not None
            ]
            self.assertTrue(row_findings)
            for finding in row_findings:
                self.assertEqual(finding["decision_id"], by_key[finding["key"]])

    def test_the_balance_finding_names_the_accounts_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, payload, _, _ = self._payload(Path(tmp))
            balance = [
                finding
                for finding in payload["differences"]
                if finding["code"] == "balance_mismatch"
            ]
            self.assertEqual(len(balance), 1)
            account_ids = {
                decision["decision_id"]
                for decision in payload["decisions"]
                if decision["account"] == "AC1"
            }
            self.assertEqual(set(balance[0]["decision_ids"]), account_ids)
            self.assertEqual(balance[0]["decision_id"], "", "an aggregate covers more than one")

    def test_the_text_report_shows_the_pairs_and_the_identical_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            code, out, _ = _run([str(left), str(right), "--account-column", "account"])
            self.assertEqual(code, 1)
            self.assertIn("Decisions: 3", out)
            self.assertRegex(out, r"d[0-9a-f]{8}  account=AC1  key=K1  paired=1 identical=1")
            self.assertIn("a line 2    <-> b line 2     identical", out)
            self.assertIn("only in a", out)
            for finding in ("amount_outside_tolerance", "only_in_a"):
                self.assertRegex(out, r"%s.*decision=d[0-9a-f]{8}" % finding)

    def test_explain_accepts_a_decision_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            _, payload, _, _ = self._payload(Path(tmp))
            identifier = [
                decision["decision_id"]
                for decision in payload["decisions"]
                if decision["key"] == "K2"
            ][0]
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--explain-key", identifier]
            )
            self.assertEqual(code, 0)
            self.assertIn(identifier, out)
            self.assertIn("key: K2", out)

    def test_explain_for_an_account_shows_the_total_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--explain-key", "AC1"]
            )
            self.assertEqual(code, 0)
            self.assertIn("balance_mismatch", out)
            self.assertIn("account level findings", out)
            self.assertIn("decisions:", out)

    def test_an_empty_key_can_be_explained(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(root / "a.csv", "id,amount,date\nK1,10,2026-01-01\n,20,2026-01-02\n")
            right = _write(root / "b.csv", "id,amount,date\nK1,10,2026-01-01\n,20,2026-01-03\n")
            code, out, err = _run([str(left), str(right), "--explain-key", ""])
            self.assertEqual(code, 0, err)
            self.assertIn("key: <none>", out)
            self.assertIn("missing_key", out)
            self.assertNotIn("decision: ", out, "an empty key must not pull in other decisions")


class AccountIdentity(unittest.TestCase):
    """An empty account cell is not an account, and never shares a group with one."""

    def _files(self, root: Path):
        left = _write(
            root / "a.csv",
            "id,amount,date,account\n"
            "K1,10,2026-01-01,unknown\n"
            "K2,50,2026-01-02,\n",
        )
        right = _write(
            root / "b.csv",
            "id,amount,date,account\n"
            "K1,10,2026-01-01,unknown\n"
            "K2,50,2026-01-02,\n",
        )
        return left, right

    def test_a_named_unknown_account_is_not_the_empty_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--format", "json"]
            )
            payload = json.loads(out)
            labels = {
                finding["detail"].get("account_label")
                for finding in payload["notes"] + payload["differences"]
                if finding["code"].startswith("balance_")
            }
            self.assertIn("unknown", labels)
            self.assertIn("<no account>", labels)

    def test_money_in_an_empty_account_is_not_masked_by_a_named_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv",
                "id,amount,date,account\n"
                "K1,10,2026-01-01,unknown\n"
                "K2,50,2026-01-02,\n",
            )
            right = _write(
                root / "b.csv",
                "id,amount,date,account\n"
                "K1,60,2026-01-01,unknown\n"
                "K2,50,2026-01-02,\n",
            )
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--format", "json"]
            )
            self.assertEqual(code, 1)
            payload = json.loads(out)
            balance = {
                finding["detail"]["account_label"]: finding["detail"]["delta"]
                for finding in payload["differences"]
                if finding["code"] == "balance_mismatch"
            }
            self.assertEqual(balance.get("unknown"), "50")
            self.assertNotIn("<no account>", balance, "the unnamed group reconciles")

    def test_the_row_keeps_its_file_and_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left, right = self._files(root)
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--format", "json"]
            )
            payload = json.loads(out)
            bad = [row for row in payload["bad_rows"] if "missing_account" in row["problems"]]
            self.assertEqual(len(bad), 2)
            for row in bad:
                self.assertTrue(row["file"].endswith(".csv"))
                self.assertGreater(row["line"], 1)
                self.assertEqual(row["account"], "")


class CompositeKeys(unittest.TestCase):
    """A composite key keeps its boundaries, so two different keys cannot collide."""

    def _files(self, root: Path):
        left = _write(
            root / "a.csv",
            "account,ref,amount,date\n"
            "A|B,C,10,2026-01-01\n"
            "A,B|C,20,2026-01-02\n",
        )
        right = _write(
            root / "b.csv",
            "account,ref,amount,date\n"
            "A|B,C,10,2026-01-01\n"
            "A,B|C,20,2026-01-02\n",
        )
        return left, right

    def _payload(self, left, right):
        code, out, _ = _run(
            [str(left), str(right), "--key", "account,ref", "--format", "json"]
        )
        return code, json.loads(out)

    def test_two_keys_that_flatten_alike_are_two_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            _, payload = self._payload(left, right)
            decisions = payload["decisions"]
            self.assertEqual(len(decisions), 2)
            self.assertEqual(
                {tuple(decision["key_parts"]) for decision in decisions},
                {("A|B", "C"), ("A", "B|C")},
            )
            ids = {decision["decision_id"] for decision in decisions}
            self.assertEqual(len(ids), 2, "the flattened key text is not the identity")

    def test_the_id_does_not_depend_on_row_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv",
                "account,ref,amount,date\n"
                "A|B,C,10,2026-01-01\n"
                "A,B|C,20,2026-01-02\n"
                "A|B,D,30,2026-01-03\n",
            )
            right = _write(
                root / "b.csv",
                "account,ref,amount,date\n"
                "A,B|C,20,2026-01-02\n"
                "A|B,D,30,2026-01-03\n"
                "A|B,C,10,2026-01-01\n",
            )
            _, payload = self._payload(left, right)
            by_parts = {
                tuple(decision["key_parts"]): decision["decision_id"]
                for decision in payload["decisions"]
            }
            _, again = self._payload(right, left)
            again_by_parts = {
                tuple(decision["key_parts"]): decision["decision_id"]
                for decision in again["decisions"]
            }
            self.assertEqual(by_parts, again_by_parts)

    def test_explain_says_which_selector_it_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv",
                "account,ref,amount,date\nA|B,C,10,2026-01-01\nA|B,D,30,2026-01-03\n",
            )
            right = _write(
                root / "b.csv",
                "account,ref,amount,date\nA|B,C,10,2026-01-01\nA|B,D,30,2026-01-03\n",
            )
            _, payload = self._payload(left, right)
            identifier = payload["decisions"][0]["decision_id"]
            for selector, label in ((identifier, "decision id"), ("A|B|D", "key")):
                code, out, _ = _run(
                    [str(left), str(right), "--key", "account,ref", "--explain-key", selector]
                )
                self.assertEqual(code, 0)
                self.assertIn("selector: %s" % label, out)


class GroupFindingOwnership(unittest.TestCase):
    """A finding about a group names that group, even when key text collides."""

    def _files(self, root: Path):
        left = _write(
            root / "a.csv",
            "account,ref,amount,date\n"
            "A|B,C,10,2026-01-01\n"
            "A|B,C,10,2026-01-01\n"
            "A,B|C,20,2026-01-02\n",
        )
        right = _write(
            root / "b.csv",
            "account,ref,amount,date\n"
            "A|B,C,10,2026-01-01\n"
            "A,B|C,20,2026-01-02\n",
        )
        return left, right

    def test_a_duplicate_finding_belongs_to_one_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            code, out, _ = _run(
                [str(left), str(right), "--key", "account,ref", "--format", "json"]
            )
            payload = json.loads(out)
            duplicate = [
                finding
                for finding in payload["differences"]
                if finding["code"] == "duplicate_count_mismatch"
            ]
            self.assertEqual(len(duplicate), 1)
            self.assertEqual(len(duplicate[0]["decision_ids"]), 1, "one group, one id")
            owner = {
                tuple(decision["key_parts"]): decision["decision_id"]
                for decision in payload["decisions"]
            }[("A|B", "C")]
            self.assertEqual(duplicate[0]["decision_id"], owner)

    def test_explain_for_the_other_group_does_not_show_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = self._files(Path(tmp))
            code, out, _ = _run(
                [str(left), str(right), "--key", "account,ref", "--format", "json"]
            )
            payload = json.loads(out)
            other = {
                tuple(decision["key_parts"]): decision["decision_id"]
                for decision in payload["decisions"]
            }[("A", "B|C")]
            code, out, _ = _run(
                [str(left), str(right), "--key", "account,ref", "--explain-key", other]
            )
            self.assertEqual(code, 0)
            self.assertNotIn("duplicate_count_mismatch", out)

    def test_an_ambiguous_selector_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            left = _write(
                root / "a.csv",
                "id,account,amount,date\n"
                "K9,AC1,10,2026-01-01\n"
                "AC1,AC9,20,2026-01-02\n",
            )
            right = _write(
                root / "b.csv",
                "id,account,amount,date\n"
                "K9,AC1,10,2026-01-01\n"
                "AC1,AC9,20,2026-01-02\n",
            )
            code, out, _ = _run(
                [str(left), str(right), "--account-column", "account", "--explain-key", "AC1"]
            )
            self.assertEqual(code, 0)
            self.assertIn("selector: ambiguous", out)
            self.assertIn("account (1)", out)
            self.assertIn("key (1)", out)
