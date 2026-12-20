"""Rendering the reconciliation result as text or JSON."""

from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from . import __version__
from .matching import Finding, MatchConfig, MatchResult, Prepared
from .materiality import summarize
from .model import escape_text, format_decimal
from .status import exit_code_for


@dataclass
class SideView:
    """What the report needs to know about one input file.

    The whole-file path builds this from the parsed table. The account
    partition builds it from what its streaming pass counted, because by then
    the records are gone. Both then render the same lines, which is what makes
    the two paths comparable line for line.
    """

    path: str
    rows: int
    delimiter: str
    encoding: str
    decimal_separator: Optional[str]
    thousands_separator: Optional[str]
    numbers_text: str
    date_order: str
    date_order_confident: bool
    repairs: Dict[str, int] = field(default_factory=dict)
    parts: List[Dict[str, object]] = field(default_factory=list)

    @classmethod
    def from_prepared(cls, prepared: Prepared) -> "SideView":
        parts = [
            {
                "path": part.table.path,
                "rows": len(part.table.rows),
                "repairs": part.table.repair_counts(),
            }
            for part in prepared.parts
        ]
        rows = sum(part["rows"] for part in parts) if parts else len(prepared.table.rows)
        return cls(
            path=prepared.source or prepared.table.path,
            rows=rows,
            delimiter=prepared.table.delimiter,
            encoding=prepared.table.encoding,
            decimal_separator=prepared.number_format.decimal_separator,
            thousands_separator=prepared.number_format.thousands_separator,
            numbers_text=prepared.number_format.describe(),
            date_order=prepared.date_order.order,
            date_order_confident=prepared.date_order.confident,
            repairs=prepared.table.repair_counts(),
            parts=parts,
        )

    @classmethod
    def from_facts(cls, facts) -> "SideView":
        return cls(
            path=facts.path,
            rows=facts.rows,
            delimiter=facts.delimiter,
            encoding=facts.encoding,
            decimal_separator=facts.number_format.decimal_separator,
            thousands_separator=facts.number_format.thousands_separator,
            numbers_text=facts.number_format.describe(),
            date_order=facts.date_order.order,
            date_order_confident=facts.date_order.confident,
            repairs=dict(facts.repairs),
        )

    def as_json(self) -> Dict[str, object]:
        return {
            "path": self.path,
            "rows": self.rows,
            "delimiter": self.delimiter,
            "encoding": self.encoding,
            "number_format": {
                "decimal_separator": self.decimal_separator,
                "thousands_separator": self.thousands_separator,
            },
            "date_order": self.date_order,
            "date_order_confident": self.date_order_confident,
            "repairs": dict(self.repairs),
            "parts": [dict(part) for part in self.parts],
        }


def _view(side) -> SideView:
    """Accept either a parsed side or an already built view."""

    return side if isinstance(side, SideView) else SideView.from_prepared(side)


def _repair_summary(view: SideView) -> str:
    if not view.repairs:
        return "none"
    return ", ".join(
        "%s x%d" % (code, count) for code, count in sorted(view.repairs.items())
    )


def _file_lines(view: SideView, label: str) -> List[str]:
    if view.parts:
        lines = [
            "  %s: %s, %d account file(s), %d rows in total"
            % (label, _safe(view.path), len(view.parts), view.rows)
        ]
        for part in view.parts[:10]:
            name = _safe(str(part["path"]).rsplit("/", 1)[-1])
            line = "    %-28s rows: %d" % (name, part["rows"])
            if part["repairs"]:
                line += "  repairs: " + ", ".join(
                    "%s x%d" % (code, count)
                    for code, count in sorted(part["repairs"].items())
                )
            lines.append(line)
        if len(view.parts) > 10:
            lines.append("    ... %d more file(s)" % (len(view.parts) - 10))
        return lines
    lines = [
        "  %s: %s" % (label, _safe(view.path)),
        "    rows: %d" % view.rows,
        "    delimiter: %r, encoding: %s" % (view.delimiter, view.encoding),
        "    numbers: %s" % _safe(view.numbers_text),
        "    dates: %s order%s"
        % (
            view.date_order,
            "" if view.date_order_confident else " (no decisive evidence, day first assumed)",
        ),
        "    repairs: %s" % _repair_summary(view),
    ]
    return lines


def _safe(text: str) -> str:
    """Keep control characters from reaching a terminal."""

    return escape_text(text)


def _where(finding: Finding) -> str:
    parts = []
    if finding.line_a is not None:
        parts.append("a line %d" % finding.line_a)
    if finding.line_b is not None:
        parts.append("b line %d" % finding.line_b)
    return " ".join(parts)


