"""The model path of a search (no real CLI; a fake `ask`): a cached suggestion does not call the
model again, an off-schema answer is rejected, without a model the list stays and the reason is
written; queries go through the search, names only through the catalog (a made-up name is no
candidate); a short query never reaches the model."""

import json
import os
import time

import pytest

from builtalready.cli import find
from builtalready.core.failures import Side
from builtalready.infra import paths
from builtalready.llm import calls, expansion, named, need_spec
from builtalready.search import one_query, pipeline
from tests import factories
from tests.fake_web import NOTHING
from tests.llm.helpers import SENTENCE, SUGGESTION, candidate, counting, result
from tests.platforms import POSIX_MODES


@pytest.fixture(autouse=True)
def _nothing_on_pypi(monkeypatch):
    monkeypatch.setattr(named.deps_dev, "latest", lambda *_: {})


def test_cached_suggestion_is_not_asked_again_and_off_asks_nothing(with_model, monkeypatch):
    ask, asked = counting(SUGGESTION)
    assert expansion.suggest(SENTENCE, ask)[:2] == (SUGGESTION, "") and expansion.suggest(
        SENTENCE, ask
    )[:2] == (SUGGESTION, "")
    assert len(asked) == 1 and asked[0] == expansion.PROMPT + SENTENCE  # only the need
    expansion.suggest(SENTENCE + " too", ask)
    assert len(asked) == 2  # other text, other cache key
    monkeypatch.setattr(expansion, "VERSION", "2")  # the prompt version is in the key
    expansion.suggest(SENTENCE, ask)
    assert len(asked) == 3
    monkeypatch.setenv("BUILTALREADY_NO_MODEL", "1")
    with pytest.raises(expansion.ModelUnavailable, match="off"):
        expansion.suggest("a new sentence", ask)


@pytest.mark.parametrize(
    "answer",
    [
        {"queries": [1], "names": []},
        {"queries": ["a", "b", "c", "d"], "names": []},
        {"queries": [], "names": ["x" * 101]},
        {"queries": [], "names": [], "command": "rm -rf /"},
        {"queries": "a b"},
    ],
)
def test_off_schema_answer_is_rejected_and_not_cached(with_model, answer):
    ask, asked = counting(answer)
    for _ in range(2):
        with pytest.raises(expansion.ModelUnavailable, match="does not match the schema"):
            expansion.suggest(SENTENCE, ask)
    assert len(asked) == 2


def expand(s, scan, ask):
    """The model path with the original scan `s` ready (sub-queries come from `scan`)."""
    return expansion.expand(s["query"], lambda q: s if q == s["query"] else scan(q), ask)


def test_without_model_the_list_stays_and_the_reason_is_written(with_model):
    s = result([candidate("x/y")])
    ask, _ = counting(
        expansion.ModelUnavailable(
            "codex did not run: [Errno 2] No such file or directory: 'codex'"
        )
    )
    expand(s, lambda q: pytest.fail("extra scan without a model"), ask)
    assert [a["name"] for a in s["candidates"]] == ["x/y"] and "model" not in s["sources_checked"]
    assert s["model"].startswith("model unavailable: codex: codex did not run")


def test_queries_go_through_search_and_names_only_through_the_catalog(with_model):
    s = result([candidate("x/y"), candidate("z/w")])
    scanned = []

    def scan(q):
        scanned.append(q)
        return {"candidates": [candidate("z/w", "github-search")], "unavailable": {"npm": "429"},
                "neighbors": ["sandbox"]}  # fmt: skip

    s["neighbors"] = ["cli"]
    expand(s, scan, counting(SUGGESTION)[0])
    assert scanned == SUGGESTION["queries"] and s["neighbors"] == ["cli", "sandbox"]
    names = [a["name"] for a in s["candidates"]]
    assert names == ["caddyserver/caddy", "z/w", "x/y"]  # 2/11 > 0.5/12+1/11 > 0.5/11
    assert "made-up-tool" not in str(names) and "baska/caddy" not in names  # most stars
    caddy = s["candidates"][0]
    assert (
        caddy["sources"] == ["model-name"] and caddy["stars"] == 60000
    )  # stale count from the catalog
    assert "model-query" in s["candidates"][1]["sources"] and list(s["unavailable"].values()) == [
        "429"
    ]
    assert "model" in s["sources_checked"] and "3, found by name: 1" in s["model"]


