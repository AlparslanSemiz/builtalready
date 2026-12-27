"""The judge (fake model, no network): the pool's READMEs are read, a cached answer is not asked
again, if the judge fails the order stays, there is no verdict and the result is incomplete;
Claude runs without tools, settings or session, with a time box and the model from the
environment; the table shows a verdict line and a judge column."""

import json
import re
import threading
from typing import Any, cast

import pytest

from builtalready.cli import find
from builtalready.core.failures import Side
from builtalready.core.judgment import judging
from builtalready.core.need import spec_rules
from builtalready.core.result import ModelState, incomplete_reasons
from builtalready.core.view import render
from builtalready.infra import json_schema, net
from builtalready.llm import calls, claude_cli, expansion, judge, judge_calls, need_spec
from builtalready.search import channels, one_query, pipeline, slots
from builtalready.sources.github import search_budget
from tests import factories
from tests.platforms import CHILD_ENV

SPEC = spec_rules.merge(
    {"job": "Lint markdown.", "must": [{"text": "lint markdown", "origin": "stated"}],
     "must_not": [{"text": "Node.js", "origin": "stated"}]}, None,
)  # fmt: skip
ANSWER = {"items": []}


def result() -> dict[str, Any]:
    candidates = [
        factories.candidate(name, description="markdown linter", stars=500, sources=["hn"])
        for name in ("o/node", "o/good")
    ]
    made = factories.result(
        *candidates,
        query="markdown linter please",
        spec=SPEC,
        sources_checked=["github-search", "model"],
        model_state=ModelState("answered"),
        name_guesses={"given": ["o/good"], "found": ["o/good"]},
    )
    return cast("dict[str, Any]", made)  # tests change it freely


@pytest.fixture
def judged(with_model, monkeypatch):
    monkeypatch.setenv(need_spec.KEY, "1")
    read = []

    def gh(path, param=None, raw=False):
        read.append(path)
        return "# node\nUses Node.js runtime." if "o/node" in path else "# good\nA markdown linter."

    monkeypatch.setattr(one_query.remote_search, "github", gh)
    return read


def fake_ask(asked):
    def ask(prompt):
        asked.append(prompt)
        data = json.loads(prompt.split("<<<DATA ", 1)[1].split("\n", 1)[1].rsplit("<<<END", 1)[0])
        identity = {v["name"]: v["id"] for v in data}
        return {"items": [
            {"id": identity["o/node"], "checks": [{"c": 3, "s": "violated", "q": "uses node.js"}],
             "why": "node"},
            {"id": identity["o/good"], "checks": [{"c": 1, "s": "met", "q": "a markdown linter"},
                                               {"c": 2, "s": "met", "q": "a markdown linter"},
                                               {"c": 3, "s": "met", "q": "made-up quote"}],
             "why": "good"}]}  # fmt: skip

    return ask


def test_readmes_are_read_violator_goes_last_cached_answer_not_asked_again(judged):
    asked = []
    s = result()
    judge.evaluate(s, fake_ask(asked))
    assert set(judged) == {"repos/o/good/readme", "repos/o/node/readme"}
    assert [a["name"] for a in s["candidates"]] == ["o/good", "o/node"]
    assert s["judge"]["verdict"] == "verify" and s["judge"]["adapter"] == "claude/sonnet"
    assert "Uses Node.js runtime." in asked[0]  # the README goes to the judge, stars do not
    judge.evaluate(result(), fake_ask(asked))
    assert len(asked) == 1  # same prompt: from cache


def test_failed_judge_keeps_order_gives_no_verdict_and_the_result_is_incomplete(judged):
    s = result()
    judge.evaluate(s, lambda _: (_ for _ in ()).throw(expansion.ModelUnavailable("codex 3")))
    assert [a["name"] for a in s["candidates"]] == ["o/node", "o/good"]
    assert s["judge"] == {"verdict": None, "reason": "judge unavailable: claude: codex 3"}
    assert s["models"] == {"judge": "-", "failed": {"judge": "claude: codex 3"}}
    assert incomplete_reasons(s) == ["judge unavailable: claude: codex 3"]
    table = find.table(s)
    assert "Verdict: none (judge unavailable" in table and "| judge |" in table
    nothing = result() | {"candidates": [], "name_guesses": {"given": [], "found": []}}
    judge.evaluate(nothing, lambda _: pytest.fail("judge asked about nothing"), deep=True)
    assert nothing["judge"]["verdict"] == "no-strong-candidate"  # every source answered
    empty = result() | {"spec": None}
    judge.evaluate(empty, lambda _: pytest.fail("judge called without a spec"))
    assert empty["judge"] == {"verdict": None, "reason": "no spec"}


