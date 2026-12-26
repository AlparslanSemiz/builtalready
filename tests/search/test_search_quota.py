"""One need stays within GitHub's search allowance (fake network and model, no catalog)."""

import collections
import json

import pytest

from builtalready.infra import net
from builtalready.llm import expansion
from builtalready.search import one_query, pipeline
from tests.fake_web import NOTHING

QUOTA_SENTENCE = (
    "I need a tool that checks markdown documents for broken tables and prose style problems "
    "in pull requests"
)
SEARCH_QUOTA = 30


@pytest.fixture
def no_catalog(monkeypatch, tmp_path):
    """The model path without a catalog, with a fake GitHub that counts its calls."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "missing.db"))
    monkeypatch.delenv("BUILTALREADY_NO_MODEL", raising=False)
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))
    counter: collections.Counter = collections.Counter()

    def gh(path, p=None, raw=False):
        counter["search" if path.startswith("search/") else "other"] += 1
        if path.startswith("search/"):
            n = abs(hash((p or {})["q"])) % 997
            items = [{"full_name": f"o{i}/r{n}", "description": "x", "stargazers_count": 9}
                     for i in range(10)]  # fmt: skip
            return json.dumps({"items": items})
        return "# readme" if raw else json.dumps({"full_name": path[6:], "stargazers_count": 5})

    monkeypatch.setattr(net, "github", gh)
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *_a, **_k: json.dumps(NOTHING))
    return counter


def _counting_model(monkeypatch) -> list:
    call: list = []

    def ask(_prompt):
        call.append(1)
        return {"queries": ["markdown table linter", "docs lint tool", "prose checker"],
                "names": []}  # fmt: skip

    original = expansion.expand
    monkeypatch.setattr(expansion, "expand", lambda s, t, ask_=ask, plan=None: original(s, t, ask_))
    return call


def test_one_sentence_stays_within_the_search_quota(no_catalog, monkeypatch):
    _counting_model(monkeypatch)
    result = pipeline.scan(QUOTA_SENTENCE)
    assert "codex" in result["model"], result["model"]
    assert 0 < no_catalog["search"] <= SEARCH_QUOTA, dict(no_catalog)


def test_the_same_sentence_does_not_go_to_codex_twice(no_catalog, monkeypatch):
    call = _counting_model(monkeypatch)
    pipeline.scan(QUOTA_SENTENCE)
    pipeline.scan(QUOTA_SENTENCE)
    assert len(call) == 1, call
