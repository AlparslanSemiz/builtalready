"""Process calls and the packaged data directory, shared by the adapters."""

import contextlib
import contextvars
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from builtalready.infra import outgoing, process_tree, windows_job

ProcessError = subprocess.CalledProcessError  # callers catch these without importing subprocess
ProcessTimeout = subprocess.TimeoutExpired
# The only variables a model CLI gets: no token. The folders of its own login and the proxy decide
# which account and which way it uses; without them it would silently take another one.
ENV_NAMES = (
    "PATH", "HOME", "LANG", "USER", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
    "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy",
    # the user's own switches against telemetry of these programs
    "DO_NOT_TRACK", "DISABLE_TELEMETRY", "DISABLE_ERROR_REPORTING",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
)  # fmt: skip
# Windows also needs these to start a program at all (system folder, `cmd.exe` for npm shims,
# PATHEXT) and to find the CLI's own login and temporary folder in the user profile.
WINDOWS_ENV_NAMES = (
    "SYSTEMROOT", "COMSPEC", "PATHEXT", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
)  # fmt: skip
LIVE: set[subprocess.Popen[str]] = set()  # running child processes (their groups close on Ctrl-C)
# Guards LIVE and the shutdown flag (blocking starts stay outside). Re-entrant: a signal handler
# runs in the main thread, which may hold it.
LIVE_LOCK = threading.RLock()
SHUTDOWN = {"active": False}  # `kill_children` sets it: no new process starts after that
CANCEL_TOKEN: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "token", default=None
)
WITH_TOKEN: dict[subprocess.Popen[str], threading.Event] = {}  # processes of cancellable threads
HANGUP: tuple[signal.Signals, ...] = (
    (signal.SIGHUP,) if sys.platform != "win32" else ()
)  # the terminal was closed
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, *HANGUP)


@dataclass(frozen=True)
class Environment:
    """The environment of a model CLI run: working directory, the variables that are set
    explicitly (nothing is inherited from the parent), stdin (closed if empty) and the time box."""

    directory: Path
    variables: dict[str, str]
    given: str = ""
    timeout: float = 600


class ShuttingDown(OSError):
    """The command is shutting down (Ctrl-C): no new child process was started."""


class NotInstalled(FileNotFoundError):
    """The program is not on this machine (not found in PATH)."""


def not_started(program: str, error: OSError) -> str:
    """The short reason for a program that could not start, in fixed words (no outside text;
    nothing after a colon, which `limits.reason_of` would cut). `ShuttingDown` is no failure of
    the program: it is raised again, so a cancelled call does not fall back to another family."""
    if isinstance(error, ShuttingDown):
        raise error
    if isinstance(error, NotInstalled):
        return f"{program} is not installed"
    if isinstance(error, process_tree.UnsafeArgument):
        return f"{program} is a .cmd file that Windows cannot call safely (install the .exe build)"
    return f"{program} did not run ({type(error).__name__})"


def kill_children() -> None:
    """Close every running process group (on Ctrl-C, before the command exits, so that no
    process stays orphaned). No new child process starts after this (`ShuttingDown`)."""
    with LIVE_LOCK:
        SHUTDOWN["active"] = True
        live = list(LIVE)
    process_tree.close(live)


def ignore_stops() -> None:
    """From here on no stop signal is answered (main thread): a second Ctrl-C must not break the
    shutdown between SIGTERM and SIGKILL."""
    for number in STOP_SIGNALS:
        signal.signal(number, signal.SIG_IGN)


@contextlib.contextmanager
def close_children_on(*numbers: signal.Signals) -> Iterator[None]:
    """Inside the block these signals close every child process group first and then end the
    command as they do without a handler. A signal that the parent ignores (`nohup`) stays
    ignored. After the block every stop signal has its earlier handler again."""
    previous = {number: signal.getsignal(number) for number in STOP_SIGNALS}
    for number in numbers:
        if previous[number] != signal.SIG_IGN:
            signal.signal(number, _close_and_end)
    try:
        yield
    finally:
        for number, handler in previous.items():
            signal.signal(number, signal.SIG_DFL if handler is None else handler)


def _close_and_end(number: int, _frame: object) -> None:
    ignore_stops()
    kill_children()
    signal.signal(number, signal.SIG_DFL)
    signal.raise_signal(number)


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
        target = [child for child, event in WITH_TOKEN.items() if event is token]
    process_tree.close(target)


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


