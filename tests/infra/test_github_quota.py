"""The wait budget of a search run: another process with the same login can keep the search quota
used up, and the waits of one search must not add up without a limit (a quick search once took
39 minutes: 36 waits of about a minute)."""

import json
import threading
from collections import Counter
from typing import Any

import pytest

from builtalready.cli import find
from builtalready.core.failures import Failures, Part
from builtalready.core.result import ModelState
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


def _finish(unavailable: Failures) -> Any:  # a partial search result
    result = {
        "unavailable": unavailable,
        "candidates": [{"name": "o/a"}],
        "sources_checked": ["github-search", "hn", "model"],
        "model_state": ModelState("answered"),
    }
    return pipeline._note_incompleteness(result, "markdown linter", {"used": [], "skipped": []})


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
        result = _finish({Part("model-query", "x", "x"): reason, "hn": f"{reason}; timed out"})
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
        github_quota.BUDGET.refused = True
        with github_quota.limited_waits(10):
            assert not github_quota.BUDGET.refused
        assert github_quota.BUDGET.left == 50 and github_quota.BUDGET.refused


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


PRIMARY = "gh: API rate limit exceeded for user ID 1. (HTTP 403)"
SECONDARY = "gh: You have exceeded a secondary rate limit. (HTTP 403)"


@pytest.fixture
def shared(github, monkeypatch):
    """The fake clock of `github`, but through `gh` and the real request slots: the quota says 30
    are left, then another process takes them, so search calls fail until the window
    renews in 12 s. Returns the sleeps and the settings (`error`, `readable`)."""
    sleeps, _, quota = github
    clock = quota["clock"]
    start, lock = clock["now"], threading.Lock()
    settings = {"error": PRIMARY, "readable": True, "failed": 0}

    def gh(*args, timeout):
        renewed = clock["now"] >= start + 12
        if "rate_limit" in args:
            if settings["failed"] and not settings["readable"]:
                raise OSError("no network")
            left = 30 if renewed or not settings["failed"] else 0
            reset = clock["now"] + 60 if renewed else start + 12
            return json.dumps({"resources": {"search": {"remaining": left, "reset": reset}}})
        if renewed:
            return '{"items": []}'
        with lock:
            settings["failed"] += 1
        raise OSError(settings["error"])

    monkeypatch.setattr(net, "is_installed", lambda: True)
    monkeypatch.setattr(net, "gh", gh)
    return sleeps, settings


def test_calls_that_another_process_left_without_quota_wait_once_until_it_renews(shared):
    """Seen with six searches at once: every thread slept 30 s, whatever the reset, and two such
    sleeps at the same time used up the budget, so 20 of 48 calls were lost."""
    sleeps, _ = shared
    with github_quota.limited_waits():
        assert _searches(20) == ['{"items": []}'] * 20
    assert sleeps == [13]


def test_the_quota_read_after_an_error_has_its_slot_before_the_lock(shared, monkeypatch):
    """In the instant between the lock and the read, other search calls take every free slot and
    wait for the lock: a read that had no slot yet would never get one."""
    read, others = net._read_quota, []

    def crowded_read():
        if shared[1]["failed"] and not others:
            others.extend(
                threading.Thread(target=_searches, args=(1,), daemon=True)
                for _ in range(net.CONCURRENCY_MAX)
            )
            for thread in others:
                thread.start()
            threading.Event().wait(0.2)  # real time; `time.sleep` is the fake clock's
        read()

    monkeypatch.setattr(net, "_read_quota", crowded_read)
    first = threading.Thread(target=_searches, args=(1,), daemon=True)
    with github_quota.limited_waits():
        first.start()
        first.join(5)
        assert not first.is_alive(), "deadlock"
        for thread in others:
            thread.join(5)
            assert not thread.is_alive(), "deadlock"
    assert len(others) == net.CONCURRENCY_MAX


@pytest.mark.parametrize(
    "change",
    [{"error": SECONDARY}, {"error": SECONDARY.replace("sec", "Sec")}, {"readable": False}],
)
def test_a_limit_without_a_known_reset_keeps_the_fixed_wait(shared, change):
    sleeps, settings = shared
    settings |= change
    with github_quota.limited_waits():
        assert _searches(1) == ['{"items": []}']
    assert sleeps == [github_quota.QUOTA_WAIT]


def test_a_refusal_although_calls_seem_to_be_left_keeps_the_fixed_wait(shared, monkeypatch):
    sleeps, _ = shared
    left = {"resources": {"search": {"remaining": 5, "reset": 2_000_000}}}
    errors = iter([OSError("HTTP 429")] * 2)

    def gh(*args, timeout):
        if "rate_limit" in args:
            return json.dumps(left)
        if error := next(errors, None):
            raise error
        return "{}"

    monkeypatch.setattr(net, "gh", gh)
    assert net.github("search/repositories", {"q": "need"}) == "{}"
    assert sleeps == [github_quota.QUOTA_WAIT]


def test_no_more_searches_go_out_than_the_quota_has_left(github):
    """GitHub names the calls left once a window; the run counts them down itself."""
    sleeps, sent, quota = github
    quota["remaining"] = 3
    with github_quota.limited_waits():
        _searches(3)
        assert (sent["search"], sleeps) == (3, [])
        _searches(3)  # the window is used up: they wait for the next one
    assert (sent["search"], sleeps) == (6, [61])


def test_a_quota_error_on_another_path_makes_the_next_search_read_the_quota_again(github):
    """The server disagreed with the count: another process may have taken the calls."""
    sleeps, sent, quota = github
    quota["remaining"] = 30
    _searches(1)
    with pytest.raises(Unavailable):
        net.github("repos/o/r")
    assert sleeps == [30] and sent["rate_limit"] == 1  # still inside the first window
    quota["remaining"] = 0
    with github_quota.limited_waits():
        assert github_quota.USED_UP in _searches(1)[0]
    assert sent["search"] == 1 and sleeps == [30, 61]  # it waited instead of being refused
