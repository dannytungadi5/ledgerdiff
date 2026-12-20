"""What the partition costs when the pair has many accounts."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tests_heavy.support import LINUX, LINUX_REASON, PEAK_WRAPPER, peak_of
from tests.support import ROOT


@unittest.skipUnless(LINUX, LINUX_REASON)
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
                PEAK_WRAPPER,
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
        return completed, seconds, peak_of(completed.stderr)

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
