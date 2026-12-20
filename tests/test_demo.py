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

    def _blocks(self, page: str):
        """The fenced output blocks of the demo, in the order they were run."""

        import re

        blocks = re.findall(r"```\n(.*?)```", page, re.S)
        return [block for block in blocks if "ledgerdiff 0.1.0" in block]

    def test_it_shows_both_plans_and_the_reason_for_the_exit_code(self) -> None:
        page = self._build()
        self.assertEqual(
            page.count("# exit 1"), 3, "the three text runs exit 1 because the pair differs"
        )
        blocks = self._blocks(page)
        self.assertEqual(len(blocks), 2, "one reconciliation report per plan")
        self.assertIn("selector: key 'TX-1002'", page, "the explanation of one key")
        # The fourth block is the JSON report, which is what a script reads.
        self.assertIn('"tool": "ledgerdiff"', page)
        self.assertIn("--format json", page)
        self.assertIn("--explain-key", page)
        self.assertIn("mode: whole file", blocks[0])
        self.assertIn("mode: account partition, one account at a time", blocks[1])
        # The account exists on the right and not on the left, so it is named by
        # the code for that side, and the code has to be in the block that shows
        # it rather than anywhere on the page.
        self.assertIn("account_missing_in_a", blocks[1])
        self.assertIn("AC-3", blocks[1])
        self.assertNotIn("account_missing_in_a", blocks[0])
        self.assertNotIn("account_missing_in_b", page)


if __name__ == "__main__":
    unittest.main()
