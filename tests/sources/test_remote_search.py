"""Reads of the outside sources (no network; `fetch` is faked): the language filter and the
ecosyste.ms 404 distinction."""

import functools
import json
import time

import pytest

from builtalready.core import candidate_rows
from builtalready.core.failures import Failures, Side, labels
from builtalready.core.result import incomplete_reasons
from builtalready.infra import concurrency, disk_cache, net
from builtalready.infra.net import NotApplicable, Unavailable
from builtalready.search import one_query
from builtalready.sources import remote_search
from builtalready.sources.registries import deps_dev, ecosystems
from tests import factories

QUERY = "markdown link checker"


def test_package_search_does_not_call_the_registry_for_another_language(monkeypatch):
    call = []
    monkeypatch.setattr(
        remote_search, "fetch", lambda url: call.append(url) or '{"objects": [], "crates": []}'
    )
    assert remote_search.search_packages("task runner python", "npm") == []
    assert remote_search.search_packages("task runner python", "crates") == []
    assert call == []  # no call to npm or crates.io for a Python query
    remote_search.search_packages("task runner rust", "crates")
    assert len(call) == 1 and call[0].startswith("https://crates.io/")


def test_ecosystem_404_means_missing_and_any_other_error_means_unavailable(monkeypatch):
    r = {"full_name": "o/a", "stargazers_count": 3, "language": "Python"}
    candidate = candidate_rows.candidate_from_repo(r)
    released = candidate_rows.candidate_from_repo(r | {"latest_release_at": "2026-12-15T10:00:00Z"})

    def fetch(url):
        if "awesome" in url:
            raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))
        return json.dumps([{"latest_release_published_at": "2026-12-01T00:00:00Z", "downloads": 7}])

    monkeypatch.setattr(remote_search, "fetch", fetch)
    unavailable = {}
    ecosystems.add_package_facts([candidate, released], unavailable)
    assert (
        unavailable == {}
        and candidate["last_release"] == "2026-12-01"
        and "awesome" not in candidate
    )
    assert released["last_release"] == "2026-12-15"  # a later GitHub release stays

    def broken(url):
        raise Unavailable("HTTP Error 503: 404 upstream", None, net.Http(503))

    monkeypatch.setattr(remote_search, "fetch", broken)
    ecosystems.add_package_facts([candidate_rows.candidate_from_repo(r)], unavailable)
    # a note per candidate; the source does not count as dropped in the measurement
    assert Side("ecosyste.ms", "o/a") in unavailable
    # deps.dev too: a "404" in the message does not mean there is no record
    with pytest.raises(Unavailable):
        deps_dev.scorecard("o/a")
    monkeypatch.setattr(remote_search, "fetch", lambda url: fetch("awesome"))
    assert deps_dev.scorecard("o/a") == "none"


def test_github_search_skips_a_rejected_variant_without_counting_it_missing(monkeypatch):
    """A variant that GitHub rejects (422) is skipped: the candidates of the other variants come,
    and there is no error."""
    call = []

    def github(path, param=None, raw=False):
        call.append((param or {})["q"])
        if len(call) == 1:
            raise NotApplicable("gh api search/repositories: HTTP 422")
        return json.dumps({"items": [{"full_name": "o/r", "description": "x"}]})

    monkeypatch.setattr(remote_search, "github", github)
    candidates, errors = remote_search.search_github("terminal multiplexer")
    assert len(call) > 1 and errors == [] and [a["name"] for a in candidates] == ["o/r"]


def test_within_a_run_the_same_request_goes_out_once_and_an_error_is_not_cached(monkeypatch):
    """Run memory: the same GitHub request (even a concurrent one) goes out once; an error is not
    stored; with the memory off every call goes to the network."""
    call = []

    def github(path, param=None, raw=False):
        call.append(path)
        if call == ["repos/a/b", "repos/k/k"]:  # the first attempt breaks
            raise Unavailable("HTTP 502")
        return path

    monkeypatch.setattr(remote_search, "github", github)
    with disk_cache.run_scope():
        results = concurrency.run_concurrently(
            [lambda: remote_search.read_github("repos/a/b") for _ in range(6)]
        )
        assert [s.result() for s in results] == ["repos/a/b"] * 6 and call == ["repos/a/b"]
        with pytest.raises(Unavailable):
            remote_search.read_github("repos/k/k")
        assert (
            remote_search.read_github("repos/k/k") == "repos/k/k" and call.count("repos/k/k") == 2
        )
    remote_search.read_github("repos/a/b")
    assert call.count("repos/a/b") == 2  # the run is over: the memory is off


