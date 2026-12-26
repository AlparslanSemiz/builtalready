"""The model path (no real CLI; a fake `ask`): a cached suggestion does not call the model again,
an off-schema answer is rejected, without a model the list stays and the reason is written; queries
go through the search, names only through the catalog (a made-up name is no candidate); a short
query never reaches the model."""

import collections
import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from builtalready.cli import find
from builtalready.infra import net, paths, process
from builtalready.infra.process_tree import UnsafeArgument
from builtalready.llm import calls, claude_cli, codex_cli, expansion, gemini_cli
from builtalready.search import one_query, pipeline
from builtalready.sources.local import catalog_names
from tests.platforms import CHILD_ENV, POSIX_MODES

SENTENCE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
SUGGESTION = {
    "queries": ["reverse proxy automatic https"],
    "names": ["caddy", "made-up-tool", "../x"],
}


def counting(answer):
    asked = []

    def ask(prompt):
        asked.append(prompt)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return ask, asked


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


def result(candidates):
    return {
        "query": SENTENCE,
        "candidates": candidates,
        "sources_checked": ["hn"],
        "unavailable": {},
        "not_applicable": {},
    }


def expand(s, scan, ask):
    """The model path with the original scan `s` ready (sub-queries come from `scan`)."""
    return expansion.expand(s["query"], lambda q: s if q == s["query"] else scan(q), ask)


def candidate(name, source="hn"):
    return {"name": name, "url": f"https://github.com/{name}", "stars": 1, "sources": [source]}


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
    assert "model-query" in s["candidates"][1]["sources"] and s["unavailable"] == {"npm": "429"}
    assert "model" in s["sources_checked"] and "1/3 found in the catalog or on GitHub" in s["model"]


def test_a_name_no_candidate_stands_for_is_listed_only_when_no_judge_checks_names(with_model):
    s = result([candidate("x/y")])
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    judged = s | {"judge": {"verdict": None}}
    pipeline._list_made_up_names(s)  # pyright: ignore[reportPrivateUsage]
    pipeline._list_made_up_names(judged)  # pyright: ignore[reportPrivateUsage]
    assert s["unresolved_names"] == ["made-up-tool"]  # caddy resolved; "../x" is not plain
    assert "unresolved_names" not in judged and len(s["candidates"]) == 2  # never a candidate


def test_name_resolution_is_exact_and_skips_bad_formats(with_model):
    found = catalog_names.resolve_names(
        ["Baska/Caddy", "b_c", "a b", "caddy", "x;y"], path=with_model
    )
    assert [a["name"] for a in found] == [
        "baska/caddy",
        "a/b_c",
        "caddyserver/caddy",
    ]  # "a b" → no a-b; b_c does not match a/bxc (99999 stars); "caddy" is added once
    assert (
        catalog_names.resolve_names(["caddyserver/caddy", "caddy"])
        and len(catalog_names.resolve_names(["caddy", "caddy"])) == 1
    )


def test_on_a_name_clash_the_repo_matching_the_need_wins_else_none(with_model):
    """ "caddy" is in two repos: the one whose description overlaps the need wins (even with
    fewer stars); with no overlap it is ambiguous and gives no candidate. "owner/name" and a
    single match ignore the need."""
    copy = [{"copy"}]
    assert [a["name"] for a in catalog_names.resolve_names(["caddy"], copy)] == ["baska/caddy"]
    assert catalog_names.resolve_names(["caddy"], [{"database"}]) == []
    assert [
        a["name"] for a in catalog_names.resolve_names(["caddyserver/caddy", "b_c"], [{"x"}])
    ] == [
        "caddyserver/caddy",
        "a/b_c",
    ]


@pytest.mark.usefixtures("empty_network")
def test_single_word_skips_the_model_and_no_model_reason_is_in_the_table(with_model, monkeypatch):
    monkeypatch.setattr(expansion, "suggest", lambda *a: pytest.fail("model for a single word"))
    assert pipeline.scan("traefik")["model"] == ""
    asked = []

    def suggest(query, *_, **__):
        asked.append(query)
        raise expansion.ModelUnavailable("none")

    monkeypatch.setattr(expansion, "suggest", suggest)
    pipeline.scan("traefik", model=expansion.ModelPlan(deep=True))
    assert asked == ["traefik"]  # the judge needs conditions, also for one word
    result = pipeline.scan(SENTENCE, model=False)
    assert "model unavailable: off (--no-model)" in find.table(result)


@pytest.fixture
def claude_fails(monkeypatch):
    """When Codex fails Claude is next and fails too (no real CLI); returns the environments."""
    envs = []
    monkeypatch.setattr(claude_cli, "execute", lambda _k, o: envs.append(o) or (1, "", "none"))
    return envs


def test_real_path_runs_codex_read_only(with_model, claude_fails, monkeypatch):
    commands = []

    def execute(command, env):
        commands.append((command, env))
        raise FileNotFoundError("codex")

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable, match="codex did not run"):
        expansion.suggest(SENTENCE)
    command, env = commands[0]
    assert command[:4] == ["codex", "exec", "-s", "read-only"] and "--ephemeral" in command
    assert env.given == expansion.PROMPT + SENTENCE and env.timeout == expansion.DEFAULT_TIMEOUT
    assert set(env.variables) <= CHILD_ENV
    assert [o.given for o in claude_fails] == [expansion.PROMPT + SENTENCE]  # once to Claude


