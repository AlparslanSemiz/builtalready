"""Web search candidates (no real CLI or network; fakes): Claude runs with web tools only, Codex
with `--search` read-only; a cached answer is not asked again, an off-schema answer is rejected;
verification drops made-up names (404), marks archived repos and resolves packages to their repo;
the families can run one after the other or both at once; when off, nothing changes."""

import json
import time

import pytest

from builtalready.cli import find
from builtalready.core.judgment import verdict
from builtalready.core.result import incomplete_reasons
from builtalready.core.view import json_view
from builtalready.infra import net
from builtalready.infra.net import Unavailable
from builtalready.infra.process import run
from builtalready.llm import claude_cli, codex_cli, launcher, web_prompt, web_search
from builtalready.search import one_query, pipeline
from builtalready.sources import web_verify
from tests import factories

CANDIDATE = {"name": "o/a", "registry": "github", "seen_at": ["https://news.ycombinator.com/x"],
        "why": "good"}  # fmt: skip


OTHER_FORMS = {  # package -> its repository address as registries write it
    "with-www": "https://www.github.com/p/q",
    "with-git": "git+https://github.com/p/q.git",
    "in-a-folder": "https://github.com/p/q/tree/main/packages/x",
}


def _repo(name, **extra):
    return json.dumps(factories.repo_answer(name, stargazers_count=5, **extra))


@pytest.fixture(autouse=True)
def model_on(monkeypatch):
    """The web search is a model call: these tests fake its runners with the model path on."""
    monkeypatch.delenv("BUILTALREADY_NO_MODEL", raising=False)


@pytest.fixture
def web_network(monkeypatch, tmp_path):
    """Fake GitHub (`o/a`, archived `o/b`, `p/q`) and ecosyste.ms (`pypi q` → `p/q`; `npm
    outside` and `bad-record` without a repo; `quota` → 429; anything else 404); the model
    cache is in a temp dir."""
    monkeypatch.setenv("BUILTALREADY_WEB_CACHE", str(tmp_path))
    repos = {"o/a": _repo("o/a"), "o/b": _repo("o/b", archived=True), "p/q": _repo("p/q")}

    def gh(path, *_, **__):
        if (name := path.removeprefix("repos/")) in repos:
            return repos[name]
        raise Unavailable("gh: Not Found", None, net.Http(404))

    def https(address):
        if address.endswith("/pypi.org/packages/q"):
            return '{"repository_url": "https://github.com/p/q"}'
        if name := OTHER_FORMS.get(address.rpartition("/npmjs.org/packages/")[2]):
            return json.dumps({"repository_url": name})
        if address.endswith("/npmjs.org/packages/outside"):  # repo not on GitHub
            return ('{"repository_url": "https://git.example/x", '
                    '"registry_url": "https://www.npmjs.com/package/outside"}')  # fmt: skip
        if address.endswith("/npmjs.org/packages/bad-record"):  # registry link is not https
            return '{"registry_url": "javascript:alert(1)"}'
        raise Unavailable("HTTP", None, net.Http(429 if "quota" in address else 404))

    monkeypatch.setattr(one_query.remote_search, "read_github", gh)
    monkeypatch.setattr(one_query.remote_search, "read_https", https)
    return tmp_path


def test_claude_gets_only_web_tools_and_codex_runs_search_read_only(monkeypatch):
    commands = []
    output = {"type": "result", "structured_output": {"candidates": []}, "usage": {}}

    def run_claude(command, _env):
        commands.append(command)
        return 0, json.dumps(output), ""

    monkeypatch.setattr(claude_cli, "execute", run_claude)
    monkeypatch.setattr(launcher, "select_wrapper", lambda *_, **__: None)  # no sandbox
    with pytest.raises(web_search.WebUnavailable, match="without a sandbox"):  # model is not called
        web_search._claude("need", 5)
    assert commands == []
    selected = []
    monkeypatch.setattr(launcher, "select_wrapper", lambda *_, web: selected.append(web) or (
        lambda command, _directory: command))  # fmt: skip
    assert web_search._claude("need", 5) == {"candidates": []}
    tools = commands[0][commands[0].index("--tools") + 1]
    settings = json.loads(commands[0][commands[0].index("--settings") + 1])["permissions"]
    assert tools == "WebSearch,WebFetch" and settings["allow"] == ["WebSearch", "WebFetch"]
    assert selected == [True]  # the web run picks its own sandbox (Seatbelt on macOS)
    assert "Read(~/.ssh/**)" in settings["deny"]  # denied secret paths stay
    assert "--permission-mode" in commands[0]
    tool = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}
    monkeypatch.setattr(claude_cli, "execute", lambda *_: (0, f"{json.dumps(tool)}\n"
                                                         f"{json.dumps(output)}", ""))  # fmt: skip
    with pytest.raises(web_search.WebUnavailable, match="called a tool other than web"):
        web_search._claude("need", 5)

    def run_codex(command, _env):
        commands.append(command)
        return 1, "", "not logged in"

    monkeypatch.setattr(codex_cli, "execute", run_codex)
    with pytest.raises(web_search.WebUnavailable, match="codex 1"):
        web_search._codex("need", 5)
    k = commands[-1]
    assert k[:3] == ["codex", "--search", "exec"]
    assert k[k.index("-s") + 1] == "read-only"
    assert "features.shell_tool=false" in k


