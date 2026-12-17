"""History file of the exam: one JSON line per run, and the signature of a data file.

The history is a local file that holds no query text and no repository name (see `eval.exam`).
It is read and written without following symlinks."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from builtalready.infra.net import Unavailable, read_json


def file_signature(path: Path) -> dict[str, str] | str:
    """Return the modification date and the content digest (first 16 digits) of a data file.

    Return "none" if the file is missing."""
    try:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            while chunk := file.read(1 << 20):
                digest.update(chunk)
        day = datetime.fromtimestamp(path.stat().st_mtime, UTC).date().isoformat()
    except OSError:
        return "none"
    return {"date": day, "digest": digest.hexdigest()[:16]}


def last_run(path: Path, digest: str) -> dict[str, Any] | None:
    """Return the last record of the same exam (by content digest) in the history.

    A symlink, an irregular, unreadable or non-UTF-8 file counts as no history. A broken line is
    skipped."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8") as file:
            rows = file.read().splitlines()
    except (OSError, ValueError):
        return None
    last = None
    for row in rows:
        try:
            record = read_json(row)
        except Unavailable:
            continue
        if record.get("exam_digest") == digest and isinstance(record.get("counts"), dict):
            last = record
    return last


def add(path: Path, record: dict[str, Any]) -> str | None:
    """Append one line to the history file; a directory is created, a symlink is not followed.

    An error is not fatal: return its short reason."""
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flag = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
        with os.fdopen(os.open(path, flag, 0o600), "a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    except OSError as error:
        return type(error).__name__
    return None