def test_a_name_no_candidate_stands_for_is_listed_only_when_no_judge_checks_names(with_model):
    s = result([candidate("x/y")])
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    judged = s | {"judge": {"verdict": None}}
    pipeline._list_made_up_names(s)  # pyright: ignore[reportPrivateUsage]
    pipeline._list_made_up_names(judged)  # pyright: ignore[reportPrivateUsage]
    assert s["unresolved_names"] == ["made-up-tool"]  # caddy resolved; "../x" is not plain
    assert "unresolved_names" not in judged and len(s["candidates"]) == 2  # never a candidate


@pytest.mark.usefixtures("empty_network")
def test_single_word_skips_the_model_and_no_model_reason_is_in_the_table(with_model, monkeypatch):
    monkeypatch.setattr(expansion, "suggest", lambda *a: pytest.fail("model for a single word"))
    note = 'model not asked: the need counts as one search term ("{}")'
    assert pipeline.scan("traefik")["model"].startswith(note.format("traefik"))
    searched = pipeline.scan("retry library for python")  # a sentence, but one term
    assert searched["model"].startswith(note.format("retry")) and not searched["incomplete"]
    assert pipeline.scan("traefik", model=False)["model"] == ""  # turned off: nothing to explain
    asked = []

    def suggest(query, *_, **__):
        asked.append(query)
        raise expansion.ModelUnavailable("none")

    monkeypatch.setattr(expansion, "suggest", suggest)
    pipeline.scan("traefik", model=expansion.ModelPlan(deep=True))
    assert asked == ["traefik"]  # the judge needs conditions, also for one word
    result = pipeline.scan(SENTENCE, model=False)
    assert "model unavailable: off (--no-model)" in find.table(result)


def cache_path(query=SENTENCE):
    key = calls.hashlib.sha256(f"{expansion.VERSION}\n{query}".encode()).hexdigest()[:32]
    return paths.cache_dir() / "model" / f"{key}.json"


@pytest.mark.parametrize(
    "content", [b'{"queries": ["x"] , "names": [], "command": 1}', b"\xff\xfe broken", b"[1, 2]"]
)
def test_poisoned_or_broken_cache_is_a_miss_and_asked_again(with_model, content):
    path = cache_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    ask, asked = counting(SUGGESTION)
    assert expansion.suggest(SENTENCE, ask)[:2] == (SUGGESTION, "") and len(asked) == 1
    assert (
        path.read_text() and expansion.suggest(SENTENCE, ask)[0] == SUGGESTION and len(asked) == 1
    )


def test_cache_does_not_follow_links_and_writes_atomically(with_model, tmp_path):
    target = tmp_path / "victim.json"
    target.write_text('{"queries": ["poison"], "names": []}')  # valid, but someone else's file
    path = cache_path()
    path.parent.mkdir(parents=True)
    path.symlink_to(target)
    ask, asked = counting(SUGGESTION)
    assert expansion.suggest(SENTENCE, ask)[:2] == (SUGGESTION, "") and len(asked) == 1
    assert "poison" in target.read_text() and not path.is_symlink()  # a file replaced the link
    assert not [p for p in path.parent.iterdir() if p.suffix == ".tmp"]  # no temp file left


@POSIX_MODES
def test_cache_directory_is_created_0700(with_model):
    ask, _ = counting(SUGGESTION)
    expansion.suggest(SENTENCE, ask)
    assert cache_path().parent.stat().st_mode & 0o777 == 0o700


def test_unwritable_cache_still_uses_the_answer_and_notes_it(with_model, monkeypatch):
    def cannot_write(*a, **k):
        raise PermissionError("no permission")

    monkeypatch.setattr(calls.disk_cache.tempfile, "mkstemp", cannot_write)
    s = result([candidate("x/y")])
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    assert (
        "model" in s["sources_checked"]
        and "could not write the cache (PermissionError)" in s["model"]
    )


def test_sub_queries_never_reach_the_model_again(with_model, monkeypatch):
    monkeypatch.setattr(
        one_query, "select_sources", lambda v, area=None: []
    )  # no network, no sources
    monkeypatch.setattr(one_query.remote_search, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *a, **k: json.dumps(NOTHING))
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))
    asked = []

    def suggestion(query, ask=None):
        asked.append(query)
        assert len(asked) == 1, "recursion: a sub-query went to the model again"
        return expansion.Answer(
            {
                "queries": [SENTENCE + " again", "another very long sentence about many things"],
                "names": [],
            },
            "",
            "codex",
            [],
        )

    monkeypatch.setattr(expansion, "suggest", suggestion)
    pipeline.scan(SENTENCE)
    assert asked == [SENTENCE]  # model queries are scanned without the model


