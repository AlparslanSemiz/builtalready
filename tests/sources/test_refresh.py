"""Current name and measures of candidates (`enrich.refresh`; no network, a fake GraphQL): a
moved repo becomes one row, a stale measure and the archive mark are refreshed, REST is not
called, and with the batch read off the list stays as it is."""

import pytest

from builtalready.core import parsing
from builtalready.infra import disk_cache
from builtalready.search import pipeline
from builtalready.sources import enrich, github_batch, remote_search
from tests.sources.test_speed import fake_gh, node


def _candidate(name, *source, **extra):
    return (
        parsing.empty_candidate(name, f"https://github.com/{name}")
        | {"sources": list(source)}
        | extra
    )


def test_a_moved_repo_becomes_one_row_and_a_stale_measure_is_refreshed(tmp_path, monkeypatch):
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(
        monkeypatch,
        {
            "facebook/pyrefly": node("pyrefly-org/pyrefly"),
            "o/gone": None,
            "pyrefly-org/pyrefly": node("pyrefly-org/pyrefly"),
        },
        call,
    )
    result = {
        "candidates": [
            _candidate("facebook/pyrefly", "catalog", stars=5, catalog_stale=True),
            _candidate("o/gone", "hn", stars=7),
            _candidate("pyrefly-org/pyrefly", "web", "catalog"),
        ],
        "web": {"candidates": [{"name": "facebook/pyrefly"}]},
        "name_guesses": {"given": [], "found": ["facebook/pyrefly", "o/gone"]},
        "channel_pool": ["facebook/pyrefly"],
    }
    with disk_cache.run_scope():
        enrich.refresh(result)
    first, absent = result["candidates"]
    assert len(call) == 1 and first["name"] == "pyrefly-org/pyrefly"
    assert first["sources"] == ["catalog", "web"] and first["stars"] == 722
    assert "catalog_stale" not in first and absent["name"] == "o/gone" and absent["stars"] == 7
    assert result["web"]["candidates"][0]["name"] == "pyrefly-org/pyrefly"
    assert result["name_guesses"]["found"] == ["pyrefly-org/pyrefly", "o/gone"]
    assert result["channel_pool"] == ["pyrefly-org/pyrefly"]


def test_with_the_batch_read_off_the_list_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    candidates = [_candidate("o/a", "hn"), _candidate("o/b", "hn", stars=3)]
    result = {"candidates": [dict(a) for a in candidates]}
    with disk_cache.run_scope():
        enrich.refresh(result)
    assert result["candidates"] == candidates


def test_scan_refreshes_after_the_web_step_and_before_demoting_dead_repos(
    empty_network, monkeypatch
):
    """A candidate that turns out archived in the live read can be moved back."""
    rank = []
    monkeypatch.setattr(pipeline.web_search, "add", lambda *_a, **_k: rank.append("web"))
    monkeypatch.setattr(pipeline.enrich, "refresh", lambda _s: rank.append("refresh"))
    monkeypatch.setattr(
        pipeline, "demote_dead", lambda candidates, _b: rank.append("dead") or candidates
    )
    pipeline.scan("traefik")
    assert rank == ["web", "refresh", "dead"]
