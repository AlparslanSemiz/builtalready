"""Local JSONL files (one record per line): append and read, without following symlinks."""

import json
import os
from pathlib import Path
from typing import Any

from builtalready.infra.net import Unavailable, read_json


def append(path: Path, record: dict[str, Any]) -> str | None:
    """Append one line; a missing directory is created. An error is not fatal: its short reason
    comes back."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flag = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        with os.fdopen(os.open(path, flag, 0o600), "a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as error:
        return type(error).__name__
    return None


def records(path: Path) -> list[dict[str, Any]]:
    """The records of the file. A broken line is skipped; a symlink, an irregular, unreadable or
    non-UTF-8 file counts as empty."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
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
