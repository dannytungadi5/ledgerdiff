"""Tests for amount parsing: separators, signs, parentheses, precision."""

from __future__ import annotations

import unittest
from decimal import Decimal

from ledgerdiff.numbers import infer_number_format, parse_amount


class NumberParsingTest(unittest.TestCase):
    def test_plain_integer(self) -> None:
        self.assertEqual(parse_amount("1250").value, Decimal("1250"))

    def test_dot_decimal(self) -> None:
        self.assertEqual(parse_amount("1250.75").value, Decimal("1250.75"))

    def test_comma_decimal_with_dot_thousands(self) -> None:
        value = parse_amount("1.250,75").value
        self.assertEqual(value, Decimal("1250.75"))

    def test_dot_thousands_with_comma_decimal(self) -> None:
        self.assertEqual(parse_amount("1,250.75").value, Decimal("1250.75"))

    def test_negative_parentheses(self) -> None:
        result = parse_amount("(1,250.75)")
        self.assertEqual(result.value, Decimal("-1250.75"))
        self.assertIn("negative_parentheses", [repair.code for repair in result.repairs])

    def test_unicode_minus(self) -> None:
        self.assertEqual(parse_amount("\u221212.50").value, Decimal("-12.50"))

    def test_trailing_minus(self) -> None:
        self.assertEqual(parse_amount("12.50-").value, Decimal("-12.50"))

    def test_currency_prefix_and_suffix(self) -> None:
        self.assertEqual(parse_amount("Rp 1.250,00").value, Decimal("1250.00"))
        self.assertEqual(parse_amount("1250.00 EUR").value, Decimal("1250.00"))
        self.assertEqual(parse_amount("$1,250.00").value, Decimal("1250.00"))

    def test_space_grouping(self) -> None:
        self.assertEqual(parse_amount("1 234 567,89").value, Decimal("1234567.89"))

    def test_non_breaking_space_grouping(self) -> None:
        self.assertEqual(parse_amount("1\u00a0234\u00a0567,89").value, Decimal("1234567.89"))

    def test_apostrophe_grouping(self) -> None:
        self.assertEqual(parse_amount("1'234'567.89").value, Decimal("1234567.89"))

    def test_very_large_amount_is_exact(self) -> None:
        value = parse_amount("123.456.789.012.345.678.901.234.567.890,12").value
        self.assertEqual(value, Decimal("123456789012345678901234567890.12"))

    def test_scientific_notation(self) -> None:
        self.assertEqual(parse_amount("1.5e3").value, Decimal("1500"))

    def test_empty_amount(self) -> None:
        for text in ("", "  ", "-", "n/a"):
            result = parse_amount(text)
            self.assertIsNone(result.value)
            self.assertIn("empty_amount", [repair.code for repair in result.repairs])

    def test_letters_are_rejected(self) -> None:
        result = parse_amount("12a3")
        self.assertIsNone(result.value)
        self.assertIn("unparseable_amount", [repair.code for repair in result.repairs])

    def test_sign_in_the_middle_is_rejected(self) -> None:
        self.assertIsNone(parse_amount("12-34").value)

    def test_ambiguous_single_separator_is_flagged(self) -> None:
        result = parse_amount("1.234")
        self.assertEqual(result.value, Decimal("1.234"))
        self.assertIn("ambiguous_separator", [repair.code for repair in result.repairs])

    def test_ambiguous_separator_resolved_by_file_format(self) -> None:
        comma_decimal = infer_number_format(["1.000.000,00", "12,5"])
        self.assertEqual(comma_decimal.decimal_separator, ",")
        self.assertEqual(parse_amount("1.234", comma_decimal).value, Decimal("1234"))

        dot_decimal = infer_number_format(["1,000,000.00", "12.5"])
        self.assertEqual(dot_decimal.decimal_separator, ".")
        self.assertEqual(parse_amount("1,234", dot_decimal).value, Decimal("1234"))

    def test_decimal_precision_is_exact(self) -> None:
        left = parse_amount("0.1").value
        right = parse_amount("0.3").value
        self.assertEqual(right - left, Decimal("0.2"))

    def test_trailing_zeros_do_not_change_value(self) -> None:
        self.assertEqual(parse_amount("1.10").value, parse_amount("1.1").value)

    def test_multiple_decimal_points_are_rejected(self) -> None:
        result = parse_amount("1.23.456")
        self.assertIsNone(result.value)
        self.assertIn("unparseable_amount", [repair.code for repair in result.repairs])

    def test_three_digit_group_after_comma_is_grouping(self) -> None:
        self.assertEqual(parse_amount("1,234,567").value, Decimal("1234567"))

    def test_zero_with_decimal_tail_is_decimal(self) -> None:
        self.assertEqual(parse_amount("0.500").value, Decimal("0.500"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
