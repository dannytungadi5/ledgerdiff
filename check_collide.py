import sys, tempfile
from pathlib import Path
sys.path.insert(0, ".")
from tests.spool_fixtures import fixtures, match_config
from ledgerdiff.csvio import read_table
from ledgerdiff.records import prepare_table
from ledgerdiff.matching import match
from ledgerdiff.partition import match_by_account

coll = 0
checked = 0
for item in fixtures():
    config = match_config(item.config)
    if not config.account_column:
        continue
    with tempfile.TemporaryDirectory() as tmp:
        ps = []
        for name, text in (("a.csv", item.left), ("b.csv", item.right)):
            p = Path(tmp)/name; p.write_text(text); ps.append(str(p))
        try:
            result, _, _ = match_by_account(ps[0], ps[1], config)
        except Exception as exc:
            print("partition failed", item.name, type(exc).__name__, exc); continue
    seen = {}
    for d in result.decisions:
        rows = [(r.side, r.line) for p in d.pairs for r in p] + [(r.side, r.line) for r in d.left_only + d.right_only]
        for key in rows:
            if key in seen and seen[key] is not d:
                coll += 1
            seen[key] = d
    checked += 1
print("account fixtures:", checked, "cross-decision row-key collisions:", coll)
