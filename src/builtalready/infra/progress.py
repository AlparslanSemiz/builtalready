"""Progress lines of a long run (stderr only)."""

import sys
import threading
import time

from builtalready.core import safe_text

LOCK = threading.Lock()  # progress lines come from concurrent scans

# `head` (start time) is set by the command that wants progress lines; without it nothing prints.
PROGRESS: dict[str, float | str | None] = {"head": None, "last": None}


def progress(stage: str, repeat: bool = False) -> None:
    """Print a short stage line to stderr during a long run, only if the command turned it on
    (stdout and JSON stay clean). A line appears when the stage changes (the word before ":",
    for example searching, enriching, model, waiting). With `repeat` (a waiting pulse) it
    appears every time."""
    if not isinstance(head := PROGRESS["head"], float):
        return
    name = stage.split(":", maxsplit=1)[0]
    with LOCK:
        if not repeat and PROGRESS["last"] == name:
            return
        PROGRESS["last"] = None if repeat else name
        row = f"builtalready: [{time.monotonic() - head:3.0f} s] {safe_text.sanitize(stage)}"
        print(row, file=sys.stderr, flush=True)