def test_cached_answer_is_not_asked_again_and_off_schema_is_rejected(monkeypatch, web_network):
    answers = iter([{"candidates": "broken"}, {"candidates": [CANDIDATE]}])  # no third
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: next(answers))
    with pytest.raises(web_search.WebUnavailable, match="does not match the schema"):
        web_search.ask("claude", "x", 5)  # not cached
    assert web_search.ask("claude", "x", 5)[1]["cache"] is False
    data, info = web_search.ask("claude", "x", 5)  # a model call would raise StopIteration
    assert (data, info["cache"]) == ({"candidates": [CANDIDATE]}, True)
    assert len(list(web_network.glob("claude/*.json"))) == 1


@pytest.mark.usefixtures("web_network")
def test_verification_drops_made_up_marks_archived_resolves_packages():
    candidates = [{"name": name, "record": record, "urls": ["https://a.example"], "reason": ""}
               for name, record in (("o/a", "github"), ("o/b", "github"), ("no/such", "github"),
                                 ("q", "pypi"), ("nope", "npm"), ("quota", "npm"))]  # fmt: skip
    correct, counter = web_verify.verify(candidates)
    assert [a["name"] for a in correct] == ["o/a", "o/b", "p/q"]
    assert correct[1]["flag"] == ["archived"]
    assert counter == {
        "fabricated": 1, "package_missing": 1, "unreadable": 1, "extra": 0, "same_name": 0,
    }  # fmt: skip


@pytest.mark.usefixtures("web_network")
@pytest.mark.parametrize("package", OTHER_FORMS)
def test_a_package_finds_its_repository_in_every_form_of_the_address(package):
    suggestion = {"name": package, "record": "npm", "urls": ["https://a.example"], "reason": ""}
    (found,), _ = web_verify.verify([suggestion])
    assert found["name"] == "p/q" and found["candidate"]["stars"] == 5 and found["flag"] == []


@pytest.mark.usefixtures("web_network")
def test_auto_tries_codex_first_then_claude_once(monkeypatch):
    asked = []

    def fake(family, answer):
        def ask(prompt, _duration):
            asked.append(family)
            if answer is None:
                raise web_search.WebUnavailable("usage limit")
            return {"candidates": answer}

        return ask

    monkeypatch.setitem(web_search.ASKERS, "codex", fake("codex", None))
    monkeypatch.setitem(
        web_search.ASKERS, "claude", fake("claude", [CANDIDATE, CANDIDATE | {"name": "o/b"}])
    )
    result = {"candidates": [], "unavailable": {}, "sources_checked": []}
    web_search.add_web_candidates(result, "need", "auto")  # one call per family, in order
    assert asked == ["codex", "claude"] and result["web"]["family"] == "claude"
    assert "claude, single call; failed: codex: usage limit" in result["web"]["note"]
    assert json_view.build(result | {"query": "x"}).get("web", {}).get("family") == "claude"
    monkeypatch.setitem(web_search.ASKERS, "claude", fake("claude", None))
    empty = {"candidates": [], "unavailable": {}, "sources_checked": []}
    web_search.add_web_candidates(empty, "another need", "auto")
    assert (
        empty["web"]["family"] is None
        and empty["web"]["incomplete"]
        and "codex" in empty["unavailable"]["web"]
    )
    assert any("web search incomplete" in n for n in incomplete_reasons(empty))


def test_family_choice_variable_wins_over_the_request(monkeypatch):
    assert web_search.families() == () and web_search.families("auto") == ("codex", "claude")
    monkeypatch.setenv(web_search.KEY, "claude")
    assert web_search.families("auto") == ("claude",)
    monkeypatch.setenv(web_search.KEY, "other")
    assert web_search.families() == ()


