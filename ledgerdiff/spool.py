"""Findings and decisions kept on disk, in the order the run made them.

A reconciliation of two large ledgers used to hold every finding and every
decision in memory until the report was written, which is why the peak grew
with the number of distinct keys. Here each one is written out as it is made
and read back once, so the run holds one at a time. What stays in memory is
what the report itself is built from: the counters, the digest of each
decision, and the reader's own rows.

Nothing about the report changes. The lines written here are the same facts
the in-memory objects carry, and the byte-identity test compares the two.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple


def decision_digest(decision) -> str:
    """One digest over what a decision decides: its account and its key parts."""

    digest = hashlib.sha1()
    digest.update((decision.account or "").encode("utf-8"))
    digest.update(b"\x00")
    for part in decision.key_parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


def row_fingerprint(decision) -> str:
    """A digest over the rows a decision holds, in an order that is not discovery order."""

    rows = []
    for left_record, right_record in decision.pairs:
        rows.append("a%d:b%d" % (left_record.line, right_record.line))
    for record in decision.left_only:
        rows.append("a%d:" % record.line)
    for record in decision.right_only:
        rows.append("b%d:" % record.line)
    digest = hashlib.sha1("\n".join(sorted(rows)).encode("utf-8"))
    return digest.hexdigest()


def row_line(record) -> Dict[str, Any]:
    """One row as a reader can trace it: which file, which line, which account."""

    from .model import format_decimal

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


def decision_line(decision, pair_cost=None) -> Dict[str, Any]:
    """One key group, with the rows it holds already flattened to what the report prints.

    The cost of each pair is written with it when the run knows how to compute
    one, because it is the one thing an explanation prints that cannot be read
    back from the rendered rows.
    """

    identical = 0
    pairs = []
    for left_record, right_record in decision.pairs:
        same = identical < decision.identical_pairs
        if same:
            identical += 1
        pair = {
            "identical": same,
            "a": row_line(left_record),
            "b": row_line(right_record),
        }
        if pair_cost is not None:
            pair["cost"] = [str(part) for part in pair_cost(left_record, right_record)]
        pairs.append(pair)
    return {
        "digest": decision_digest(decision),
        "fingerprint": row_fingerprint(decision),
        "account": decision.account,
        "key": decision.key_text,
        "key_parts": list(decision.key_parts),
        "account_missing": decision.account_missing,
        "identical_pairs": decision.identical_pairs,
        "pairs": pairs,
        "only_in_a": [row_line(record) for record in decision.left_only],
        "only_in_b": [row_line(record) for record in decision.right_only],
        "notes": [{"code": code, "message": message} for code, message in decision.notes],
    }


def finding_line(finding) -> Dict[str, Any]:
    """One finding, with the decisions it comes from held as digests.

    An id is the shortest prefix of a digest that no other decision in the run
    shares, so how long it is is only known once every decision exists. The
    digest is what this line can hold now; the id is cut from it when the line
    is read back.
    """

    digests: Optional[List[str]] = None
    if finding.decision_ids:
        digests = [
            item if isinstance(item, str) else decision_digest(item)
            for item in finding.decision_ids
        ]
    return {
        "code": finding.code,
        "severity": finding.severity,
        "key": finding.key,
        "message": finding.message,
        "line_a": finding.line_a,
        "line_b": finding.line_b,
        "detail": dict(finding.detail or {}),
        "digests": digests,
    }


class SpoolError(Exception):
    """The run's own scratch file could not be written.

    Kept apart from an input error: a full disk or a temporary directory that
    cannot be created says nothing about the ledgers, and reporting it as an
    unreadable input would send the reader to the wrong file.
    """


class Spool:
    """A throwaway directory holding the run's findings and decisions."""

    def __init__(self) -> None:
        self.pair_cost = None
        self._tmp = tempfile.TemporaryDirectory(prefix="ledgerdiff-spool-")
        self.directory = Path(self._tmp.name)
        self._handles: Dict[str, Any] = {}

    def _handle(self, kind: str):
        handle = self._handles.get(kind)
        if handle is None:
            handle = (self.directory / ("%s.jsonl" % kind)).open("w", encoding="utf-8")
            self._handles[kind] = handle
        return handle

    def write(self, kind: str, line: Dict[str, Any]) -> None:
        try:
            handle = self._handle(kind)
            handle.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
            handle.write("\n")
        except OSError as error:
            raise self._failure(error)

    def _flush(self, kind: str) -> None:
        handle = self._handles.get(kind)
        if handle is None:
            return
        try:
            handle.flush()
        except OSError as error:
            raise self._failure(error)

    def read(self, kind: str) -> Iterator[Dict[str, Any]]:
        # What has been written is read back while the run is still writing,
        # so the buffer is emptied before the file is opened for reading.
        self._flush(kind)
        path = self.directory / ("%s.jsonl" % kind)
        if not path.exists():
            return
        try:
            with path.open("r", encoding="utf-8") as handle:
                for raw in handle:
                    if raw.strip():
                        yield json.loads(raw)
        except OSError as error:
            raise self._failure(error)

    def copy(self, kind: str, other: "Spool") -> None:
        """Append every line another spool holds for the same kind."""

        if other is self:
            return
        other._flush(kind)
        path = other.directory / ("%s.jsonl" % kind)
        if not path.exists():
            return
        try:
            handle = self._handle(kind)
            with path.open("r", encoding="utf-8") as source:
                for raw in source:
                    handle.write(raw)
        except OSError as error:
            raise self._failure(error)

    def _failure(self, error: OSError) -> "SpoolError":
        """The one message every scratch failure carries, whatever the operation."""

        return SpoolError(
            "the run's scratch file under %s could not be written (%s); the "
            "ledgers were not the problem. Free space there, point TMPDIR at a "
            "directory with room, or raise --max-bytes"
            % (self.directory, error.strerror or error)
        )

    def close(self) -> None:
        for handle in self._handles.values():
            try:
                handle.close()
            except OSError:  # pragma: no cover - a closed handle is already closed
                pass
        self._handles.clear()
        self._tmp.cleanup()

    def __enter__(self) -> "Spool":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


