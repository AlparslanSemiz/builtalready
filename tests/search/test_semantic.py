"""Without a model the semantic index takes part in a quick search (a fake index; no network)."""

import pytest

from builtalready.core.candidate_rows import empty_candidate
from builtalready.llm import expansion
from builtalready.search import pipeline, semantic
from builtalready.sources.local import embeddings
from tests.factories import result


def _rows(*names):
    return [
        empty_candidate(name, f"https://github.com/{name}") | {"stars": 50, "sources": ["x"]}
        for name in names
    ]


@pytest.fixture
def lists(monkeypatch):
    found: dict[str, list] = {}
    monkeypatch.setattr(embeddings, "is_enabled", lambda: True)
    monkeypatch.setattr(semantic.channels, "channels", lambda *_, **__: found)
    monkeypatch.setattr(semantic.hub_index, "is_enabled", lambda: False)
    return found


def test_the_semantic_list_has_one_vote_and_brings_new_candidates(lists):
    lists |= {"embeddings": _rows("o/meaning", "O/both"), "dir": _rows("o/listed", "no-repository")}
    lists["catalog"] = _rows("o/ignored")
    result = {"candidates": _rows("o/words", "o/both"), "sources_checked": []}
    semantic.fuse(result, "back up photos")
    # 2/12 > 1/11 (twice, first seen first) > 0.5/11
    names = [candidate["name"] for candidate in result["candidates"]]
    assert names == ["o/both", "o/words", "o/meaning", "o/listed"]
    assert result["candidates"][0]["sources"] == ["x", "extra channel: embeddings"]


def test_it_is_used_only_without_a_model_and_for_english(lists, empty_network, monkeypatch):
    used = []
    monkeypatch.setattr(semantic, "fuse", lambda _result, query: used.append(query))
    pipeline.scan("back up photos", model=False)
    pipeline.scan("foto\u011fraflar\u0131 yedekle", model=False)
    pipeline.scan("back up photos", model={"queries": ["photo backup"], "names": []})
    judged = pipeline.RunMode.of(expansion.ModelPlan())._replace(judged=True)
    pipeline._add_extra_channels(result(query="back up files"), judged, ahead=None)  # the judge
    monkeypatch.setattr(embeddings, "is_enabled", lambda: False)
    pipeline.scan("back up videos", model=False)
    assert used == ["back up photos"]
