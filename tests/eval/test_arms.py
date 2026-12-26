"""Baseline arms and counters of the exam (offline, fake `scan` and model suggestion).

The names-only baseline skips the search pipeline and is unmeasured without a catalog. The
query-only baseline adds no name guesses. If the model fails, a baseline is unmeasured and is asked
again after `forget`. Fresh and cached answers are counted. The audit hook counts HTTPS requests,
Codex calls and other processes."""

import subprocess
import sys

import pytest

from builtalready.core import candidate_rows
from builtalready.eval import arms
from builtalready.llm import expansion
from builtalready.sources.local import catalog_names

SENTENCE = "I need a secret tool that does many different useful things for me"


def candidate(name):
    return candidate_rows.empty_candidate(name, "") | {"sources": ["hn"]}


def scan_log(calls):
    def scan(text, is_open):
        calls.append((text, is_open))
        names = {SENTENCE: ["o/original"], "q1": ["o/query", "o/original"]}.get(text, [])
        return {
            "candidates": [candidate(a) for a in names],
            "unavailable": {"npm": "429"} if text == "q1" else {},
            "sources_checked": ["hn"],
            "model": "",
        }

    return scan


@pytest.fixture
def suggestion(monkeypatch):
    """Fake model suggestion: the first calls can fail (`failures`); a fresh call counts."""
    state = {"failures": 0, "asked": []}

    def fake(text, ask=None, fresh=False):
        state["asked"].append((text, fresh))
        if state["failures"]:
            state["failures"] -= 1
            raise expansion.ModelUnavailable("codex did not run")
        if fresh:
            state["counter"]["model"] += 1
        return expansion.Answer({"queries": ["q1"], "names": ["name1", "name2"]}, "", "codex", [])

    monkeypatch.setattr(expansion, "suggest", fake)
    return state


def meter(suggestion, calls, fresh=False):
    suggestion["counter"] = counter = {"https": 0, "gh": 0, "model": 0}
    return arms.Meter(scan_log(calls), counter, fresh)


def test_names_baseline_skips_the_search_and_is_unmeasured_without_a_catalog(
    suggestion, monkeypatch
):
    calls = []
    o = meter(suggestion, calls)
    monkeypatch.setattr(
        catalog_names, "resolve_names", lambda names, groups, **_: [candidate("o/" + names[1])]
    )
    assert [a["name"] for a in o.result("sentence-names", SENTENCE)["candidates"]] == ["o/name2"]
    assert calls == []  # no search pipeline
    monkeypatch.setattr(
        catalog_names,
        "resolve_names",
        lambda *_, **__: (_ for _ in ()).throw(
            arms.NotApplicable("no catalog file on this machine")
        ),
    )
    assert "catalog" in o.result("sentence-names", SENTENCE)["unavailable"]
    assert o.result("sentence-names", "short") == o.result(
        "short-off", "short"
    )  # it does not see the model
    assert suggestion["asked"] == [(SENTENCE, False)]  # one suggestion per question


def test_query_baseline_adds_no_names_gives_the_original_half_a_vote_and_merges_unavailable(
    suggestion,
):
    calls = []
    result = meter(suggestion, calls).result("sentence-query", SENTENCE)
    assert [a["name"] for a in result["candidates"]] == [
        "o/original",
        "o/query",
    ]  # 0.5/11 + 1/12 > 1/11
    assert result["unavailable"] == {"npm": "429"} and "model-name" not in str(result["candidates"])
    assert sorted(calls) == [(SENTENCE, False), ("q1", False)]


def test_query_baseline_drops_a_repository_that_a_subquery_found_missing(suggestion, monkeypatch):
    """A repository of the original list returned 404 in the enrichment of a subquery. Like the
    product (`expansion.expand`), the baseline drops it; otherwise a repository that does not
    exist would count as a hit."""
    original = scan_log([])

    def scan(text, is_open):
        return original(text, is_open) | ({"not_found": ["o/original"]} if text == "q1" else {})

    o = arms.Meter(scan, {"https": 0, "gh": 0, "model": 0})
    monkeypatch.setattr(catalog_names, "resolve_names", lambda *_: [])
    assert [a["name"] for a in o.result("sentence-query", SENTENCE)["candidates"]] == ["o/query"]