def test_model_off_asks_no_family_on_the_web(empty_network, monkeypatch):
    asked = []
    monkeypatch.setattr(web_search, "generate", lambda *a, **k: asked.append(a))
    monkeypatch.setenv(web_search.KEY, "both")
    pipeline.scan("disk usage", model=pipeline.expansion.ModelPlan(None, None, True, "both", True))
    pipeline.scan("disk usage", model=False)
    assert asked == []  # `--no-model`, also with `--deep` or `BUILTALREADY_WEB`
    monkeypatch.setenv("BUILTALREADY_NO_MODEL", "1")
    assert web_search.families("both") == ()


def test_prompt_with_spec_has_job_must_form_and_exclusions_only_as_rejection():
    assert web_prompt.build_prompt("raw need") == web_prompt.PROMPT.format(need="raw need")
    spec = {"job": "Lint markdown files.", "must": [{"text": "checks links"}],
            "must_not": [{"text": "Electron"}], "form": {"value": "cli"}}  # fmt: skip
    text = web_prompt.build_prompt("raw need", spec)
    need = text.split("Need: ", 1)[1]
    assert need.startswith("Lint markdown files.\nMust have: checks links\nForm: it is a com")
    assert text.count("Electron") == 1 and "never search for these terms): Electron" in text
    assert "raw need" not in text


def test_deep_option_asks_for_both_families(monkeypatch):
    taken = []
    monkeypatch.setattr(pipeline, "scan", lambda s, area=None, **extra: taken.append(extra) or {
        "query": s, "candidates": [], "sources_checked": ["x"], "unavailable": {}, "model": ""}
    )  # fmt: skip
    monkeypatch.setattr(find, "table", lambda *_: "")
    monkeypatch.setattr(pipeline, "incomplete_reasons", lambda _s: [])
    find.main(["markdown link checker", "--deep"])
    find.main(["markdown link checker"])
    assert taken[0]["model"].web == "both" and taken[0]["model"].deep
    assert taken[1]["model"] is True  # no web search asked for


@pytest.mark.usefixtures("web_network")
def test_add_changes_nothing_when_off_and_fuses_with_web_source_when_on(monkeypatch):
    result = {"candidates": [{"name": "x/y", "sources": ["github-search"]}], "unavailable": {},
             "sources_checked": ["github-search"]}  # fmt: skip
    web_search.add_web_candidates(result, "need")
    assert "web" not in result and len(result["candidates"]) == 1  # off: nothing changes
    monkeypatch.setenv("BUILTALREADY_WEB", "claude")
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: {"candidates": [CANDIDATE]})
    web_search.add_web_candidates(result, "need")
    assert [a["name"] for a in result["candidates"]] == ["x/y", "o/a"]
    assert result["candidates"][1]["sources"] == ["web"]
    assert result["web"]["candidates"][0]["urls"] == ["https://news.ycombinator.com/x"]
    monkeypatch.setitem(
        web_search.ASKERS,
        "claude",
        lambda *_: (_ for _ in ()).throw(web_search.WebUnavailable("y")),
    )
    web_search.add_web_candidates(result | {"unavailable": {}}, "another need")


@pytest.mark.usefixtures("web_network")
def test_candidate_link_comes_from_the_verified_record_not_the_model():
    """Security finding: the model's "seen at" address never becomes the candidate's main link.
    A repo link comes from the `repos/` answer, a package without a repo gets its registry page
    (or nothing)."""
    attacker = "https://evil.example/download"
    candidates = [{"name": name, "record": record, "urls": [attacker], "reason": ""}
               for name, record in (("o/a", "github"), ("q", "pypi"), ("outside", "npm"),
                                 ("bad-record", "npm"))]  # fmt: skip
    correct, _ = web_verify.verify(candidates)
    links = [a["candidate"]["url"] for a in correct]
    assert links == ["https://github.com/o/a", "https://github.com/p/q",
                       "https://www.npmjs.com/package/outside", ""]  # fmt: skip
    assert all(a["urls"] == [attacker] for a in correct)  # only in the "seen at" field


def test_scan_passes_the_web_family_and_runs_web_before_the_judge(empty_network, monkeypatch):
    rank = []
    monkeypatch.setattr(
        pipeline.web_search,
        "add_web_candidates",
        lambda s, q, requested, off: rank.append(("web", requested)),
    )
    monkeypatch.setenv("BUILTALREADY_JUDGE", "1")
    monkeypatch.setenv("BUILTALREADY_NO_MODEL", "1")  # the suggestion; web and judge are faked
    monkeypatch.setattr(pipeline.judge, "evaluate", lambda s, deep: rank.append(("judge", None)))
    pipeline.scan("disk usage", model=pipeline.expansion.ModelPlan(None, None, False, "auto"))
    assert rank == [("web", "auto"), ("judge", None)]


