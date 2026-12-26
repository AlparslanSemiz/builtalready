"""Current name and measures of candidates (`enrich.refresh`; no network, a fake GraphQL): a
moved repo becomes one row, a stale measure and the archive mark are refreshed, REST is not
called, and with the batch read off the list stays as it is."""

import pytest

from builtalready.core import candidate_rows
from builtalready.infra import disk_cache
from builtalready.search import last_order, pipeline
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_batch
from tests.sources.test_speed import fake_gh, node


def _candidate(name, *source, **extra):
    return (
        candidate_rows.empty_candidate(name, f"https://github.com/{name}")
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
            _candidate("pyrefly-org/pyrefly", "web", "catalog", last_release="2026-12-18"),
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
    assert first["last_release"] == "2026-12-18"  # the merged row's later date stays
    assert "catalog_stale" not in first and absent["name"] == "o/gone" and absent["stars"] == 7
    assert result["web"]["candidates"][0]["name"] == "pyrefly-org/pyrefly"
    assert result["name_guesses"]["found"] == ["pyrefly-org/pyrefly", "o/gone"]
    assert result["channel_pool"] == ["pyrefly-org/pyrefly"]


def test_a_go_module_whose_path_looks_like_a_repo_stays_and_is_not_asked(tmp_path, monkeypatch):
    """`modernc.org/sqlite` is not on GitHub: asked as a repository it would be "not found"."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(monkeypatch, {"modernc.org/sqlite": None, "o/a": node("o/a")}, call)
    result = {"candidates": [_candidate("modernc.org/sqlite", "web"), _candidate("o/a", "hn")]}
    with disk_cache.run_scope():
        enrich.refresh(result)
    assert [candidate["name"] for candidate in result["candidates"]] == [
        "modernc.org/sqlite",
        "o/a",
    ]
    assert not result.get("not_found") and "modernc" not in str(call)


def test_the_release_date_is_the_later_of_the_package_and_the_github_release(tmp_path, monkeypatch):
    """github/spec-kit: a GitHub release but an old package; a package newer than the release or
    a repo without a release keeps the package date."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    released = {"latestRelease": {"publishedAt": "2026-12-15T10:00:00Z"}}
    nodes: dict[str, dict | None] = {"o/a": node("o/a", **released), "o/b": node("o/b", **released),
                                     "o/c": node("o/c")}  # fmt: skip
    fake_gh(monkeypatch, nodes, [])
    result = {"candidates": [_candidate("o/a", "hn", last_release="2026-06-17"),
                             _candidate("o/b", "hn", last_release="2026-12-18"),
                             _candidate("o/c", "hn", last_release="2026-06-17")]}  # fmt: skip
    with disk_cache.run_scope():
        enrich.refresh(result)
    dates = [candidate["last_release"] for candidate in result["candidates"]]
    assert dates == ["2026-12-15", "2026-12-18", "2026-06-17"]


def test_a_repo_github_answers_not_found_for_leaves_the_result_and_its_lists(tmp_path, monkeypatch):
    """Only the null node with its own NOT_FOUND error drops a candidate; a bare null node, a
    FORBIDDEN one and a NOT_FOUND inside the node (a fork's parent) do not. The next run knows it
    from disk ("missing", like a REST 404) without a request. A name in `not_found` leaves too."""
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    nodes = {"o/a": node("o/a"), "o/gone": None, "o/null": None, "o/b": node("o/b"),
             "o/shut": None, "o/fork": None}  # fmt: skip
    call = []
    errors = {"o/gone": ("NOT_FOUND",), "o/shut": ("FORBIDDEN",), "o/fork": ("NOT_FOUND", "parent")}
    fake_gh(monkeypatch, nodes, call, errors)
    unclear = ["o/null", "o/shut", "o/fork"]

    def result():
        return {
            "candidates": [_candidate(name, "hn") for name in ["o/a", "o/gone", *unclear, "o/b"]]
            + [_candidate("o/old", "catalog")],
            "web": {"candidates": [{"name": "o/gone"}, {"name": "o/b"}]},
            "name_guesses": {"given": [], "found": ["o/gone", "o/a"]},
            "hub_neighbors": ["o/gone"],
            "channel_pool": ["o/b", "o/gone"],
            "not_found": ["o/old"],
        }

    for run in range(2):
        refreshed = result()
        with disk_cache.run_scope():
            enrich.refresh(refreshed)
        assert [c["name"] for c in refreshed["candidates"]] == ["o/a", *unclear, "o/b"]
        assert refreshed["web"]["candidates"] == [{"name": "o/b"}]
        assert refreshed["name_guesses"]["found"] == ["o/a"]
        assert not refreshed["hub_neighbors"] and refreshed["channel_pool"] == ["o/b"]
        assert refreshed["not_found"] == ["o/gone", "o/old"]
        assert len(call) == 2 + run  # 7 names: two requests; then one for the unclear ones
        assert '"gone"' not in call[-1] or run == 0


def test_with_the_batch_read_off_the_list_stays_as_it_is(monkeypatch):
    monkeypatch.setattr(
        remote_search, "github", lambda path, *a, **k: pytest.fail(f"REST read: {path}")
    )
    candidates = [_candidate("o/a", "hn"), _candidate("o/b", "hn", stars=3)]
    result = {"candidates": [dict(a) for a in candidates]}
    with disk_cache.run_scope():
        enrich.refresh(result)
    assert result["candidates"] == candidates
    # (the exam) a repo of `not_found` that a channel brought back leaves all the same
    result["candidates"].insert(1, _candidate("o/gone", "extra channel: dir"))
    result |= {"not_found": ["o/gone"], "channel_pool": ["o/gone"]}
    enrich.refresh(result)
    assert result["candidates"] == candidates and result["channel_pool"] == []


def test_scan_refreshes_after_the_web_step_and_before_demoting_dead_repos(
    empty_network, monkeypatch
):
    """A candidate that turns out archived in the live read can be moved back."""
    rank = []
    monkeypatch.setattr(
        pipeline.web_search, "add_web_candidates", lambda *_a, **_k: rank.append("web")
    )
    monkeypatch.setattr(pipeline.enrich, "refresh", lambda _s: rank.append("refresh"))
    monkeypatch.setattr(
        pipeline, "demote_dead", lambda candidates, _b: rank.append("dead") or candidates
    )
    pipeline.scan("traefik")
    assert rank == ["web", "refresh", "dead"]


def test_the_judge_pool_names_that_refresh_reads_include_the_model_names_found():
    result = {"candidates": [], "name_guesses": {"found": ["o/far"]}, "channel_pool": ["o/c"]}
    assert pipeline.pool_names(result) == ["o/c", "o/far"]


def test_a_row_the_last_order_moves_up_from_beyond_the_live_read_is_read_then(
    tmp_path, monkeypatch
):
    """Read only that row, in one request; one that GitHub has not leaves the first ten."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(monkeypatch, {"o/gone": None}, call, {"o/gone": ("NOT_FOUND",)})
    rows = [_candidate(f"o/r{i}", "hn", stars=5, match="yes") for i in range(enrich.REFRESHED)]
    result = {"candidates": [*rows, _candidate("o/gone", "catalog", stars=300, match="yes")]}
    with disk_cache.run_scope():
        last_order.apply(result, depsdev=False)
    assert len(call) == 1 and '"r0"' not in call[0] and '"gone"' in call[0]
    assert [c["name"] for c in result["candidates"]] == [c["name"] for c in rows]
    assert result["not_found"] == ["o/gone"]
