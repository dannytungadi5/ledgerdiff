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
