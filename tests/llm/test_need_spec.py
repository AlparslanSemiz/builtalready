"""The spec (fake model, no network): one call also returns the spec, no exclusion reaches a
search query, name guesses are "owner/name"; the caller gives a spec on the command line or as
JSON (same schema, every condition "stated"); assumptions show above the table and in JSON; when
off the plain suggestion path runs."""

import io
import json

import pytest

from builtalready.cli import find
from builtalready.core.need import spec_rules
from builtalready.core.view import render
from builtalready.llm import expansion, need_spec
from builtalready.search import one_query, pipeline
from builtalready.sources.local import catalog
from tests import factories
from tests.llm.helpers import SENTENCE, candidate, counting, result

ANSWER = {
    "job": "Serve apps behind a reverse proxy with automatic TLS.",
    "form": {"value": "service", "origin": "assumed"},
    "language": {"value": "", "origin": "assumed"},
    "platform": {"value": "", "origin": "assumed"},
    "must": [{"text": "automatic TLS certificates", "origin": "stated"}],
    "must_not": [{"text": "nginx", "origin": "stated"}],
    "anchors": [],
    "queries": ["reverse proxy automatic https", "nginx alternative proxy"],
    "names": ["caddyserver/caddy", "caddy", "wrong/caddy"],
}


@pytest.fixture
def with_spec(with_model, monkeypatch):
    monkeypatch.setenv(need_spec.KEY, "1")
    return with_model


def test_one_call_gives_the_spec_drops_non_owner_names_rejects_old_format(with_spec):
    ask, asked = counting(ANSWER)
    o = expansion.suggest(SENTENCE, ask).data
    assert len(asked) == 1 and asked[0].startswith(need_spec.PROMPT) and SENTENCE in asked[0]
    assert o["names"] == ["caddyserver/caddy", "wrong/caddy"]  # "caddy" is not owner/name
    with pytest.raises(expansion.ModelUnavailable, match="does not match the schema"):
        expansion.suggest(SENTENCE + "!", counting({"queries": [], "names": []})[0])


def test_exclusions_reach_no_search_and_the_spec_is_in_the_result(with_spec):
    scanned = []

    def scan(q):
        scanned.append(q)
        return result([]) | {"query": q}

    sentence = "a reverse proxy without nginx that gets TLS certificates on its own"
    s = expansion.expand(sentence, scan, counting(ANSWER)[0])
    assert scanned[0] == "a reverse proxy that gets TLS certificates on its own"
    assert not any("nginx" in q.lower() for q in scanned) and s["query"] == sentence
    assert s["queries"] == ["reverse proxy automatic https", "alternative proxy"]
    assert s["spec"]["must_not"] == ANSWER["must_not"]
    assert s["name_guesses"]["found"] == ["caddyserver/caddy"]  # wrong/caddy → caddy (once)
    assert (
        s["assumptions"][0]["field"] == "job"
        and {"field": "form", "text": "service"} in (s["assumptions"])
    )


def test_when_off_the_plain_prompt_is_used_and_no_spec_fields(with_model, monkeypatch):
    monkeypatch.delenv(need_spec.KEY, raising=False)
    ask, asked = counting({"queries": ["reverse proxy"], "names": ["caddy"]})
    s = expansion.expand(SENTENCE, lambda q: result([candidate("x/y")]) | {"query": q}, ask)
    assert asked == [expansion.PROMPT + SENTENCE]
    assert not {"spec", "assumptions", "name_guesses"} & set(s)


def test_caller_spec_is_in_the_prompt_wins_and_holds_without_model(with_model):
    given = need_spec.parse_input({"job": "Proxy.", "must_not": ["Traefik"], "form": "cli"})
    ask, asked = counting(ANSWER)
    s = expansion.expand(
        SENTENCE, lambda q: result([]) | {"query": q}, ask, expansion.ModelPlan(None, given)
    )
    assert '"must_not": [{"text": "Traefik", "origin": "stated"}]' in asked[0]
    assert s["spec"]["form"] == {"value": "cli", "origin": "stated"}
    assert [k["text"] for k in s["spec"]["must_not"]] == ["Traefik", "nginx"]
    assert s["assumptions"] == []  # job, form and conditions come from the caller or the text
    scanned = []
    s = expansion.expand(
        "proxy without traefik for my many small apps", lambda q: scanned.append(q) or result([]),
        counting(expansion.ModelUnavailable("codex 3"))[0], expansion.ModelPlan(None, given),
    )  # fmt: skip
    assert scanned == ["proxy for my many small apps"] and s["spec"]["must_not"][0]["origin"] == (
        "stated"
    )


