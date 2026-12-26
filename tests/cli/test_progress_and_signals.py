"""While the command runs: one progress line per stage, and what Ctrl-C and SIGTERM leave behind."""

import signal
import sys
import time

import pytest

from builtalready.cli import find
from builtalready.infra import progress
from builtalready.search import pipeline

QUERY = "markdown link checker"


def test_progress_prints_one_line_per_stage_change_and_a_pulse_every_time(monkeypatch, capsys):
    monkeypatch.setitem(progress.PROGRESS, "head", time.monotonic())
    monkeypatch.setitem(progress.PROGRESS, "last", None)
    for stage in ("searching: a", "searching: b", "enriching: 3", "searching: c"):
        progress.progress(stage)
    progress.progress("waiting: model", True)
    progress.progress("waiting: model", True)
    rows = capsys.readouterr().err.splitlines()
    stages = [row.split("] ")[1] for row in rows]
    assert stages == ["searching: a", "enriching: 3", "searching: c", *["waiting: model"] * 2]


def test_the_command_prints_its_first_line_at_once_and_stdout_stays_clean(monkeypatch, capsys):
    # main sets it up; monkeypatch restores it at the end
    monkeypatch.setitem(progress.PROGRESS, "head", None)
    monkeypatch.setitem(progress.PROGRESS, "last", None)
    monkeypatch.setattr(pipeline, "scan", lambda *a, **k: pytest.fail("done"))
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    with pytest.raises(pytest.fail.Exception):
        find.main(["markdown link checker", "--json"])
    output = capsys.readouterr()
    assert "[  0 s] started: markdown link checker" in output.err and not output.out


def test_sigterm_prints_interrupted_to_stdout_and_exits_143(monkeypatch, capsys):
    monkeypatch.setitem(progress.PROGRESS, "head", None)
    exit_info, killed = [], []

    def interrupted(*_a, **_k):
        signal.raise_signal(signal.SIGTERM)  # os.kill would end the process on Windows
        time.sleep(0.5)  # the handler runs here
        return pytest.fail("SIGTERM was not handled")

    monkeypatch.setattr(pipeline, "scan", interrupted)
    monkeypatch.setattr(find, "kill_children", lambda: killed.append(1))

    def out_path(code):
        exit_info.append(code)
        raise SystemExit(code)

    monkeypatch.setattr(find.os, "_exit", out_path)
    previous = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        find.main(["markdown link checker"])
    assert exit_info == [143] and killed == [1]
    assert capsys.readouterr().out.startswith("builtalready: INTERRUPTED, no result")
    assert signal.getsignal(signal.SIGTERM) == previous  # the handler is back


def test_ctrl_c_prints_no_traceback_kills_the_children_and_exits_with_130(monkeypatch, capsys):
    killed, exit_info = [], []

    def interrupted(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "scan", interrupted)
    monkeypatch.setattr(find, "kill_children", lambda: killed.append(1))
    monkeypatch.setattr(find.os, "_exit", exit_info.append)
    find.main([QUERY])
    assert exit_info == [130] and killed == [1]
    error = capsys.readouterr().err
    assert "interrupted" in error and "Traceback" not in error
