"""Process calls and the packaged data directory, shared by the adapters."""

import contextlib
import contextvars
import os
import signal
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"  # packaged settings, lists and schemas
ProcessError = subprocess.CalledProcessError  # callers catch these without importing subprocess
ProcessTimeout = subprocess.TimeoutExpired
ENV_NAMES = ("PATH", "HOME", "LANG", "USER")  # the only variables a model CLI gets (no identity)
TERMINATION_WAIT = 2.0  # seconds from SIGTERM to SIGKILL
LIVE: set[subprocess.Popen[str]] = set()  # running child processes (their groups close on Ctrl-C)
LIVE_LOCK = threading.Lock()  # guards LIVE and the shutdown flag (blocking starts stay outside)
SHUTDOWN = {"active": False}  # `kill_children` sets it: no new process starts after that
CANCEL_TOKEN: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "token", default=None
)
WITH_TOKEN: dict[subprocess.Popen[str], threading.Event] = {}  # processes of cancellable threads


class ShuttingDown(OSError):
    """The command is shutting down (Ctrl-C): no new child process was started."""


def _group_alive(process: subprocess.Popen[str]) -> bool:
    """Whether any process of the group is still alive. The leader is reaped first, so its
    zombie does not make the group look alive."""
    process.poll()
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _close_groups(processes: list[subprocess.Popen[str]]) -> None:
    """SIGTERM the whole process group of each process, grandchildren included (for example the
    binary that a node wrapper starts). Wait up to `TERMINATION_WAIT` for the groups to end (not
    only the leader), then SIGKILL the members that are still alive, so a child that ignores
    SIGTERM cannot stay behind. A group that is already gone is skipped silently."""
    for process in processes:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGTERM)
    last = time.monotonic() + TERMINATION_WAIT
    while (remaining := [s for s in processes if _group_alive(s)]) and time.monotonic() < last:
        time.sleep(0.02)
    for process in remaining:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)


def kill_children() -> None:
    """Close every running process group (on Ctrl-C, before the command exits, so that no
    process stays orphaned). No new child process starts after this (`ShuttingDown`)."""
    with LIVE_LOCK:
        SHUTDOWN["active"] = True
        live = list(LIVE)
    _close_groups(live)


@contextlib.contextmanager
def cancellable(token: threading.Event) -> Iterator[None]:
    """Processes started in this block (in this thread) are closed with their group by
    `cancel(token)`. Once the token is set, no new process starts (`ShuttingDown`). Meant for the
    slower of two concurrent model calls."""
    reset_token = CANCEL_TOKEN.set(token)
    try:
        yield
    finally:
        CANCEL_TOKEN.reset(reset_token)


def cancel(token: threading.Event) -> None:
    """Close the process groups of the token (grandchildren included). No process starts in
    that block afterwards."""
    with LIVE_LOCK:
        token.set()
        target = [s for s, t in WITH_TOKEN.items() if t is token]
    _close_groups(target)


def _register(process: subprocess.Popen[str]) -> bool:
    """Add the process to `LIVE` (and to `WITH_TOKEN` if the thread has a token). Returns False
    when shutdown began or the token is set: the process that started late is then closed."""
    with LIVE_LOCK:
        if _stopping():
            return False
        LIVE.add(process)
        if token := CANCEL_TOKEN.get():
            WITH_TOKEN[process] = token
    return True


def _stopping() -> bool:
    """Whether shutdown began or this thread's token was set (call with the lock held)."""
    return SHUTDOWN["active"] or bool((token := CANCEL_TOKEN.get()) and token.is_set())


@contextlib.contextmanager
def _defer_sigint() -> Iterator[None]:
    """In the main thread, hold SIGINT until the block ends and then send it again, so that a
    Ctrl-C between start and registration cannot leave an orphan. `pthread_sigmask` is not
    enough: Python runs its handler in the main thread, whichever thread got the signal."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    incoming: list[int] = []
    old = signal.signal(signal.SIGINT, lambda number, _frame: incoming.append(number))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.SIG_DFL if old is None else old)
        if incoming:
            signal.raise_signal(signal.SIGINT)


def _start(
    command: list[str], given: str | None, env: "Environment | None"
) -> subprocess.Popen[str]:
    """Start the process and register it in `LIVE`. `Popen` can block, so it runs outside the
    lock (shutdown does not wait for it). If shutdown began before the registration, the process
    that started late is closed (`ShuttingDown`)."""
    with LIVE_LOCK:
        if _stopping():
            raise ShuttingDown("shutting down: no new process started")
    with _defer_sigint():
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE if given is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
            cwd=env.directory if env else None,
            env=env.variables if env else None,
        )
        late = not _register(process)
    if late:
        with process:
            _close_groups([process])
        raise ShuttingDown("shutting down: a process that started late was closed")
    return process


def _run_in_group(
    command: list[str], given: str | None, timeout: float | None, env: "Environment | None" = None
) -> tuple[int, str, str]:
    """Run without a shell, in its own process group (a new session): (code, stdout, stderr).
    On timeout or interrupt the whole group is closed, then TimeoutExpired (or the interrupt) is
    raised again. Starting and registering happen in `_start`: once shutdown began, no process
    starts, or the one that started late is closed (`ShuttingDown`)."""
    process = _start(command, given, env)
    with process:
        try:
            output, error = process.communicate(given, timeout=timeout)
        except BaseException:
            _close_groups([process])
            raise
        finally:
            with LIVE_LOCK:
                LIVE.discard(process)
                WITH_TOKEN.pop(process, None)
    return process.returncode, output, error


def run(command: list[str], timeout: float | None = None, given: str | None = None) -> str:
    """Run the command without a shell, with a list of arguments, and return its stdout.
    `given` is written to stdin (an empty string closes stdin; None inherits it).

    Raises CalledProcessError on failure and TimeoutExpired on timeout. The process runs in its
    own group; on timeout the group is closed with its grandchildren (`_run_in_group`).
    """
    code, output, error = _run_in_group(command, given, timeout)
    if code:
        raise subprocess.CalledProcessError(code, command, output=output, stderr=error)
    return output


@dataclass(frozen=True)
class Environment:
    """The environment of a model CLI run: working directory, the variables that are set
    explicitly (nothing is inherited from the parent), stdin (closed if empty) and the time box."""

    directory: Path
    variables: dict[str, str]
    given: str = ""
    timeout: float = 600


def minimal_env() -> dict[str, str]:
    """Only the variables in `ENV_NAMES`: no token or identity variable passes."""
    return {name: os.environ[name] for name in ENV_NAMES if name in os.environ}


def execute(command: list[str], env: Environment) -> tuple[int, str, str]:
    """Run the command in the given environment without a shell. Returns the exit code, stdout
    and stderr (the output is not lost on the error path either). On timeout TimeoutExpired is
    raised, with the process group and its grandchildren already closed."""
    return _run_in_group(command, env.given, env.timeout, env)
