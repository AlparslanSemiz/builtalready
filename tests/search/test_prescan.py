"""The extra channels of a quick search with a model read every query of the run: the lists of the
first model query stay as they were and come first, the first new names of the user's text and
of the other model queries follow up to the new maximum, a failing query costs only itself, and
nothing changes without a model or in a judged run (fake channels; no network, no model)."""

import sqlite3
from typing import Any

import pytest

from builtalready.core.parsing import empty_candidate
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
    assert len(after["channel_pool"]) + len(after["channel_others"]) == channels.CHECK_MAX == 60
    assert after["channel_others"][:2] == ["catalog-a/0", "catalog-a/1"]
    assert after["channel_others"][-1] == "fresh-c/0"  # 2 x 7 lists + 1


@pytest.fixture
def scanned(monkeypatch):
    """Fake channels: (query, with embeddings) of every scan; the query "broken" fails."""
    calls: list[tuple[str, bool]] = []

    def scan(query, _not_applicable, embedded=False):
        calls.append((query, embedded))
        if query == "broken":
            raise sqlite3.OperationalError("database disk image is malformed")
        return {"catalog": _rows(query.replace(" ", "-"), 2)}

    monkeypatch.setattr(prescan.channels, "channels", scan)
    return calls


def test_ahead_starts_every_query_and_a_failing_one_costs_only_itself(scanned):
    ahead = prescan.Ahead(True, "my need")
    ahead.start(["first", "broken", "my need", "second", "first"])
    others = ahead.others()
    assert sorted(scanned) == sorted(
        [("first", True), ("my need", False), ("broken", False), ("second", False)]
    )
    assert [lists["catalog"][0]["name"] for lists in others] == ["my-need/0", "second/0"]
    assert ahead.lists("first")[0]["catalog"][0]["name"] == "first/0"


@pytest.mark.usefixtures("empty_network")
def test_a_judged_run_and_a_search_without_a_model_read_one_query(scanned):
    judged = prescan.Ahead(True)
    judged.start(["first", "second"])
    assert judged.others() == [] and prescan.Ahead(True, "my need").others() == []
    pipeline.scan("photo backup tool", model=False)
    assert [query for query, _ in scanned] == ["first", "photo backup tool"]


@pytest.mark.usefixtures("empty_network")
def test_a_quick_search_with_a_model_scans_the_text_and_every_model_query(scanned):
    result = pipeline.scan(
        "back up my photos", model={"queries": ["photo backup", "image sync"], "names": []}
    )
    assert sorted(scanned) == [
        ("back up my photos", False),
        ("image sync", False),
        ("photo backup", True),
    ]
    assert result["channel_others"] == [
        f"{name}/{i}" for name in ("back-up-my-photos", "image-sync") for i in (0, 1)
    ]
