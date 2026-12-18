"""Marks for tests that check a property only POSIX has."""

import sys

import pytest

WINDOWS = sys.platform == "win32"
POSIX_MODES = pytest.mark.skipif(
    WINDOWS, reason="Windows has no POSIX file modes: chmod sets only the read-only flag"
)
