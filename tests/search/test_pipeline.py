"""The steps of a search with recorded real answers (`tests/data/pipeline`): merging, the registry,
the order, and "unavailable" with no made-up value on a broken answer."""

import json
import pathlib
import time

import pytest

from builtalready.cli import find
from builtalready.core.texts import linked_tools, readme_text
from builtalready.core.view import json_view, render
from builtalready.infra import net
from builtalready.search import one_query, pipeline
from builtalready.search.one_query import SearchOptions
from builtalready.sources import remote_search
from tests.fake_web import NEED, repo

SAMPLE = pathlib.Path(__file__).parents[1] / "data" / "pipeline"

QUERY = "claude code hook guard"


def sample(name):
    return (SAMPLE / name).read_text(encoding="utf-8")


def no_brew(monkeypatch):
    """The Homebrew index is read neither from the cache nor from the network (the test must not
    depend on the machine)."""
    monkeypatch.setattr(one_query.homebrew, "brew_index", lambda: ([], None))


@pytest.fixture
def recorded_network(monkeypatch, fixed_sources):
    """With the fixed sources (conftest), binds the GitHub and HTTPS calls to the recorded answers
    and returns the paths that were called."""
    calls = []

    def github(path, param=None, raw=False):
        calls.append(path)
        if path == "search/repositories":
            return sample("github_search.json")
        if path.endswith("/readme"):
            return sample("awesome.md")
        if path.count("/") == 2 and path != "repos/JeongJaeSoon/agent-guard":
            return json.dumps({"full_name": path.removeprefix("repos/")})  # repo exists, no metrics
        raise net.Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    def fetch(url, headers=None):
        calls.append(url)
        if url.startswith("https://hn.algolia.com/"):
            return sample("hn.json")
        if "Dicklesworthstone" in url:
            return sample("depsdev.json")
        raise net.Unavailable("HTTP Error 404: Not Found", None, net.Http(404))

    for module in (one_query, one_query.remote_search):
        monkeypatch.setattr(module, "github", github)
    monkeypatch.setattr(one_query.remote_search, "fetch", fetch)
    no_brew(monkeypatch)
    return calls


def test_a_turkish_query_without_the_model_gives_a_warning_and_is_incomplete(empty_network):
    result = pipeline.scan("sunucu izleme arac\u0131", model=False)  # Turkish on purpose
    assert result["incomplete"] and result["incomplete_reasons"][0] == pipeline.NON_ENGLISH_WARNING
    assert find.table(result).startswith(f"INCOMPLETE RESULT: {pipeline.NON_ENGLISH_WARNING}")
    assert not pipeline.scan("server monitoring tool", model=False)["incomplete"]


def test_the_scan_moves_a_dead_candidate_back(empty_network, monkeypatch):
    def repo(name, push, stars=30):
        return {"full_name": name, "stargazers_count": stars, "pushed_at": push, "description": "x"}

    dead = repo("o/disk-usage", "2019-01-01", 140)  # leads by score: fully relevant, many stars
    items = [dead, *(repo(f"o/disk-c{i}", "2026-12-01") for i in range(11))]
    for module in (one_query, remote_search):
        monkeypatch.setattr(module, "github", lambda *a, **k: json.dumps({"items": items}))
    names = [a["name"] for a in pipeline.scan("disk usage", model=False)["candidates"]]
    # it was 7th by score; now it is behind the live ones that follow
    assert names[-1] == "o/disk-usage"


def test_pool_names_are_the_first_candidates_then_web_hub_and_channel_names():
    result = {
        "candidates": [{"name": f"o/a{i}"} for i in range(40)],
        "web": {"candidates": [{"name": "w/x"}]},
        "hub_neighbors": ["d/y"],
        "channel_pool": ["k/z"],
    }
    names = pipeline.pool_names(result)
    assert names[: pipeline.judging.POOL] == [f"o/a{i}" for i in range(pipeline.judging.POOL)]
    assert names[pipeline.judging.POOL :] == ["w/x", "d/y", "k/z"]


def test_list_search_title_threshold_badge_and_non_github_entry():
    names = [a["name"] for a in linked_tools.search_list(sample("awesome.md"), QUERY)]
    # the most words in the title come first
    assert names[:2] == ["Claude Code Hooks Guide", "inoX-Network/claude-code-safety-guard"]
    assert set(names) == {  # the badge line and "x/unrelated" are not candidates
        "Claude Code Hooks Guide",
        "inoX-Network/claude-code-safety-guard",
        "ferrumclaudepilgrim/claude-code-android",
        "JeongJaeSoon/agent-guard",
    }


