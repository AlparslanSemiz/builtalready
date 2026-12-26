"""Disk cache and in-run memory.

Disk (`read`, `write`): used by the Homebrew index, the model suggestions and, when switched on
(`builtalready exam <file> --cache`, to run an exam again without spending the quota), GitHub
answers (`github`, `enabled`). Writes are atomic and directories are 0700; reads do not
follow links. A record that cannot be read or checked is deleted and counts as a miss, a record
dated in the future is stale, and a disk error becomes a note, not a failed run.
In-run memory (`run_scope`, `once`): during one scan the same request goes out only once
(sub-queries enrich the same repository); a concurrent identical request waits for the first,
and an error is not remembered."""

import contextlib
import dataclasses
import hashlib
import json
import os
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from pathlib import Path

from builtalready.infra import net
from builtalready.infra.files import open_no_link

TTL = 7 * 24 * 3600  # seconds: an older record is ignored and fetched again from the network
DISK_MAX = 50 * 1024 * 1024  # bytes: cap of the GitHub disk cache (the oldest go first)
PARTIAL_AGE = 60  # seconds: an older `.write-*.tmp` file is an unfinished write
LOW = 0.8  # past the cap, prune down to this share (so that not every write scans the directory)
STATE: dict[str, Path | None] = {"dir": None}  # `enabled` sets it for its block (exam `--cache`)
COUNTER = {"disk": 0, "network": 0, "unwritable": 0}  # `enabled` resets it, `github` counts
LOCK = threading.Lock()  # the counters and the in-run memory are written by concurrent threads


@dataclasses.dataclass
class Run:
    """The in-run memory and how many open blocks (`run_scope`) keep it alive."""

    memory: dict[str, Future[str]] | None = None
    open_blocks: int = 0


RUN = Run()
# size estimate (bytes) of the GitHub cache; `enabled` measures it, each write adds to it
BUDGET = {"total": 0}
# The budget, pruning and GitHub writes share one lock (no pruning between reserving and
# writing). It is re-entrant: `write` calls `delete_partials`, which takes the same lock.
BUDGET_LOCK = threading.RLock()
CLEANED_DIRS: set[Path] = set()  # directories that `delete_partials` cleaned in this process


@contextlib.contextmanager
def run_scope() -> Iterator[None]:
    """Keep the in-run memory open during the block. Nested or concurrent blocks share the same
    memory. It is counted: the memory closes when the last open block exits, in whatever order
    the blocks exit."""
    with LOCK:
        RUN.open_blocks += 1
        if RUN.open_blocks == 1:
            RUN.memory = {}
    try:
        yield
    finally:
        with LOCK:
            RUN.open_blocks -= 1
            if not RUN.open_blocks:
                RUN.memory = None


def once(key: str, fetch: Callable[[], str]) -> str:
    """If the in-run memory is open, `fetch` is called once for the same `key`; a concurrent
    second call waits for the result of the first. An error is not remembered (the next call
    tries again)."""
    memory = RUN.memory
    if memory is None:
        return fetch()
    with LOCK:
        future = memory.get(key)
        owner = future is None
        if future is None:
            future = memory[key] = Future()
    if not owner:
        return future.result()
    try:
        result = fetch()
    except BaseException as error:
        with LOCK:
            memory.pop(key, None)
        future.set_exception(error)
        raise
    future.set_result(result)
    return result


def put(key: str, text: str, replace: bool = False) -> None:
    """If the in-run memory is open, store the answer for `key` in advance (batch reads). An
    existing answer is left alone, unless `replace` (a fuller record than a finished one)."""
    if (memory := RUN.memory) is None:
        return
    with LOCK:
        if key not in memory or (replace and memory[key].done()):
            future = Future()
            future.set_result(text)
            memory[key] = future


def peek(key: str) -> str | None:
    """The finished answer in the in-run memory; None if there is none, it is still running or
    it failed (nothing goes to the network)."""
    future = (RUN.memory or {}).get(key)
    if future is None or not future.done() or future.exception():
        return None
    return future.result()


def _count(name: str) -> None:
    with LOCK:
        COUNTER[name] += 1


def ensure_dir(directory: Path) -> None:
    """Create the cache directory and its missing parents with mode 0700. An existing directory
    is not touched."""
    missing = [folder for folder in (directory, *directory.parents) if not folder.exists()]
    for folder in reversed(missing):
        folder.mkdir(mode=0o700, exist_ok=True)


