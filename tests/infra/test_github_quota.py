"""The wait budget of a search run: another process with the same login can keep the search quota
used up, and the waits of one search must not add up without a limit (a quick search once took
39 minutes: 36 waits of about a minute)."""

import json

import pytest

from builtalready.cli import find
from builtalready.infra import github_quota, net
from builtalready.infra.concurrency import run_concurrently
from builtalready.infra.net import Unavailable
from builtalready.search import pipeline
from builtalready.sources import remote_search


@pytest.fixture
def used_up(monkeypatch):
    """The search quota is used up and never renews in time; sleeping moves a fake clock."""
    clock, sleeps = {"now": 1_000_000.0}, []

    def sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    def fetch(url, headers=None, permission=None):
        if "rate_limit" in url:
            return json.dumps(
                {"resources": {"search": {"remaining": 0, "reset": clock["now"] + 60}}}
            )
        if permission:
            permission()
        if "/repos/" in url:
            raise Unavailable("HTTP Error 429", 30, net.Http(429))
        return '{"items": []}'

    monkeypatch.setattr(github_quota, "SEARCH", github_quota.Quota())
    monkeypatch.setattr(net, "SEARCH", github_quota.SEARCH)
    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "time", lambda: clock["now"])
    monkeypatch.setattr(net.time, "sleep", sleep)
    return sleeps


def _search(i: int) -> str:
    try:
        return net.github("search/repositories", {"q": f"need {i}"})
    except Unavailable as error:
        return str(error)


def test_twenty_search_calls_of_a_run_wait_at_most_the_budget_together(used_up):
    with github_quota.limited_waits():
        answers = [
            future.result()
            for future in run_concurrently([lambda i=i: _search(i) for i in range(20)])
        ]
        with pytest.raises(Unavailable, match=github_quota.USED_UP):
            net.github("repos/o/r")  # a 429 on another path shares the budget: no wait either
    assert sum(used_up) <= github_quota.RUN_BUDGET
    assert sum(github_quota.USED_UP in answer for answer in answers) >= 18
    assert github_quota.BUDGET.left is None  # after the search command, jobs wait as before


def test_the_notes_of_a_used_up_budget_become_one_reason():
    reason = f"{github_quota.USED_UP} (waited 65 s)"
    result = {
        "unavailable": {
            "github-search (3 variants)": f"{reason}; a b: timed out",
            "model-query (x y)": reason,
            "model-query (z)": reason,
            "repos/o/r": reason,
            "hn": "timed out",
        },
        "candidates": [{"name": "o/a"}],
        "sources_checked": ["github-search", "hn", "model"],
    }
    pipeline._finish(result, "markdown linter", {"used": [], "skipped": []})
    assert result["incomplete_reasons"] == [reason, "github-search (3 variants) unavailable"]
    assert result["unavailable"] == {
        "github-search (3 variants)": "a b: timed out",
        "hn": "timed out",
    }


def test_the_search_command_limits_its_waits_and_an_exam_does_not(monkeypatch):
    seen = []
    monkeypatch.setattr(find, "_enable_speedups", lambda: None)
    monkeypatch.setattr(find.history, "add_search", lambda *_: None)
    monkeypatch.setattr(pipeline, "scan", lambda *a, **k: seen.append(github_quota.BUDGET.left) or {
        "query": a[0], "registry_matches": [], "sources_checked": ["hn"], "unavailable": {},
        "candidates": [],
    })  # fmt: skip
    monkeypatch.setattr(find.exam, "golden", lambda *_, **__: seen.append(github_quota.BUDGET.left))
    find.main(["--no-model", "markdown linter"])
    find.main(["--golden"])
    assert seen == [github_quota.RUN_BUDGET, None]


def test_search_variants_refused_by_the_budget_leave_one_note(monkeypatch):
    """Not one note per variant: their joined text is cut at 300 characters."""
    reason = f"{github_quota.USED_UP} (waited 65 s)"

    def refused(*_a, **_k):
        raise Unavailable(reason)

    monkeypatch.setattr(remote_search, "read_github", refused)
    with pytest.raises(Unavailable) as error:
        remote_search.search_github("markdown link checker for docs")
    assert str(error.value) == reason