class _LightRow(dict):
    """A row read back from the spool.

    It is the dictionary the JSON report prints, with the attributes the text
    report reads on top, so both renderers take a row from here the way they
    take one from the reader.
    """

    @property
    def line(self) -> int:
        return self["line"]

    @property
    def side(self) -> str:
        return self["side"]

    @property
    def account(self):
        return self["account"] or None

    @property
    def key_text(self) -> str:
        return self["key"]

    @property
    def source(self) -> str:
        return self["file"]

    @property
    def problems(self):
        return self["problems"]

    @property
    def amount(self):
        """The amount as the report prints it, which is what this row holds."""

        text = self["amount"]
        return None if text == "" else text

    @property
    def moment(self):
        """The date as the report prints it, in the shape a reader calls describe()."""

        text = self["date"]
        if not text:
            return None
        return _PrintedDate(text)


class _PrintedDate:
    """A date already rendered, which a reader can ask to describe itself."""

    __slots__ = ("text",)

    def __init__(self, text: str) -> None:
        self.text = text

    def describe(self) -> str:
        return self.text


class _LightDecision:
    """A decision read back from the spool, carrying what the report prints."""

    __slots__ = (
        "account",
        "key_text",
        "key_parts",
        "account_missing",
        "identical_pairs",
        "decision_id",
        "pairs",
        "left_only",
        "right_only",
        "notes",
    )

    def __init__(self, data: Dict[str, Any], resolver) -> None:
        self.account = data["account"]
        self.key_text = data["key"]
        self.key_parts = tuple(data["key_parts"])
        self.account_missing = data["account_missing"]
        self.identical_pairs = data["identical_pairs"]
        self.decision_id = "" if resolver is None else resolver.id_for(data["digest"])
        self.pairs = []
        for pair in data["pairs"]:
            left, right = _LightRow(pair["a"]), _LightRow(pair["b"])
            if "cost" in pair:
                cost = tuple(Decimal(part) for part in pair["cost"])
                left.cost = cost
                right.cost = cost
            self.pairs.append((left, right))
        self.left_only = [_LightRow(row) for row in data["only_in_a"]]
        self.right_only = [_LightRow(row) for row in data["only_in_b"]]
        self.notes = [(note["code"], note["message"]) for note in data["notes"]]

    @property
    def matched(self) -> int:
        return len(self.pairs)


