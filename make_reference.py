"""Record what the published report looks like, so a later build can be held to it.

The hashes in ``tests/spool_reference.json`` were recorded from commit
4195e10, the build before findings and decisions were written to disk. Running
this again records whatever the current tree produces, which is only correct
when the report is meant to change: a test that can be refreshed by the change
it is meant to catch proves nothing.

    python3 make_reference.py
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from tests.spool_fixtures import fixtures, run_fixture

records = {}
for item in fixtures():
    rendered = run_fixture(item)
    records[item.name] = {
        key: hashlib.sha256(value.encode("utf-8")).hexdigest()
        for key, value in rendered.items()
    }

environment = dict(os.environ)
environment["LEDGERDIFF_AVAILABLE_BYTES"] = str(64 * 1024 * 1024 * 1024)
cli = {}
for name, extra in (("text", []), ("json", ["--format", "json"])):
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "ledgerdiff",
            *extra,
            "examples/ledger_a.csv",
            "examples/ledger_b.csv",
        ],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=environment,
    )
    if completed.returncode not in (0, 1):
        raise SystemExit("the recorded run failed: %s" % completed.stderr[-300:])
    cli[name] = hashlib.sha256(completed.stdout.encode("utf-8")).hexdigest()
records["golden_cli"] = cli

(ROOT / "tests" / "spool_reference.json").write_text(
    json.dumps(records, indent=1, sort_keys=True) + "\n", encoding="utf-8"
)
print("fixtures recorded:", len(records))
