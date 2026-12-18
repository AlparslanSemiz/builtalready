"""Local JSONL files (one record per line): append and read, without following symlinks."""

import json
import os
from pathlib import Path
from typing import Any

from builtalready.infra.files import open_no_link
from builtalready.infra.net import Unavailable, read_json


def append(path: Path, record: dict[str, Any]) -> str | None:
    """Append one line; a missing directory is created. An error is not fatal: its short reason
    comes back."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flag = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        with os.fdopen(open_no_link(path, flag), "a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as error:
        return type(error).__name__
    return None


def records(path: Path) -> list[dict[str, Any]]:
    """The records of the file. A broken line is skipped; a symlink, an irregular, unreadable or
    non-UTF-8 file counts as empty."""
    try:
        fd = open_no_link(path, os.O_RDONLY)
        with os.fdopen(fd, encoding="utf-8") as file:
            rows = file.read().splitlines()
    except (OSError, ValueError):
        return []
    found = []
    for row in rows:
        try:
            found.append(read_json(row))
        except Unavailable:
            continue
    return found
