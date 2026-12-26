"""The live read of the model's `owner/name` guesses: what GitHub lacks is missing, not unread,
and the disk cache remembers it until the repository comes back."""

import pytest

from builtalready.infra import disk_cache, net
from builtalready.infra.net import Unavailable
from builtalready.sources import remote_search
from builtalready.sources.github import github_batch, live_names
from tests.fake_gh import fake_gh, node


@pytest.fixture
def records(tmp_path, monkeypatch):
    """The persistent cache is on, in an empty directory."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    return tmp_path


def test_a_repository_that_the_rest_read_does_not_find_is_missing(monkeypatch):
    def absent(path, *_a, **_k):
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    monkeypatch.setattr(remote_search, "github", absent)
    with disk_cache.run_scope():
        checked = live_names.check(["O/Gone"], rest=True)
    assert checked.missing == ["o/gone"] and checked.settled() == {"o/gone"}


def test_another_rest_error_leaves_the_name_unread(monkeypatch):
    def broken(path, *_a, **_k):
        raise Unavailable("HTTP Error 502: Bad Gateway", None, net.Http(502))

    monkeypatch.setattr(remote_search, "github", broken)
    with disk_cache.run_scope():
        assert live_names.check(["o/a"], rest=True) == live_names.NONE


def test_missing_is_kept_on_disk_and_a_later_record_replaces_it(records, monkeypatch):
    path = "repos/o/a"
    record = github_batch.disk_file(path, False)
    assert record is not None
    live_names.store(path, '{"full_name": "o/a"}')
    live_names.store(path, None)  # deleted on GitHub
    assert record.with_suffix(".missing").is_file() and not record.with_suffix(".txt").exists()
    live_names.store(path, '{"full_name": "o/a"}')  # and back
    assert record.with_suffix(".txt").is_file() and not record.with_suffix(".missing").exists()


def test_a_name_that_github_calls_missing_is_not_asked_again(records, monkeypatch):
    queries = []
    fake_gh(monkeypatch, {"o/gone": None}, queries, {"o/gone": ("NOT_FOUND",)})
    for _ in range(2):
        with disk_cache.run_scope():
            assert live_names.check(["o/gone"]).missing == ["o/gone"]
    assert len(queries) == 1


def test_a_found_name_is_admitted_under_todays_name(records, monkeypatch):
    fake_gh(monkeypatch, {"o/old": node("o/new", stargazerCount=900)}, [])
    with disk_cache.run_scope():
        checked = live_names.check(["o/old"])
    assert checked.admitted["o/old"]["name"] == "o/new"


def test_a_name_that_the_batch_answered_costs_no_rest_call(records, monkeypatch):
    """Also when the disk cannot remember that it is missing."""
    (records / "file").write_text("")
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", records / "file" / "below-a-file")
    fake_gh(monkeypatch, {"o/gone": None}, [], {"o/gone": ("NOT_FOUND",)})
    asked = []

    def rest(path, *_a, **_k):
        asked.append(path)
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    monkeypatch.setattr(remote_search, "github", rest)
    with disk_cache.run_scope():
        checked = live_names.check(["o/gone", "o/unread"], rest=True)
    assert checked.missing == ["o/gone", "o/unread"]
    assert asked == ["repos/o/unread"]