def test_a_failed_model_makes_baselines_unmeasured_and_is_asked_again_after_forget(suggestion):
    suggestion["failures"] = 1
    o = meter(suggestion, [], fresh=True)
    failed = o.result("sentence-query", SENTENCE)
    assert failed["model"] == "model unavailable: codex did not run" and not failed["candidates"]
    assert (
        o.result("sentence-on", SENTENCE)["model"] == failed["model"]
    )  # the product fails the same way
    o.forget(SENTENCE)
    assert len(o.model_results()) == 1  # the result with the model survives a remeasurement
    assert o.result("sentence-query", SENTENCE)["candidates"]
    assert o.model_answer == {"fresh": 1, "cache": 0, "failed": 1, "family": {"codex": 1}}
    assert suggestion["asked"] == [(SENTENCE, True), (SENTENCE, True)]


def test_forget_drops_the_oracle_arm_of_the_question_too(suggestion):
    """An unmeasured oracle arm was reported as retried, but the retry got the kept result."""
    calls: list = []
    o = meter(suggestion, calls)
    for text in (SENTENCE, SENTENCE, "other"):
        o.result(arms.ORACLE, text, {"job": "x"})
    o.forget(SENTENCE)
    for text in (SENTENCE, "other"):
        o.result(arms.ORACLE, text, {"job": "x"})
    assert [text for text, _ in calls] == [SENTENCE, "other", SENTENCE]


def test_product_and_baselines_share_one_suggestion_and_fresh_counts_the_product_too(suggestion):
    """`--fresh-model` applies to the first (and only) suggestion call. The product arm does not
    call the model again; it gets the same suggestion as the baselines. The fresh counter also
    counts a question that starts with the product arm."""
    calls = []
    o = meter(suggestion, calls, fresh=True)
    for mode in ("sentence-on", "sentence-names", "sentence-query"):
        o.result(mode, SENTENCE)
    assert suggestion["asked"] == [(SENTENCE, True)] and o.model_answer["fresh"] == 1
    assert (SENTENCE, {"queries": ["q1"], "names": ["name1", "name2"]}) in calls
    assert (SENTENCE, True) not in calls  # the product made no suggestion call of its own


def test_call_counter_counts_https_model_cli_and_other_processes_only_inside_the_block():
    """The audit events are raised directly: no process starts and nothing goes to the network."""

    def process(*command):
        sys.audit("subprocess.Popen", command[0], list(command), None, None)

    with arms.call_counter() as counter:
        sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
        process("/usr/local/bin/gh", "api")
        process("codex", "exec")
        process("/opt/bin/claude", "-p")
        process("sandbox-exec", "-f", "p.sb", "claude", "-p")  # sandboxed web run
        process("gh", "search", "claude")  # a name in the arguments is not a model
    assert counter == {"https": 1, "process": 2, "model": 3}
    sys.audit("urllib.Request", "https://x.invalid", None, {}, "GET")
    assert counter["https"] == 1  # not counted outside the block


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        (["agy", "-p=question"], "model"),  # the reserve family
        ([r"C:\Program Files\nodejs\codex.CMD", "exec", "-"], "model"),
        ([r"C:\Users\x\.local\bin\claude.exe", "-p", 'a "quoted" text'], "model"),
        ([r"C:\Users\x\bin\agy.EXE", "-p=question"], "model"),
        ([r"C:\Program Files\GitHub CLI\gh.exe", "search", "claude"], "process"),
    ],
)
def test_a_model_call_is_recognized_in_the_windows_command_line_too(command, kind):
    """On Windows the audit event carries one string, with the program's full path and suffix."""
    with arms.call_counter() as counter:
        sys.audit("subprocess.Popen", None, subprocess.list2cmdline(command), None, None)
        sys.audit("subprocess.Popen", None, command, None, None)
    assert counter == {"https": 0, "process": 0, "model": 0} | {kind: 2}


def test_a_model_call_inside_the_macos_sandbox_is_a_model_call():
    """`sandbox.mac_wrap` starts `env`, and names the resolved program: the native installation
    of Claude is a link to `versions/<number>`."""
    program = "/Users/x/.local/share/claude/versions/2.1.346"
    command = ["/usr/bin/env", "HOME=/r", "/usr/bin/sandbox-exec", "-p", "(profile)", program, "-p"]
    with arms.call_counter() as counter:
        sys.audit("subprocess.Popen", command[0], command, None, None)
    assert counter == {"https": 0, "process": 0, "model": 1}