def test_scan_merges_and_makes_nothing_up(recorded_network):
    result = pipeline.scan(QUERY)
    assert set(result["sources_checked"]) == {
        "awesome",
        "github-search",
        "hn",
        "deps.dev",
        "homebrew",
    }
    candidates = {a["name"]: a for a in result["candidates"]}
    dcg = candidates["Dicklesworthstone/destructive_command_guard"]
    assert (dcg["stars"], dcg["license"], dcg["scorecard"]) == (6435, "NOASSERTION", "8.2")
    assert candidates["LeriderTechnologies/bright-lines"]["sources"] == ["hn (2 points)"]
    # the repo endpoint gave 404: the candidate leaves the list, the reason is written and the
    # table shows the count
    assert "JeongJaeSoon/agent-guard" not in candidates
    assert "repos/JeongJaeSoon/agent-guard" in result["unavailable"]
    assert "Candidates not found on GitHub (404), dropped: 1" in find.table(result)
    row = next(s for s in find.table(result).splitlines() if "| [Dicklesworthstone" in s)
    assert row.count("|") == len(render.COLUMNS) + 1  # the quality notes column holds


def test_arm_list_is_scanned_only_when_an_area_is_given(recorded_network):
    claude_code = next(
        k for k in pipeline.own_registry.load()["sources"] if k["name"] == "awesome-claude-code"
    )
    area = pipeline.own_registry.areas(claude_code)[0]
    pipeline.scan(QUERY)
    assert "repos/hesreallyhim/awesome-claude-code/readme" not in recorded_network
    pipeline.scan(QUERY, SearchOptions(area))
    assert "repos/hesreallyhim/awesome-claude-code/readme" in recorded_network


@pytest.mark.parametrize("answer", ["[]", '{"items": [{}]}', '{"items": 5}', "truncated {"])
def test_a_malformed_answer_makes_the_source_unavailable(monkeypatch, answer):
    for module in (one_query, one_query.remote_search):
        monkeypatch.setattr(module, "github", lambda *a, **k: answer)
    monkeypatch.setattr(one_query.remote_search, "fetch", lambda *a, **k: answer)
    no_brew(monkeypatch)
    result = pipeline.scan(QUERY)
    # no crash, nothing made up
    assert "github-search" in result["unavailable"] and not result["candidates"]


def test_scan_searches_the_registry_first_and_marks_the_candidates(recorded_network, monkeypatch):
    result = pipeline.scan("safety net")
    assert ("trial", "cc-safety-net") in [
        (m["status"], m["name"]) for m in result["registry_matches"]
    ]
    data = pipeline.own_registry.load()
    data["tools"].append(
        {
            "name": "x",
            "url": "https://github.com/Dicklesworthstone/destructive_command_guard",
            "status": "rejected",
            "note": "test",
        }
    )
    monkeypatch.setattr(pipeline.own_registry, "load", lambda: data)
    in_registry = {a["name"]: a["in_registry"] for a in pipeline.scan(QUERY)["candidates"]}
    assert in_registry["Dicklesworthstone/destructive_command_guard"] == "rejected: test"
    assert in_registry["inoX-Network/claude-code-safety-guard"] == ""


@pytest.mark.usefixtures("recorded_network")
def test_starred_source_is_optional_and_matches_are_marked(monkeypatch):
    """Your stars are scanned only with `--starred`; a matching repository is marked "starred";
    without a gh login the source is skipped with an "unavailable" note (the tool still works)."""
    starred = [
        {"full_name": "s/guard", "description": "claude code hook guard", "stargazers_count": 3},
        {"full_name": "s/game", "description": "a game", "topics": []},
    ]
    first = one_query.remote_search.github

    def github(path, param=None, raw=False):
        return json.dumps(starred) if path == "user/starred" else first(path, param, raw)

    monkeypatch.setattr(one_query.remote_search, "github", github)
    no_brew(monkeypatch)
    one_query.remote_search.stars_of.cache_clear()
    assert "starred" not in pipeline.scan(QUERY)["sources_checked"]
    found = pipeline.scan(QUERY, SearchOptions(starred=True))["candidates"]
    candidates = {candidate["name"]: candidate for candidate in found}
    assert "starred" in candidates["s/guard"]["sources"] and "s/game" not in candidates
    assert all(star["sources"] == [] for star in one_query.remote_search.stars_of())  # cached list
    monkeypatch.setattr(one_query.remote_search, "github", first)  # no login: 404
    one_query.remote_search.stars_of.cache_clear()
    assert "starred" in pipeline.scan(QUERY, SearchOptions(starred=True))["unavailable"]


# the core layer cannot import `time` (import-linter): the timing test lives here
@pytest.mark.parametrize(
    "bad", ["<" * 200_000, "```" + "x" * 200_000, "[" * 200_000, "<!--" * 50_000]
)
def test_readme_intro_is_fast_on_malicious_input(bad):
    start = time.perf_counter()
    readme_text.readme_intro(bad)
    assert time.perf_counter() - start < 0.5