def _delete(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()


def read(
    path: Path, ttl: float | None, valid: Callable[[str], bool] | None = None
) -> tuple[str, float] | None:
    """The record text and its age in seconds, or None for a miss. A symlink, an unusual file,
    a record dated in the future and one older than `ttl` are misses. A record that cannot be
    read, is not UTF-8 or fails `valid` is deleted (the next read downloads it again), unless it
    was being replaced meanwhile (`_replaced_meanwhile`). Line ends stay as they came (`newline`, in
    `write` too): a text from the cache must equal the one from the network."""
    delete_partials(path.parent)
    try:
        info = path.lstat()
    except OSError:
        return None
    age = time.time() - info.st_mtime
    if not stat.S_ISREG(info.st_mode) or age < 0 or (ttl is not None and age >= ttl):
        return None
    try:
        with os.fdopen(open_no_link(path, os.O_RDONLY), encoding="utf-8", newline="") as f:
            text = f.read()
    except OSError as error:
        if _replaced_meanwhile(error):  # a miss; keep what is there
            return None
        text = None
    except ValueError:  # including UnicodeDecodeError
        text = None
    if text is None or (valid is not None and not valid(text)):
        _delete(path)
        return None
    return text, age


def _replaced_meanwhile(error: OSError) -> bool:
    """Whether the open failed because another run deleted or replaces the record. Everywhere: it
    is gone (pruning, another run). Windows also: permission denied, because a file that is
    being replaced cannot be opened there. On POSIX permission denied means a broken record."""
    if isinstance(error, FileNotFoundError):
        return True
    return sys.platform == "win32" and isinstance(error, PermissionError)


def write(path: Path, text: str) -> str:
    """Atomic write: directory 0700, an exclusive temporary file in the same directory, then
    `replace` (a link at the target is not followed; a file takes its place). A failure is not
    fatal: it returns a note (empty on success)."""
    temp = None
    try:
        ensure_dir(path.parent)
        delete_partials(path.parent)
        descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".write-", suffix=".tmp")
        temp = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        temp.replace(path)
    except OSError as error:
        if temp is not None:
            _delete(temp)
        return f"could not write the cache ({type(error).__name__})"
    return ""


def is_storable(text: str) -> bool:
    """Whether an answer may go into the cache: it must parse as JSON (not broken or cut off) and
    must not be a search that GitHub reports as incomplete (`incomplete_results: true`; such a
    record on disk is a miss too and is deleted)."""
    try:
        data = net.read_json(text, kind=object)
    except net.Unavailable:
        return False
    return not (isinstance(data, dict) and data.get("incomplete_results") is True)


def _stale_partial(entry: os.DirEntry[str]) -> bool:
    try:
        age = time.time() - entry.stat(follow_symlinks=False).st_mtime
    except OSError:
        return False
    return entry.name.startswith(".write-") and entry.name.endswith(".tmp") and age > PARTIAL_AGE


def delete_partials(directory: Path) -> None:
    """Delete the unfinished writes (`.write-*.tmp`) in the directory that are older than
    `PARTIAL_AGE`. It runs once per directory in this process (`read` and `write` call it)."""
    with BUDGET_LOCK:
        if directory in CLEANED_DIRS:
            return
        CLEANED_DIRS.add(directory)
    with contextlib.suppress(OSError):
        for entry in [child for child in os.scandir(directory) if _stale_partial(child)]:
            _delete(Path(entry.path))


def prune(directory: Path, ttl: float, size_max: int) -> int:
    """Delete expired and future-dated records and unfinished temporary files. If what remains
    is larger than `size_max` bytes, delete the oldest first. Returns the remaining total (0 if the
    directory cannot be scanned). Errors are not fatal."""
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return 0
    now = time.time()
    remaining = []
    for entry in entries:
        with contextlib.suppress(OSError):
            info = entry.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode):
                continue
            age = now - info.st_mtime
            is_partial = entry.name.startswith(".write-")  # maybe still being written
            is_dead = age > PARTIAL_AGE if is_partial else not 0 <= age < ttl
            if is_dead:
                _delete(Path(entry.path))
            elif not is_partial:
                remaining.append((info.st_mtime, info.st_size, Path(entry.path)))
    total = sum(size for _, size, _ in remaining)
    for _, size, path in sorted(remaining):
        if total <= size_max:
            break
        _delete(path)
        total -= size
    return total


def _write_within_budget(directory: Path, file: Path, text: str) -> str:
    """Reserve space in the budget. If that passes the cap, scan the directory once and prune
    the oldest records down to `LOW` of the cap. Then write. All three steps run under one lock
    (space reserved by another writer that has not written yet is not lost in the pruning; the
    scan happens only on overflow). Returns what `write` returns."""
    size = len(text.encode())
    with BUDGET_LOCK:
        BUDGET["total"] += size
        if BUDGET["total"] > DISK_MAX:
            target = max(0, int(DISK_MAX * LOW) - size)
            BUDGET["total"] = prune(directory, TTL, target) + size
        return write(file, text)


@contextlib.contextmanager
def enabled(directory: Path | None) -> Iterator[dict[str, int]]:
    """With a `directory`, the cache is on during the block. Yields the counts of calls that came
    from disk, from the network and that could not be written to disk."""
    if directory is not None:
        BUDGET["total"] = prune(directory, TTL, DISK_MAX)
    STATE["dir"] = directory
    COUNTER.update(disk=0, network=0, unwritable=0)
    try:
        yield COUNTER
    finally:
        STATE["dir"] = None


def github(path: str, param: dict[str, str | int] | None = None, raw: bool = False) -> str:
    """Same signature as `net.github`; with the cache on, it looks on disk first."""
    directory = STATE["dir"]
    if directory is None:
        return net.github(path, param, raw)
    key = json.dumps([path, param or {}, raw], sort_keys=True, ensure_ascii=False)
    file = directory / f"{hashlib.sha256(key.encode()).hexdigest()}.txt"
    if (record := read(file, TTL, None if raw else is_storable)) is not None:
        _count("disk")
        return record[0]
    text = net.github(path, param, raw)
    _count("network")
    if (raw or is_storable(text)) and _write_within_budget(directory, file, text):
        _count("unwritable")
    return text
