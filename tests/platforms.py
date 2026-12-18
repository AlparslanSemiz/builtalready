"""Marks for tests that check a property only POSIX has."""

import sys

import pytest

WINDOWS = sys.platform == "win32"
POSIX_ENV = {"PATH", "HOME", "LANG", "USER"}
WINDOWS_ENV = {
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "TEMP",
    "TMP",
}
CHILD_ENV = POSIX_ENV | WINDOWS_ENV if WINDOWS else POSIX_ENV  # what a model CLI may get
POSIX_MODES = pytest.mark.skipif(
    WINDOWS, reason="Windows has no POSIX file modes: chmod sets only the read-only flag"
)
