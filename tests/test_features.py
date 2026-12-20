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
