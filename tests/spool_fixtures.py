"""Deterministic ledger pairs used to prove the report did not move.

The pairs are generated from a seed, so the same file, the same rows and the
same settings come back on every machine and every run. They are deliberately
awkward: duplicate keys, two column keys, accounts that exist on one side only,
bad rows, unicode, tolerance, compared columns and empty files. A report that
changes on any of them changes a hash in ``spool_reference.json``.
"""

from __future__ import annotations

import contextlib
import os
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

FIXTURE_COUNT = 200

AMOUNTS = ["10.00", "10.5", "0", "-3.25", "1000", "2.005", "1e3", " 7 "]
REFS = ["alpha", "béta", "gamma delta", "", "Ω-1", "x,y", 'q"q']
DATES = ["2026-01-01", "2026-01-02", "2026-02-01", "2025-12-31", "2026-01-01T10:00:00"]


@dataclass
class Fixture:
    """One pair of ledgers and the settings they are reconciled under."""

    name: str
    left: str
    right: str
    config: Dict[str, object] = field(default_factory=dict)

    def texts(self) -> Tuple[str, str]:
        return self.left, self.right


def _csv(header: List[str], rows: List[List[str]]) -> str:
    lines = [",".join(header)]
    for row in rows:
        cells = []
        for cell in row:
            if any(ch in cell for ch in ',"\n'):
                cells.append('"' + cell.replace('"', '""') + '"')
            else:
                cells.append(cell)
        lines.append(",".join(cells))
    return "\n".join(lines) + "\n"


def fixture(seed: int) -> Fixture:
    rng = random.Random(seed)
    rows = rng.choice([0, 1, 2, 3, 5, 8, 13])
    keys = 2 if seed % 7 == 0 else 1
    accounts = seed % 3 == 0
    compare = seed % 5 == 0
    header = ["id"] + (["region"] if keys == 2 else []) + ["amount", "date", "ref"]
    if accounts:
        header.append("account")
    if compare:
        header.append("memo")

    def row(index: int, side: int) -> List[str]:
        identifier = "K%d" % rng.randrange(max(1, rows))
        cells = [identifier]
        if keys == 2:
            cells.append(rng.choice(["north", "south"]))
        cells.append(rng.choice(AMOUNTS))
        cells.append(rng.choice(DATES))
        cells.append(rng.choice(REFS))
        if accounts:
            cells.append(rng.choice(["ACC-1", "ACC-2", "", "ACC 3"]))
        if compare:
            cells.append(rng.choice(["m1", "m2", ""]))
        if seed % 11 == 0 and index == 0:
            cells[1 if keys == 1 else 2] = ""  # one unreadable amount
        return cells

    left_rows = [row(index, 0) for index in range(rows)]
    right_rows = [row(index, 1) for index in range(rows)]
    if seed % 4 == 0 and left_rows:
        right_rows = right_rows[: max(0, len(right_rows) - 1)]
    if seed % 6 == 0:
        left_rows.append(["ONLY-A"] + ["x"] * (len(header) - 1))
    if seed % 8 == 0:
        right_rows.append(["ONLY-B"] + ["y"] * (len(header) - 1))

    config: Dict[str, object] = {}
    if accounts:
        config["account_column"] = "account"
    if compare:
        config["compare_columns"] = ("memo",)
    if seed % 9 == 0:
        config["tolerance"] = ("0.5", None, None)
    if seed % 13 == 0:
        config["date_granularity"] = "month"
    if seed % 17 == 0:
        config["double_post_hint"] = True
    if keys == 2:
        config["key_columns"] = ("id", "region")
    return Fixture(
        name="pair-%03d" % seed,
        left=_csv(header, left_rows),
        right=_csv(header, right_rows),
        config=config,
    )


def golden() -> Fixture:
    """The pair the README walks through, so the documented run is covered too."""

    root = Path(__file__).resolve().parent.parent / "examples"
    return Fixture(
        name="golden",
        left=(root / "ledger_a.csv").read_text(encoding="utf-8"),
        right=(root / "ledger_b.csv").read_text(encoding="utf-8"),
        config={},
    )


def fixtures() -> List[Fixture]:
    return [fixture(seed) for seed in range(FIXTURE_COUNT)] + [golden()]


def match_config(config: Dict[str, object]):
    """Build a MatchConfig from a fixture's settings."""

    from decimal import Decimal

    from ledgerdiff.matching import MatchConfig, Tolerance

    settings = dict(config)
    tolerance = settings.pop("tolerance", None)
    if tolerance is not None:
        absolute, percent, cap = tolerance
        settings["tolerance"] = Tolerance(
            absolute=Decimal(absolute),
            relative_percent=None if percent is None else Decimal(percent),
            relative_cap=None if cap is None else Decimal(cap),
        )
    return MatchConfig(**settings)


@contextlib.contextmanager
def _inside(directory: str):
    """Run with the fixture directory as the working directory.

    The report names the files it read, so a fixture has to be read under the
    same relative name every time or the hash of its report changes with the
    temporary directory the run happened to get.
    """

    previous = os.getcwd()
    os.chdir(directory)
    try:
        yield
    finally:
        os.chdir(previous)


def run_fixture(
    item: Fixture, spooled: bool = False, materiality: bool = False
) -> Dict[str, str]:
    """Reconcile one fixture and render it every way the CLI can."""

    import tempfile
    from pathlib import Path

    from ledgerdiff.csvio import read_table
    from ledgerdiff.matching import match
    from ledgerdiff.records import prepare_table
    from ledgerdiff.report import render_json, render_text

    config = match_config(item.config)
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp) / item.name
        directory.mkdir()
        for name, text in (("a.csv", item.left), ("b.csv", item.right)):
            (directory / name).write_text(text, encoding="utf-8")
        with _inside(tmp):
            paths = [item.name + "/a.csv", item.name + "/b.csv"]
            left = prepare_table(read_table(paths[0]), "a", config)
            right = prepare_table(read_table(paths[1]), "b", config)
            if spooled:
                from ledgerdiff.spool import Spool

                with Spool() as spool:
                    result = match(left, right, config, spool=spool)
                    return _render(result, config, left, right, materiality)
            result = match(left, right, config)
            return _render(result, config, left, right, materiality)


def _render(result, config, left, right, materiality: bool = False) -> Dict[str, str]:
    from ledgerdiff.report import render_json, render_text

    return {
        "text": render_text(result, config, left, right, materiality=materiality),
        "text_truncated": render_text(
            result, config, left, right, max_findings=2, materiality=materiality
        ),
        "json": render_json(result, config, left, right, materiality=materiality),
    }
