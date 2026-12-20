"""Shared helpers for the LedgerDiff test suite."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def write_file(path: str, text: str, encoding: str = "utf-8") -> str:
    """Write text with exact line endings (no newline translation)."""

    with open(path, "w", encoding=encoding, newline="") as handle:
        handle.write(text)
    return str(path)


def write_bytes(path: str, payload: bytes) -> str:
    with open(path, "wb") as handle:
        handle.write(payload)
    return str(path)


# What the guard is told the machine has when a test runs the CLI. It is stated
# here rather than read from the host, so a normal CLI test gives the same verdict
# on a busy laptop, in a container and in CI; a test that wants the guard to
# refuse passes its own value through ``env``.
DEFAULT_AVAILABLE_BYTES = str(64 * 1024 * 1024 * 1024)


def run_cli(args, cwd=None, env=None) -> subprocess.CompletedProcess:
    """Run the CLI in a subprocess, the way a pipeline would."""

    environment = dict(os.environ)
    environment.pop("LEDGERDIFF_AVAILABLE_BYTES", None)
    environment["LEDGERDIFF_AVAILABLE_BYTES"] = DEFAULT_AVAILABLE_BYTES
    environment.update(env or {})
    return subprocess.run(
        [sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        env=environment,
    )


class TempDirTestCase(unittest.TestCase):
    """Test case with a throwaway directory for input files."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def path(self, name: str = "ledger.csv") -> str:
        return str(self.dir / name)
