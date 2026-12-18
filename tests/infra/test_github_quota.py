"""The wait budget of a search run: another process with the same login can keep the search quota
used up, and the waits of one search must not add up without a limit (a quick search once took
39 minutes: 36 waits of about a minute)."""

import json
from collections import Counter

import pytest

from builtalready.cli import find
from builtalready.infra import github_quota, net
from builtalready.infra.concurrency import run_concurrently
from builtalready.infra.net import Unavailable
from builtalready.search import pipeline
from builtalready.sources import remote_search


@pytest.fixture
def github(monkeypatch):
    """A fake GitHub on a fake clock: the search quota is used up and renews only in a minute
    (`quota`: `remaining`, `reset` in seconds from now, `shape` False: the answer cannot be read,
    `retry_after` of the 429 that `repos/` answers). Returns the sleeps, the requests sent by
    kind, and `quota`."""
    clock, sleeps, sent = {"now": 1_000_000.0}, [], Counter()
    quota = {"remaining": 0, "reset": 60, "shape": True, "retry_after": 30, "clock": clock}

    def sleep(seconds):
        sleeps.append(seconds)
        clock["now"] += seconds

    def fetch(url, headers=None, permission=None):
        if "rate_limit" in url:
            sent["rate_limit"] += 1
            search = {"remaining": quota["remaining"], "reset": clock["now"] + quota["reset"]}
            return json.dumps({"resources": {"search": search if quota["shape"] else None}})
        if permission:
            permission()
        sent["search" if "/search/" in url else "repos"] += 1
        if "/repos/" in url:
            raise Unavailable("HTTP Error 429", quota["retry_after"], net.Http(429))
        return '{"items": []}'

    monkeypatch.setattr(github_quota, "SEARCH", github_quota.Quota())  # one module is enough
    monkeypatch.setattr(net, "is_installed", lambda: False)
    monkeypatch.setattr(net, "fetch", fetch)
    monkeypatch.setattr(net.time, "time", lambda: clock["now"])
    monkeypatch.setattr(net.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(net.time, "sleep", sleep)
    return sleeps, sent, quota


def _searches(count: int) -> list[str]:
    def search(i: int) -> str:
        try:
            return net.github("search/repositories", {"q": f"need {i}"})
        except Unavailable as error:
            return str(error)

    jobs = [lambda i=i: search(i) for i in range(count)]
    return [future.result() for future in run_concurrently(jobs)]


def _finish(unavailable: dict[str, str]) -> dict:
    result = {
        "unavailable": unavailable,
        "candidates": [{"name": "o/a"}],
        "sources_checked": ["github-search", "hn", "model"],
    }
    return pipeline._finish(result, "markdown linter", {"used": [], "skipped": []})


def test_twenty_search_calls_of_a_run_wait_once_and_then_return_at_once(github):
    """Worst case with the quota gone for good: one wait, two quota reads, no search sent; the
    calls queued behind the wait return without a request or a sleep. After the refusal nothing
    waits, not even a wait that would fit in the rest of the budget (4 s)."""
    sleeps, sent, quota = github
    quota["retry_after"] = 3
    with github_quota.limited_waits():
        answers = _searches(20)
        with pytest.raises(Unavailable, match=github_quota.USED_UP):
            net.github("repos/o/r")  # sent (it takes no quota unit); its retry is refused
        answers += _searches(1)  # the refused retry left the known reset: no new quota read
    assert sleeps == [61]
    assert sent == {"rate_limit": 2, "repos": 1}
    assert all(github_quota.USED_UP in answer for answer in answers)
    assert github_quota.BUDGET.left is None  # after the search command, jobs wait as before


def test_the_pace_of_an_unreadable_quota_counts_in_the_budget(github):
    sleeps, _, quota = github
    quota["shape"] = False  # 2.1 s between calls: 40 calls would sleep 82 s
    with github_quota.limited_waits():
        answers = _searches(40)
    assert sum(sleeps) <= github_quota.RUN_BUDGET
    reason = f"{github_quota.USED_UP} (waited 63 s, {github_quota.SHARED})"  # 30 waits of 2.1 s
    assert reason in answers


def test_the_reason_shows_the_whole_seconds_of_the_waits(github):
    with github_quota.limited_waits(), pytest.raises(github_quota.UsedUp, match="waited 63 s,"):
        for _ in range(31):  # 30 waits of 2.1 s add up to 63.00000000000003 in floating point
            github_quota.wait_for_quota(2.1)


def test_an_empty_quota_whose_reset_has_passed_waits_like_a_quota_error(github):
    """Clocks differ: GitHub's reset time is behind ours while the quota is still empty."""
    sleeps, _, quota = github
    quota["reset"] = -5
    with github_quota.limited_waits():
        _searches(1)
    assert sleeps == [github_quota.QUOTA_WAIT]


def test_a_refused_wait_on_any_path_makes_the_result_incomplete_once(github):
    """A repository read whose caller drops the error still leaves the reason, once."""
    with github_quota.limited_waits(20):
        with pytest.raises(Unavailable) as error:
            net.github("repos/o/r")  # Retry-After 30 s does not fit in 20 s
        reason = str(error.value)
        result = _finish({"model-query (x)": reason, "hn": f"{reason}; timed out"})
    assert result["incomplete_reasons"] == [reason]
    assert result["unavailable"] == {"hn": "timed out"}


def test_only_the_result_made_while_a_wait_was_refused_is_incomplete(github):
    """Two queries in one run (`--in-house`): the second is served from a renewed window."""
    _, _, quota = github
    with github_quota.limited_waits():
        first = _searches(1), _finish({})
        quota.update(remaining=30)
        quota["clock"]["now"] += 60  # the window renews
        second = _searches(1), _finish({})
    assert github_quota.USED_UP in first[0][0] and first[1]["incomplete"]
    assert second[0] == ['{"items": []}'] and not second[1]["incomplete"]


def test_a_nested_budget_gives_the_outer_one_back(github):
    with github_quota.limited_waits(50):
        with github_quota.limited_waits(10):
            pass
        assert github_quota.BUDGET.left == 50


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


def test_search_variants_refused_by_the_budget_leave_one_note_first(monkeypatch):
    """Not one note per variant, and before the others: their joined text is cut at 300."""
    reason, calls = f"{github_quota.USED_UP} (waited 65 s)", []

    def refused(*_a, **_k):
        calls.append(1)
        raise Unavailable("timed out " * 30 if len(calls) == 1 else reason)

    monkeypatch.setattr(remote_search, "read_github", refused)
    with pytest.raises(Unavailable) as error:
        remote_search.search_github("markdown link checker for docs")
    assert str(error.value).startswith(f"{reason}; ") and str(error.value).count(reason) == 1