def _detail_text(finding: Finding) -> str:
    """The facts behind one finding, without an empty account field.

    An account level finding carries the account it is about; a finding that has
    no account used to print `account=` with nothing after it, which reads like
    a missing value rather than a finding that does not concern an account.
    """

    if not finding.detail:
        return ""
    detail = dict(finding.detail)
    label = detail.pop("account_label", None)
    account = detail.pop("account", None)
    pieces = []
    if account:
        pieces.append("account=%s" % _safe(str(label or account)))
    preferred = [
        "sum_a",
        "sum_b",
        "rows_a",
        "rows_b",
        "amount_a",
        "amount_b",
        "amount",
        "delta",
        "tolerance",
        "date_a",
        "date_b",
        "date",
        "count",
        "count_a",
        "count_b",
        "column",
        "value_a",
        "value_b",
        "lines",
    ]
    for key in preferred:
        if key in detail:
            pieces.append("%s=%s" % (key, _safe(str(detail[key]))))
    for key, value in detail.items():
        if key in preferred or key in ("line", "line_a", "line_b", "side"):
            continue
        pieces.append("%s=%s" % (key, _safe(str(value))))
    return " ".join(pieces)


def _finding_lines(findings: Sequence[Finding], marker: str, indent: str = "  ") -> List[str]:
    lines = []
    for index, finding in enumerate(findings, start=1):
        where = _where(finding)
        detail = _detail_text(finding)
        head = "%s%2d. %-26s key=%s" % (indent, index, finding.code, _safe(finding.key) or "<none>")
        if finding.decision_id:
            head += "  decision=%s" % finding.decision_id
        elif finding.decision_ids:
            head += "  decisions=%s" % ",".join(finding.decision_ids)
        if where:
            head += "  (%s)" % where
        lines.append(head)
        lines.append("%s    %s" % (indent, _safe(finding.message)))
        if detail:
            lines.append("%s    %s" % (indent, detail))
    return lines


def _decision_lines(decision, pair_limit: int = 4) -> List[str]:
    """One decision as the report states it: its pairs, its identical count, its leftovers."""

    head = "  %s  " % decision.decision_id
    if decision.account is not None:
        head += "account=%s  " % (_safe(decision.account) or "<none>")
    if len(decision.key_parts) > 1:
        head += "key=%s parts=%s" % (
            _safe(decision.key_text) or "<none>",
            "(" + ", ".join(repr(_safe(part)) for part in decision.key_parts) + ")",
        )
    else:
        head += "key=%s" % (_safe(decision.key_text) or "<none>")
    if decision.account_missing:
        head += "  account present on one side only"
    head += "  paired=%d identical=%d only_in_a=%d only_in_b=%d" % (
        decision.matched,
        decision.identical_pairs,
        len(decision.left_only),
        len(decision.right_only),
    )
    lines = [head]
    for index, (left_record, right_record) in enumerate(decision.pairs):
        if index >= pair_limit:
            lines.append(
                "    ... %d more pair(s)" % (len(decision.pairs) - pair_limit)
            )
            break
        marker = "  identical" if index < decision.identical_pairs else ""
        lines.append(
            "    a line %-4d <-> b line %-4d%s" % (left_record.line, right_record.line, marker)
        )
    for record in decision.left_only[:pair_limit]:
        lines.append("    a line %-4d only in a" % record.line)
    if len(decision.left_only) > pair_limit:
        lines.append(
            "    ... %d more row(s) only in a" % (len(decision.left_only) - pair_limit)
        )
    for record in decision.right_only[:pair_limit]:
        lines.append("    b line %-4d only in b" % record.line)
    if len(decision.right_only) > pair_limit:
        lines.append(
            "    ... %d more row(s) only in b" % (len(decision.right_only) - pair_limit)
        )
    return lines