class _LightFinding:
    """A finding read back from the spool, with its ids cut from its digests."""

    __slots__ = (
        "code",
        "severity",
        "key",
        "message",
        "line_a",
        "line_b",
        "detail",
        "decision_id",
        "decision_ids",
    )

    def __init__(self, data: Dict[str, Any], ids: List[str]) -> None:
        self.code = data["code"]
        self.severity = data["severity"]
        self.key = data["key"]
        self.message = data["message"]
        self.line_a = data["line_a"]
        self.line_b = data["line_b"]
        self.detail = data["detail"]
        self.decision_ids = ids
        self.decision_id = ids[0] if len(ids) == 1 else ""


class IdResolver:
    """Turns a decision's digest into the id the report prints.

    The id is the shortest prefix of the digest that no other decision in the
    run shares. Two decisions that share a whole digest share an account and a
    key as well, and are told apart by a digest of the rows they hold.
    """

    __slots__ = ("width", "shared", "fingerprints")

    def __init__(self, width: int, shared: bool, fingerprints: Dict[str, str]) -> None:
        self.width = width
        self.shared = shared
        self.fingerprints = fingerprints

    def id_for(self, digest: str) -> str:
        identifier = "d" + digest[: self.width]
        if self.shared:
            # Two decisions share a whole digest. Every id in the run carries
            # the row digest that tells the two apart, so which of them is
            # which never depends on the order they were found in.
            identifier += "-" + self.fingerprints.get(digest, "")[:6]
        return identifier


class View:
    """A severity of a log, counted as it was written and read on demand."""

    __slots__ = ("log", "severity")

    def __init__(self, log: "Log", severity: str) -> None:
        self.log = log
        self.severity = severity

    def __len__(self) -> int:
        return self.log.counts.get(self.severity, 0)

    def __iter__(self):
        for finding in self.log:
            if finding.severity == self.severity:
                yield finding

    def __eq__(self, other) -> bool:
        """Equal to the same findings held as a list, so a caller can compare."""

        if isinstance(other, View):
            return list(self) == list(other)
        return list(self) == other

    def __repr__(self) -> str:
        return repr(list(self))

    def __getitem__(self, index):
        if isinstance(index, slice):
            wanted = []
            if index.stop is not None and index.stop <= 0:
                return wanted
            for position, finding in enumerate(self):
                if index.stop is not None and position >= index.stop:
                    break
                if position >= (index.start or 0):
                    wanted.append(finding)
            return wanted
        for position, finding in enumerate(self):
            if position == index:
                return finding
        raise IndexError(index)