@pytest.mark.usefixtures("web_network")
def test_both_families_run_at_once_shared_finds_first_one_failing_is_enough(monkeypatch):
    b = CANDIDATE | {"name": "o/b"}
    pq = {"name": "q", "registry": "pypi", "seen_at": ["https://pypi.org/q"], "why": ""}
    answer = {
        "codex": [b, CANDIDATE],
        "claude": [pq, CANDIDATE | {"seen_at": ["https://reddit.com/r"]}],
    }
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: {"candidates": answer["codex"]})
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: {"candidates": answer["claude"]})
    result = {"candidates": [], "unavailable": {}, "sources_checked": []}
    web_search.add_web_candidates(result, "need", web_search.deep(True))
    assert [a["name"] for a in result["web"]["candidates"]] == [
        "o/a",
        "o/b",
        "p/q",
    ]  # found by both: first
    assert result["web"]["candidates"][0]["urls"] == [
        "https://news.ycombinator.com/x", "https://reddit.com/r"]  # fmt: skip
    assert (
        result["web"]["family"] == "claude+codex"
        and result["web"]["note"] == "claude+codex, concurrent"
    )
    assert result["models"] == {"web": "claude+codex"}
    monkeypatch.setitem(
        web_search.ASKERS, "codex", lambda *_: (_ for _ in ()).throw(web_search.WebUnavailable("x"))
    )
    single = {"candidates": [], "unavailable": {}, "sources_checked": []}
    web_search.add_web_candidates(single, "another need", web_search.deep(True))
    assert (
        single["web"]["family"] == "claude"
        and single["web"]["note"] == "claude, single call; failed: codex: x"
    )
    assert single["models"] == {"web": "claude", "failed": {"web": "codex: x"}}
    monkeypatch.setitem(
        web_search.ASKERS,
        "claude",
        lambda *_: (_ for _ in ()).throw(web_search.WebUnavailable("y")),
    )
    empty = {"candidates": [], "unavailable": {}, "sources_checked": []}
    web_search.add_web_candidates(empty, "a third need", web_search.deep(True))
    assert empty["web"]["incomplete"] and empty["unavailable"]["web"] == "codex: x; claude: y"


def test_a_cached_later_family_does_not_skip_the_first(monkeypatch, web_network):
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: {"candidates": [CANDIDATE]})
    web_search.ask("claude", "x", 5)  # Claude cached, Codex not
    web_search.ask("claude", "y", 5)
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: {"candidates": []})
    assert list(web_search._call(("codex", "claude"), "x", False)[0]) == ["codex"]
    monkeypatch.setitem(
        web_search.ASKERS, "codex", lambda *_: (_ for _ in ()).throw(web_search.WebUnavailable("x"))
    )
    ready, failed = web_search._call(("codex", "claude"), "y", False)  # Codex not cached
    assert list(ready) == ["claude"] and failed == ["codex: x"]


def test_paired_with_one_cached_answer_still_drops_the_late_family(monkeypatch, web_network):
    monkeypatch.setattr(web_search.routing, "LATENESS", 0.3)
    monkeypatch.setitem(web_search.ASKERS, "claude", lambda *_: {"candidates": []})
    web_search.ask("claude", "x", 5)  # cached
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: run(["sleep", "30"], 60))
    head = time.monotonic()
    ready, failed = web_search._call(("codex", "claude"), "x", True)
    assert list(ready) == ["claude"] and failed == ["codex: 0.3 s was not enough, dropped"]
    assert time.monotonic() - head < 5


@pytest.mark.usefixtures("web_network")
def test_the_variable_can_ask_both_families_without_deep(monkeypatch):
    asked = []
    for family in ("codex", "claude"):
        monkeypatch.setitem(
            web_search.ASKERS,
            family,
            lambda *_, name=family: asked.append(name) or {"candidates": [CANDIDATE]},
        )
    for value, families in (("both", ["claude", "codex"]), ("auto", ["codex"])):
        asked.clear()
        monkeypatch.setenv("BUILTALREADY_WEB", value)
        result = {"candidates": [], "unavailable": {}, "sources_checked": []}
        web_search.add_web_candidates(result, f"a need for {value}")
        assert sorted(asked) == families


