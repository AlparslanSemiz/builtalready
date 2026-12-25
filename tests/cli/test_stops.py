"""A command that is stopped leaves no child process behind and is not stopped halfway: the
command runs for real, with a sleeping child in place of the search."""

import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from builtalready.cli import find, mcp_server
from builtalready.infra import process
from tests.platforms import WINDOWS

POSIX = pytest.mark.skipif(WINDOWS, reason="signals and process groups of POSIX")
CHILD = "import os, sys, time; print(os.getpid(), file=open(sys.argv[1], 'w')); time.sleep(30)"
FIND = "from builtalready.cli import find; find._run = child; find.main([])"
SERVER = """
from types import SimpleNamespace
from builtalready.cli import mcp_server
mcp_server.build = lambda: SimpleNamespace(run=lambda: child(None))
mcp_server.main([])
"""


def _started(path):
    """The process id that the child wrote, once it runs."""
    end = time.monotonic() + 10
    while time.monotonic() < end:
        with contextlib.suppress(FileNotFoundError):
            if (text := path.read_text()).endswith("\n"):
                return int(text)
        time.sleep(0.01)
    return pytest.fail("the child did not start")


def _gone(pid):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.01)
    os.kill(pid, signal.SIGKILL)
    return False


@POSIX
@pytest.mark.parametrize(
    ("command", "number"),
    [(FIND, "SIGHUP"), (SERVER, "SIGHUP"), (SERVER, "SIGTERM"), (SERVER, "SIGINT")],
)
def test_a_signal_closes_the_children_and_then_ends_the_command(tmp_path, command, number):
    number, pid_file = getattr(signal, number), tmp_path / "pid"
    run = f"process.run({[sys.executable, '-c', CHILD, str(pid_file)]!r})"
    code = f"from builtalready.infra import process\nchild = lambda _: {run}\n{command}"
    with subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE) as parent:
        child = _started(pid_file)
        parent.send_signal(number)
        error = parent.communicate(timeout=10)[1]
    assert _gone(child)
    assert (parent.returncode, error) == (-number, b"")


STUBBORN = f"import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); {CHILD}"
QUICK = "from builtalready.infra import process_tree; process_tree.TERMINATION_WAIT = 0.4"
QUICK += "; process_tree.WAIT['seconds'] = 0.4"


@POSIX
def test_the_server_leaves_a_search_the_time_to_close_a_stubborn_child(tmp_path):
    """Three sessions: the server, the search command and a child of it that ignores SIGTERM."""
    pid_file = tmp_path / "pid"
    run = "from builtalready.infra import process\nchild = lambda _: process.run("
    search = f"{QUICK}\n{run}{[sys.executable, '-c', STUBBORN, str(pid_file)]!r})\n{FIND}"
    shorter = QUICK.replace("0.4", "0.2")  # without the longer wait the server is always first
    server = f"{shorter}\n{run}{[sys.executable, '-c', search]!r})\n{SERVER}"
    with subprocess.Popen([sys.executable, "-c", server]) as parent:
        child = _started(pid_file)
        parent.send_signal(signal.SIGTERM)
    assert _gone(child)


@POSIX
def test_a_second_ctrl_c_while_a_child_is_closed_leaves_nothing_behind(tmp_path):
    pid_file = tmp_path / "pid"
    command = [sys.executable, "-c", STUBBORN, str(pid_file)]
    code = f"{QUICK}\nfrom builtalready.infra import process\n"
    code += f"child = lambda _: process.run({command!r})\n{FIND}"
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE) as parent:
        child = _started(pid_file)
        parent.send_signal(signal.SIGINT)
        time.sleep(0.45)  # `communicate` waits 0.25 s first; then between SIGTERM and SIGKILL
        parent.send_signal(signal.SIGINT)
        output = parent.communicate(timeout=10)[0]
    assert _gone(child)
    assert parent.returncode == 130 and b"INTERRUPTED" in output


