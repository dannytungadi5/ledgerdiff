"""The demo page is a real run, and it shows both plans and both exit codes."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import demo  # noqa: E402


class TheDemo(unittest.TestCase):
    def _build(self) -> str:
        with mock.patch.dict(
            os.environ, {"LEDGERDIFF_AVAILABLE_BYTES": str(64 * 1024 * 1024 * 1024)}
        ):
            return demo.build()

    def test_the_page_is_the_run(self) -> None:
        page = (ROOT / "DEMO.md").read_text(encoding="utf-8")
        self.assertEqual(page.strip("\n"), self._build().strip("\n"))

    def test_it_shows_both_plans_and_the_reason_for_the_exit_code(self) -> None:
        page = self._build()
        self.assertEqual(page.count("# exit 1"), 2, "both runs exit 1 because the pair differs")
        self.assertIn("mode: whole file", page)
        self.assertIn("mode: account partition, one account at a time", page)
        self.assertIn("account_missing_in_b", page)


if __name__ == "__main__":
    unittest.main()
