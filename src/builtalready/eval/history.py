"""History of the exams: the last run of the same exam, and the signature of a data file.

The history is a local file that holds no query text and no repository name (see `eval.exam`)."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from builtalready.infra import jsonl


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
    """Return the last record of the same exam (by content digest) in the history."""
    same = [
        record
        for record in jsonl.records(path)
        if record.get("exam_digest") == digest and isinstance(record.get("counts"), dict)
    ]
    return same[-1] if same else None