@pytest.mark.parametrize(
    ("refusal", "reason"),
    [
        (None, "claude: claude is not installed"),
        (UnsafeArgument("claude.cmd: arguments"), "claude: claude is a .cmd file that Windows "
         "cannot call safely (install the .exe build)"),
    ],
)  # fmt: skip
def test_a_claude_that_cannot_start_is_a_failed_call_with_a_fixed_reason(
    with_model, monkeypatch, refusal, reason
):
    """Codex fails, Claude is not installed (an empty PATH, the real start) or is a refused npm
    batch file on Windows: the search goes on and the reason says what to do, in fixed words."""
    monkeypatch.setattr(codex_cli, "execute", lambda _c, _e: (1, "", "codex broke"))
    monkeypatch.setattr(claude_cli, "execute", process.execute)
    monkeypatch.setenv("PATH", str(Path(__file__).parent / "no-such-folder"))
    if refusal is not None:

        def refuse(_command):
            raise refusal

        monkeypatch.setattr(process.process_tree, "program", refuse)
    with pytest.raises(expansion.ModelUnavailable) as caught:
        expansion.suggest(SENTENCE)
    assert str(caught.value).endswith(reason) and "arguments" not in str(caught.value)


def test_a_cancelled_call_is_not_a_failure_that_falls_back(monkeypatch):
    """Ctrl-C or a set token: the start is refused with `ShuttingDown`, which no adapter turns
    into a failed call (routing would ask the next family)."""
    for adapter in (claude_cli, codex_cli, gemini_cli):
        monkeypatch.setattr(adapter, "execute", process.execute)
    token = threading.Event()
    token.set()
    with process.cancellable(token):
        for ask in (
            lambda: calls.ask_claude("x"),
            lambda: calls.ask_codex("x"),
            lambda: gemini_cli.ask("x", {}, 5),
        ):
            with pytest.raises(process.ShuttingDown):
                ask()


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

    original = calls.disk_cache.tempfile.mkstemp
    monkeypatch.setattr(calls.disk_cache.tempfile, "mkstemp", cannot_write)
    s = result([candidate("x/y")])
    expand(s, lambda q: {"candidates": [], "unavailable": {}}, counting(SUGGESTION)[0])
    assert (
        "model" in s["sources_checked"]
        and "could not write the cache (PermissionError)" in s["model"]
    )
    monkeypatch.setattr(calls.disk_cache.tempfile, "mkstemp", original)
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    path.chmod(0)  # unreadable cache: a miss, the search goes on
    try:
        assert expansion.suggest(SENTENCE, counting(SUGGESTION)[0])[0] == SUGGESTION
    finally:
        path.chmod(0o600)


def test_codex_runs_directly_without_tools_and_hides_raw_stderr(
    with_model, claude_fails, monkeypatch
):
    commands = []

    def execute(command, env):
        commands.append(command)
        return 3, "", "auth failed TOKEN=secret-value-123"

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable) as error:
        expansion.suggest(SENTENCE)
    assert commands[0][0] == "codex"
    assert str(error.value) == "codex: codex 3; claude: claude 1"  # no raw stderr
    assert "secret" not in str(error.value) and len(claude_fails) == 1
    for flag in ("mcp_servers={}", "features.shell_tool=false", "features.view_image=false"):
        assert flag in commands[0]


def test_invalid_utf8_output_means_no_model(with_model, claude_fails, monkeypatch):
    def execute(command, env):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")

    monkeypatch.setattr(codex_cli, "execute", execute)
    with pytest.raises(expansion.ModelUnavailable, match="cannot read the output"):
        expansion.suggest(SENTENCE)
    assert len(claude_fails) == 1


def test_sub_queries_never_reach_the_model_again(with_model, monkeypatch):
    monkeypatch.setattr(one_query, "github", lambda *a, **k: pytest.fail("network"))
    monkeypatch.setattr(
        one_query, "select_sources", lambda v, area=None: []
    )  # no network, no sources
    monkeypatch.setattr(one_query.remote_search, "github", lambda *a, **k: '{"items": []}')
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *a, **k: "{}")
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
    lower = {"candidates": [], "unavailable": {"repos/o/dead": "404"}, "not_found": ["o/dead"]}
    expand(s, lambda q: lower, counting(SUGGESTION)[0])
    assert [a["name"] for a in s["candidates"]] == ["caddyserver/caddy", "x/y"]


# Red team a08: search quota use (fake network and model, no catalog)
QUOTA_SENTENCE = (
    "I need a tool that checks markdown documents for broken tables and prose style problems "
    "in pull requests"
)
SEARCH_QUOTA = 30


@pytest.fixture
def no_catalog(monkeypatch, tmp_path):
    def forbidden(*_a, **_k):
        raise AssertionError("real network")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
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
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *_a, **_k: "{}")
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


def test_a08_one_sentence_stays_within_the_search_quota(no_catalog, monkeypatch):
    _counting_model(monkeypatch)
    result = pipeline.scan(QUOTA_SENTENCE)
    assert "codex" in result["model"], result["model"]
    assert no_catalog["search"] <= SEARCH_QUOTA, dict(no_catalog)


def test_a08_same_sentence_does_not_go_to_codex_twice(no_catalog, monkeypatch):
    call = _counting_model(monkeypatch)
    pipeline.scan(QUOTA_SENTENCE)
    pipeline.scan(QUOTA_SENTENCE)
    assert len(call) == 1, call


def test_a08_quota_counter_really_counts(no_catalog):
    """Negative control: each variant is a separate search."""
    for i in range(SEARCH_QUOTA + 1):
        net.github("search/repositories", {"q": f"q{i}"})
    assert no_catalog["search"] > SEARCH_QUOTA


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