def _forget(process: subprocess.Popen[str]) -> None:
    """The process has ended: nothing is left to close."""
    with LIVE_LOCK:
        LIVE.discard(process)
        WITH_TOKEN.pop(process, None)


def _stopping() -> bool:
    """Whether shutdown began or this thread's token was set (call with the lock held)."""
    token = CANCEL_TOKEN.get()
    return SHUTDOWN["active"] or (token is not None and token.is_set())


@contextlib.contextmanager
def _defer_sigint() -> Iterator[None]:
    """In the main thread, hold SIGINT until the block ends and then send it again, so that a
    Ctrl-C between start and registration cannot leave an orphan. `pthread_sigmask` is not
    enough: Python runs its handler in the main thread, whichever thread got the signal."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    incoming: list[int] = []
    previous = signal.signal(signal.SIGINT, lambda number, _frame: incoming.append(number))
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, signal.SIG_DFL if previous is None else previous)
        if incoming:
            signal.raise_signal(signal.SIGINT)


def _popen(command: list[str], given: str | None, env: Environment | None) -> subprocess.Popen[str]:
    """`Popen` without a shell, in a group of its own; a program that is not found raises
    `NotInstalled`."""
    try:
        process = subprocess.Popen(
            process_tree.program(command),
            stdin=subprocess.PIPE if given is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **process_tree.text_options(),
            **process_tree.group_options(),
            cwd=env.directory if env else None,
            env=env.variables if env else None,
        )
    except FileNotFoundError as error:
        raise NotInstalled(f"not installed: {command[0]}") from error
    windows_job.add(process)
    return process


def _start(command: list[str], given: str | None, env: Environment | None) -> subprocess.Popen[str]:
    """Start the process and register it in `LIVE`. `Popen` can block, so it runs outside the
    lock (shutdown does not wait for it). If shutdown began before the registration, the process
    that started late is closed (`ShuttingDown`)."""
    with LIVE_LOCK:
        if _stopping():
            raise ShuttingDown("shutting down: no new process started")
    with _defer_sigint():
        process = _popen(command, given, env)
        late = not _register(process)
    if late:
        with process:
            process_tree.close([process])
        raise ShuttingDown("shutting down: a process that started late was closed")
    return process


def _run_in_group(
    command: list[str], given: str | None, timeout: float | None, env: Environment | None = None
) -> tuple[int, str, str]:
    """Run without a shell, in its own process group (a new session): (code, stdout, stderr).
    On timeout or interrupt the whole group is closed, then TimeoutExpired (or the interrupt) is
    raised again. Starting and registering happen in `_start`: once shutdown began, no process
    starts, or the one that started late is closed (`ShuttingDown`)."""
    outgoing.check_process(command, given)
    process = _start(command, given, env)
    with process:
        try:
            output, error = process.communicate(given, timeout=timeout)
        except BaseException:
            process_tree.close([process])  # broken by a second Ctrl-C: still in `LIVE`, so
            _forget(process)  # `kill_children` closes it
            raise
        _forget(process)
    return process.returncode, output, error


def run(
    command: list[str],
    timeout: float | None = None,
    given: str | None = None,
    variables: dict[str, str] | None = None,
) -> str:
    """Run the command without a shell, with a list of arguments, and return its stdout.
    `given` is written to stdin (an empty string closes stdin; None inherits it).
    `variables` is the whole environment of the process (None: that of this one).

    Raises CalledProcessError on failure and TimeoutExpired on timeout. The process runs in its
    own group; on timeout the group is closed with its grandchildren (`_run_in_group`).
    """
    env = Environment(Path(), variables) if variables is not None else None
    code, output, error = _run_in_group(command, given, timeout, env)
    if code:
        raise subprocess.CalledProcessError(code, command, output=output, stderr=error)
    return output


def minimal_env() -> dict[str, str]:
    """Only the variables in `ENV_NAMES` (on Windows also `WINDOWS_ENV_NAMES`): no token
    variable passes."""
    names = (*ENV_NAMES, *WINDOWS_ENV_NAMES) if sys.platform == "win32" else ENV_NAMES
    return {name: os.environ[name] for name in names if name in os.environ}


def execute(command: list[str], env: Environment) -> tuple[int, str, str]:
    """Run the command in the given environment without a shell. Returns the exit code, stdout
    and stderr (the output is not lost on the error path either). On timeout TimeoutExpired is
    raised, with the process group and its grandchildren already closed."""
    return _run_in_group(command, env.given, env.timeout, env)