class Log:
    """The findings or the decisions of one run, in the order they were made."""

    def __init__(self, kind: str, spool: Optional[Spool] = None) -> None:
        self.kind = kind
        self.spool = spool
        self._items: Optional[List[Any]] = [] if spool is None else None
        self.count = 0
        self.counts: Dict[str, int] = {"difference": 0, "note": 0}
        self.resolver: Optional[IdResolver] = None
        self.overrides: Dict[int, List[str]] = {}

    # -- writing ---------------------------------------------------------

    def append(self, item) -> None:
        if self.spool is not None:
            if self.kind == "decision":
                line = decision_line(item, getattr(self.spool, "pair_cost", None))
            else:
                line = finding_line(item)
            self.spool.write(self.kind, line)
            self.count += 1
            if self.kind == "finding":
                self.counts[item.severity] = self.counts.get(item.severity, 0) + 1
            return
        self._items.append(item)
        self.count += 1
        if self.kind == "finding":
            self.counts[item.severity] = self.counts.get(item.severity, 0) + 1

    def extend(self, other: "Log") -> None:
        if other is self:
            return
        if self.spool is not None and other.spool is not None:
            self.spool.copy(self.kind, other.spool)
            self.count += other.count
            for severity, value in other.counts.items():
                self.counts[severity] = self.counts.get(severity, 0) + value
            return
        for item in other:
            self.append(item)

    # -- reading ---------------------------------------------------------

    def __len__(self) -> int:
        return self.count

    def __iter__(self) -> Iterator[Any]:
        if self.spool is None:
            for item in self._items:
                yield item
            return
        for position, line in enumerate(self.spool.read(self.kind)):
            yield self._build(position, line)

    def _build(self, position: int, line: Dict[str, Any]):
        if self.kind == "decision":
            return _LightDecision(line, self.resolver)
        digests = line.get("digests")
        if position in self.overrides:
            return _LightFinding(line, self.overrides[position])
        if digests is None or self.resolver is None:
            return _LightFinding(line, [])
        return _LightFinding(
            line, sorted(self.resolver.id_for(digest) for digest in digests)
        )

    def __getitem__(self, index):
        if isinstance(index, slice):
            wanted = []
            stop = index.stop
            if stop is not None and stop <= 0:
                return wanted
            start = index.start or 0
            for position, item in enumerate(self):
                if stop is not None and position >= stop:
                    break
                if position >= start:
                    wanted.append(item)
            return wanted
        for position, item in enumerate(self):
            if position == index:
                return item
        raise IndexError(index)

    def view(self, severity: str) -> View:
        return View(self, severity)

    def __eq__(self, other) -> bool:
        """Equal to the same items held as a list, so a caller can compare."""

        if isinstance(other, Log):
            return list(self) == list(other)
        return list(self) == other

    def __repr__(self) -> str:
        return repr(list(self))

    # -- what the id pass needs ------------------------------------------

    def digests(self) -> List[str]:
        if self.spool is None:
            return [decision_digest(item) for item in self._items]
        return [line["digest"] for line in self.spool.read(self.kind)]

    def fingerprints(self, digests: Iterable[str]) -> Dict[str, str]:
        wanted = set(digests)
        found: Dict[str, str] = {}
        if not wanted:
            return found
        if self.spool is None:
            for item in self._items:
                digest = decision_digest(item)
                if digest in wanted:
                    found[digest] = row_fingerprint(item)
            return found
        for line in self.spool.read(self.kind):
            if line["digest"] in wanted:
                found[line["digest"]] = line["fingerprint"]
        return found

    def index_rows(self) -> Iterator[Tuple[str, Optional[str], str, List[Tuple[str, int]]]]:
        """Each decision's digest, account, key and the rows it holds."""

        if self.spool is None:
            for item in self._items:
                rows = []
                for left_record, right_record in item.pairs:
                    rows.append((left_record.side, left_record.line))
                    rows.append((right_record.side, right_record.line))
                for record in item.left_only + item.right_only:
                    rows.append((record.side, record.line))
                yield decision_digest(item), item.account, item.key_text, rows
            return
        for line in self.spool.read(self.kind):
            rows = []
            for pair in line["pairs"]:
                rows.append((pair["a"]["side"], pair["a"]["line"]))
                rows.append((pair["b"]["side"], pair["b"]["line"]))
            for row in line["only_in_a"] + line["only_in_b"]:
                rows.append((row["side"], row["line"]))
            yield line["digest"], line["account"], line["key"], rows

    def unstamped(self) -> List[Tuple[int, Any]]:
        """Findings that did not name their decision when they were made."""

        if self.spool is None:
            return [
                (position, finding)
                for position, finding in enumerate(self._items)
                if not finding.decision_ids
            ]
        return [
            (position, line)
            for position, line in enumerate(self.spool.read(self.kind))
            if line.get("digests") is None
        ]

    def attach(self, resolver: IdResolver) -> None:
        """Give the log the id plan, and stamp what is still in memory."""

        self.resolver = resolver
        if self.spool is not None:
            return
        if self.kind == "decision":
            for decision in self._items:
                decision.decision_id = resolver.id_for(decision_digest(decision))
            return
        for finding in self._items:
            if finding.decision_ids and not isinstance(finding.decision_ids[0], str):
                stamped = sorted(
                    resolver.id_for(decision_digest(item)) for item in finding.decision_ids
                )
                finding.decision_ids = stamped
                finding.decision_id = stamped[0] if len(stamped) == 1 else ""

    def assign(self, position: int, ids: List[str]) -> None:
        """Record the ids chosen for one finding that named none."""

        if self.spool is not None:
            self.overrides[position] = ids
            return
        finding = self._items[position]
        finding.decision_ids = ids
        finding.decision_id = ids[0] if len(ids) == 1 else ""
