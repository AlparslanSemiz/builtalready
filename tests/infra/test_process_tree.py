"""Child processes on every platform: a time box ends the child with its grandchild; on Windows
the program is found in PATH (not in the current directory) and a batch file gets no argument
that `cmd.exe` could read as a command."""

import os
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from builtalready.infra import github_cli, process, process_tree
from builtalready.infra.process import ProcessTimeout, run
from builtalready.infra.process_tree import (
    UnsafeArgument,
    check_batch,
    find,
    group_options,
    program,
    taskkill_path,
    text_options,
)
from builtalready.llm import codex_cli

GRANDCHILD = (
    "import sys, time\nwhile True:\n    open(sys.argv[1], 'a').write('.')\n    time.sleep(0.05)"
)
CHILD = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]])\n"
    "time.sleep(60)"
)


def test_a_time_box_ends_the_child_and_its_grandchild(tmp_path):
    beat = tmp_path / "beat"
    with pytest.raises(ProcessTimeout):
        run([sys.executable, "-c", CHILD, GRANDCHILD, str(beat)], timeout=4)
    size = beat.stat().st_size  # the grandchild was running
    time.sleep(0.5)
    assert size and beat.stat().st_size == size  # and is gone


@pytest.mark.skipif(sys.platform != "win32", reason="job objects exist only on Windows")
def test_a_time_box_ends_the_grandchild_also_when_taskkill_gives_no_help(tmp_path, monkeypatch):
    """A slow `taskkill` left the grandchild alive, and it kept the output pipe open: the command
    waited without an end."""
    monkeypatch.setattr(process_tree, "taskkill_path", lambda _root: str(tmp_path / "none.exe"))
    beat = tmp_path / "beat"
    with pytest.raises(ProcessTimeout):
        run([sys.executable, "-c", CHILD, GRANDCHILD, str(beat)], timeout=4)
    size = beat.stat().st_size
    time.sleep(0.5)
    assert size and beat.stat().st_size == size


@pytest.mark.parametrize("argument", ['a"b', "%PATH%", "x&calc", "a|b", "^x", "!x!", "(x)", "a\nb"])
def test_a_batch_file_gets_no_argument_that_cmd_could_read_as_a_command(argument):
    with pytest.raises(UnsafeArgument):
        check_batch(r"C:\npm\codex.CMD", ["exec", argument])
    check_batch(r"C:\bin\codex.exe", ["exec", argument])  # an .exe parses its own arguments


def test_the_codex_call_passes_through_an_npm_shim():
    folder = r"C:\Users\someone\AppData\Local\Temp\builtalready-codex-k2_x9"
    argv = codex_cli._argv("codex", folder, rf"{folder}\schema.json", rf"{folder}\answer.json")
    check_batch(r"C:\npm\codex.cmd", argv[1:])


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows looks the program up itself")
def test_windows_finds_the_program_in_path_not_in_the_current_directory(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "tool.cmd").write_text("@echo off\n")
    (tmp_path / "tool.cmd").write_text("@echo off\n")  # planted in the working directory
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", f".;{tmp_path / 'bin'}")
    found, argument = program(["tool", "-x"])
    assert os.path.normcase(found) == os.path.normcase(tmp_path / "bin" / "tool.cmd")
    assert argument == "-x"
    monkeypatch.setenv("PATH", ".")
    assert find("tool") is None  # what `status` reports and `gh` counts on
    with pytest.raises(FileNotFoundError):
        program(["tool"])


@pytest.mark.parametrize(
    ("root", "used"),
    [
        (r"D:\Win", r"D:\Win"),
        ("", r"C:\Windows"),
        ("Windows", r"C:\Windows"),
        ("\\", r"C:\Windows"),
    ],
)
def test_taskkill_comes_from_an_absolute_system_folder(root, used):
    assert taskkill_path(root) == used + r"\System32\taskkill.exe"