def test_caller_spec_is_checked_against_the_schema():
    assert need_spec.parse_input({"must": ["a"]})["must"] == [{"text": "a", "origin": "stated"}]
    for bad in ({"form": "rocket"}, {"must": [3]}, {"for_whom": "x"}, {"must": ["a\x00"]}):
        with pytest.raises(ValueError, match=r"schema|unknown"):
            need_spec.parse_input(bad)
    with pytest.raises(TypeError):
        need_spec.parse_input(["list"])


def _command(monkeypatch, argv, stdin=""):
    taken = []

    def scan(query, area=None, **extra):
        taken.append((query, extra.get("model", True)))
        return {
            "query": query,
            "registry_matches": [],
            "sources_checked": ["hn"],
            "unavailable": {},
            "candidates": [],
            "assumptions": [{"field": "language", "text": "Go"}],
        }

    monkeypatch.setattr(pipeline, "scan", scan)
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(stdin.encode())))
    find.main(argv)
    return taken


def test_command_line_spec_from_options_json_file_and_stdin(monkeypatch, tmp_path, capsys):
    argv = ["--job", "markdown linter", "--must", "a", "--must", "b", "--must-not", "node"]
    ((query, model),) = _command(monkeypatch, [*argv, "--no-model"])
    assert query == "markdown linter" and model.off and model.suggestion is None
    assert [k["text"] for k in model.given["must"]] == ["a", "b"]
    assert model.given["must_not"] == [{"text": "node", "origin": "stated"}]
    assert "Assumed: language: Go" in capsys.readouterr().out
    file = tmp_path / "spec.json"
    file.write_text(json.dumps({"job": "x y", "must": ["c"]}), encoding="utf-8")
    ((_, model),) = _command(monkeypatch, ["markdown linter", "--spec-json", str(file), "--json"])
    assert model.given["must"][0]["text"] == "c" and not model.off
    assert json.loads(capsys.readouterr().out)["assumptions"] == [
        {"field": "language", "text": "Go"}
    ]
    ((query, model),) = _command(monkeypatch, ["--spec-json", "-"], '{"job": "pdf merge tool"}')
    assert query == "pdf merge tool" and model.given["job"] == "pdf merge tool"
    assert _command(monkeypatch, ["markdown linter"]) == [("markdown linter", True)]


@pytest.mark.parametrize(
    "argv",
    [["x y", "--spec-json", "-", "--must", "a"], ["x y", "--spec-json", "-"],
     ["--form", "rocket", "x y"], ["--must", "a"]],
)  # fmt: skip
def test_command_line_bad_spec_exits_2(monkeypatch, argv):
    with pytest.raises(SystemExit) as exit_info:
        _command(monkeypatch, argv, '{"must": [1]}')
    assert exit_info.value.code == 2


def test_scan_without_model_skips_exclusions_and_writes_the_spec(empty_network, monkeypatch):
    scanned = []
    original = one_query.search_one_query
    monkeypatch.setattr(
        one_query, "search_one_query", lambda v, q, *a: scanned.append(q) or original(v, q, *a)
    )
    given = need_spec.parse_input({"must_not": ["docker"]})
    s = pipeline.scan("disk usage without docker", model=expansion.ModelPlan(None, given, off=True))
    assert scanned == ["disk usage"] and s["query"] == "disk usage without docker"
    assert s["spec"]["must_not"] == given["must_not"] and "model" not in s["sources_checked"]


def test_wrong_owner_name_resolves_by_repo_name_only_with_spec(with_model):
    assert [a["name"] for a in need_spec.resolve_names(["wrong/caddy"], [], True)] == [
        "caddyserver/caddy"
    ]
    assert need_spec.resolve_names(["wrong/caddy"], []) == []  # spec off: exact names only


def test_spec_and_judge_follow_the_key_and_deep_setting(empty_network, monkeypatch):
    called = []
    monkeypatch.setattr(pipeline.judge, "evaluate", lambda s, deep: called.append(deep))
    monkeypatch.setattr(expansion, "expand", lambda query, single, plan: single(query))
    states = ((None, False, True), ("1", True, True), ("0", False, False))
    for key, fast, deep in states:
        monkeypatch.delenv(need_spec.KEY, raising=False)
        if key:
            monkeypatch.setenv(need_spec.KEY, key)
        for requested, is_open in ((False, fast), (True, deep)):
            called.clear()
            pipeline.scan("pdf merge tool", model=expansion.ModelPlan(deep=requested))
            assert (need_spec.is_enabled(requested), bool(called)) == (is_open, is_open), (
                key,
                requested,
            )


