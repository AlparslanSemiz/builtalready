"""Marks for tests that check a property only POSIX has."""

import sys

import pytest

WINDOWS = sys.platform == "win32"
POSIX_ENV = (
    {"PATH", "HOME", "LANG", "USER", "CLAUDE_CONFIG_DIR", "CODEX_HOME"}
    | {
        "DO_NOT_TRACK",
        "DISABLE_TELEMETRY",
        "DISABLE_ERROR_REPORTING",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    }
    | {
        name
        for proxy in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
        for name in (proxy, proxy.lower())
    }
)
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
