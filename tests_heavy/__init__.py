"""Tests that need POSIX rusage and Linux-calibrated figures.

They live outside `tests/` on purpose: the default suite has to run anywhere, so
the peak measurements and the margins fitted to them are here and are run with

    python3 -m unittest discover -s tests_heavy -t .
"""
