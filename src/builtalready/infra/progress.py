"""Progress lines of a long run (stderr only): one line when the stage changes, and a sign of life
every `PULSE` seconds without one, so that nobody takes a slow search for a dead one."""

import contextlib
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from builtalready.core import safe_text

LOCK = threading.Lock()  # progress lines come from concurrent scans
PULSE = 8.0  # seconds of silence before the stage is named again
LOOK = 0.5  # seconds between two looks at the clock

# `head` (start time) is set by the command that wants progress lines (`shown`); without it
# nothing prints. `last`: the stage of the last line, `stage`: what runs now, `printed`: when.
PROGRESS: dict[str, float | str | None] = {
    "head": None, "last": None, "stage": "", "printed": 0.0,
}  # fmt: skip
SEEN: set[str] = set()  # the lines of this run: a stage that comes back says nothing new


@dataclass(eq=False)
class Count:
    """How many jobs of a stage are done; scans at the same time each have their own."""

    stage: str
    total: int
    done: int = 0


COUNTS: list[Count] = []


@contextlib.contextmanager
def shown(wanted: bool) -> Iterator[None]:
    """Print progress lines during the block if `wanted`. The pulse ends with the block, also on
    an error or Ctrl-C."""
    if not wanted:
        yield
        return
    now, ended = time.monotonic(), threading.Event()
    SEEN.clear()
    PROGRESS.update(head=now, last=None, stage="", printed=now)
    pulse = threading.Thread(target=_pulse, args=(ended,), daemon=True, name="progress")
    pulse.start()
    try:
        yield
    finally:
        stop()
        ended.set()
        pulse.join(timeout=1)


def stop() -> None:
    """No more lines. It takes no lock, because a signal handler calls it too."""
    PROGRESS["head"] = None


def progress(stage: str) -> None:
    """Name the stage that starts now, only if the command turned progress on (stdout and JSON
    stay clean). A line appears when the stage changes (the word before ":", for example
    searching, enriching, model) and was not printed before in this run."""
    if PROGRESS["head"] is None:
        return
    name, line = _name(stage), stage.casefold()
    with LOCK:
        PROGRESS["stage"] = stage
        is_news = PROGRESS["last"] != name and line not in SEEN
        PROGRESS["last"] = name
        if is_news:
            SEEN.add(line)
            _write(stage)


@contextlib.contextmanager
def counted(stage: str, total: int) -> Iterator[Callable[[object], None]]:
    """Count the finished jobs of a stage (its name, the word before ":") for the pulse. Yields
    the function to call after each job; its argument is not read."""
    count = Count(stage, total)

    def finished(_job: object) -> None:
        with LOCK:
            count.done += 1

    with LOCK:
        COUNTS.append(count)
    try:
        yield finished
    finally:
        with LOCK:
            COUNTS.remove(count)


def tick() -> None:
    """Name the running stage again if nothing was printed for `PULSE` seconds."""
    with LOCK:
        stage, printed = str(PROGRESS["stage"]), PROGRESS["printed"]
        if not isinstance(printed, float) or time.monotonic() - printed < PULSE:
            return
        counts = [count for count in COUNTS if count.stage == _name(stage)]
        if counts:
            done, total = sum(c.done for c in counts), sum(c.total for c in counts)
            _write(f"{_name(stage)}: {done}/{total}")
        else:
            _write(f"{stage}, still running")


def _pulse(ended: threading.Event) -> None:
    """The thread behind `shown`; a closed stderr ends it quietly."""
    with contextlib.suppress(OSError, ValueError):
        while not ended.wait(LOOK):
            tick()


def _name(stage: str) -> str:
    return stage.split(":", maxsplit=1)[0]


def _write(text: str) -> None:
    """Print one line, unless `stop` came first. The caller holds `LOCK`."""
    if not isinstance(head := PROGRESS["head"], float):
        return
    now = time.monotonic()
    PROGRESS["printed"] = now
    row = f"builtalready: [{now - head:3.0f} s] {safe_text.sanitize(text)}"
    print(row, file=sys.stderr, flush=True)
