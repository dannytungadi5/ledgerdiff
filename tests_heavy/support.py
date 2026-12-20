"""Peak memory measurement, for the tests that are calibrated on Linux."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

try:  # POSIX only. Kept out of tests/support.py so the default suite never
    # imports it: on Windows this import fails and would stop discovery.
    import resource as _resource
except ImportError:  # pragma: no cover - only on Windows
    _resource = None

HAVE_RUSAGE = _resource is not None
LINUX = HAVE_RUSAGE and sys.platform.startswith("linux")
LINUX_REASON = "the figures this test compares are calibrated on Linux with rusage"

# ru_maxrss is kilobytes on Linux and bytes on macOS; one conversion for both
# reports a macOS peak 1.024 times too large, so the conversion happens here.
PEAK_WRAPPER = """import subprocess
import sys

try:
    import resource
except ImportError:
    sys.stderr.write("PEAK_MIB unavailable\\n")
    sys.exit(subprocess.run(sys.argv[1:]).returncode)

completed = subprocess.run(sys.argv[1:])
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
# ru_maxrss counts kilobytes on Linux and bytes on macOS, so the divisor is a
# mebibyte in the unit the platform uses. Applying one divisor to both is how a
# macOS peak came out 1.024 times too large, and how a Linux peak came out 1024
# times too small when the units were swapped the other way.
units_per_mib = 1024 * 1024 if sys.platform == "darwin" else 1024
sys.stderr.write("PEAK_MIB %.1f\\n" % (peak / units_per_mib))
sys.exit(completed.returncode)
"""


def peak_of(stderr: str) -> float:
    """The peak a wrapped run reported, in MiB."""

    for line in stderr.splitlines():
        if line.startswith("PEAK_MIB unavailable"):
            raise unittest.SkipTest("this platform has no resource.getrusage")
        if line.startswith("PEAK_MIB "):
            return float(line.split()[1])
    raise AssertionError("the run did not report its peak: %r" % stderr[-300:])


def peak_run(args, extra_env=None, cwd=None):
    """Run the CLI under the peak wrapper and return (completed, peak MiB)."""

    environment = dict(os.environ)
    environment.update(extra_env or {})
    completed = subprocess.run(
        [sys.executable, "-c", PEAK_WRAPPER, sys.executable, "-m", "ledgerdiff", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        env=environment,
    )
    return completed, peak_of(completed.stderr)
