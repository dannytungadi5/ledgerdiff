"""Exact arithmetic, checked against an independent rational oracle.

The oracle is :class:`fractions.Fraction`, which is exact by construction and
shares no code with the decimal paths. If a delta, a tolerance limit, a total or
a fingerprint is rounded anywhere, these tests disagree with it.
"""

from __future__ import annotations

import random
import threading
import unittest
from decimal import ROUND_DOWN, Decimal, getcontext, localcontext
from fractions import Fraction

from ledgerdiff.matching import Tolerance
from ledgerdiff.model import (
    DECIMAL_CONTEXT,
    canonical_decimal,
    decimal_policy,
    format_decimal,
)
from ledgerdiff.numbers import parse_amount


def _as_fraction(text: str) -> Fraction:
    return Fraction(Decimal(text))


class ArithmeticPolicy(unittest.TestCase):
    def test_the_tool_states_its_precision(self):
        self.assertGreaterEqual(DECIMAL_CONTEXT.prec, 66)
        self.assertEqual(str(DECIMAL_CONTEXT.rounding), "ROUND_HALF_UP")


class Deltas(unittest.TestCase):
    def test_delta_is_exact_against_the_oracle(self):
        rng = random.Random(4)
        for _ in range(200):
            whole_a = rng.randrange(1, 10**20)
            whole_b = rng.randrange(1, 10**20)
            cents_a = rng.randrange(0, 100)
            cents_b = rng.randrange(0, 100)
            a = parse_amount("%d.%02d" % (whole_a, cents_a)).value
            b = parse_amount("%d.%02d" % (whole_b, cents_b)).value
            within, delta, _limit = Tolerance().within(a, b)
            exact = abs(Fraction(a) - Fraction(b))
            self.assertEqual(Fraction(Decimal(format_decimal(delta))), exact)
            self.assertEqual(within, exact == 0)

    def test_relative_tolerance_limit_is_exact_against_the_oracle(self):
        rng = random.Random(9)
        for _ in range(200):
            a = parse_amount("%d.%02d" % (rng.randrange(1, 10**15), rng.randrange(0, 100))).value
            b = parse_amount("%d.%02d" % (rng.randrange(1, 10**15), rng.randrange(0, 100))).value
            percent = Decimal(rng.choice(("0.1", "0.5", "1", "2.5")))
            cap = Decimal(rng.choice(("1", "5", "50", "5000")))
            tolerance = Tolerance(relative_percent=percent, relative_cap=cap)
            within, _delta, limit = tolerance.within(a, b)
            base = max(abs(Fraction(a)), abs(Fraction(b)))
            exact_limit = min(base * Fraction(percent) / 100, Fraction(cap))
            self.assertEqual(Fraction(Decimal(format_decimal(limit))), exact_limit)
            exact_delta = abs(Fraction(a) - Fraction(b))
            self.assertEqual(within, exact_delta <= exact_limit)


class Totals(unittest.TestCase):
    def test_a_sum_of_large_amounts_is_exact(self):
        rng = random.Random(11)
        amounts = []
        for _ in range(200):
            text = "%d.%02d" % (rng.randrange(1, 10**28), rng.randrange(0, 100))
            amounts.append(parse_amount(text).value)
        with decimal_policy():
            total = sum(amounts, Decimal(0))
        exact = sum((Fraction(amount) for amount in amounts), Fraction(0))
        self.assertEqual(Fraction(Decimal(format_decimal(total))), exact)


class HostileCallerContext(unittest.TestCase):
    """Another library's decimal context must not change a result."""

    def test_a_narrow_caller_context_changes_nothing(self):
        a = parse_amount("123456789012345678901234567890.12").value
        b = parse_amount("123456789012345678901234567890.13").value
        with decimal_policy():
            expected = Tolerance().within(a, b)
        with localcontext() as caller:
            caller.prec = 5
            caller.rounding = ROUND_DOWN
            self.assertEqual(Tolerance().within(a, b), expected)
            self.assertEqual(getcontext().prec, 5)
        self.assertEqual(Tolerance().within(a, b), expected)

    def test_threads_with_different_contexts_agree(self):
        a = parse_amount("987654321098765432109876543210.98").value
        b = parse_amount("987654321098765432109876543211.01").value
        relative = Tolerance(relative_percent=Decimal("0.5"), relative_cap=Decimal("10"))
        with decimal_policy():
            expected = relative.within(a, b)
        results = []
        errors = []

        def worker(precision):
            try:
                with localcontext() as context:
                    context.prec = precision
                    context.rounding = ROUND_DOWN
                    results.append(relative.within(a, b))
            except Exception as error:  # pragma: no cover - surfaced below
                errors.append(error)

        threads = [
            threading.Thread(target=worker, args=(precision,))
            for precision in (3, 9, 28, 60)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 4)
        for result in results:
            self.assertEqual(result, expected)


class Fingerprints(unittest.TestCase):
    def test_trailing_zeros_do_not_change_a_fingerprint(self):
        a = parse_amount("123456789012345678901234567890.12").value
        b = parse_amount("123456789012345678901234567890.1200").value
        self.assertEqual(canonical_decimal(a), canonical_decimal(b))

    def test_a_cent_at_thirty_digits_is_a_different_fingerprint(self):
        a = parse_amount("123456789012345678901234567890.12").value
        b = parse_amount("123456789012345678901234567890.13").value
        self.assertNotEqual(canonical_decimal(a), canonical_decimal(b))

    def test_the_fingerprint_keeps_every_digit(self):
        a = parse_amount("123456789012345678901234567890.12").value
        self.assertEqual(canonical_decimal(a), "123456789012345678901234567890.12")

    def test_negative_zero_is_written_as_zero(self):
        self.assertEqual(canonical_decimal(parse_amount("-0.00").value), "0")


class ParsedDomain(unittest.TestCase):
    def test_the_largest_supported_amount_survives_parsing(self):
        text = "9" * 29 + ".99"
        value = parse_amount(text).value
        self.assertIsNotNone(value)
        self.assertEqual(format_decimal(value), text)

    def test_beyond_the_domain_is_refused_rather_than_rounded(self):
        self.assertIsNone(parse_amount("1" + "0" * 30).value)
        self.assertIsNone(parse_amount("0." + "0" * 30 + "1").value)


if __name__ == "__main__":
    unittest.main()
