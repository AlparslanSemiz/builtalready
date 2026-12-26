"""While the command runs: one progress line per stage, and what Ctrl-C and SIGTERM leave behind."""

import signal
import sys
import threading
import time

import pytest

from builtalready import __main__
from builtalready.cli import find
from builtalready.core.wording import INTERRUPTED
from builtalready.infra import concurrency, progress
from builtalready.search import pipeline

QUERY = "markdown link checker"


def _stages(capsys):
    return [row.split("] ")[1] for row in capsys.readouterr().err.splitlines()]


def test_progress_prints_one_line_per_stage_change_and_none_twice(capsys):
    with progress.shown(True):
        for stage in ("searching: a", "searching: b", "enriching: 3", "searching: A"):
            progress.progress(stage)
        progress.progress("scoring: x")
        progress.progress("searching: c")
    assert _stages(capsys) == ["searching: a", "enriching: 3", "scoring: x", "searching: c"]


def test_a_silent_stage_gives_a_sign_of_life_with_a_count_if_there_is_one(monkeypatch, capsys):
    monkeypatch.setattr(progress, "PULSE", 0.05)
    monkeypatch.setattr(progress, "LOOK", 0.01)
    first_done = threading.Event()

    def second():
        first_done.wait(5)
        time.sleep(0.4)

    with progress.shown(True):
        progress.progress("judging: 8 candidates")
        time.sleep(0.4)
        progress.progress("enriching: 2 candidates")
        concurrency.run_concurrently([first_done.set, second], "enriching")
    stages = _stages(capsys)
    assert "judging: 8 candidates, still running" in stages and "enriching: 1/2" in stages
    assert not progress.COUNTS


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, ValueError])
def test_the_pulse_ends_with_the_search_also_on_an_error(monkeypatch, capsys, error):
    monkeypatch.setattr(progress, "PULSE", 0.02)
    monkeypatch.setattr(progress, "LOOK", 0.01)
    with pytest.raises(error), progress.shown(True):
        progress.progress("searching: a")
        raise error
    capsys.readouterr()
    time.sleep(0.1)
    assert not capsys.readouterr().err
    assert "progress" not in {thread.name for thread in threading.enumerate()}


def test_without_progress_nothing_is_printed_and_no_thread_runs(monkeypatch, capsys):
    monkeypatch.setattr(progress, "PULSE", 0.0)
    with progress.shown(False):
        progress.progress("searching: a")
        progress.tick()
        assert "progress" not in {thread.name for thread in threading.enumerate()}
    assert capsys.readouterr() == ("", "")


def test_ctrl_c_while_the_search_is_still_loading_says_that_there_is_no_result(monkeypatch, capsys):
    def interrupted(_name):
        raise KeyboardInterrupt

    monkeypatch.setattr(__main__.importlib, "import_module", interrupted)
    monkeypatch.setattr(__main__.signal, "signal", lambda *_: None)
    for argv, expected in (([QUERY], INTERRUPTED + "\n"), (["status"], "")):
        with pytest.raises(SystemExit) as exit_info:
            __main__.main(argv)
        output = capsys.readouterr()
        assert (exit_info.value.code, output.out) == (130, expected)
        assert "builtalready: interrupted" in output.err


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