def test_claude_judge_runs_without_tools_or_settings_in_a_time_box(monkeypatch):
    ran = []

    def execute(command, env):
        ran.append((command, env))
        result_ = {"type": "result", "structured_output": ANSWER, "num_turns": 1}
        return 0, json.dumps(result_), ""

    monkeypatch.setattr(claude_cli, "execute", execute)
    monkeypatch.setenv(judge_calls.ADAPTER, "claude")
    monkeypatch.delenv(judge_calls.MODEL, raising=False)
    families, model = judge_calls.adapter()
    assert judge_calls.asker(families[0], model)("prompt") == ANSWER and model == "sonnet"
    assert families == ("claude",)  # an explicit choice alone
    command, env = ran[0]
    assert (
        command[command.index("--tools") + 1] == ""
        and command[command.index("--model") + 1] == "sonnet"
    )
    assert (
        command[command.index("--setting-sources") + 1] == ""
        and "--no-session-persistence" in command
    )
    assert env.given == "prompt" and env.timeout == judge_calls.TIMEOUT == 90
    assert set(env.variables) <= CHILD_ENV
    monkeypatch.setenv(judge_calls.MODEL, "opus")
    assert judge_calls.adapter() == (("claude",), "opus")
    monkeypatch.setattr(claude_cli, "execute", lambda *_: (1, "", "login TOKEN=secret"))
    with pytest.raises(expansion.ModelUnavailable) as error:
        judge_calls.asker("claude", "sonnet")("prompt")
    assert "secret" not in str(error.value)
    monkeypatch.setenv(judge_calls.ADAPTER, "other")
    with pytest.raises(expansion.ModelUnavailable, match="other is none of"):
        judge_calls.adapter()


def test_the_default_model_of_the_judge_is_set_in_one_place(monkeypatch):
    """The bundled settings file named a default model that no call used."""
    monkeypatch.delenv(judge_calls.MODEL, raising=False)
    monkeypatch.setattr(calls, "CLAUDE_MODEL", "haiku")
    assert judge_calls.adapter()[1] == "haiku"


def test_scan_calls_the_judge_only_with_the_key_and_the_model_on(empty_network, monkeypatch):
    call = []
    monkeypatch.setattr(pipeline.judge, "evaluate", lambda s, deep: call.append((s["query"], deep)))
    monkeypatch.delenv(need_spec.KEY, raising=False)
    pipeline.scan("disk usage")
    assert call == []
    monkeypatch.setenv(need_spec.KEY, "1")
    pipeline.scan("disk usage", model=False)
    assert call == []
    pipeline.scan("disk usage")
    assert call == [("disk usage", False)]
    pipeline.scan("disk usage", model=pipeline.expansion.ModelPlan(deep=True))
    assert call[-1] == ("disk usage", True)  # `--deep`: second look


