"""`/dev/null` switches a file off on every system. On Windows the same text would otherwise be a
folder `dev` on the current drive, which a write would create."""

import os
from pathlib import Path

import pytest

from builtalready.cli import history, remind, setup
from builtalready.infra import config, paths
from builtalready.llm import web_search
from tests.platforms import WINDOWS

NAMES = ["/dev/null", os.devnull, *(["NUL"] if WINDOWS else [])]


@pytest.mark.parametrize("name", NAMES)
def test_no_configuration_file_takes_part(name, monkeypatch):
    monkeypatch.setenv(paths.CONFIG_VARIABLE, name)
    assert config.locate() == [] and config.load() is None


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("file", paths.FILES.values(), ids=lambda file: file.name)
def test_a_data_file_is_the_null_device_of_this_system(file, name, monkeypatch):
    monkeypatch.setenv(file.variable, name)
    assert file.path() == Path(os.devnull)


def test_the_web_cache_is_the_null_device_of_this_system(monkeypatch):
    monkeypatch.setenv("BUILTALREADY_WEB_CACHE", "/dev/null")
    assert web_search.cache_dir() == Path(os.devnull)


def test_a_history_that_is_off_keeps_nothing_and_creates_no_file(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("BUILTALREADY_HISTORY", "/dev/null")
    assert paths.FILES["history"].path() == Path(os.devnull)  # else the next line creates \dev
    history.chose(["o/tool"])
    history.show([])
    assert "the history is off" in capsys.readouterr().out
    assert remind.reply('{"session_id": "s1"}', history.datetime.now(history.UTC)) is None
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["", "/dev/nullx", "null", "history.jsonl"])
def test_any_other_name_is_a_file(name):
    assert not paths.is_off(name)


def test_status_says_off_instead_of_an_age(monkeypatch, capsys):
    monkeypatch.setenv("BUILTALREADY_HISTORY", "/dev/null")
    state = setup._file_state(paths.FILES["history"])
    setup._print_file(state)
    assert state["exists"] is False and "switched off" in capsys.readouterr().out
