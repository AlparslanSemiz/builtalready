"""One build of a data file at a time.

The lock is an exclusive SQLite transaction on a small file next to the output, so it works the
same on every system and the system releases it when the process ends, however it ends. The file
itself stays (deleting it could take the lock from another build)."""

import contextlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from builtalready.infra import errors


@contextlib.contextmanager
def only_one(output: Path) -> Iterator[None]:
    """Hold the lock of `output` in the block; end the run with a message if another build has it.
    Where the file system has no locks, the build runs without one."""
    output.parent.mkdir(parents=True, exist_ok=True)
    lock = output.with_name(f".{output.name}.lock")
    with contextlib.closing(sqlite3.connect(lock, timeout=0, isolation_level=None)) as connection:
        try:
            connection.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                errors.stop(f"another build of {output} is running; wait until it is done")
        yield