def test_a_query_that_a_source_rejects_does_not_spoil_the_measurement(
    recorded_network, monkeypatch
):
    """npm rejects a long text with 400: the source becomes "not applicable", and the question
    does not become unmeasurable."""
    first = one_query.remote_search.fetch

    def fetch(url, headers=None):
        if "registry.npmjs.org" in url:
            raise net.NotApplicable("HTTP Error 400: Bad Request")
        return first(url, headers)

    monkeypatch.setattr(one_query.remote_search, "fetch", fetch)
    result = pipeline.scan(QUERY)
    # the measurement looks only at `unavailable`
    assert "npm" in result["not_applicable"] and "npm" not in result["unavailable"]


@pytest.mark.usefixtures("empty_network")
def test_ecosystem_data_decides_the_order_again(monkeypatch):
    repos = [
        {"full_name": name, "stargazers_count": stars, "description": "secret scanner"}
        for name, stars in (("o/famous", 1000), ("o/downloaded", 10))
    ]
    for module in (one_query, one_query.remote_search):
        monkeypatch.setattr(module, "github", lambda *_, **__: json.dumps({"items": repos}))

    def ecosystem(candidates, unavailable):
        next(a for a in candidates if a["name"] == "o/downloaded").update(
            monthly_downloads=10**10, eco="npm"
        )

    monkeypatch.setattr(pipeline.ecosystems, "add_package_facts", ecosystem)
    assert [a["name"] for a in pipeline.scan("secret scanner")["candidates"]] == [
        "o/downloaded",
        "o/famous",
    ]


@pytest.mark.parametrize(
    ("need", "judge", "stated"),
    [
        ("parse dates, must support German", {}, True),
        ("parse dates in a notebook", {}, False),
        ("parse dates", {"spec": {"must": [{"text": "MIT licensed"}], "must_not": []}}, True),
        ("parse dates, must support German", {"judge": {"verdict": None, "reason": "x"}}, True),
    ],
)
def test_a_search_without_a_judge_says_that_stated_conditions_were_not_checked(need, judge, stated):
    base = {"query": need, "candidates": [], "unavailable": {}, "sources_checked": ["model"]}
    result = pipeline._note_incompleteness(base | judge, need, {"used": [], "skipped": []})
    assert result.get("conditions_checked") is (False if stated else None)
    assert ("conditions_checked" in json_view.build(result)) is stated


@pytest.mark.usefixtures("fixed_sources")
@pytest.mark.parametrize("judged", [False, True])
def test_model_names_without_a_candidate_are_listed_only_when_nothing_judged(
    web, monkeypatch, judged
):
    monkeypatch.delenv("BUILTALREADY_NO_MODEL")
    if judged:
        monkeypatch.setenv("BUILTALREADY_JUDGE", "1")
        monkeypatch.setattr(pipeline.judge, "evaluate", lambda result, **_: result.update(judge={}))
    result = pipeline.scan(NEED, model={"queries": [], "names": ["made-up-tool"]})
    assert result.get("unresolved_names") == (None if judged else ["made-up-tool"])


@pytest.mark.usefixtures("fixed_sources")
def test_a_non_english_need_is_weak_only_without_the_model(web, monkeypatch):
    monkeypatch.delenv("BUILTALREADY_NO_MODEL")
    need = "sunucu izleme arac\u0131"  # Turkish on purpose
    modelled = pipeline.scan(need, model={"queries": ["server monitor"], "names": []})
    assert pipeline.NON_ENGLISH_WARNING not in modelled.get("extra_incomplete", [])
    assert pipeline.NON_ENGLISH_WARNING in pipeline.scan(need, model=False)["extra_incomplete"]


@pytest.mark.usefixtures("fixed_sources")
def test_a_topic_that_the_first_candidates_share_is_searched_too(web):
    repos = [repo(f"o/r{i}", NEED, 100 + i) | {"topics": ["pdf-splitting"]} for i in range(5)]
    web.answer = lambda url: {"items": repos} if "/search/" in url else None
    result = pipeline.scan(NEED, model=False)
    assert result["neighbors"] == ["pdf-splitting"] and "neighbor" in result["sources_checked"]


def test_a_list_whose_address_is_no_repository_is_named_and_not_read(monkeypatch, recorded_network):
    source = {"name": "my-list", "url": "https://example.com/list", "scanner": "list"}
    monkeypatch.setattr(one_query, "select_sources", lambda *_: [source])
    result = pipeline.scan(QUERY, model=False)
    assert "not a GitHub repository" in result["unavailable"]["my-list"]
    assert not any("None" in path for path in recorded_network)