def test_concurrent_runs_keep_the_order_and_return_an_error_in_place():
    def wait_and_return(n):
        time.sleep(0.01 * (3 - n))  # the last one finishes first
        if n == 1:
            raise NotApplicable("x")
        return n

    results = concurrency.run_concurrently(
        [functools.partial(wait_and_return, n) for n in range(3)]
    )
    assert results[0].result() == 0 and results[2].result() == 2
    assert isinstance(results[1].exception(), NotApplicable)


@pytest.mark.parametrize(
    ("page", "remark"),
    [
        ({"items": [{"full_name": "o/r"}], "incomplete_results": True}, "incomplete_results"),
        ({"items": [{"full_name": "o/r"}, None]}, "1 malformed items"),
    ],
)
def test_an_incomplete_or_partly_broken_page_keeps_the_candidate_and_marks_the_variant_missing(
    monkeypatch, page, remark
):
    """An explicit incomplete notice from GitHub and a single broken item: the candidate stays and
    every variant gets a note (both were silent once, and the result counted as complete)."""
    monkeypatch.setattr(remote_search, "read_github", lambda *_a, **_k: json.dumps(page))
    candidates, errors = remote_search.search_github("markdown link checker")
    assert [a["name"] for a in candidates] == ["o/r"]
    assert errors and all(remark in h for h in errors)


def test_a_variant_that_fails_for_allowance_is_a_reason_for_an_incomplete_result(monkeypatch):
    """A single variant that hits the allowance on the retry too: the candidates of the other
    variants stay, the variant gets a `github-search (1 variants)` note and the result is
    incomplete."""

    def read_github(_path, param=None, **_k):
        if "in:name" in str((param or {}).get("q")):
            raise Unavailable("HTTP Error 403: You have exceeded a secondary rate limit")
        return json.dumps({"items": [{"full_name": "o/r"}]})

    monkeypatch.setattr(remote_search, "read_github", read_github)
    unavailable: Failures = {}
    candidates = one_query.search_source(
        {"name": "github-search", "scanner": "github-search"}, QUERY, unavailable
    )
    assert [a["name"] for a in candidates] == ["o/r"] and labels(unavailable) == [
        "github-search (1 variants)"
    ]
    result = {"unavailable": unavailable, "candidates": candidates, "model": ""}
    assert incomplete_reasons(result) == ["github-search (1 variants) unavailable"]


@pytest.mark.parametrize(
    "search",
    [
        remote_search.search_hn,
        functools.partial(remote_search.search_packages, scanner="npm"),
        functools.partial(remote_search.search_packages, scanner="crates"),
        functools.partial(remote_search.search_neighbors, topic="markdown"),
        remote_search.search_github,
    ],
)
def test_an_answer_of_another_shape_is_a_failed_source_and_not_an_empty_one(monkeypatch, search):
    text = '{"message": "moved"}'
    monkeypatch.setattr(remote_search, "fetch", lambda *_: text)
    monkeypatch.setattr(remote_search, "github", lambda *_, **__: text)
    with pytest.raises(Unavailable, match="unexpected response format"):
        search(QUERY)


def test_your_stars_are_read_to_the_last_page_and_the_best_matches_kept(monkeypatch):
    """The best match is on the second page and behind weaker ones."""
    weak = [factories.repo_answer(f"o/w{i}", description="markdown link") for i in range(100)]
    pages = [weak, [factories.repo_answer("o/best", description=QUERY)]]
    monkeypatch.setattr(
        remote_search, "github", lambda _path, param: json.dumps(pages[param["page"] - 1])
    )
    remote_search.stars_of.cache_clear()
    try:
        found = remote_search.search_starred(QUERY)
    finally:
        remote_search.stars_of.cache_clear()
    assert found[0]["name"] == "o/best" and len(found) == remote_search.STARS_MAX
