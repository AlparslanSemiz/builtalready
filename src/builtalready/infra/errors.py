"""What counts as a survivable failure of one source, and how it is reported."""

import importlib
import importlib.metadata
import json
import os
import sqlite3
import sys
import traceback
from importlib.util import find_spec
from typing import NoReturn

from builtalready.infra.net_errors import FORMAT_ERRORS, Unavailable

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
AS_JSON = {"on": False}  # the entry point sets it when the call has `--json`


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
    # the system's words for it ("No space left on device"), never the path in `str(error)`
    detail = f" ({error.strerror})" if isinstance(error, OSError) and error.strerror else ""
    return f"internal error: {type(error).__name__}{detail}"


def install_command(extra: str) -> str:
    """The command that installs builtalready with an optional extra (it is not on PyPI). It
    names the extras that are installed already too: a reinstall keeps only the named ones."""
    wanted = sorted({extra, *(name for name, module in EXTRAS.items() if find_spec(module))})
    release = importlib.metadata.version("builtalready")  # not the newest, unreleased state
    return f"uv tool install --force 'builtalready[{','.join(wanted)}] @ {REPOSITORY}@v{release}'"


def as_json(message: str, code: str) -> None:
    """With `--json`: the error as an object on stdout, which would be empty otherwise. `code` is
    "usage" (another call helps) or "failed" (a file, the disk or the network)."""
    if not AS_JSON["on"]:
        return
    view = importlib.import_module("builtalready.core.view.json_view")  # slow, only needed here
    error = {"code": code, "message": message}
    print(json.dumps({"schema_version": view.SCHEMA_VERSION, "error": error}, ensure_ascii=False))


def stop(message: str, code: str = "usage") -> NoReturn:
    """End the run because of wrong usage or a broken local file (exit code 2)."""
    as_json(message, code)
    print(f"builtalready: {message}", file=sys.stderr)
    raise SystemExit(2)
