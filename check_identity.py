import hashlib, json, sys
sys.path.insert(0, ".")
from pathlib import Path
from tests.spool_fixtures import fixtures, run_fixture

reference = json.loads(Path("tests/spool_reference.json").read_text())
bad = []
for item in fixtures():
    rendered = run_fixture(item)
    for key, value in rendered.items():
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        if digest != reference[item.name][key]:
            bad.append((item.name, key))
print("mismatches:", len(bad), bad[:10])
