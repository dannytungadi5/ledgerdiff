import sys, collections
sys.path.insert(0, ".")
from tests.spool_fixtures import fixtures, run_fixture, match_config
import tempfile
from pathlib import Path
from ledgerdiff.csvio import read_table
from ledgerdiff.records import prepare_table
from ledgerdiff.matching import match

codes = collections.Counter()
withids = 0
withdiff = 0
for item in fixtures():
    config = match_config(item.config)
    with tempfile.TemporaryDirectory() as tmp:
        ps = []
        for name, text in (("a.csv", item.left), ("b.csv", item.right)):
            p = Path(tmp)/name; p.write_text(text); ps.append(str(p))
        left = prepare_table(read_table(ps[0]), "a", config)
        right = prepare_table(read_table(ps[1]), "b", config)
        r = match(left, right, config)
    for f in r.findings:
        codes[f.code] += 1
    if r.differences: withdiff += 1
    if any(d.decision_id for d in r.decisions): withids += 1
print("pairs with differences:", withdiff, "with decision ids:", withids)
print(codes.most_common())
