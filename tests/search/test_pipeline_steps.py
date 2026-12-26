"""What the steps of a search hand to each other: their order, and what a later step reads
again."""

import json

import pytest

from builtalready.infra import net
from builtalready.llm import claude_cli, codex_cli, need_spec
from builtalready.search import pipeline
from builtalready.sources.github import github_allowance, github_batch
from tests.fake_gh import fake_gh, node
from tests.fake_web import empty, repo


def _finds_nothing(*args: str, **_: object) -> str:
    """The `gh api -X GET <path>` of the single reads."""
    return json.dumps(empty(f"https://api.github.com/{args[3]}"))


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


@pytest.mark.usefixtures("empty_network", "with_model")
def test_a_tool_of_a_channel_gets_todays_measures_after_the_relevance_check(
    fresh, monkeypatch, tmp_path
):
    """The fresh catalog is weeks old: a tool that was archived since then goes behind the others,
    whatever the model says of its description."""
    monkeypatch.setenv("BUILTALREADY_RELEVANCE", "1")
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    today = {name: node(name, stargazerCount=400) for name in fresh}
    today[fresh[0]] = node(fresh[0], isArchived=True)
    fake_gh(monkeypatch, today, [])
    monkeypatch.setattr(net, "gh", _finds_nothing)
    answer = {"type": "result", "structured_output": {"yes": [1, 2, 3], "part": []}}
    monkeypatch.setattr(claude_cli, "execute", lambda *_: (0, json.dumps(answer), ""))
    monkeypatch.setattr(codex_cli, "execute", lambda *_: (0, "", ""))
    suggestion = {"queries": ["split pdf"], "names": []}
    found = pipeline.scan("split pdf pages", model=suggestion)
    assert [(row["name"], row["stars"], row.get("match")) for row in found["candidates"]] == [
        (fresh[1], 400, "yes"),
        (fresh[2], 400, "yes"),
        (fresh[0], 722, "yes"),
    ]


@pytest.mark.usefixtures("empty_network", "with_model")
def test_a_tool_of_a_channel_gets_todays_measures_before_the_judge_too(
    fresh, monkeypatch, tmp_path
):
    """It stands behind the rows that the first refresh read, or came into the list after it."""
    monkeypatch.setenv(need_spec.KEY, "1")
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    fake_gh(monkeypatch, {name: node(name, stargazerCount=400) for name in fresh}, [])
    answer = {"type": "result", "structured_output": {"items": []}}
    monkeypatch.setattr(claude_cli, "execute", lambda *_: (0, json.dumps(answer), ""))
    monkeypatch.setattr(net, "gh", _finds_nothing)
    suggestion = {"queries": ["split pdf"], "names": []}
    found = pipeline.scan("split pdf pages", model=suggestion)
    assert {row["name"]: row["stars"] for row in found["candidates"]} == dict.fromkeys(fresh, 400)


@pytest.mark.usefixtures("empty_network")
def test_a_tool_that_only_a_model_query_found_gets_its_list_count_from_the_local_index(
    index, web, monkeypatch
):
    """The sub-queries only collect names, so the count is made on the merged list; the remote
    site, which knows one list, is not asked."""
    monkeypatch.delenv("BUILTALREADY_NO_MODEL")
    monkeypatch.setenv("BUILTALREADY_HUB_INDEX", str(index))

    def answer(url):
        if "/search/repositories" in url and "restic" in url:
            return {"items": [repo("restic/restic", "backup", 300)]}
        return {"categories": ["one"]} if "awesome.ecosyste.ms" in url else empty(url)

    web.answer = answer
    found = pipeline.scan("save my files", model={"queries": ["restic"], "names": []})
    counts = {row["name"]: row.get("awesome") for row in found["candidates"]}
    assert counts["restic/restic"] == 2
    assert not [url for url in web.requests if "awesome.ecosyste.ms" in url]


@pytest.mark.usefixtures("empty_network", "with_model")
@pytest.mark.parametrize(("remaining", "read"), [(4000, True), (100, False)])
def test_what_a_model_query_found_is_not_read_one_by_one_while_the_allowance_is_low(
    web, monkeypatch, remaining, read
):
    monkeypatch.setattr(github_allowance, "STATE", {"remaining": remaining, "reset": None})

    def answer(url):
        if "hn.algolia.com" in url and "splitter" in url:
            hit = {"title": "Show HN: pdf splitter", "url": "https://github.com/o/hn", "points": 9}
            return {"hits": [hit]}
        return repo("o/hn", "pdf splitter", 70) if url.endswith("/repos/o/hn") else empty(url)

    web.answer = answer
    found = pipeline.scan("split pages", model={"queries": ["pdf splitter"], "names": []})
    assert [row["stars"] for row in found["candidates"]] == [70 if read else "?"]
    assert any(url.endswith("/repos/o/hn") for url in web.requests) is read