def render_text(
    result: MatchResult,
    config: MatchConfig,
    left,
    right,
    max_findings: int = 200,
    show_notes: bool = True,
    mode: str = "",
    materiality: bool = False,
) -> str:
    left = _view(left)
    right = _view(right)
    differences = result.differences
    notes = result.notes
    lines: List[str] = []
    lines.append("ledgerdiff %s" % __version__)
    lines.append(
        "comparing %s with %s"
        % (
            _safe(left.path),
            _safe(right.path),
        )
    )
    if mode:
        # The mode is the plan the run was executed under: the same one the
        # memory guard estimated and the reader followed.
        lines.append("mode: %s" % mode)
    if config.account_column:
        lines.append("account column: %s" % _safe(config.account_column))
    lines.append(
        "key: %s, amount: %s, date: %s"
        % (
            _safe(", ".join(config.key_columns)),
            _safe(config.amount_column),
            _safe(config.date_column),
        )
    )
    lines.append("tolerance: %s" % config.tolerance.describe())
    lines.append("date comparison: %s granularity" % config.date_granularity)
    lines.append(
        "compared columns: %s"
        % (
            _safe(", ".join(result.compared_columns))
            if result.compared_columns
            else "none beyond key, amount and date"
        )
    )
    lines.append(
        "not compared: %s"
        % (
            _safe(", ".join(result.ignored_columns))
            if result.ignored_columns
            else "none"
        )
    )
    lines.append("")
    lines.append("Files")
    lines.extend(_file_lines(left, "a"))
    lines.extend(_file_lines(right, "b"))
    lines.append("")
    lines.append("Differences: %d" % len(differences))
    shown = differences[:max_findings]
    lines.extend(_finding_lines(shown, "!"))
    if len(differences) > len(shown):
        lines.append("  ... %d more difference(s) not shown" % (len(differences) - len(shown)))
    if show_notes:
        lines.append("")
        lines.append("Notes: %d" % len(notes))
        shown_notes = notes[:max_findings]
        lines.extend(_finding_lines(shown_notes, "-"))
        if len(notes) > len(shown_notes):
            lines.append("  ... %d more note(s) not shown" % (len(notes) - len(shown_notes)))
    lines.append("")
    lines.append("Decisions: %d" % len(result.decisions))
    shown_decisions = result.decisions[:max_findings]
    for decision in shown_decisions:
        lines.extend(_decision_lines(decision))
    if len(result.decisions) > len(shown_decisions):
        lines.append(
            "  ... %d more decision(s) not shown"
            % (len(result.decisions) - len(shown_decisions))
        )
    if materiality:
        # Off by default, so the report a reader already parses does not change
        # shape. The block covers the findings this report shows: with
        # --no-notes the notes are hidden above, so they are not summed here.
        lines.append("")
        # The block covers every finding in the run, including the ones this
        # report hides, and says so: a truncated report and its JSON twin must
        # summarize the same thing.
        lines.extend(summarize(itertools.chain(differences, notes)).lines())
    exit_code = exit_code_for(result)
    lines.append("")
    lines.append(
        "Summary: %d row(s) matched, %d difference(s), %d note(s), exit code %d"
        % (result.matched, len(differences), len(notes), exit_code)
    )
    return "\n".join(lines)


def _finding_dict(finding: Finding) -> Dict[str, object]:
    return {
        "code": finding.code,
        "key": finding.key,
        "line_a": finding.line_a,
        "line_b": finding.line_b,
        "decision_id": finding.decision_id,
        "decision_ids": list(finding.decision_ids),
        "message": finding.message,
        "detail": finding.detail,
    }


def _row_dict(record) -> Dict[str, object]:
    """One row as a reader can trace it: which file, which line, which account."""

    if isinstance(record, dict):
        # A row read back from the spool already is this dictionary.
        return dict(record)
    return {
        "side": record.side,
        "account": record.account or "",
        "key": record.key_text,
        "file": record.source or "",
        "line": record.line,
        "amount": format_decimal(record.amount),
        "date": record.moment.describe() if record.moment else "",
        "problems": list(record.problems),
    }


def _decision_dict(decision) -> Dict[str, object]:
    """One key group as the reconciliation decided it."""

    identical = 0
    pairs = []
    for left_record, right_record in decision.pairs:
        same = identical < decision.identical_pairs
        if same:
            identical += 1
        pairs.append(
            {
                "identical": same,
                "a": _row_dict(left_record),
                "b": _row_dict(right_record),
            }
        )
    return {
        "decision_id": decision.decision_id,
        "account": decision.account or "",
        "key": decision.key_text,
        "key_parts": list(decision.key_parts),
        "account_missing_on_one_side": decision.account_missing,
        "matched": decision.matched,
        "identical_pairs": decision.identical_pairs,
        "pairs": pairs,
        "only_in_a": [_row_dict(record) for record in decision.left_only],
        "only_in_b": [_row_dict(record) for record in decision.right_only],
        "notes": [
            {"code": code, "message": message} for code, message in decision.notes
        ],
    }


class _Stream:
    """Items the report emits one at a time instead of holding them all."""

    __slots__ = ("items",)

    def __init__(self, items) -> None:
        self.items = items


