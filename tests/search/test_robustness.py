"""Partial failures inside a search (the network is fake): the error of one source or of one item
does not stop the run, and an incomplete result says so."""

import json
import time

import pytest

from builtalready.core import candidate_rows, word_match
from builtalready.infra import net, progress
from builtalready.infra.net import Unavailable
from builtalready.search import one_query, pipeline, scoring
from builtalready.sources import enrich, remote_search
from tests.conftest import SOURCES

QUERY = "markdown link checker"


def _repo(name, **extra):
    return {
        "full_name": name,
        "stargazers_count": 50,
        "description": "markdown link checker",
    } | extra


def fake_network(monkeypatch, fetch=None, items=None):
    """GitHub search returns `items`, every other GitHub read gives 404; HTTPS `fetch` (404 if
    none is given)."""

    def github(path, param=None, raw=False):
        if path.startswith("search/"):
            return json.dumps({"items": items if items is not None else [_repo("o/good")]})
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    def absent(url, *_a, **_k):
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", github)
    monkeypatch.setattr(remote_search, "fetch", fetch or absent)


def test_deeply_nested_json_drops_the_source_not_the_run(monkeypatch):
    with pytest.raises(Unavailable, match="JSON"):
        net.read_json("[" * 100_000)

    def fetch(url, *_a, **_k):
        if url.startswith("https://hn.algolia.com/"):
            return "[" * 100_000
        raise Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    fake_network(monkeypatch, fetch)
    result = pipeline.scan(QUERY, model=False)
    assert "JSON" in result["unavailable"]["hn"] and "github-search" in result["sources_checked"]
    assert [a["name"] for a in result["candidates"]] == ["o/good"]


def test_an_unexpected_error_of_a_source_becomes_an_internal_error_note(monkeypatch):
    fake_network(monkeypatch)

    def broken(_query):
        return 1 // 0

    monkeypatch.setattr(remote_search, "search_hn", broken)
    result = pipeline.scan(QUERY, model=False)
    assert result["unavailable"]["hn"] == "internal error: ZeroDivisionError"
    assert [a["name"] for a in result["candidates"]] == ["o/good"]


def test_an_unexpected_error_of_enrichment_is_noted_per_candidate(monkeypatch):
    def read_github(path, *_a, **_k):
        if path == "repos/o/a":
            raise IndexError("x")
        return json.dumps(_repo(path.removeprefix("repos/")))

    monkeypatch.setattr(remote_search, "read_github", read_github)
    candidates = {
        name: candidate_rows.empty_candidate(name, f"https://github.com/{name}")
        for name in ("o/a", "o/b")
    }
    unavailable: dict[str, str] = {}
    enrich.enrich_all(candidates, unavailable)
    assert (
        unavailable == {"repos/o/a": "internal error: IndexError"}
        and candidates["o/b"]["stars"] == 50
    )


def test_the_list_survives_a_crash_of_the_judge_or_of_the_package_check(monkeypatch):
    """Seen in a real run: a candidate without a repository broke the second look, and with it
    the whole search."""

    def crash(*_a, **_k):
        raise ValueError("not enough values to unpack")

    fake_network(monkeypatch)
    monkeypatch.setattr(pipeline.own_registry, "load", lambda: SOURCES)
    monkeypatch.setattr(pipeline.need_spec, "is_enabled", lambda *_: True)
    monkeypatch.setattr(pipeline.judge, "evaluate", crash)
    monkeypatch.setattr(scoring.package_names, "add", crash)
    suggestion = {"queries": [], "names": []}
    s = pipeline.scan(QUERY, model=suggestion)
    assert s["candidates"][0]["name"] == "o/good" and s["judge"]["verdict"] is None
    assert s["incomplete"] and "not enough values" in s["incomplete_reasons"][0]
    assert s["unavailable"]["packages/names"] == "not enough values to unpack"


def test_a_broken_item_drops_only_itself(monkeypatch):
    items = [
        _repo("o/one"),
        _repo("o/odd", pushed_at=12345, stargazers_count="many", topics="x", description=5),
        {"full_name": "../../x"},
        "text",
        _repo("o/two"),
    ]
    fake_network(monkeypatch, items=items)
    candidates, errors = remote_search.search_github(QUERY)
    name = {a["name"]: a for a in candidates}
    assert set(name) == {"o/one", "o/odd", "o/two"}  # good items stay, the page gets a note
    assert errors and all(h.endswith(": 2 malformed items") for h in errors)
    odd = name["o/odd"]
    assert (odd["stars"], odd["last_push"], odd["topics"], odd["description"]) == (
        "?",
        "?",
        [],
        "?",
    )
    assert name["o/two"]["rrf"] > 0  # the next item did not drop


def test_a_variant_with_only_broken_items_is_unavailable(monkeypatch):
    fake_network(monkeypatch, items=[{}, {"full_name": 3}])
    with pytest.raises(Unavailable, match="malformed items"):
        remote_search.search_github(QUERY)


SENTENCE = "I need a command line tool that checks markdown files for broken links in docs"


def test_a_failed_requested_model_path_is_incomplete_but_not_when_turned_off(monkeypatch):
    fake_network(monkeypatch)

    def failed(*_a, **_k):
        raise pipeline.expansion.ModelUnavailable("codex 1")

    monkeypatch.setattr(pipeline.expansion, "suggest", failed)
    result = pipeline.scan(SENTENCE)
    assert result["incomplete"] and "model unavailable: codex 1" in result["incomplete_reasons"]
    # --no-model is a choice, not incompleteness
    assert not pipeline.scan(SENTENCE, model=False)["incomplete"]


def test_without_candidates_an_unavailable_source_makes_the_result_incomplete(monkeypatch):
    fake_network(monkeypatch, items=[])
    result = pipeline.scan(QUERY, model=False)
    assert not result["candidates"] and "hn unavailable" in result["incomplete_reasons"]


def test_words_are_unique_and_ordered():
    assert word_match.words("lint Markdown lint docs markdown") == ["lint", "markdown", "docs"]


def test_model_time_box_is_at_most_60_s_and_progress_shows_while_waiting(monkeypatch, capsys):
    assert pipeline.expansion.DEFAULT_TIMEOUT <= 60
    monkeypatch.setattr(pipeline.expansion, "WAIT_INTERVAL", 0.05)
    monkeypatch.setitem(progress.PROGRESS, "head", time.monotonic())

    def slow_ask(_prompt):
        time.sleep(0.3)
        raise pipeline.expansion.ModelUnavailable("time box used up (60 s)")

    monkeypatch.setattr(pipeline.expansion, "suggest", lambda s, ask: slow_ask(s))
    result = pipeline.expansion.expand(
        SENTENCE, lambda q: {"candidates": [], "unavailable": {}, "model": ""}
    )
    assert "model unavailable" in result["model"]
    assert capsys.readouterr().err.count("waiting for the model") >= 2  # a heartbeat every time