def test_repo_with_404_on_live_read_does_not_return_as_model_name(with_model):
    s = result([candidate("x/y")])
    s["not_found"] = ["caddyserver/caddy"]
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    assert [a["name"] for a in s["candidates"]] == ["x/y"]


def test_sub_query_404_also_drops_the_model_name(with_model):
    s = result([candidate("x/y")])
    lower = {"candidates": [], "unavailable": {}, "not_found": ["caddyserver/caddy"]}
    expand(s, lambda q: lower, counting(SUGGESTION)[0])
    assert [a["name"] for a in s["candidates"]] == ["x/y"]


def test_original_candidate_with_404_in_a_sub_query_leaves_the_list(with_model):
    s = result([candidate("x/y"), candidate("o/dead")])
    lower = {
        "candidates": [],
        "unavailable": {Side("repos", "o/dead"): "404"},
        "not_found": ["o/dead"],
    }
    expand(s, lambda q: lower, counting(SUGGESTION)[0])
    assert [a["name"] for a in s["candidates"]] == ["caddyserver/caddy", "x/y"]


def test_two_terms_go_to_the_model_one_word_does_not():
    assert not expansion.needs_model("tmux")  # one word: a name search
    assert expansion.needs_model("terminal multiplexer") and expansion.needs_model(
        "find duplicate files"
    )


def test_without_catalog_name_guesses_get_a_not_applicable_note(with_model, monkeypatch, tmp_path):
    monkeypatch.setenv("BUILTALREADY_CATALOG", str(tmp_path / "missing.db"))
    s = result([candidate("x/y")])
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    assert "catalog" in s["not_applicable"]["model-name"] and "model-name" not in str(
        s["candidates"]
    )


def test_cache_older_than_thirty_days_or_fresh_asks_again(with_model):
    ask, asked = counting(SUGGESTION)
    expansion.suggest(SENTENCE, ask)
    (path,) = (paths.cache_dir() / "model").iterdir()
    for age, expected in ((calls.TTL - 86400, 1), (calls.TTL + 86400, 2)):
        clock = time.time() - age
        os.utime(path, (clock, clock))
        expansion.suggest(SENTENCE, ask)
        assert len(asked) == expected
    expansion.suggest(SENTENCE, ask, fresh=True)  # the entry is fresh, but `fresh` skips it
    assert len(asked) == 3


def test_turkish_query_goes_to_the_model_even_as_one_word():
    """The dictionary is English, so a Turkish query needs the model even as one word."""
    assert expansion.needs_model("dosya yedekleme") and expansion.needs_model("çoğaltma")


@POSIX_MODES
def test_an_unreadable_cache_entry_is_asked_again(with_model):
    path = cache_path()
    path.parent.mkdir(parents=True)
    path.write_text('{"queries": ["from the cache"], "names": []}')
    path.chmod(0)
    ask, asked = counting(SUGGESTION)
    try:
        assert expansion.suggest(SENTENCE, ask)[0] == SUGGESTION and len(asked) == 1
    finally:
        path.chmod(0o600)


REFUSALS = """log viewer not Acme-vault
log viewer, not Acme-vault
log viewer other than AcmeVault
log viewer unlike AcmeVault
anything but AcmeVault log viewer
log viewer without our internal AcmeVault service
log viewer that is not AcmeVault
log viewer except for AcmeVault
log viewer, no AcmeVault
log viewer that must not use AcmeVault
log viewer excluding AcmeVault
log viewer but not our AcmeVault
log viewer apart from AcmeVault
log viewer that avoids AcmeVault
log viewer rather than AcmeVault
log viewer minus AcmeVault
log viewer, don't suggest AcmeVault
log viewer that is not from AcmeVault
Log-Viewer ohne AcmeVault""".splitlines()


@pytest.mark.parametrize("need", REFUSALS)
@pytest.mark.parametrize("off", [True, False])
def test_a_refused_name_is_in_no_search(need, off, monkeypatch):
    """0.36.0 did this only without a model and after a comma."""
    monkeypatch.setattr(need_spec.catalog_names, "resolve_names", lambda *_, **__: [])
    searched = []

    def scan(text):
        searched.append(text)
        return factories.result(factories.candidate("o/a"), query=text)

    if off:
        need_spec.without_model(need, scan, None)
    else:
        name = "Acme-vault" if "Acme-vault" in need else "AcmeVault"
        suggestion = {"queries": ["log viewer", f"{name} log viewer"], "names": []}
        expansion.expand(need, scan, plan=expansion.ModelPlan(suggestion))
    assert searched and not any("acme" in text.lower() for text in searched)
    assert any("log" in text.lower() for text in searched)
