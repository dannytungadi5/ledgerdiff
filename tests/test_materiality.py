"""The materiality summary: what each reason code costs, in money.

The summary is an addition. It aggregates findings the run already made, so it
is tested on findings built here rather than through a whole reconciliation,
and one test holds it to a real run so the wiring is covered too.
"""

from __future__ import annotations

import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ledgerdiff.findings import Finding  # noqa: E402
from ledgerdiff.materiality import summarize  # noqa: E402


def finding(code, severity="difference", detail=None, key="K1"):
    return Finding(code=code, severity=severity, key=key, message="m", detail=detail or {})


class TheSummaryAddsUp(unittest.TestCase):
    def test_one_code_sums_the_absolute_values(self) -> None:
        summary = summarize(
            [
                finding("amount_outside_tolerance", detail={"delta": "10.50"}),
                finding("amount_outside_tolerance", detail={"delta": "-4.50"}),
            ]
        )
        self.assertEqual(len(summary.codes), 1)
        self.assertEqual(summary.codes[0].count, 2)
        self.assertEqual(summary.codes[0].total, Decimal("15.00"))
        self.assertEqual(summary.total, Decimal("15.00"))

    def test_a_money_code_without_an_amount_is_counted_not_guessed(self) -> None:
        # A guard, not a shape the command line produces: an unreadable amount
        # is reported as `unparseable_amount`, which is not a money code, so
        # this combination is built here to pin what the aggregation does if a
        # future finding ever carries money without carrying an amount.
        summary = summarize(
            [
                finding("only_in_a", detail={"line": "3"}),
                finding("only_in_a", detail={"line": "4", "amount": "7.25"}),
            ]
        )
        code = summary.codes[0]
        self.assertEqual(code.count, 2)
        self.assertEqual(code.total, Decimal("7.25"))
        self.assertEqual(code.not_summed, 1)
        self.assertEqual(summary.not_summed, 1)

    def test_two_codes_on_one_row_are_counted_separately(self) -> None:
        summary = summarize(
            [
                finding("amount_outside_tolerance", detail={"delta": "3.00"}),
                finding("date_mismatch", detail={"date_a": "2026-01-01"}),
            ]
        )
        self.assertEqual([code.code for code in summary.codes], ["amount_outside_tolerance", "date_mismatch"])
        self.assertEqual(summary.codes[0].total, Decimal("3.00"))
        self.assertIsNone(summary.codes[1].as_json()["total"])

    def test_an_empty_run_has_nothing_to_total(self) -> None:
        summary = summarize([])
        self.assertEqual(summary.codes, [])
        self.assertEqual(summary.total, Decimal(0))
        self.assertEqual(summary.lines(), ["Materiality by reason code: nothing to total"])

    def test_the_codes_are_sorted_so_the_report_is_stable(self) -> None:
        summary = summarize(
            [
                finding("only_in_b", detail={"amount": "1"}),
                finding("amount_outside_tolerance", detail={"delta": "1"}),
                finding("within_tolerance", severity="note", detail={"delta": "0.5"}),
            ]
        )
        self.assertEqual(
            [code.code for code in summary.codes],
            ["amount_outside_tolerance", "only_in_b", "within_tolerance"],
        )


class TheDefaultReportIsTheRecordedBytes(unittest.TestCase):
    """Without the flag, the report is the report the record holds.

    The summary is an addition behind a flag. The hashes in
    `tests/spool_reference.json` were recorded from the build before it existed,
    and they are the proof that the default output did not move: a byte that
    leaks into it fails here, and re-recording the file is what would hide that.
    """

    def test_the_default_report_matches_the_reference(self) -> None:
        import hashlib
        import json

        from tests.spool_fixtures import fixtures, run_fixture

        reference = json.loads(
            (ROOT / "tests" / "spool_reference.json").read_text(encoding="utf-8")
        )
        compared = 0
        for item in fixtures()[:20]:
            rendered = run_fixture(item, spooled=False)
            for kind, value in rendered.items():
                self.assertEqual(
                    hashlib.sha256(value.encode("utf-8")).hexdigest(),
                    reference[item.name][kind],
                    "%s moved for %s" % (kind, item.name),
                )
            compared += 1
        self.assertGreater(compared, 10)

    def test_the_flag_is_what_adds_the_block(self) -> None:
        from tests.spool_fixtures import fixtures, run_fixture

        item = fixtures()[0]
        plain = run_fixture(item, spooled=False)
        asked = run_fixture(item, spooled=False, materiality=True)
        self.assertNotIn("Materiality by reason code:", plain["text"])
        self.assertIn("Materiality by reason code:", asked["text"])
        self.assertNotIn("materiality", json.loads(plain["json"]))
        self.assertIn("materiality", json.loads(asked["json"]))


class TheSummaryMatchesTheFindings(unittest.TestCase):
    """On every fixture, the totals are the sum of the findings they name."""

    def test_every_fixture_totals_to_its_own_findings(self) -> None:
        from tests.spool_fixtures import fixtures, run_fixture

        compared = 0
        for item in fixtures()[:40]:
            rendered = run_fixture(item, spooled=False, materiality=True)
            report = json.loads(rendered["json"])
            findings = report["differences"] + report["notes"]
            expected = {}
            for entry in findings:
                code = entry["code"]
                bucket = expected.setdefault(code, {"count": 0, "total": Decimal(0), "not_summed": 0})
                bucket["count"] += 1
                detail = entry.get("detail") or {}
                if code in ("amount_outside_tolerance", "within_tolerance", "only_in_a", "only_in_b", "balance_mismatch", "balance_ok"):
                    value = detail.get("delta", detail.get("amount"))
                    if value in (None, ""):
                        bucket["not_summed"] += 1
                    else:
                        bucket["total"] += abs(Decimal(str(value)))
            got = {entry["code"]: entry for entry in report["materiality"]["codes"]}
            self.assertEqual(sorted(got), sorted(expected), item.name)
            for code, bucket in expected.items():
                self.assertEqual(got[code]["count"], bucket["count"], code)
                if got[code]["total"] is not None:
                    self.assertEqual(Decimal(got[code]["total"]), bucket["total"], code)
                self.assertEqual(got[code]["not_summed"], bucket["not_summed"], code)
            compared += 1
        self.assertGreater(compared, 20, "the comparison reached too few fixtures")

    def test_the_text_report_shows_the_block(self) -> None:
        from tests.spool_fixtures import fixtures, run_fixture

        text = run_fixture(fixtures()[0], spooled=False, materiality=True)["text"]
        self.assertIn("Materiality by reason code:", text)
        self.assertIn("in all", text)
        self.assertLess(text.index("Materiality by reason code:"), text.index("Summary:"))


if __name__ == "__main__":
    unittest.main()
