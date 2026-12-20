"""Command line interface for LedgerDiff."""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import List, Optional, Sequence

from . import __version__
from .csvio import read_table
from .matching import (
    explain_decision,
    MatchConfig,
    Tolerance,
    explain_key,
    match,
    prepare_directory,
    prepare_table,
)
from .model import InputError, UsageError
from . import budget
from .partition import PartitionNotPossible, match_by_account
from .report import SideView, escape_text, iter_json, render_text
from .spool import Spool, SpoolError
from .status import (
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
        dest="balance_check",
        action="store_false",
        default=True,
        help="skip the per account totals check",
    )
    parser.add_argument(
        "--compare",
        default="",
        help="extra columns compared verbatim, separated by commas",
    )
    parser.add_argument(
        "--double-post-hint",
        action="store_true",
        help="add an uncertain hint when an extra row repeats another row's amount and date",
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
        "--decimal-separator-a",
        choices=(".", ","),
        default=None,
        help="force the decimal separator for the first ledger only",
    )
    parser.add_argument(
        "--decimal-separator-b",
        choices=(".", ","),
        default=None,
        help="force the decimal separator for the second ledger only",
    )
    parser.add_argument(
        "--thousands-separator-a",
        default=None,
        help="force the thousands separator for the first ledger only",
    )
    parser.add_argument(
        "--thousands-separator-b",
        default=None,
        help="force the thousands separator for the second ledger only",
    )
    parser.add_argument(
        "--delimiter",
        default=None,
        help="force the CSV delimiter for both files (comma, semicolon, tab, pipe)",
    )
    parser.add_argument(
        "--config-file",
        default=None,
        help="read settings from a JSON file; flags given on the command line win",
    )
    parser.add_argument(
        "--write-config",
        default=None,
        help="write the settings this run used to a JSON file, for the next run",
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
        "--materiality",
        action="store_true",
        help=(
            "add a summary by reason code: how many findings and, for the codes "
            "that carry money, the total of their absolute amounts"
        ),
    )
    parser.add_argument(
        "--ignore-memory-guard",
        action="store_true",
        help=(
            "run even when the pair is larger than this machine can be expected "
            "to hold; the estimate is printed when it refuses"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version="ledgerdiff %s" % __version__,
    )
    return parser


SETTINGS_SCHEMA_VERSION = 1

# Every option that can change what the tool reads or what it decides is a
# setting, so a repeat run from the exported file reaches the same verdict.
# Each entry maps the setting name to the flags that set it and the attribute
# the parser stores it in.
CONFIG_OPTIONS = {
    "key": (("--key",), "key"),
    "amount": (("--amount",), "amount"),
    "date": (("--date",), "date"),
    "account_column": (("--account-column",), "account_column"),
    "compare": (("--compare",), "compare"),
    "compare_all": (("--compare-all",), "compare_all"),
    "tolerance": (("--tolerance",), "tolerance"),
    "rel_tolerance": (("--rel-tolerance",), "rel_tolerance"),
    "rel_cap": (("--rel-cap",), "rel_cap"),
    "tolerance_exclusive": (("--tolerance-exclusive",), "tolerance_exclusive"),
    "date_granularity": (("--date-granularity",), "date_granularity"),
    "date_order": (("--date-order",), "date_order"),
    "decimal_separator": (("--decimal-separator",), "decimal_separator"),
    "thousands_separator": (("--thousands-separator",), "thousands_separator"),
    "decimal_separator_a": (("--decimal-separator-a",), "decimal_separator_a"),
    "decimal_separator_b": (("--decimal-separator-b",), "decimal_separator_b"),
    "thousands_separator_a": (("--thousands-separator-a",), "thousands_separator_a"),
    "thousands_separator_b": (("--thousands-separator-b",), "thousands_separator_b"),
    "delimiter": (("--delimiter",), "delimiter"),
    "encoding": (("--encoding",), "encoding"),
    "balance_check": (("--no-balance-check", "--balance-check"), "balance_check"),
    "double_post_hint": (("--double-post-hint",), "double_post_hint"),
    "max_findings": (("--max-findings",), "max_findings"),
    "max_bytes": (("--max-bytes",), "max_bytes"),
    "max_rows": (("--max-rows",), "max_rows"),
}


def _provided_flags(argv: Sequence[str]) -> set:
    """Option names the user typed, so a config file cannot override them."""

    provided = set()
    for token in argv:
        if token.startswith("--"):
            provided.add(token.split("=", 1)[0])
    return provided


def _read_settings_file(path: Path) -> dict:
    """Read and validate a settings file, without applying it."""

    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as error:
        raise UsageError("--config-file %s: cannot be read (%s)" % (path, error.strerror))
    try:
        settings = json.loads(raw)
    except ValueError as error:
        raise UsageError("--config-file %s: not valid JSON (%s)" % (path, error))
    if not isinstance(settings, dict):
        raise UsageError("--config-file %s: the top level must be an object" % path)
    settings = dict(settings)
    version = settings.pop("schema_version", SETTINGS_SCHEMA_VERSION)
    if isinstance(version, bool) or not isinstance(version, int):
        raise UsageError("--config-file %s: schema_version must be a whole number" % path)
    if version != SETTINGS_SCHEMA_VERSION:
        raise UsageError(
            "--config-file %s: schema_version %d was written by a different version of this "
            "tool; this build reads version %d and will not guess what an older file meant"
            % (path, version, SETTINGS_SCHEMA_VERSION)
        )
    unknown = sorted(set(settings) - set(CONFIG_OPTIONS))
    if unknown:
        raise UsageError(
            "--config-file %s: unknown setting(s): %s; known settings: %s"
            % (path, ", ".join(unknown), ", ".join(sorted(CONFIG_OPTIONS)))
        )
    return settings


def _apply_settings(args: argparse.Namespace, settings: dict, provided: set) -> None:
    """Fill unset options from validated settings."""

    for name, value in settings.items():
        if name == "schema_version":
            continue
        flags, destination = CONFIG_OPTIONS[name]
        if any(flag in provided for flag in flags):
            continue
        if isinstance(value, (list, tuple)):
            if not all(isinstance(item, str) for item in value):
                raise UsageError("%r must be a list of strings" % name)
            value = ",".join(value)
        if value is None:
            setattr(args, destination, None)
            continue
        if isinstance(value, bool):
            setattr(args, destination, value)
            continue
        if not isinstance(value, (str, int, float)):
            raise UsageError("%r must be a string, number or true/false" % name)
        if destination in ("max_findings", "max_bytes", "max_rows"):
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise UsageError("%r must be a whole number" % name)
            setattr(args, destination, value)
            continue
        setattr(args, destination, str(value))


def _apply_config_file(args: argparse.Namespace, argv: Sequence[str]) -> None:
    """Fill unset options from a JSON settings file."""

    if not args.config_file:
        return
    settings = _read_settings_file(Path(args.config_file))
    _apply_settings(args, settings, _provided_flags(argv))


def _config_snapshot(args: argparse.Namespace) -> dict:
    """The settings a repeat run needs, in the shape --config-file reads."""

    snapshot = {"schema_version": SETTINGS_SCHEMA_VERSION}
    for name, (_flags, destination) in CONFIG_OPTIONS.items():
        value = getattr(args, destination)
        if name in ("key", "compare") and isinstance(value, str):
            value = [part.strip() for part in value.split(",") if part.strip()]
        snapshot[name] = value
    return snapshot


def _effective(args: argparse.Namespace) -> dict:
    """What the run would actually do with these options."""

    config = _config_from_args(args)
    effective = dict(vars(config))
    effective.update(
        {
            "encoding": args.encoding,
            "delimiter": args.delimiter,
            "max_findings": args.max_findings,
            "max_bytes": args.max_bytes,
            "max_rows": args.max_rows,
        }
    )
    return effective


def _unreproducible(args: argparse.Namespace, settings: dict) -> List[str]:
    """Settings a repeat run from this file would read differently.

    The comparison is on the effective configuration, not on the file's text: a
    value the parser would coerce, ignore or reject is a setting that does not
    survive the round trip, even though it is written down.
    """

    try:
        original = _effective(args)
    except UsageError:
        return []
    replayed = build_parser().parse_args(["a.csv", "b.csv"])
    try:
        _apply_settings(replayed, dict(settings), provided=set())
        again = _effective(replayed)
    except UsageError:
        return sorted(name for name in settings if name != "schema_version")
    return sorted(name for name in original if original[name] != again.get(name))


def _write_settings(path: Path, args: argparse.Namespace) -> None:
    """Write the settings a repeat run needs, or refuse to write a lossy file."""

    settings = _config_snapshot(args)
    lossy = _unreproducible(args, settings)
    if lossy:
        raise OutputError(
            "--write-config %s: this configuration cannot be written so that a repeat run "
            "reproduces it; these settings would change: %s" % (path, ", ".join(lossy))
        )
    try:
        path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        raise OutputError("--write-config %s: %s" % (path, error))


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
        balance_check=args.balance_check,
        compare_all=args.compare_all,
        double_post_hint=args.double_post_hint,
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


def _write(text: str, flush: bool = True) -> None:
    """Write the report, turning any failure into an output status."""

    try:
        sys.stdout.write(text)
        if flush:
            sys.stdout.flush()
    except (BrokenPipeError, OSError) as error:
        raise OutputError(str(error))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    spool = None
    status = None
    try:
        _apply_config_file(args, raw_argv)
        config = _config_from_args(args)
        if args.max_findings < 0:
            raise UsageError("--max-findings cannot be negative")
        if args.max_bytes <= 0 or args.max_rows <= 0:
            raise UsageError("--max-bytes and --max-rows must be positive")
        delimiter = _delimiter_option(args.delimiter)
        decimal_a = args.decimal_separator_a or args.decimal_separator
        decimal_b = args.decimal_separator_b or args.decimal_separator
        thousands_a = (
            args.thousands_separator_a
            if args.thousands_separator_a is not None
            else args.thousands_separator
        )
        thousands_b = (
            args.thousands_separator_b
            if args.thousands_separator_b is not None
            else args.thousands_separator
        )
        left_path = Path(args.left)
        right_path = Path(args.right)
        left_is_dir = left_path.is_dir()
        right_is_dir = right_path.is_dir()
        if left_is_dir != right_is_dir:
            raise UsageError(
                "compare two files or two directories, not one of each"
            )
        # One plan, decided once: the memory guard estimates for it, the reader
        # executes it, and the report says which one it was. Asking for
        # --explain-key with an account column skips the partition and reads both
        # files whole, so that run is planned as a whole-file read.
        if left_is_dir:
            mode = "directory, one file per account"
        elif config.account_column and args.explain_key is None:
            mode = "account partition, one account at a time"
        else:
            mode = "whole file"
        will_partition = mode.startswith("account partition")
        if left_is_dir and args.account_column:
            raise UsageError(
                "in directory mode each file is one account; --account-column is for single files"
            )
        # One pass per file for the bytes, the rows and the cells: the guard
        # measures what the reader will read, with one filter for both modes.
        total_bytes, total_rows, total_cells = budget.measure_with_cells(
            (args.left, args.right), args.max_bytes
        )
        # The partitioned path holds one account's part, so its cell term is
        # charged on the largest part rather than on the whole file.
        # The partitioned path holds one account's part, so its cell and byte
        # terms are charged on the largest part rather than on the whole file.
        largest_cells, largest_bytes = (
            budget.largest_account_part(
                (args.left, args.right),
                config.account_column,
                delimiter=delimiter,
                encoding=args.encoding,
            )
            if will_partition
            else (None, None)
        )
        refusal = budget.check(
            total_bytes,
            total_rows,
            will_partition,
            budget.available_bytes(),
            allow=args.ignore_memory_guard,
            total_cells=total_cells,
            largest_cells=largest_cells,
            largest_bytes=largest_bytes,
        )
        if refusal is not None:
            raise InputError(refusal)
        # Findings and decisions are written out as the run makes them, so the
        # report is read back from disk instead of being held in memory. The
        # directory is thrown away when the run ends, however it ends. A
        # machine with no writable temporary directory still gets its report:
        # the run falls back to holding them in memory, which is slower and
        # heavier but never wrong.
        try:
            spool = Spool()
        except OSError:
            # No scratch file, so the run will hold the findings and decisions
            # the spool would have written. The estimate that admitted it
            # describes the spooled run, so the in-memory path is estimated on
            # its own fit before it is allowed to start: the path that will run
            # is the path that has to fit.
            refusal = budget.check_without_spool(
                total_bytes,
                total_rows,
                will_partition,
                budget.available_bytes(),
                allow=args.ignore_memory_guard,
                total_cells=total_cells,
                largest_cells=largest_cells,
                largest_bytes=largest_bytes,
            )
            if refusal is not None:
                raise InputError(refusal)
            spool = None
        # The check that admits the path that actually runs: the spooled fit
        # when there is a scratch file, the in-memory fit when there is not.
        recheck = budget.check if spool is not None else budget.check_without_spool
        if left_is_dir:
            left = prepare_directory(
                args.left,
                "a",
                config,
                decimal_separator=decimal_a,
                thousands_separator=thousands_a,
                delimiter=delimiter,
                encoding=args.encoding,
                max_bytes=args.max_bytes,
                max_rows=args.max_rows,
            )
            right = prepare_directory(
                args.right,
                "b",
                config,
                decimal_separator=decimal_b,
                thousands_separator=thousands_b,
                delimiter=delimiter,
                encoding=args.encoding,
                max_bytes=args.max_bytes,
                max_rows=args.max_rows,
            )
            result = match(left, right, config, spool=spool)
        else:
            partitioned = None
            if config.account_column and args.explain_key is None:
                try:
                    partitioned = match_by_account(
                        args.left,
                        args.right,
                        config,
                        spool=spool,
                        read_options={
                            "delimiter": delimiter,
                            "encoding": args.encoding,
                            "max_bytes": args.max_bytes,
                            "max_rows": args.max_rows,
                        },
                        decimal_a=decimal_a,
                        thousands_a=thousands_a,
                        decimal_b=decimal_b,
                        thousands_b=thousands_b,
                    )
                except PartitionNotPossible:
                    partitioned = None
                    # The report says which plan ran, so the plan that ran is
                    # what it must say.
                    mode = "whole file, after the account split was not possible"
                    # The plan has just changed from one account at a time to
                    # both files whole, which needs more memory than the plan
                    # that was checked. The path that will run is the one that
                    # has to fit.
                    refusal = recheck(
                        total_bytes,
                        total_rows,
                        False,
                        budget.available_bytes(),
                        allow=args.ignore_memory_guard,
                        total_cells=total_cells,
                        largest_cells=None,
                        largest_bytes=None,
                    )
                    if refusal is not None:
                        raise InputError(refusal)
            if partitioned is not None:
                result, facts_left, facts_right = partitioned
                left = SideView.from_facts(facts_left)
                right = SideView.from_facts(facts_right)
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
                    decimal_separator=decimal_a,
                    thousands_separator=thousands_a,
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
                    decimal_separator=decimal_b,
                    thousands_separator=thousands_b,
                )
                result = match(left, right, config, spool=spool)
        if args.explain_key is not None:
            # The decisions are the ones this run already made: the pairing, the
            # rows and the cost of each pair were written with them, so nothing
            # is reconciled a second time and nothing is held twice.
            lines = explain_decision(result, args.explain_key, config)
            if not lines:
                sys.stderr.write(
                    "ledgerdiff: key %r was not found in either file\n"
                    % escape_text(args.explain_key)
                )
                return EXIT_INPUT
            _write("\n".join(escape_text(line) for line in lines) + "\n")
            return EXIT_OK
        if args.write_config:
            _write_settings(Path(args.write_config), args)
        if args.format == "json":
            for piece in iter_json(
                result, config, left, right, mode=mode, materiality=args.materiality
            ):
                _write(piece, flush=False)
            _write("\n")
        else:
            _write(
                render_text(
                    result,
                    config,
                    left,
                    right,
                    max_findings=args.max_findings,
                    show_notes=not args.no_notes,
                    mode=mode,
                    materiality=args.materiality,
                )
                + "\n"
            )
        status = exit_code_for(result)
    except MemoryError:
        _silence_stdout()
        sys.stderr.write(
            "ledgerdiff: this pair did not fit in the memory this machine has; "
            "nothing was reported rather than a partial report. Compare a smaller "
            "pair, or free memory and run it again. --ignore-memory-guard runs a "
            "pair the estimate would have refused, but it cannot make the memory "
            "appear\n"
        )
        return EXIT_INPUT
    except UsageError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error.message)
        return EXIT_USAGE
    except InputError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error.message)
        return EXIT_INPUT
    except SpoolError as error:
        _silence_stdout()
        sys.stderr.write("ledgerdiff: %s\n" % error)
        return EXIT_OUTPUT
    except OutputError as error:
        _silence_stdout()
        sys.stderr.write("ledgerdiff: the output could not be written (%s)\n" % error)
        return EXIT_OUTPUT
    except OSError as error:
        sys.stderr.write("ledgerdiff: %s\n" % error)
        return EXIT_INPUT
    finally:
        if spool is not None:
            spool.close()

    return status


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
