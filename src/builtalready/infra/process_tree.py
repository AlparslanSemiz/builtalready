"""A child process together with its descendants: how it starts in a group of its own, how that
group is closed and how the program is found. This is the only place where POSIX and Windows
differ; `process` builds on it.

POSIX: the child starts a new session (its own process group). Closing sends SIGTERM to the
group, waits up to `TERMINATION_WAIT` for the whole group, then sends SIGKILL to what is left.

Windows: the standard library has no tree kill (`Popen.kill` ends only the child). The child
starts in a new process group, so a Ctrl-C in the console does not reach it (`kill_children`
closes it), and `taskkill /T /F`, which ships with Windows, ends it with its descendants. There is
no SIGTERM step: a console program has nothing it must answer, so it is ended at once.
Not covered on Windows: `taskkill` follows the parent links, so a descendant whose parent has
already ended is not found, and when the child itself has ended, its descendants that still run
are not looked for. A job object would close that gap; it is not built, because it needs
`ctypes` code that cannot be verified beyond the test runner."""

import contextlib
import ctypes
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path, PureWindowsPath
from typing import Any

TERMINATION_WAIT = 2.0  # seconds from SIGTERM to SIGKILL (POSIX)
# The wait in effect. `builtalready mcp` raises it: its children are `builtalready` itself, which
# needs the wait above to close its own children (other groups; a SIGKILL would leave them behind).
WAIT = {"seconds": TERMINATION_WAIT}
BATCH = (".bat", ".cmd")
# What `cmd.exe` cannot read as a command, whatever the quoting: no quotes, `%`, `!`, `^`, `&`,
# `|`, `<`, `>`, brackets or line breaks.
PLAIN_ARGUMENT = re.compile(r"[\w\-.,:=/\\{}+@~ ]*")


class UnsafeArgument(OSError):
    """A Windows batch file (`.cmd`, `.bat`, for example an npm shim) runs through `cmd.exe`,
    which would read some characters of its arguments as commands. Such a call does not start."""


def _no_window() -> int:
    """Windows: the flag that keeps a child from opening a console window, needed only when this
    process has no console (started by an MCP client or an agent). With a console the child shares
    it and must keep it: closing the terminal then ends the child too."""
    if sys.platform != "win32" or ctypes.windll.kernel32.GetConsoleCP():
        return 0
    return subprocess.CREATE_NO_WINDOW


def group_options() -> dict[str, Any]:
    """The `Popen` arguments that start the child in a group of its own, without a new window."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | _no_window()}
    return {"start_new_session": True}


def find(name: str) -> str | None:
    """Where the program `name` is, or None; every lookup of a program goes through here.
    POSIX: `shutil.which`. Windows: only the absolute folders of PATH, with the extensions of
    PATHEXT; never the current directory or a relative entry, where a file from outside could
    lie (`shutil.which` and `CreateProcess` look in the current directory first)."""
    if sys.platform != "win32":
        return shutil.which(name)
    path = Path(name)
    folders = os.environ.get("PATH", "").split(os.pathsep)
    candidates = [path] if path.name != name else [Path(f) / path for f in folders if f]
    # A path with a folder is looked up there only (no current directory; PATHEXT applies).
    for candidate in candidates:
        if candidate.is_absolute() and (hit := shutil.which(candidate)):
            return hit
    return None


def text_options() -> dict[str, Any]:
    """The `Popen` arguments for text pipes. POSIX: the locale's encoding, as before. Windows:
    UTF-8, which the CLIs speak; the code page would garble or refuse other characters."""
    if sys.platform == "win32":
        return {"encoding": "utf-8"}
    return {"text": True}


def program(command: list[str]) -> list[str]:
    """The command as it is started. POSIX: unchanged (exec looks the name up in PATH). Windows:
    the program comes from `find` (`CreateProcess` would try only `.exe`, and the current
    directory first) and a batch file gets only plain arguments (`check_batch`). A missing
    program raises `FileNotFoundError`, as `Popen` would."""
    if sys.platform != "win32":
        return command
    if (found := find(command[0])) is None:
        raise FileNotFoundError(f"program not found: {command[0]}")
    check_batch(found, command[1:])
    return [found, *command[1:]]


def check_batch(path: str, arguments: list[str]) -> None:
    """Raise `UnsafeArgument` if `path` is a batch file and an argument is not plain text."""
    if Path(path).suffix.lower() not in BATCH:
        return
    if unsafe := [arg for arg in arguments if not PLAIN_ARGUMENT.fullmatch(arg)]:
        raise UnsafeArgument(
            f"{Path(path).name} is a batch file; cmd.exe could read {len(unsafe)} of its "
            "arguments as commands, so it does not start (install the program as an .exe)"
        )


def close(processes: list[subprocess.Popen[str]]) -> None:
    """End each process with its descendants (`group_options` started them in a group). A process
    that has already ended is skipped silently."""
    if sys.platform == "win32":
        _end_trees(processes)
    else:
        _close_groups(processes)


def taskkill_path(system_root: str) -> str:
    """`taskkill.exe` in the system folder. An empty or relative SYSTEMROOT would make Windows
    look the program up from the current directory: the default folder is used instead."""
    root = system_root if PureWindowsPath(system_root).is_absolute() else r"C:\Windows"
    return str(PureWindowsPath(root, "System32", "taskkill.exe"))


def _end_trees(processes: list[subprocess.Popen[str]]) -> None:
    """Windows: `taskkill /T /F` from the system folder (not from PATH), then `Popen.kill` for a
    child that is still alive. A running child keeps its handle open, so its pid is not reused."""
    taskkill = taskkill_path(os.environ.get("SYSTEMROOT", ""))
    for process in processes:
        if process.poll() is not None:
            continue
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [taskkill, "/T", "/F", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,  # under `builtalready mcp` stdin is the protocol
                capture_output=True,
                timeout=TERMINATION_WAIT,
                check=False,
                creationflags=_no_window(),
            )
        if process.poll() is None:
            with contextlib.suppress(OSError):
                process.kill()


def _group_alive(process: subprocess.Popen[str]) -> bool:
    """POSIX: whether any process of the group is still alive. The leader is reaped first, so
    its zombie does not make the group look alive."""
    process.poll()
    try:
        os.killpg(process.pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _close_groups(processes: list[subprocess.Popen[str]]) -> None:
    """POSIX: SIGTERM the whole process group of each process, grandchildren included (for
    example the binary that a node wrapper starts). Wait up to `WAIT` for the groups
    to end (not only the leader), then SIGKILL the members that are still alive, so a child that
    ignores SIGTERM cannot stay behind."""
    for process in processes:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + WAIT["seconds"]
    remaining = [child for child in processes if _group_alive(child)]
    while remaining and time.monotonic() < deadline:
        time.sleep(0.02)
        remaining = [child for child in processes if _group_alive(child)]
    for process in remaining:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