def test_judge_is_opposite_of_searcher_pools_web_candidates_and_notes_same_family(
    judged, monkeypatch
):
    assert judge_calls.adapter({"codex"})[0] == ("claude", "codex")
    assert judge_calls.adapter({"claude"})[0] == ("codex", "claude")
    assert judge_calls.adapter({"claude", "codex"})[0] == ("claude", "codex")  # both searched
    assert judge_calls.adapter() == (("claude", "codex"), "sonnet")  # unknown searcher: Codex
    assert judge_calls.searchers({"web": {"family": "claude+codex"}}) == {"claude", "codex"}
    assert judge_calls.searchers({"models": {"suggestion": "claude"}}) == {"claude"}  # no web
    monkeypatch.setenv(judge_calls.ADAPTER, "codex")
    assert judge_calls.adapter({"codex"}) == (("codex",), "sonnet")
    monkeypatch.delenv(judge_calls.ADAPTER)
    s = result()
    remote = [
        {"name": f"o/d{i}", "url": "", "description": "x", "sources": ["hn"]} for i in range(30)
    ]
    s["candidates"] += [
        *remote,
        {"name": "o/web", "url": "", "description": "x", "sources": ["web"]},
    ]
    s["web"] = {"family": "codex", "candidates": [{"name": "o/web"}]}
    asked = []
    judge.evaluate(s, lambda prompt: asked.append(prompt) or ANSWER)
    assert '"name": "o/web"' in "".join(asked)  # 33rd in the fused list, still in the pool
    s = result() | {"hub_neighbors": ["o/d29"]}
    s["candidates"] += remote
    asked.clear()
    judge.evaluate(s, lambda prompt: asked.append(prompt) or ANSWER)
    assert '"name": "o/d29"' in "".join(asked) and '"name": "o/d28"' not in "".join(
        asked
    )  # hub neighbour
    monkeypatch.setattr(claude_cli, "execute", lambda *_: (1, "", "not logged in"))
    monkeypatch.setattr(expansion.calls, "ask_codex", lambda prompt, schema_name, seconds: ANSWER)
    s = result() | {"web": {"family": "codex", "candidates": []}}
    judge.evaluate(s)  # Claude fails: the same prompt goes once to Codex (same as the searcher)
    assert s["judge"]["adapter"] == "codex/-"
    assert "searcher and judge are the same family (codex)" in s["judge"]["notes"]
    assert s["models"] == {"judge": "codex", "failed": {"judge": "claude: claude 1"}}


def test_name_guess_outside_catalog_is_verified_and_404_is_no_gap(with_model, monkeypatch):
    def read_github(path, param=None, raw=False):
        if path.endswith("/readme"):
            return "# x\nA markdown linter."
        if path in ("repos/o/real", "repos/o/old"):  # o/old is archived: the gate refuses it
            name = path.removeprefix("repos/")
            return json.dumps({"full_name": name, "html_url": f"https://github.com/{name}",
                               "stargazers_count": 300, "archived": name == "o/old",
                               "fork": False})  # fmt: skip
        if path == "repos/o/quota":
            raise net.Unavailable("HTTP", None, net.Http(503))
        raise net.Unavailable("gh: Not Found", None, net.Http(404))

    monkeypatch.setattr(one_query.remote_search, "read_github", read_github)
    s = result()
    s["name_guesses"] = {
        "given": ["o/good", "o/real", "o/made-up", "only-name"],
        "found": ["o/good"],
    }
    s["candidates"] += [{"name": f"o/d{i}", "url": "", "description": "x", "sources": ["hn"]}
                     for i in range(30)]  # fmt: skip
    asked = []
    with search_budget.record() as search:
        search["skipped"].append("q · budget")
        judge.evaluate(s, lambda prompt: asked.append(prompt) or ANSWER)
    assert s["judge"]["over_budget"] == 1
    assert '"name": "o/real"' in "".join(asked) and "o/made-up" not in "".join(asked)
    assert next(a for a in s["candidates"] if a["name"] == "o/real")["sources"] == ["model"]
    assert not any("unreadable" in n for n in s["judge"]["incomplete"])  # a 404 is no gap
    s = result() | {"name_guesses": {"given": ["o/quota"], "found": []}}
    names, unreadable, tried = judge.name_guesses(s)
    assert (names, unreadable, tried) == ([], 1, 1)
    s = result() | {"name_guesses": {"given": ["o/made-up"], "found": []}}
    assert judge.name_guesses(s) == ([], 0, 1)  # a 404 is made up, not unreadable
    s = result() | {"name_guesses": {"given": ["o/real", "o/made-up"], "found": []}}
    assert judge.name_guesses(s) == (["o/real"], 0, 1)  # the verified one counts once, in the pool
    s = result() | {"name_guesses": {"given": ["o/old"], "found": []}}
    assert judge.name_guesses(s) == ([], 0, 1)  # the same gate as the quick search


def test_same_family_choice_adds_a_note_to_the_verdict(judged, monkeypatch):
    monkeypatch.setenv(judge_calls.ADAPTER, "codex")
    s = result()
    judge.evaluate(s, fake_ask([]))
    assert s["judge"]["notes"] == ["searcher and judge are the same family (codex)"]
    assert "searcher and judge are the same family (codex)" in render.table(s, [])