def test_the_dropped_candidates_of_every_family_and_of_the_check_add_up():
    info = {"duration_s": 1.5, "cache": False, "raw": 4}
    infos = [info | {"failed": {"no url": 2}}, info | {"failed": {"no url": 1, "unsafe": 1}}]
    total = web_search._totals(infos, {"no url": 3, "not found": 1})
    assert total["failed"] == {"no url": 6, "unsafe": 1, "not found": 1}
    assert (total["call"], total["model_s"], total["raw"]) == (2, 3.0, 8)


def _web_result(monkeypatch, packages):
    finds = [
        {"name": name, "registry": "npm", "seen_at": ["https://x.example"], "why": ""}
        for name in packages
    ]
    monkeypatch.setitem(web_search.ASKERS, "codex", lambda *_: {"candidates": [CANDIDATE, *finds]})
    result = factories.result(factories.candidate("o/z"))
    web_search.add_web_candidates(result, "need", "codex")
    return result


@pytest.mark.usefixtures("web_network")
def test_finds_that_could_not_be_checked_are_named_and_break_the_coverage(monkeypatch):
    """They are not in the list: without this the result would say that the web has nothing."""
    result = _web_result(monkeypatch, ["quota"])
    assert "1 of 2 finds could not be checked" in result["web"]["note"]
    assert any("web search incomplete" in reason for reason in incomplete_reasons(result))
    assert "web" in verdict.coverage(result, 1, 1, verdict.Answer({}, 0, 0, 0))


@pytest.mark.usefixtures("web_network")
def test_a_made_up_find_or_one_unread_among_many_leaves_the_web_search_complete(monkeypatch):
    made_up = _web_result(monkeypatch, ["made-up"])
    assert not made_up["web"]["incomplete"] and "checked" not in made_up["web"]["note"]
    many = [CANDIDATE | {"name": f"o/{i}"} for i in range(5)]
    counts = dict.fromkeys(("fabricated", "package_missing", "extra", "same_name"), 0)
    counts["unreadable"] = 1
    info = {"duration_s": 1.0, "cache": False, "raw": 0, "failed": {}}
    monkeypatch.setattr(web_search, "_call", lambda *_: ({"codex": ([], info)}, []))
    monkeypatch.setattr(web_search.web_verify, "verify", lambda _: (many, dict(counts)))
    web = web_search.generate("x", ("codex",))
    assert not web["incomplete"] and "1 of 6 finds could not be checked" in web["note"]


def test_two_finds_that_lead_to_one_repository_keep_the_first_one(monkeypatch):
    def verify_one(find):
        return {"name": "o/new", "flag": [find["name"]], "candidate": {"name": "o/new"}}, "repo"

    monkeypatch.setattr(web_verify, "_verify_one", verify_one)
    monkeypatch.setattr(web_verify, "VERIFICATION_MAX", 2)
    found, counts = web_verify.verify([{"name": name} for name in ("o/new", "o/old", "o/more")])
    assert [find["flag"] for find in found] == [["o/new"]]
    assert (counts["extra"], counts["same_name"]) == (1, 0)


def test_a_package_of_the_same_name_in_another_registry_is_counted_not_mixed_in(monkeypatch):
    def record(address):
        return json.dumps({"repository_url": "https://gitlab.com/a/b", "registry_url": address})

    monkeypatch.setattr(web_verify.remote_search, "read_https", record)
    finds = [
        {"name": "slugify", "record": name, "urls": [], "reason": ""} for name in ("npm", "pypi")
    ]
    found, counts = web_verify.verify(finds)
    assert [find["candidate"]["ecosystem"] for find in found] == ["npm"]
    assert counts["same_name"] == 1
    row = factories.candidate("slugify", ecosystem="pypi", sources=["hub"])
    result = factories.result(row)
    web_search._fuse(result, found)
    assert row["sources"] == ["hub"]  # npm's find says nothing about PyPI's package


def test_a_mistyped_family_leaves_a_deep_search_incomplete(monkeypatch):
    monkeypatch.setenv(web_search.KEY, "cluade")
    result = factories.result(factories.candidate("o/a"))
    web_search.add_web_candidates(result, "x", web_search.BOTH)
    assert "cluade" in result["unavailable"]["web"] and result["web"]["incomplete"]
    monkeypatch.setenv(web_search.KEY, "0")
    off = factories.result(factories.candidate("o/a"))
    web_search.add_web_candidates(off, "x", web_search.BOTH)
    assert "web" not in off
