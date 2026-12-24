"""What counts as a survivable failure of one source, and how it is reported."""

import sqlite3
import sys
from typing import NoReturn

from builtalready.infra.net import FORMAT_ERRORS, Unavailable

REPOSITORY = "git+https://github.com/AlparslanSemiz/builtalready"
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
    """The note for an error: a network or format error keeps its own message, anything else
    becomes "internal error: <class>"."""
    return (
        str(error)
        if isinstance(error, (Unavailable, *FORMAT_ERRORS))
        else f"internal error: {type(error).__name__}"
    )


def install_command(extra: str) -> str:
    """The command that installs builtalready with an optional extra (it is not on PyPI)."""
    return f"uv tool install --force 'builtalready[{extra}] @ {REPOSITORY}'"


def stop(message: str) -> NoReturn:
    """End the run because of wrong usage or a broken local file (exit code 2)."""
    print(f"builtalready: {message}", file=sys.stderr)
    raise SystemExit(2)