def test_unreadable_readme_counts_but_404_does_not(monkeypatch):
    def read_github(path, param=None, raw=False):
        state = {"repos/o/missing/readme": 404, "repos/o/quota/readme": 503}.get(path)
        if state:
            raise net.Unavailable("HTTP", None, net.Http(state))
        return "# ok\nfine"

    monkeypatch.setattr(one_query.remote_search, "read_github", read_github)
    candidates = [{"name": a} for a in ("o/missing", "o/quota", "o/ok", "only-name")]
    assert judge.read_readmes(candidates) == 1 and candidates[2]["judge_readme"] == "ok fine"


def test_a_name_guess_that_github_did_not_answer_for_breaks_the_coverage(judged, monkeypatch):
    """One of three guesses could not be read, two are made up; two candidates are in the pool."""

    def gh(path, param=None, raw=False):
        if path.endswith("/readme"):
            return "# x\nA markdown linter."
        raise net.Unavailable("HTTP", None, net.Http(503 if path == "repos/o/quota" else 404))

    monkeypatch.setattr(one_query.remote_search, "github", gh)
    s = result()
    s["name_guesses"] = {"given": ["o/quota", "o/made-up", "o/too"], "found": []}
    judge.evaluate(s, lambda _prompt: ANSWER)
    assert "unreadable: 1/5 (README or suggested name)" in s["judge"]["incomplete"]


def test_pool_chunks_run_at_once_each_candidate_once_failed_chunk_stays_unjudged(
    judged, monkeypatch
):
    """The pool is split into requests of `CHUNK` asked at once (so a large pool fits the time
    box); ids are unique across chunks and the answers merge. If one chunk fails, the others
    keep their verdict and its candidates stay unjudged; if all fail, there is no verdict."""
    monkeypatch.setattr(judge, "read_readmes", lambda *_: 0)
    simultaneous = threading.Barrier(3, timeout=5)
    asked: list[list[dict]] = []

    def data(prompt):
        return json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", prompt)[1])

    def ask(prompt):
        asked.append(p := data(prompt))
        simultaneous.wait()  # asked one by one, this would hang
        return {"items": [{"id": v["id"], "checks": [], "why": "x"} for v in p]}

    s = result()
    s["candidates"] = [{"name": f"o/d{i}", "url": "", "description": "x", "sources": ["hn"]}
                    for i in range(25)]  # fmt: skip
    judge.evaluate(s, ask)
    identities = [v["id"] for p in asked for v in p]
    assert sorted(map(len, asked)) == [1, judge.CHUNK, judge.CHUNK]
    assert sorted(identities) == list(range(1, 26)) and s["judge"]["coverage"]["judged"] == 25

    def one_fails(prompt):
        if len(p := data(prompt)) == 1:
            raise expansion.ModelUnavailable("timed out")
        return {"items": [{"id": v["id"], "checks": [], "why": "x"} for v in p]}

    s["candidates"] = [a | {"judge": None, "description": "y"} for a in s["candidates"]]
    judge.evaluate(s, one_fails)
    assert s["judge"]["coverage"]["judged"] == 24
    assert s["models"]["failed"]["judge"] == "claude: timed out"
    assert incomplete_reasons(s) == ["judge 24/25"]


@pytest.mark.parametrize(("message", "judged_names"), [("claude 1", 25), ("time box used up", 24)])
def test_a_chunk_that_fails_while_others_answer_is_asked_once_more(
    judged, monkeypatch, message, judged_names
):
    """Seen in a real run: one of four calls failed, and the best-known tool stayed unjudged. A
    used-up time box is not tried again, because the second try would double the wait."""
    monkeypatch.setattr(judge, "read_readmes", lambda *_: 0)
    failures = [expansion.ModelUnavailable(message)]

    def ask(prompt):
        rows = json.loads(re.split(r"<<<(?:DATA|END) \w+>>>", prompt)[1])
        if len(rows) == 1 and failures:
            raise failures.pop()
        return {"items": [{"id": row["id"], "checks": [], "why": "x"} for row in rows]}

    s = result()
    s["candidates"] = [{"name": f"o/e{i}", "url": "", "description": "x", "sources": ["hn"]}
                    for i in range(25)]  # fmt: skip
    judge.evaluate(s, ask)
    assert s["judge"]["coverage"]["judged"] == judged_names


def test_nobody_is_asked_again_when_every_chunk_failed(judged):
    """Then the family is down: a second round would only double the wait."""
    asked = []

    def ask(prompt):
        asked.append(prompt)
        raise expansion.ModelUnavailable("claude 1")

    s = result()
    s["candidates"] = [factories.candidate(f"o/e{i}") for i in range(judge.CHUNK + 1)]
    judge.evaluate(s, ask)
    assert len(asked) == 2 and s["judge"]["verdict"] is None


