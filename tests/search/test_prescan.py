"""The extra channels of a quick search with a model read every query of the run: the lists of the
first model query stay as they were and come first, the first new names of the user's text and
of the other model queries follow up to the new maximum, a failing query costs only itself, and
nothing changes without a model, without the check or in a judged run. At most `AT_ONCE` channel
scans run at a time and leaving the search cancels the rest (fake channels; no network, no
model)."""

import sqlite3
import threading
import time
from typing import Any

import pytest

from builtalready.core.candidate_rows import empty_candidate
from builtalready.llm import relevance
from builtalready.search import channels, pipeline, prescan


def _rows(prefix, count):
    return [
        empty_candidate(f"{prefix}/{i}", f"https://github.com/{prefix}/{i}") | {"sources": ["x"]}
        for i in range(count)
    ]


def _first_lists():
    lists = {name: _rows(name, 8) for name in ("catalog", "fresh", "dir")}
    return lists | {"embeddings": _rows("emb", 35)}


def _pools(others):
    """(pool without the other queries, pool with them) of the same main list."""
    pools = []
    for more in ([], others):
        result: dict[str, Any] = {"candidates": _rows("main", 40)}
        channels.into_pool(result, _first_lists(), True, more)
        pools.append(result)
    return pools


def test_the_pool_of_today_stays_and_the_other_queries_follow_it():
    others = [{"catalog": [*_rows("emb", 2), *_rows("text", 3)]}]  # first 2 taken: nothing new
    listed = _rows("main", 26)[24:]  # main/24 is in the main part, main/25 further down
    others.append({"fresh": _rows("other", 3), "dir": [*listed, *_rows("text", 1)]})
    before, after = _pools(others)
    old = before["channel_pool"]
    assert len(old) == 45 and old[-1] == "emb/29"  # 5 per keyword channel, 30 semantic ones
    assert after["channel_pool"] == old
    assert after["channel_others"] == ["other/0", "other/1", "main/25", "text/0"]
    assert len(after["candidates"]) == 40 + 45 + 3  # main/25 keeps its row
    old_check = [candidate["name"] for candidate in relevance.pool(before)]
    new_check = [candidate["name"] for candidate in relevance.pool(after)]
    assert new_check[: len(old_check)] == old_check  # the check reads today's pool first
    assert sorted(new_check[len(old_check) :]) == sorted(after["channel_others"])


def test_the_maximum_cuts_only_the_other_queries():
    others = [
        {name: _rows(f"{name}-{n}", 3) for name in ("catalog", "fresh", "dir")} for n in "abc"
    ]
    before, after = _pools(others)
    assert after["channel_pool"] == before["channel_pool"]
    assert len(after["channel_pool"]) + len(after["channel_others"]) == relevance.EXTRA == 60
    assert after["channel_others"][:2] == ["catalog-a/0", "catalog-a/1"]
    assert after["channel_others"][-1] == "fresh-c/0"  # 2 x 7 lists + 1


@pytest.fixture
def scanned(monkeypatch):
    """Fake channels: (query, with embeddings) of every scan; the query "broken" fails."""
    calls: list[tuple[str, bool]] = []

    def scanners(deep=False):
        def scan(query):
            calls.append((query, deep))
            if query == "broken":
                raise sqlite3.OperationalError("database disk image is malformed")
            return _rows(query.replace(" ", "-"), 2)

        return {"catalog": scan}

    monkeypatch.setattr(prescan.channels, "scanners", scanners)
    return calls


def test_ahead_starts_every_query_and_a_failing_one_costs_only_itself(scanned):
    with prescan.Ahead(True, "my need") as ahead:
        ahead.start([])  # no query: nothing
        ahead.start(["first", "broken", "my need", "second", "first"])
        others = ahead.others()
        assert ahead.lists("first")[0]["catalog"][0]["name"] == "first/0"
    assert sorted(scanned) == sorted(
        [("first", True), ("my need", False), ("broken", False), ("second", False)]
    )
    found = [lists["catalog"][0]["name"] for lists in others if lists]
    assert found == ["my-need/0", "second/0"]


def test_at_most_four_scans_run_at_once_and_leaving_cancels_the_rest(monkeypatch):
    running, most, lock, release = [0], [0], threading.Lock(), threading.Event()

    def scan(_query):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        release.wait(5)
        time.sleep(0.01)
        with lock:
            running[0] -= 1
        return []

    names = ("catalog", "fresh", "dir", "embeddings")
    monkeypatch.setattr(prescan.channels, "scanners", lambda deep=False: dict.fromkeys(names, scan))
    with prescan.Ahead(True, "my need") as ahead:
        ahead.start(["first", "second", "third"])
        time.sleep(0.05)
    futures = [future for jobs in ahead.running.values() for future in jobs.values()]
    release.set()
    assert most[0] == prescan.AT_ONCE == 4
    assert sum(future.cancelled() for future in futures) == len(futures) - 4 == 12


def _scan_with(query, **plan):
    return pipeline.scan(
        query,
        model=pipeline.expansion.ModelPlan(
            suggestion={"queries": ["photo backup", "image sync"], "names": []}, **plan
        ),
    )


@pytest.fixture
def check(monkeypatch, empty_network, with_model):
    """The relevance check on, with a fake model that says `yes` to the first row; the prompts."""
    monkeypatch.setenv("BUILTALREADY_RELEVANCE", "1")
    asked: list[str] = []
    sort = relevance.sort

    def answer(prompt):
        asked.append(prompt)
        return {"yes": [1], "part": []}

    monkeypatch.setattr(
        pipeline.relevance, "sort", lambda result, today: sort(result, today, answer)
    )
    return asked


def test_a_quick_search_with_the_check_scans_the_text_and_every_model_query(scanned, check):
    result = _scan_with("back up my photos")
    assert sorted(scanned) == [
        ("back up my photos", False),
        ("image sync", False),
        ("photo backup", True),
    ]
    added = [f"{name}/{i}" for name in ("back-up-my-photos", "image-sync") for i in (0, 1)]
    assert result["channel_others"] == added
    assert all(f'"name": "{name}"' in check[0] for name in added)


@pytest.mark.parametrize("off", ["no model", "no check", "deep", "judge"])
def test_without_the_check_one_query_is_read_and_nothing_is_added(scanned, check, monkeypatch, off):
    if off == "no check":
        monkeypatch.setenv("BUILTALREADY_RELEVANCE", "0")
    if off == "judge":
        monkeypatch.setenv("BUILTALREADY_JUDGE", "1")
    monkeypatch.setattr(pipeline.web_search, "add_web_candidates", lambda *_: None)
    monkeypatch.setattr(pipeline.judge, "evaluate", lambda *_, **__: None)
    if off == "no model":
        result = pipeline.scan("back up my photos", model=False)
        assert scanned == [("back up my photos", False)]
    else:
        result = _scan_with("back up my photos", deep=off == "deep")
        assert scanned == [("photo backup", off != "judge")]
    assert "channel_others" not in result


def test_leaving_the_search_closes_the_scans(scanned, check, monkeypatch):
    closed = []
    monkeypatch.setattr(prescan.Ahead, "close", lambda ahead: closed.append(ahead.queries))

    def broken(*_):
        raise RuntimeError("broken step")

    monkeypatch.setattr(pipeline.slots, "add_channel_candidates", broken)
    with pytest.raises(RuntimeError):
        _scan_with("back up my photos")
    assert closed == [["photo backup", "image sync"]]
