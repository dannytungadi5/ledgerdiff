"""Command line interface for LedgerDiff."""

from __future__ import annotations

import argparse
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .csvio import read_table
from .matching import (
    MatchConfig,
    Tolerance,
    explain_key,
    match,
    prepare_directory,
    prepare_table,
)
from .model import InputError, UsageError
from .report import escape_text, render_json, render_text
from .status import (
    EXIT_DIFFERENCES,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_OUTPUT,
    EXIT_USAGE,
    OutputError,
    exit_code_for,
)

MAX_TOLERANCE = Decimal("1000000000000")
MAX_RELATIVE_PERCENT = Decimal("1000")

_DELIMITER_ALIASES = {
    "comma": ",",
    "semicolon": ";",
    "tab": "\t",
    "pipe": "|",
    "\\t": "\t",
}


def _decimal_option(value: str, flag: str) -> Decimal:
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise UsageError("%s expects a number, got %r" % (flag, value))
    if not number.is_finite():
        raise UsageError("%s must be a finite number, got %r" % (flag, value))
    return number


def _delimiter_option(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    if text in _DELIMITER_ALIASES:
        return _DELIMITER_ALIASES[text]
    if len(text) == 1:
        return text
    raise UsageError(
        "--delimiter expects one character, or one of: %s"
        % ", ".join(sorted(_DELIMITER_ALIASES))
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ledgerdiff",
        description=(
            "Compare two transaction ledgers and explain every mismatch: what "
            "changed, on which row, and why it does not reconcile."
        ),
    )
    parser.add_argument("left", metavar="FILE_A", help="first ledger (CSV)")
    parser.add_argument("right", metavar="FILE_B", help="second ledger (CSV)")
    parser.add_argument(
        "--key",
        default="id",
        help="key column, or several separated by commas (default: id)",
    )
    parser.add_argument(
        "--amount",
        default="amount",
        help="amount column (default: amount)",
    )
    parser.add_argument(
        "--date",
        default="date",
        help="date column (default: date)",
    )
    parser.add_argument(
        "--account-column",
        default=None,
        help="compare per account: rows are only matched inside the same account value",
    )
    parser.add_argument(
        "--no-balance-check",
        action="store_true",
        help="skip the per account totals check",
    )
    parser.add_argument(
        "--compare",
        default="",
        help="extra columns compared verbatim, separated by commas",
    )
    parser.add_argument(
        "--compare-all",
        action="store_true",
        help="compare every column that is not the key, the amount or the date",
    )
    parser.add_argument(
        "--tolerance",
        default="0",
        help="absolute amount tolerance (default: 0, exact)",
    )
    parser.add_argument(
        "--rel-tolerance",
        default=None,
        help="relative amount tolerance in percent; requires --rel-cap",
    )
    parser.add_argument(
        "--rel-cap",
        default=None,
        help="largest amount the relative tolerance may forgive",
    )
    parser.add_argument(
        "--tolerance-exclusive",
        action="store_true",
        help="treat a difference exactly equal to the tolerance as a difference",
    )
    parser.add_argument(
        "--date-granularity",
        choices=("day", "instant"),
        default="day",
        help="compare dates by UTC calendar day or by exact instant (default: day)",
    )
    parser.add_argument(
        "--date-order",
        choices=("auto", "dmy", "mdy"),
        default="auto",
        help="day-first or month-first numeric dates (default: auto)",
    )
    parser.add_argument(
        "--decimal-separator",
        choices=(".", ","),
        default=None,
        help="force the decimal separator instead of detecting it per file",
    )
    parser.add_argument(
        "--thousands-separator",
        default=None,
        help="force the thousands separator instead of detecting it per file",
    )
    parser.add_argument(
        "--delimiter",
        default=None,
        help="force the CSV delimiter for both files (comma, semicolon, tab, pipe)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=64 * 1024 * 1024,
        help="refuse an input file larger than this many bytes (default: 67108864)",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=1000000,
        help="refuse an input file with more data rows than this (default: 1000000)",
    )
    parser.add_argument(
        "--encoding",
        default=None,
        help="force a file encoding for both files (default: detect per file)",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="report format (default: text)",
    )
    parser.add_argument(
        "--max-findings",
        type=int,
        default=200,
        help="how many findings to print (default: 200)",
    )
    parser.add_argument(
        "--explain-key",
        default=None,
        help="print how one key was paired and exit: 0 when the key was found, 3 when it was not; this mode does not signal differences",
    )
    parser.add_argument(
        "--no-notes",
        action="store_true",
        help="hide explanatory notes and print differences only",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="ledgerdiff %s" % __version__,
    )
    return parser


def _config_from_args(args: argparse.Namespace) -> MatchConfig:
    key_columns = [part.strip() for part in args.key.split(",") if part.strip()]
    if not key_columns:
        raise UsageError("--key needs at least one column name")
    compare_columns = [part.strip() for part in args.compare.split(",") if part.strip()]

    absolute = _decimal_option(args.tolerance, "--tolerance")
    if absolute < 0:
        raise UsageError("--tolerance cannot be negative")
    if absolute > MAX_TOLERANCE:
        raise UsageError(
            "--tolerance above %s would forgive any difference; use a smaller tolerance"
            % format(MAX_TOLERANCE, "f")
        )
    relative = None
    cap = None
    if args.rel_tolerance is not None:
        relative = _decimal_option(args.rel_tolerance, "--rel-tolerance")
        if relative < 0:
            raise UsageError("--rel-tolerance cannot be negative")
        if relative > MAX_RELATIVE_PERCENT:
            raise UsageError(
                "--rel-tolerance above %s%% is not a tolerance; use a smaller percentage"
                % format(MAX_RELATIVE_PERCENT, "f")
            )
        if args.rel_cap is None:
            raise UsageError("--rel-tolerance needs --rel-cap so a percentage cannot forgive any size of difference")
        cap = _decimal_option(args.rel_cap, "--rel-cap")
        if cap < 0:
            raise UsageError("--rel-cap cannot be negative")
        if cap > MAX_TOLERANCE:
            raise UsageError("--rel-cap above %s would forgive any difference" % format(MAX_TOLERANCE, "f"))
    elif args.rel_cap is not None:
        raise UsageError("--rel-cap only makes sense together with --rel-tolerance")

    tolerance = Tolerance(
        absolute=absolute,
        relative_percent=relative,
        relative_cap=cap,
        inclusive=not args.tolerance_exclusive,
    )
    return MatchConfig(
        key_columns=tuple(key_columns),
        amount_column=args.amount,
        date_column=args.date,
        compare_columns=tuple(compare_columns),
        tolerance=tolerance,
        date_granularity=args.date_granularity,
        account_column=args.account_column,
        balance_check=not args.no_balance_check,
        compare_all=args.compare_all,
        date_order=args.date_order,
    )


def _silence_stdout() -> None:
    """Point stdout at the null device after a failed write.

    The interpreter flushes stdout again on the way out; without this, that
    second failure would replace the status this function returns.
    """

    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass


def _write(text: str) -> None:
    """Write the report, turning any failure into an output status."""

    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (BrokenPipeError, OSError) as error:
        raise OutputError(str(error))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = _config_from_args(args)
        if args.max_findings < 0:
            raise UsageError("--max-findings cannot be negative")
        if args.max_bytes <= 0 or args.max_rows <= 0:
            raise UsageError("--max-bytes and --max-rows must be positive")
        delimiter = _delimiter_option(args.delimiter)
        left_path = Path(args.left)
        right_path = Path(args.right)
        left_is_dir = left_path.is_dir()
        right_is_dir = right_path.is_dir()
        if left_is_dir != right_is_dir:
            raise UsageError(
                "compare two files or two directories, not one of each"
            )
        if left_is_dir and args.account_column:
            raise UsageError(
                "in directory mode each file is one account; --account-column is for single files"
            )
        if left_is_dir:
            left = prepare_directory(
                args.left,
                "a",
                config,
                decimal_separator=args.decimal_separator,
                thousands_separator=args.thousands_separator,
                delimiter=delimiter,
                encoding=args.encoding,
                max_bytes=args.max_bytes,
                max_rows=args.max_rows,
            )
            right = prepare_directory(
                args.right,
                "b",
                config,
                decimal_separator=args.decimal_separator,
                thousands_separator=args.thousands_separator,
                delimiter=delimiter,
                encoding=args.encoding,
                max_bytes=args.max_bytes,
                max_rows=args.max_rows,
            )
        else:
            left = prepare_table(
                read_table(
                    args.left,
                    delimiter=delimiter,
                    encoding=args.encoding,
                    max_bytes=args.max_bytes,
                    max_rows=args.max_rows,
                ),
                "a",
                config,
                decimal_separator=args.decimal_separator,
                thousands_separator=args.thousands_separator,
            )
            right = prepare_table(
                read_table(
                    args.right,
                    delimiter=delimiter,
                    encoding=args.encoding,
                    max_bytes=args.max_bytes,
                    max_rows=args.max_rows,
                ),
                "b",
                config,
                decimal_separator=args.decimal_separator,
                thousands_separator=args.thousands_separator,
            )
        if args.explain_key:
            lines = explain_key(left, right, config, args.explain_key)
            if not lines:
                sys.stderr.write(
                    "ledgerdiff: key %r was not found in either file\n"
                    % escape_text(args.explain_key)
                )
                return EXIT_INPUT
            _write("\n".join(escape_text(line) for line in lines) + "\n")
            return EXIT_OK
        result = match(left, right, config)
        if args.format == "json":
            _write(render_json(result, config, left, right) + "\n")
        else:
            _write(
                render_text(
                    result,
                    config,
                    left,
                    right,
                    max_findings=args.max_findings,
                    show_notes=not args.no_notes,
                )
                + "\n"
            )
    except UsageError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error.message)
        return EXIT_USAGE
    except InputError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error.message)
        return EXIT_INPUT
    except OutputError as error:
        _silence_stdout()
        sys.stderr.write("ledgerdiff: the report could not be written (%s)\n" % error)
        return EXIT_OUTPUT
    except OSError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error)
        return EXIT_INPUT

    return exit_code_for(result)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
