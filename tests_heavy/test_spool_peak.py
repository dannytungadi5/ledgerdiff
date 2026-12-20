"""What the report costs at the peak, measured on the shapes that showed it.

The peak used to grow with the number of distinct keys, because every finding
and every decision was held until the report was written. These two tests pin
what is left: the key count no longer moves the peak, and what does move it is
the rows the reader holds, which the guard already estimates.

Both figures are MiB of child-process peak from ``resource.getrusage``, so
they are only comparable on one machine: the limits here are wide enough for
that and narrow enough to fail if the report starts holding decisions again.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests_heavy.support import LINUX, LINUX_REASON, peak_run

ROWS = 20000
MANY_KEYS = 20000
FEW_KEYS = 2000
# One key group holds rows/MANY_KEYS rows, which stays under the group cap that
# refuses a group too large to pair.
SMALL = 10000


def _pair(root: Path, rows: int, keys: int) -> tuple:
    """Two ledgers that share every key and differ in every amount."""

    paths = []
    for name, offset in (("a.csv", 0), ("b.csv", 1)):
        path = root / name
        with path.open("w", encoding="utf-8") as handle:
            handle.write("id,amount,date,ref\n")
            for index in range(rows):
                handle.write(
                    "K%07d,%d.00,2026-01-01,ref%07d\n"
                    % (index % keys, 100 + index + offset, index)
                )
        paths.append(str(path))
    return paths[0], paths[1]


def _peak(root: Path, rows: int, keys: int, as_json: bool) -> float:
    left, right = _pair(root, rows, keys)
    args = ["--ignore-memory-guard"]
    if as_json:
        args += ["--format", "json"]
    completed, peak = peak_run(args + [left, right])
    assert completed.returncode == 1, completed.stderr[-400:]
    return peak


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheKeyCountNoLongerMovesThePeak(unittest.TestCase):
    def test_the_same_rows_with_ten_times_the_keys_cost_the_same(self) -> None:
        for as_json in (False, True):
            with self.subTest(format="json" if as_json else "text"):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    many = _peak(root, ROWS, MANY_KEYS, as_json)
                    few = _peak(root, ROWS, FEW_KEYS, as_json)
                # Measured: 2.5 MiB between these two shapes. The published
                # build needed 58.0 MiB in JSON mode and 16.9 in text, because
                # it kept one finding and one decision per key.
                self.assertLess(
                    many - few,
                    8.0,
                    "%d keys peaked at %.1f MiB against %.1f for %d keys"
                    % (MANY_KEYS, many, few, FEW_KEYS),
                )


@unittest.skipUnless(LINUX, LINUX_REASON)
class TheResidualIsTheReader(unittest.TestCase):
    def test_twice_the_rows_costs_the_records_and_not_the_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            small_text = _peak(root, SMALL, SMALL, False)
            large_text = _peak(root, ROWS, MANY_KEYS, False)
            small_json = _peak(root, SMALL, SMALL, True)
            large_json = _peak(root, ROWS, MANY_KEYS, True)
        # Measured on this shape: 46.4 MiB more for the second ten thousand
        # rows, against 60.5 before the change, and the JSON report no longer
        # costs anything the text report does not.
        self.assertLess(
            large_text - small_text,
            55.0,
            "text peaked at %.1f and %.1f MiB" % (small_text, large_text),
        )
        self.assertLess(
            large_json - large_text,
            5.0,
            "json peaked at %.1f against %.1f MiB of text" % (large_json, large_text),
        )
        self.assertLess(
            small_json - small_text,
            5.0,
            "json peaked at %.1f against %.1f MiB of text" % (small_json, small_text),
        )