@POSIX
def test_a_signal_while_the_process_list_is_locked_does_not_hang():
    code = """
import signal
from builtalready.infra import process
with process.close_children_on(signal.SIGTERM), process.LIVE_LOCK:
    signal.raise_signal(signal.SIGTERM)
"""
    with subprocess.Popen([sys.executable, "-c", code]) as parent:
        try:
            assert parent.wait(timeout=5) == -signal.SIGTERM
        finally:
            parent.kill()


def test_the_exit_code_is_that_of_the_first_signal(monkeypatch):
    """Ctrl-C at the first instant of the answer to SIGTERM, before signals are ignored."""
    exit_info, early = [], [signal.SIGINT]

    def ignoring():
        if early:
            signal.raise_signal(early.pop())
        process.ignore_stops()

    monkeypatch.setattr(find, "_run", lambda _: signal.raise_signal(signal.SIGTERM))
    monkeypatch.setattr(find, "ignore_stops", ignoring)
    monkeypatch.setattr(find, "kill_children", lambda: None)
    monkeypatch.setattr(find.os, "_exit", exit_info.append)
    find.main([])
    assert exit_info == [143]


@POSIX
def test_a_hangup_that_the_parent_ignores_stays_ignored():
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)  # what `nohup` does
    try:
        with process.close_children_on(*process.HANGUP):
            assert signal.getsignal(signal.SIGHUP) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, previous)


def test_a_second_ctrl_c_does_not_break_the_shutdown(monkeypatch, capsys):
    exit_info, previous = [], signal.getsignal(signal.SIGINT)

    def interrupted(_argv):
        raise KeyboardInterrupt

    def closing():
        signal.raise_signal(signal.SIGINT)  # while the first one closes the children
        time.sleep(0)

    monkeypatch.setattr(find, "_run", interrupted)
    monkeypatch.setattr(find, "kill_children", closing)
    monkeypatch.setattr(find.os, "_exit", exit_info.append)
    with contextlib.suppress(KeyboardInterrupt):
        find.main([])
    assert exit_info == [130] and "INTERRUPTED" in capsys.readouterr().out
    assert signal.getsignal(signal.SIGINT) == previous


@POSIX
@pytest.mark.parametrize("gone", [False, True], ids=["the call is cancelled", "the client is gone"])
def test_a_search_that_nobody_waits_for_is_closed(tmp_path, monkeypatch, gone):
    from mcp import Client

    pid_file = tmp_path / "pid"
    command = [sys.executable, "-c", CHILD, str(pid_file)]
    monkeypatch.setattr(mcp_server, "run", lambda _, **options: process.run(command, **options))

    async def talk():
        async with Client(mcp_server.build()) as client:
            call = asyncio.create_task(client.call_tool("find_existing_tools", {"need": "x"}))
            child = await asyncio.to_thread(_started, pid_file)
            if not gone:
                call.cancel()
                assert await asyncio.to_thread(_gone, child)
        call.cancel()
        return child

    head = time.monotonic()
    assert _gone(asyncio.run(talk()))
    assert time.monotonic() - head < 10  # nothing waited for the 30 s of the child


@POSIX
def test_the_server_on_stdio_ends_with_its_client(tmp_path):
    """End to end over the pipes: the client closes them during a search."""
    pid_file = tmp_path / "pid"
    code = (
        "from builtalready.cli import mcp_server\nfrom builtalready.infra import process\n"
        f"command = {[sys.executable, '-c', CHILD, str(pid_file)]!r}\n"
        "mcp_server.run = lambda _, **options: process.run(command, **options)\n"
        "mcp_server.main([])"
    )
    about = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}}
    about["clientInfo"]["version"] = "1"
    search = {"name": "find_existing_tools", "arguments": {"need": "x"}}
    messages = [
        {"id": 1, "method": "initialize", "params": about},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": search},
    ]
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "text": True}
    lines = "".join(json.dumps({"jsonrpc": "2.0"} | message) + "\n" for message in messages)
    with subprocess.Popen([sys.executable, "-c", code], **pipes) as server:
        assert server.stdin
        server.stdin.write(lines)
        server.stdin.flush()
        child = _started(pid_file)
        server.communicate(timeout=10)  # closes standard input
    assert _gone(child) and server.returncode == 0