@pytest.mark.parametrize(
    ("platform", "options"), [("win32", {"encoding": "utf-8"}), ("darwin", {"text": True})]
)
def test_only_windows_forces_utf8_on_the_pipes(monkeypatch, platform, options):
    """POSIX keeps the locale's encoding as before; Windows would get its code page."""
    monkeypatch.setattr(sys, "platform", platform)
    assert text_options() == options


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows opens console windows")
def test_a_child_opens_no_window_and_keeps_the_console_of_its_parent(monkeypatch):
    """Seen on a desktop: a window that flashed for every call of a search without a console. A
    child with a hidden console of its own would outlive a closed terminal."""
    hidden = subprocess.CREATE_NO_WINDOW
    for code_page, expected in ((0, hidden), (65001, 0)):  # 0: this process has no console
        kernel = SimpleNamespace(GetConsoleCP=lambda value=code_page: value)
        monkeypatch.setattr(process_tree.ctypes, "windll", SimpleNamespace(kernel32=kernel))
        assert group_options()["creationflags"] & hidden == expected


@pytest.mark.parametrize(("own", "expected"), [(None, "false"), ("log", "log")])
def test_gh_runs_without_its_telemetry_unless_the_user_set_it(monkeypatch, own, expected):
    monkeypatch.delenv("GH_TELEMETRY", raising=False)
    if own:
        monkeypatch.setenv("GH_TELEMETRY", own)
    monkeypatch.setenv("KEPT", "yes")  # the rest of the environment (login, proxy) passes
    real = github_cli.run
    monkeypatch.setenv("GH_HOST", "github.company.example")  # its "public" is internal
    code = "import os; print(*(os.environ[k] for k in ('GH_TELEMETRY', 'KEPT', 'GH_HOST')))"
    monkeypatch.setattr(
        github_cli, "run", lambda command, *rest: real([sys.executable, "-c", code], *rest)
    )
    assert github_cli.gh("api", timeout=20).split() == [expected, "yes", "github.com"]


def test_shutting_down_closes_a_running_child_and_starts_no_new_one(monkeypatch):
    """What Ctrl-C does: `kill_children` ends every child that was started."""
    monkeypatch.setitem(process.SHUTDOWN, "active", False)
    monkeypatch.setattr(process, "LIVE", set())
    ended: list[BaseException] = []
    command = [sys.executable, "-c", "import time; time.sleep(20)"]

    def work() -> None:
        try:
            run(command, timeout=15)
        except subprocess.CalledProcessError as error:  # killed: a non-zero exit
            ended.append(error)

    worker = threading.Thread(target=work)
    started = time.monotonic()
    worker.start()
    while not process.LIVE and time.monotonic() - started < 5:
        time.sleep(0.01)
    process.kill_children()
    worker.join(timeout=10)
    assert ended and time.monotonic() - started < 10  # not after its 20 s
    with pytest.raises(process.ShuttingDown):
        run(command)


def test_starting_a_child_leaves_the_ctrl_c_handler_as_it_was():
    before = signal.getsignal(signal.SIGINT)
    run([sys.executable, "-c", "pass"])
    assert signal.getsignal(signal.SIGINT) == before


def test_a_signal_that_the_parent_ignores_stays_ignored():
    """`nohup` and background jobs: the command must not take the signal back."""
    previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        with process.close_children_on(signal.SIGTERM):
            assert signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_a_signal_that_is_not_ignored_closes_the_children_inside_the_block_only():
    before = signal.getsignal(signal.SIGTERM)
    with process.close_children_on(signal.SIGTERM):
        assert signal.getsignal(signal.SIGTERM) not in (before, signal.SIG_IGN)
    assert signal.getsignal(signal.SIGTERM) == before


def test_an_empty_environment_is_not_the_environment_of_this_process(monkeypatch):
    """`variables` is the whole environment: `{}` must not fall back to every variable, secrets
    included."""
    given = []
    monkeypatch.setattr(
        process, "_run_in_group", lambda *args: given.append(args[3]) or (0, "", "")
    )
    process.run(["x"], variables={})
    process.run(["x"])
    assert given[0] is not None and given[0].variables == {}
    assert given[1] is None  # inherited on purpose
