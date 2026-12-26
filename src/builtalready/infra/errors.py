"""What counts as a survivable failure of one source, and how it is reported."""

import os
import sqlite3
import sys
import traceback
from importlib.util import find_spec
from typing import NoReturn

from builtalready.infra.net import FORMAT_ERRORS, Unavailable

REPOSITORY = "git+https://github.com/AlparslanSemiz/builtalready"
EXTRAS = {"build": "duckdb", "embeddings": "fastembed", "mcp": "mcp"}  # extra: its module
# Unexpected (internal) errors: they drop one source or candidate, not the whole run.
INTERNAL_ERRORS = (
    ArithmeticError,
    LookupError,
    RuntimeError,
    OSError,
    AssertionError,
    sqlite3.Error,
)


ERRORS = (Unavailable, *FORMAT_ERRORS, *INTERNAL_ERRORS)


def reason_of(error: BaseException) -> str:
    """The note for an error: `Unavailable` keeps its own message; a format error means that an
    answer had another shape (with the missing key, if it is one); anything else becomes "internal
    error: <class>". `BUILTALREADY_DEBUG=1` prints where the last two happened."""
    if isinstance(error, Unavailable):
        return str(error)
    if os.environ.get("BUILTALREADY_DEBUG") == "1":
        traceback.print_exception(error, file=sys.stderr)
    if isinstance(error, KeyError):
        return f"unexpected response format: no {error}"
    if isinstance(error, FORMAT_ERRORS):
        return f"unexpected response format ({type(error).__name__}: {str(error)[:80]})"
    return f"internal error: {type(error).__name__}"


def install_command(extra: str) -> str:
    """The command that installs builtalready with an optional extra (it is not on PyPI). It
    names the extras that are installed already too: a reinstall keeps only the named ones."""
    wanted = sorted({extra, *(name for name, module in EXTRAS.items() if find_spec(module))})
    return f"uv tool install --force 'builtalready[{','.join(wanted)}] @ {REPOSITORY}'"


def stop(message: str) -> NoReturn:
    """End the run because of wrong usage or a broken local file (exit code 2)."""
    print(f"builtalready: {message}", file=sys.stderr)
    raise SystemExit(2)
