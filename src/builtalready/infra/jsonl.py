"""Local JSONL files (one record per line): append and read, without following symlinks."""

import json
import os
from pathlib import Path
from typing import Any

from builtalready.infra.files import open_no_link
from builtalready.infra.net import Unavailable, read_json


def append(path: Path, record: dict[str, Any]) -> str | None:
    """Append one line; a missing directory is created. An error is not fatal: its short reason
    comes back. A character that UTF-8 cannot write (an argument with an invalid byte)
    becomes `?`: the record is worth more than that character."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flag = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        with os.fdopen(open_no_link(path, flag), "a", encoding="utf-8", errors="replace") as file:
            file.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as error:
        return type(error).__name__
    return None


def records(path: Path) -> list[dict[str, Any]]:
    """The records of the file. A broken line is skipped, an invalid byte costs at most its
    own line; a symlink, an irregular or unreadable file counts as empty."""
    try:
        fd = open_no_link(path, os.O_RDONLY)
        with os.fdopen(fd, encoding="utf-8", errors="replace") as file:
            text = file.read()
    except OSError:
        return []
    return _parse(text)


def _parse(text: str) -> list[dict[str, Any]]:
    """The records of the lines; a broken line is skipped. Only a line feed ends a line:
    `splitlines` would also cut a record at a U+2028 or U+0085 inside its text."""
    found = []
    for row in text.split("\n"):
        try:
            found.append(read_json(row))
        except Unavailable:
            continue
    return found


def tail(path: Path, size: int) -> list[dict[str, Any]]:
    """The records in the last `size` bytes of the file; a line cut at the start is dropped, a
    broken line skipped; an invalid byte costs at most its own line. Unlike `records`, a missing
    or unreadable file raises OSError: the caller tells "nothing yet" from "cannot know"."""
    with os.fdopen(open_no_link(path, os.O_RDONLY), "rb") as file:
        start = max(file.seek(0, os.SEEK_END) - size, 0)
        # One byte more: if it is a line feed, the cut is between two lines and drops none.
        file.seek(max(start - 1, 0))
        chunk = file.read()
    if start:
        chunk = chunk.partition(b"\n")[2]
    return _parse(chunk.decode(errors="replace"))
