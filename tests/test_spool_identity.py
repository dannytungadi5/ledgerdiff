"""The report did not move when findings and decisions moved to disk.

Every ledger pair in ``spool_fixtures`` is reconciled twice: once with the
findings and decisions held in memory, once with them written to the spool and
read back. Both reports are compared byte for byte against the hashes in
``spool_reference.json``, which were recorded from the published build before
this change (commit 4195e10). A single moved byte fails here, which is what
makes the memory saving safe to claim.

The hashes cover the text report, the text report truncated to two findings,
and the JSON report. ``golden_cli`` covers the command line the README
documents, so the streaming writer is held to the same bytes as the library.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.spool_fixtures import fixtures, run_fixture
from tests.support import DEFAULT_AVAILABLE_BYTES

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = json.loads(
    (Path(__file__).resolve().parent / "spool_reference.json").read_text(encoding="utf-8")
)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TheReportIsUnchanged(unittest.TestCase):
    def test_every_pair_renders_the_same_bytes_in_memory_and_on_disk(self) -> None:
        for item in fixtures():
            with self.subTest(fixture=item.name):
                recorded = REFERENCE[item.name]
                for spooled in (False, True):
                    rendered = run_fixture(item, spooled=spooled)
                    for kind, value in rendered.items():
                        self.assertEqual(
                            digest(value),
                            recorded[kind],
                            "%s moved for %s (spooled=%s)" % (kind, item.name, spooled),
                        )

    def test_the_documented_command_line_writes_the_same_bytes(self) -> None:
        environment = dict(os.environ)
        environment["LEDGERDIFF_AVAILABLE_BYTES"] = DEFAULT_AVAILABLE_BYTES
        for kind, extra in (("text", []), ("json", ["--format", "json"])):
            with self.subTest(kind=kind):
                completed = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "ledgerdiff",
                        *extra,
                        "examples/ledger_a.csv",
                        "examples/ledger_b.csv",
                    ],
                    cwd=str(ROOT),
                    capture_output=True,
                    text=True,
                    env=environment,
                )
                self.assertEqual(completed.returncode, 1, completed.stderr[-400:])
                self.assertEqual(digest(completed.stdout), REFERENCE["golden_cli"][kind])


class TheSpoolCleansUpAfterItself(unittest.TestCase):
    def test_no_temporary_directory_is_left_behind(self) -> None:
        before = {path.name for path in Path(tempfile.gettempdir()).glob("ledgerdiff-spool-*")}
        run_fixture(fixtures()[-1], spooled=True)
        after = {path.name for path in Path(tempfile.gettempdir()).glob("ledgerdiff-spool-*")}
        self.assertEqual(after - before, set(), "a spool directory outlived its run")

    def test_a_run_that_cannot_spool_still_reports(self) -> None:
        import contextlib
        import io

        from ledgerdiff import cli

        original = cli.Spool

        class Refused:
            def __init__(self) -> None:
                raise OSError("no room for a spool")

        captured = io.StringIO()
        cli.Spool = Refused
        try:
            with contextlib.redirect_stdout(captured):
                code = cli.main(
                    [
                        "--format",
                        "json",
                        str(ROOT / "examples" / "ledger_a.csv"),
                        str(ROOT / "examples" / "ledger_b.csv"),
                    ]
                )
        finally:
            cli.Spool = original
        self.assertEqual(code, 1)
        payload = json.loads(captured.getvalue())
        self.assertEqual(payload["tool"], "ledgerdiff")
        self.assertTrue(payload["decisions"], "the report still names its decisions")


class TheOtherPathsMatchTheirSpooledTwin(unittest.TestCase):
    """The parity evidence reached three paths; these are the two it missed.

    A partitioned run and a directory run both go through the spool now, so each
    is compared with the same run held in memory. The comparison is between the
    two paths of this build rather than against a hash recorded from an earlier
    one, because that is the claim: the storage does not change the report.
    """

    def _render(self, result, config, left, right):
        from ledgerdiff.report import render_json, render_text

        return (
            render_text(result, config, left, right),
            render_json(result, config, left, right),
        )

    def test_a_partitioned_run_matches_itself_without_a_spool(self) -> None:
        import tempfile

        from ledgerdiff.matching import MatchConfig, Tolerance
        from ledgerdiff.partition import PartitionNotPossible, match_by_account
        from ledgerdiff.spool import Spool
        from tests.spool_fixtures import fixtures, match_config

        compared = 0
        for item in fixtures():
            config = match_config(item.config)
            if not config.account_column:
                continue
            with tempfile.TemporaryDirectory() as tmp:
                paths = []
                for name, text in (("a.csv", item.left), ("b.csv", item.right)):
                    path = Path(tmp) / name
                    path.write_text(text, encoding="utf-8")
                    paths.append(str(path))
                try:
                    plain = match_by_account(paths[0], paths[1], config)
                except PartitionNotPossible:
                    continue
                from ledgerdiff.report import SideView

                with Spool() as spool:
                    spooled = match_by_account(paths[0], paths[1], config, spool=spool)
                    held = self._render(
                        spooled[0],
                        config,
                        SideView.from_facts(spooled[1]),
                        SideView.from_facts(spooled[2]),
                    )
                memory = self._render(
                    plain[0], config, SideView.from_facts(plain[1]), SideView.from_facts(plain[2])
                )
            self.assertEqual(held, memory, "%s moved when partitioned through the spool" % item.name)
            compared += 1
        self.assertGreater(compared, 20, "the comparison reached too few pairs")

    def test_a_directory_run_matches_itself_without_a_spool(self) -> None:
        import tempfile

        from ledgerdiff.matching import match, prepare_directory
        from ledgerdiff.spool import Spool
        from tests.spool_fixtures import fixtures, match_config

        compared = 0
        for item in fixtures()[:40]:
            config = match_config(item.config)
            if config.account_column:
                continue
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sides = []
                for side, text in (("a", item.left), ("b", item.right)):
                    directory = root / side
                    directory.mkdir()
                    (directory / "one.csv").write_text(text, encoding="utf-8")
                    sides.append(str(directory))
                left = prepare_directory(sides[0], "a", config)
                right = prepare_directory(sides[1], "b", config)
                memory = self._render(match(left, right, config), config, left, right)
                with Spool() as spool:
                    held = self._render(
                        match(left, right, config, spool=spool), config, left, right
                    )
            self.assertEqual(held, memory, "%s moved when read as a directory" % item.name)
            compared += 1
        self.assertGreater(compared, 20, "the comparison reached too few pairs")


class TheExplanationReadsTheSameDecisionsEitherWay(unittest.TestCase):
    """Explain is one of the three views, so it is compared like the others."""

    def test_explain_matches_between_a_spooled_run_and_an_in_memory_one(self) -> None:
        import tempfile

        from ledgerdiff.matching import MatchConfig, explain_decision, match
        from ledgerdiff.spool import Spool
        from tests.spool_fixtures import fixtures, match_config

        compared = 0
        for item in fixtures()[:60]:
            config = match_config(item.config)
            with tempfile.TemporaryDirectory() as tmp:
                from pathlib import Path

                paths = []
                for name, text in (("a.csv", item.left), ("b.csv", item.right)):
                    path = Path(tmp) / name
                    path.write_text(text, encoding="utf-8")
                    paths.append(str(path))
                from ledgerdiff.csvio import read_table
                from ledgerdiff.records import prepare_table

                left = prepare_table(read_table(paths[0]), "a", config)
                right = prepare_table(read_table(paths[1]), "b", config)
                memory_result = match(left, right, config)
                with Spool() as spool:
                    spooled_result = match(left, right, config, spool=spool)
                    keys = [decision.key_text for decision in spooled_result.decisions][:3]
                    held = [explain_decision(spooled_result, key, config) for key in keys]
                expected = [explain_decision(memory_result, key, config) for key in keys]
            self.assertEqual(held, expected, "%s explained differently through the spool" % item.name)
            compared += 1
        self.assertGreater(compared, 40, "the comparison reached too few pairs")


class AFileAndItsLineInADirectoryRun(unittest.TestCase):
    """The file a row came from survives the spool in a multi-file directory."""

    def test_three_files_keep_their_own_names_through_the_spool(self) -> None:
        import tempfile
        from pathlib import Path

        from ledgerdiff.matching import MatchConfig, match, prepare_directory
        from ledgerdiff.report import render_json, render_text
        from ledgerdiff.spool import Spool

        config = MatchConfig()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for side, rows in (
                ("left", {"alpha.csv": [("A1", "1")], "bravo.csv": [("B1", "5")], "charlie.csv": [("C1", "7"), ("C3", "9")]}),
                ("right", {"alpha.csv": [("A1", "1")], "bravo.csv": [("B1", "5.5")], "charlie.csv": [("C1", "7"), ("C2", "8")]}),
            ):
                directory = root / side
                directory.mkdir()
                for name, data in rows.items():
                    (directory / name).write_text(
                        "id,amount,date\n" + "".join("%s,%s,2026-01-01\n" % pair for pair in data),
                        encoding="utf-8",
                    )
            left = prepare_directory(str(root / "left"), "a", config)
            right = prepare_directory(str(root / "right"), "b", config)
            memory = (
                render_text(match(left, right, config), config, left, right),
                render_json(match(left, right, config), config, left, right),
            )
            with Spool() as spool:
                result = match(left, right, config, spool=spool)
                held = (
                    render_text(result, config, left, right),
                    render_json(result, config, left, right),
                )
        self.assertEqual(held, memory, "the directory report moved through the spool")
        self.assertIn("bravo.csv", held[0])
        self.assertIn("charlie.csv", held[0])