def test_spec_json_with_other_options_or_broken_json_exits_2(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exit_info:  # valid JSON, but together with --must
        _command(monkeypatch, ["x y", "--spec-json", "-", "--must", "a"], '{"job": "x y"}')
    assert exit_info.value.code == 2 and "cannot be combined" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exit_info:  # broken JSON is a command-line error too
        _command(monkeypatch, ["x y", "--spec-json", "-"], "{broken")
    assert exit_info.value.code == 2 and "cannot read" in capsys.readouterr().err


def test_spec_json_only_regular_file_up_to_64_kb_and_field_names_hidden(
    monkeypatch, tmp_path, capsys
):
    large = tmp_path / "b.json"
    large.write_text('{"job": "' + "x" * need_spec.JSON_MAX + '"}', encoding="utf-8")
    for path in (str(large), str(tmp_path)):  # too large; a directory (not a regular file)
        with pytest.raises(SystemExit):
            _command(monkeypatch, ["x y", "--spec-json", path])
        assert "64 KB" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        _command(monkeypatch, ["x y", "--spec-json", "-"], "x" * (need_spec.JSON_MAX + 5))
    assert "64 KB" in capsys.readouterr().err
    stream = io.BytesIO(("ş" * need_spec.JSON_MAX).encode())  # the limit counts bytes
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(stream))
    with pytest.raises(ValueError, match="64 KB"):
        need_spec._json("-")
    assert stream.tell() == need_spec.JSON_MAX + 1
    with pytest.raises(ValueError, match="unknown fields: 2") as error:
        need_spec.parse_input({"secret_field": 1, "other": 2})
    assert "secret" not in str(error.value)


def test_caller_form_any_overrides_the_model_assumption():
    g = need_spec.parse_input({"form": "any"})
    b = need_spec.spec_rules.merge(ANSWER, g)
    assert b["form"] == {"value": "any", "origin": "stated"}
    assert not any(v["field"] == "form" for v in need_spec.spec_rules.assumptions(b))
    assert need_spec.spec_rules.FORM_TEXT["service"] not in str(need_spec.spec_rules.conditions(b))


def test_merged_conditions_fit_the_limit_without_cutting_the_caller(monkeypatch):
    g = need_spec.parse_input({"must": [f"g{i}" for i in range(6)]})
    model = ANSWER | {"must": [{"text": f"m{i}", "origin": "assumed"} for i in range(5)],
                     "names": ["caddyserver/caddy"]}  # fmt: skip
    result_: dict = {}
    a = need_spec.write(result_, need_spec.spec_rules.merge(model, g), g)
    assert [k["text"] for k in a["must"]] == [*(f"g{i}" for i in range(6)), "m0", "m1"]
    assert {"field": "note", "text": "3 of the model's conditions dropped by the limit"} in result_[
        "assumptions"
    ]
    with pytest.raises(ValueError, match="at most 8"):  # the caller alone is over the limit
        need_spec.parse_input({"must": [f"g{i}" for i in range(9)]})


def test_model_conditions_marked_stated_also_drop_from_the_end_no_crash(with_model):
    """Four `--must` options and five model conditions marked "stated" used to exceed the
    schema limit and crash with `ValueError`. Only the caller's conditions are never cut."""
    given = need_spec.parse_input({"must": [f"g{i}" for i in range(4)]})
    answer = ANSWER | {"must": [{"text": f"m{i}", "origin": "stated"} for i in range(5)]}
    s = expansion.expand(SENTENCE, lambda q: result([]) | {"query": q}, counting(answer)[0],
                    expansion.ModelPlan(None, given))  # fmt: skip
    assert [k["text"] for k in s["spec"]["must"]] == [*(f"g{i}" for i in range(4)),
                                                       *(f"m{i}" for i in range(4))]  # fmt: skip
    assert {"field": "note", "text": "1 of the model's conditions dropped by the limit"} in s[
        "assumptions"
    ]


