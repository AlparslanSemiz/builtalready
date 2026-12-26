"""Windows job objects: a child and everything it starts are ended by one call.

`taskkill` follows parent links and can take seconds on a busy computer. A descendant that it
misses keeps the output pipe open, and the command would wait for that pipe without an end. A job
holds every descendant, also one whose parent has already ended.

A descendant that the child starts before `add` has returned is not in the job; `process_tree`
therefore uses `taskkill` when a process has no job. On POSIX nothing here does anything."""

import ctypes
import subprocess
import sys
import weakref

ACCESS = 0x0100 | 0x0001  # PROCESS_SET_QUOTA | PROCESS_TERMINATE: what adding to a job needs
JOBS: weakref.WeakKeyDictionary[subprocess.Popen[str], int] = weakref.WeakKeyDictionary()


def add(process: subprocess.Popen[str]) -> None:
    """Put a process that has just started into a job of its own. If Windows refuses, the process
    has no job. The job is freed together with the `Popen` object; that ends no process."""
    if sys.platform != "win32":
        return
    kernel = _kernel()
    if not (job := kernel.CreateJobObjectW(None, None)):
        return
    handle = kernel.OpenProcess(ACCESS, False, process.pid)
    is_added = bool(handle) and kernel.AssignProcessToJobObject(job, handle)
    if handle:
        kernel.CloseHandle(handle)
    if not is_added:
        kernel.CloseHandle(job)
        return
    JOBS[process] = job
    weakref.finalize(process, kernel.CloseHandle, job)


def end(process: subprocess.Popen[str]) -> bool:
    """End every process of the job; False if the process has none or Windows refuses."""
    if sys.platform != "win32" or (job := JOBS.get(process)) is None:
        return False
    return bool(_kernel().TerminateJobObject(job, 1))


def _kernel() -> "ctypes.WinDLL":
    """kernel32 with the argument types that 64-bit handles need."""
    handle, number = ctypes.c_void_p, ctypes.c_uint32
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateJobObjectW.argtypes = [handle, ctypes.c_wchar_p]
    kernel.CreateJobObjectW.restype = handle
    kernel.OpenProcess.argtypes = [number, ctypes.c_int, number]
    kernel.OpenProcess.restype = handle
    kernel.AssignProcessToJobObject.argtypes = [handle, handle]
    kernel.TerminateJobObject.argtypes = [handle, number]
    kernel.CloseHandle.argtypes = [handle]
    return kernel