def _emit(value, level: int):
    """Yield one value the way ``json.dumps(indent=2)`` writes it.

    The report is emitted here rather than dumped from one object because the
    object would hold every finding and every decision at once, which is the
    memory this build exists to stop spending. The output is byte for byte
    what the dump produced: same indentation, same key order, same escaping.
    """

    if isinstance(value, (list, tuple)):
        value = _Stream(value)
    if isinstance(value, _Stream):
        items = iter(value.items)
        marker = object()
        first = next(items, marker)
        if first is marker:
            yield "[]"
            return
        yield "[\n"
        for position, item in enumerate(_chain(first, items)):
            if position:
                yield ",\n"
            yield "  " * (level + 1)
            for piece in _emit(item, level + 1):
                yield piece
        yield "\n" + "  " * level + "]"
        return
    if isinstance(value, dict):
        if not value:
            yield "{}"
            return
        yield "{\n"
        for position, (key, item) in enumerate(value.items()):
            if position:
                yield ",\n"
            yield "  " * (level + 1)
            yield json.dumps(key)
            yield ": "
            for piece in _emit(item, level + 1):
                yield piece
        yield "\n" + "  " * level + "}"
        return
    yield json.dumps(value)


def _chain(first, rest):
    yield first
    for item in rest:
        yield item


def iter_json(
    result: MatchResult,
    config: MatchConfig,
    left,
    right,
    mode: str = "",
    chunk_size: int = 65536,
    materiality: bool = False,
):
    """The JSON report, in pieces, so a caller can write it as it is made."""

    left = _view(left)
    right = _view(right)
    differences = result.differences
    head = [
        ("tool", "ledgerdiff"),
        ("version", __version__),
        (
            "config",
            {
                "key": list(config.key_columns),
                "amount": config.amount_column,
                "date": config.date_column,
                "compare": list(config.compare_columns),
                "tolerance": {
                    "absolute": str(config.tolerance.absolute),
                    "relative_percent": None
                    if config.tolerance.relative_percent is None
                    else str(config.tolerance.relative_percent),
                    "relative_cap": None
                    if config.tolerance.relative_cap is None
                    else str(config.tolerance.relative_cap),
                    "inclusive": config.tolerance.inclusive,
                },
                "date_granularity": config.date_granularity,
                "account_column": config.account_column or "",
                "mode": mode,
            },
        ),
        (
            "files",
            {
                "a": left.as_json(),
                "b": right.as_json(),
            },
        ),
        (
            "summary",
            {
                "matched": result.matched,
                "differences": len(differences),
                "notes": len(result.notes),
                "exit_code": exit_code_for(result),
                "codes": {
                    code: count
                    for code, count in result.stats.items()
                    if code not in ("paired", "identical_pairs")
                },
                "counters": {
                    code: count
                    for code, count in result.stats.items()
                    if code in ("paired", "identical_pairs")
                },
                "compared_columns": list(result.compared_columns),
                "ignored_columns": list(result.ignored_columns),
            },
        ),
    ]
    if materiality:
        # The key appears only when it is asked for, so a reader parsing the
        # default JSON sees exactly the object they saw before. It sits after
        # the configuration and before the files, so a reader of the first
        # screen of the report sees it.
        head.insert(
            3,
            (
                "materiality",
                summarize(itertools.chain(differences, result.notes)).as_json(),
            ),
        )
    # The four lists are what make a report large, so each one is written out
    # an item at a time instead of being built into a list first.
    streams = [
        ("differences", _Stream(_finding_dict(finding) for finding in differences)),
        ("notes", _Stream(_finding_dict(finding) for finding in result.notes)),
        ("decisions", _Stream(_decision_dict(decision) for decision in result.decisions)),
        ("bad_rows", _Stream(_row_dict(record) for record in result.bad_rows)),
    ]

    yield "{\n"
    for key, value in head:
        yield "  %s: " % json.dumps(key)
        yield from _pieces(value, 1, chunk_size)
        yield ",\n"
    for position, (key, value) in enumerate(streams):
        yield "  %s: " % json.dumps(key)
        yield from _pieces(value, 1, chunk_size)
        yield ",\n" if position < len(streams) - 1 else "\n"
    yield "}"


def _pieces(value, level: int, chunk_size: int):
    """One value as text, in chunks of about ``chunk_size`` characters."""

    buffer: List[str] = []
    size = 0
    for piece in _emit(value, level):
        buffer.append(piece)
        size += len(piece)
        if size >= chunk_size:
            yield "".join(buffer)
            buffer = []
            size = 0
    if buffer:
        yield "".join(buffer)


def render_json(
    result: MatchResult,
    config: MatchConfig,
    left,
    right,
    mode: str = "",
    materiality: bool = False,
) -> str:
    return "".join(iter_json(result, config, left, right, mode, materiality=materiality))