def test_write_falls_back_to_the_caller_spec_on_schema_error():
    given = need_spec.parse_input({"must": ["g"]})
    s: dict = {}
    a = need_spec.write(s, need_spec.spec_rules.merge({"job": "broken\x00"}, given), given)
    assert a["job"] == "" and a["must"] == given["must"]
    assert s["assumptions"][-1] == {
        "field": "note",
        "text": "the merged spec did not match the schema; the model's part was dropped",
    }


def test_too_many_caller_conditions_exit_2_with_a_clear_message(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exit_info:
        _command(monkeypatch, ["x y", *[a for i in range(9) for a in ("--must", f"k{i}")]])
    assert (
        exit_info.value.code == 2
        and "must: at most 8 conditions (9 given)" in capsys.readouterr().err
    )


def test_deep_search_asks_for_the_spec_quick_search_does_not(with_model, monkeypatch):
    """`expand` → `suggest`: with the judge on in deep search, the spec schema is asked for."""
    monkeypatch.delenv(need_spec.KEY, raising=False)
    schemas = []

    def ask_family(families, question, ask, fresh):
        schemas.append(question("codex").schema)
        raise expansion.ModelUnavailable("schema only")

    monkeypatch.setattr(expansion.calls, "ask_family", ask_family)
    for deep in (False, True):
        expansion.expand(
            SENTENCE,
            lambda q: {"candidates": [], "unavailable": {}, "sources_checked": [], "query": q},
            plan=expansion.ModelPlan(deep=deep),
        )
    assert schemas == ["suggestion", "spec"]


def test_a_need_in_another_language_is_scanned_with_the_english_job():
    """The sources are English: the job of the spec replaces a Turkish sentence, never an English
    one."""
    turkish, job = "PDF birleştirmek için bir araç istiyorum", "merge PDF files"
    spec = spec_rules.empty() | {"job": job}
    assert need_spec.query_for(turkish, spec) == job
    assert need_spec.query_for(turkish, spec_rules.empty()) == turkish
    assert need_spec.query_for("join pdf documents", spec) == "join pdf documents"


def test_the_extra_channels_get_the_first_model_query(empty_network, monkeypatch):
    """Through the real gate: what the channels are asked with a model, and without one."""
    asked = []
    monkeypatch.setattr(
        pipeline.slots, "add_channel_candidates", lambda _result, text, *_: asked.append(text)
    )
    suggestion = {"queries": ["uptime monitor", "status page"], "names": []}
    pipeline.scan(SENTENCE, model=suggestion)
    pipeline.scan(SENTENCE, model=False)
    assert asked == ["uptime monitor", SENTENCE]


def test_without_a_model_a_known_tool_that_the_need_refuses_is_left_out(monkeypatch):
    """The first result of "… without zod" was zod. The rows are real ones of the catalog: a made-up
    row with live stars hid for 25 releases that these have none."""
    known = {"zod": 44_000, "downtime": 3}
    monkeypatch.setattr(
        need_spec.catalog_names,
        "resolve_names",
        lambda names, **_: [
            catalog.catalog_candidate(
                (f"o/{name}", "", "", "", known[name], "MIT", "Go", "2026-01-01", 0), 1
            )
            for name in names
            if name in known
        ],
    )
    searched = []

    def scan(query):
        searched.append(query)
        return factories.result(factories.candidate("c/zod"), factories.candidate("o/valid"))

    result = need_spec.without_model("validate env without zod", scan, None)
    assert searched == ["validate env"] and result["query"] == "validate env without zod"
    assert [row["name"] for row in result["candidates"]] == ["o/valid"]
    need_spec.without_model("deploy without downtime", scan, None)
    assert searched[-1] == "deploy without downtime"


def test_an_excluded_name_leaves_the_machine_in_no_query(monkeypatch):
    """The tool said "Read as excluded" and searched for it."""
    monkeypatch.setattr(need_spec.catalog_names, "resolve_names", lambda *_, **__: [])
    searched = []

    def scan(query):
        searched.append(query)
        return factories.result(factories.candidate("o/a"), query=query)

    for need in ("retry library, not Zebrafinch-internal", "retry library, no Zebrafinch"):
        result = need_spec.without_model(need, scan, None)
        assert "zebrafinch" not in searched[-1].lower()
        assert "zebrafinch" in render.excluded_line(result)
    plain = need_spec.without_model("deploy without downtime", scan, None)
    assert "Still a search word" in render.excluded_line(plain)