def test_every_id_of_the_largest_pool_fits_the_schema():
    """The largest pool (main list, name guesses, web, neighbours, extra channels) stays within
    the schema's id limit; otherwise the schema would reject that chunk's whole answer."""
    largest_id = (
        judging.POOL
        + 8
        + judge.WEB_POOL
        + slots.NEIGHBORS_OF_TOP * slots.NEIGHBORS_PER
        + channels.POOL_MAX
    )
    validate = json_schema.validator("judge")
    assert not validate({"items": [{"id": largest_id, "checks": [], "why": "x"}]})


def test_guess_by_old_name_does_not_add_a_listed_repo_twice(with_model, monkeypatch):
    repo = {"full_name": "o/good", "html_url": "https://github.com/o/good", "stargazers_count": 50,
            "fork": False}  # fmt: skip
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: json.dumps(repo))
    s: dict[str, Any] = result() | {"name_guesses": {"given": ["old/good"], "found": []}}
    assert judge.name_guesses(s) == (["o/good"], 0, 0)
    assert [a["name"] for a in s["candidates"]] == ["o/node", "o/good"]
    s = result() | {"name_guesses": {"given": ["old/good"], "found": ["o/good"]}}
    assert judge.name_guesses(s)[0] == ["o/good"]  # each repository once


def test_the_judge_does_not_read_again_what_the_first_check_answered(with_model, monkeypatch):
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: pytest.fail("read"))
    guesses = {"given": ["o/gone", "o/small"], "found": [], "checked": ["o/gone", "o/small"]}
    assert judge.name_guesses(result() | {"name_guesses": guesses}) == ([], 0, 0)


def test_limitation_at_the_end_of_the_readme_reaches_the_prompt(with_model, monkeypatch):
    long = (
        "# x\n" + "A markdown linter for everyone. " * 60 + "\n\nHTML is not supported here at all."
    )
    monkeypatch.setattr(one_query.remote_search, "read_github", lambda *a, **k: long)
    candidates: list[dict[str, Any]] = [{"name": "o/x", "description": "x"}]
    assert judge.read_readmes(candidates) == 0
    assert judging.candidate_data(candidates[0])["readme"].endswith(
        "HTML is not supported here at all."
    )


def test_a_failed_judge_leaves_the_order_of_the_relevance_check(judged, monkeypatch):
    """The check had marked the only tool that does the job; it stayed behind those marked no."""
    found = result()
    found["candidates"][0]["match"], found["candidates"][1]["match"] = "no", "yes"

    def broken(checked, deep):
        checked["judge"] = {"verdict": None, "reason": "judge unavailable: limit"}

    monkeypatch.setattr(pipeline.judge, "evaluate", broken)
    monkeypatch.setattr(pipeline.enrich, "refresh", lambda *_: None)
    pipeline._judge(found, deep=True)
    assert [tool["name"] for tool in found["candidates"]] == ["o/good", "o/node"]


def test_a_verdict_stands_when_the_risks_cannot_be_read(monkeypatch):
    def unread(*_):
        raise net.Unavailable("no answer")

    monkeypatch.setattr(judge.package_names, "add", unread)
    found = result() | {"judge": {"verdict": "use", "details": {"candidate": "o/good"}}}
    judge._risk(found)
    assert found["judge"]["verdict"] == "use"
    assert found["unavailable"][Side("judge", "risks")] == "no answer"


def test_the_first_look_of_a_deep_search_reads_the_paragraph_about_a_condition(monkeypatch):
    """Seen in a real run: bucketeer names OpenFeature far down in its README, and its row said
    that nothing states it."""
    text = "# x\nFlags.\n\n" + "Filler text here.\n\n" * 300 + "Works with OpenFeature.\n"
    monkeypatch.setattr(judge.remote_search, "read_github", lambda *_, **__: text)
    must = {"kind": "must", "text": "supports the OpenFeature standard", "origin": "stated"}
    row = {"name": "o/flags", "url": "", "sources": []}
    judge.read_readmes([row], [must])
    assert "Works with OpenFeature" in judging.candidate_data(row)["readme"]
    assert len(row["judge_readme"]) <= judging.CONDITIONS_README
