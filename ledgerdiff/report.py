"""Rendering the reconciliation result as text or JSON."""

from __future__ import annotations

import json
import unicodedata
from typing import Dict, List, Sequence

from . import __version__
from .matching import Finding, MatchConfig, MatchResult, Prepared
from .model import format_decimal
from .status import exit_code_for


def _repair_summary(prepared: Prepared) -> str:
    counts = prepared.table.repair_counts()
    if not counts:
        return "none"
    return ", ".join("%s x%d" % (code, count) for code, count in sorted(counts.items()))


def _file_lines(prepared: Prepared, label: str) -> List[str]:
    if prepared.parts:
        total_rows = sum(len(part.table.rows) for part in prepared.parts)
        lines = [
            "  %s: %s, %d account file(s), %d rows in total"
            % (label, _safe(prepared.source or prepared.table.path), len(prepared.parts), total_rows)
        ]
        for part in prepared.parts[:10]:
            name = _safe(part.table.path.rsplit("/", 1)[-1])
            counts = part.table.repair_counts()
            line = "    %-28s rows: %d" % (name, len(part.table.rows))
            if counts:
                line += "  repairs: " + ", ".join(
                    "%s x%d" % (code, count) for code, count in sorted(counts.items())
                )
            lines.append(line)
        if len(prepared.parts) > 10:
            lines.append("    ... %d more file(s)" % (len(prepared.parts) - 10))
        return lines
    table = prepared.table
    lines = [
        "  %s: %s" % (label, _safe(table.path)),
        "    rows: %d" % len(table.rows),
        "    delimiter: %r, encoding: %s" % (table.delimiter, table.encoding),
        "    numbers: %s" % _safe(prepared.number_format.describe()),
        "    dates: %s order%s"
        % (
            prepared.date_order.order,
            "" if prepared.date_order.confident else " (no decisive evidence, day first assumed)",
        ),
        "    repairs: %s" % _repair_summary(prepared),
    ]
    return lines


def _safe(text: str) -> str:
    """Keep control characters from reaching a terminal."""

    out = []
    for char in text:
        if char in "\n\t":
            out.append(" ")
        elif ord(char) < 32 or ord(char) == 127:
            out.append("\\x%02x" % ord(char))
        elif unicodedata.category(char) in ("Cf", "Co", "Cs"):
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    return "".join(out)


def escape_text(text: str) -> str:
    """Public form of the report escaping, for any line printed to a terminal."""

    return _safe(text)


def _where(finding: Finding) -> str:
    parts = []
    if finding.line_a is not None:
        parts.append("a line %d" % finding.line_a)
    if finding.line_b is not None:
        parts.append("b line %d" % finding.line_b)
    return " ".join(parts)


def _detail_text(finding: Finding) -> str:
    if not finding.detail:
        return ""
    preferred = [
        "account",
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
    pieces = []
    for key in preferred:
        if key in finding.detail:
            pieces.append("%s=%s" % (key, _safe(str(finding.detail[key]))))
    for key, value in finding.detail.items():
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
    left: Prepared,
    right: Prepared,
    max_findings: int = 200,
    show_notes: bool = True,
) -> str:
    differences = result.differences
    notes = result.notes
    lines: List[str] = []
    lines.append("ledgerdiff %s" % __version__)
    lines.append(
        "comparing %s with %s"
        % (
            _safe(left.source or left.table.path),
            _safe(right.source or right.table.path),
        )
    )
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


def render_json(
    result: MatchResult,
    config: MatchConfig,
    left: Prepared,
    right: Prepared,
) -> str:
    differences = result.differences
    payload = {
        "tool": "ledgerdiff",
        "version": __version__,
        "config": {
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
        },
        "files": {
            "a": {
                "path": left.source or left.table.path,
                "rows": sum(len(part.table.rows) for part in left.parts)
                if left.parts
                else len(left.table.rows),
                "delimiter": left.table.delimiter,
                "encoding": left.table.encoding,
                "number_format": {
                    "decimal_separator": left.number_format.decimal_separator,
                    "thousands_separator": left.number_format.thousands_separator,
                },
                "date_order": left.date_order.order,
                "date_order_confident": left.date_order.confident,
                "repairs": left.table.repair_counts(),
                "parts": [
                    {
                        "path": part.table.path,
                        "rows": len(part.table.rows),
                        "repairs": part.table.repair_counts(),
                    }
                    for part in left.parts
                ],
            },
            "b": {
                "path": right.source or right.table.path,
                "rows": sum(len(part.table.rows) for part in right.parts)
                if right.parts
                else len(right.table.rows),
                "delimiter": right.table.delimiter,
                "encoding": right.table.encoding,
                "number_format": {
                    "decimal_separator": right.number_format.decimal_separator,
                    "thousands_separator": right.number_format.thousands_separator,
                },
                "date_order": right.date_order.order,
                "date_order_confident": right.date_order.confident,
                "repairs": right.table.repair_counts(),
                "parts": [
                    {
                        "path": part.table.path,
                        "rows": len(part.table.rows),
                        "repairs": part.table.repair_counts(),
                    }
                    for part in right.parts
                ],
            },
        },
        "summary": {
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
        "differences": [_finding_dict(finding) for finding in differences],
        "notes": [_finding_dict(finding) for finding in result.notes],
        "decisions": [_decision_dict(decision) for decision in result.decisions],
        "bad_rows": [_row_dict(record) for record in result.bad_rows],
    }
    return json.dumps(payload, indent=2, sort_keys=False)
