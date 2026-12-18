"""A child process together with its descendants: how it starts in a group of its own, how that
group is closed and how the program is found. This is the only place where POSIX and Windows
differ; `process` builds on it.

POSIX: the child starts a new session (its own process group). Closing sends SIGTERM to the
group, waits up to `TERMINATION_WAIT` for the whole group, then sends SIGKILL to what is left.

Windows: the standard library has no tree kill (`Popen.kill` ends only the child). The child
starts in a new process group, so a Ctrl-C in the console does not reach it (`kill_children`
closes it), and `taskkill /T /F`, which ships with Windows, ends it with its descendants. There is
no SIGTERM step: a console program has nothing it must answer, so it is ended at once. A
descendant whose parent has already ended is no longer in the tree and is not found (`taskkill`
follows the parent links)."""

import contextlib
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

TERMINATION_WAIT = 2.0  # seconds from SIGTERM to SIGKILL (POSIX)
BATCH = (".bat", ".cmd")
# What `cmd.exe` cannot read as a command, whatever the quoting: no quotes, `%`, `!`, `^`, `&`,
# `|`, `<`, `>`, brackets or line breaks.
PLAIN_ARGUMENT = re.compile(r"[\w\-.,:=/\\{}+@~ ]*")


class UnsafeArgument(OSError):
    """A Windows batch file (`.cmd`, `.bat`, for example an npm shim) runs through `cmd.exe`,
    which would read some characters of its arguments as commands. Such a call does not start."""


def group_options() -> dict[str, Any]:
    """The `Popen` arguments that start the child in a group of its own."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def program(command: list[str]) -> list[str]:
    """The command as it is started. POSIX: unchanged (exec looks the name up in PATH). Windows:
    the name is looked up in the absolute folders of PATH with the extensions of PATHEXT
    (`CreateProcess` would try only `.exe`, and the current directory first, where a file from
    outside could lie); a batch file gets only plain arguments (`check_batch`). A missing program
    raises `FileNotFoundError`, as `Popen` would."""
    if sys.platform != "win32":
        return command
    name = Path(command[0])
    folders = os.environ.get("PATH", "").split(os.pathsep)
    candidates = [name] if name.name != command[0] else [Path(f) / name for f in folders if f]
    for candidate in candidates:
        # A path with a folder is looked up there only (no current directory, PATHEXT applies).
        if candidate.is_absolute() and (found := shutil.which(candidate)):
            check_batch(found, command[1:])
            return [found, *command[1:]]
    raise FileNotFoundError(f"program not found: {command[0]}")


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


def _end_trees(processes: list[subprocess.Popen[str]]) -> None:
    """Windows: `taskkill /T /F` from the system folder (not from PATH), then `Popen.kill` for a
    child that is still alive. A running child keeps its handle open, so its pid is not reused."""
    taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
    for process in processes:
        if process.poll() is not None:
            continue
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [str(taskkill), "/T", "/F", "/PID", str(process.pid)],
                capture_output=True,
                timeout=TERMINATION_WAIT,
                check=False,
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
    example the binary that a node wrapper starts). Wait up to `TERMINATION_WAIT` for the groups
    to end (not only the leader), then SIGKILL the members that are still alive, so a child that
    ignores SIGTERM cannot stay behind."""
    for process in processes:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + TERMINATION_WAIT
    while (
        remaining := [child for child in processes if _group_alive(child)]
    ) and time.monotonic() < deadline:
        time.sleep(0.02)
    for process in remaining:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
