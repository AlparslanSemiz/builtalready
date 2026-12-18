"""The reserve family (`agy`): suggestions only, never text from outside (fake process)."""

import json

import pytest

from builtalready.infra.process import ProcessTimeout
from builtalready.llm import calls, expansion, gemini_cli, limits, routing

ANSWER = {"queries": ["photo backup"], "names": ["immich"]}


def _stream(result, *tools):
    steps = [{"step_update": {"step_type": "tool", "tool_name": "x", "state": state}}
             for state in tools]  # fmt: skip
    return "\n".join(["warning", *(json.dumps(event) for event in [*steps, {"result": result}])])


@pytest.fixture
def agy(monkeypatch):
    """`agy` is installed; `agy["output"]` is what it prints, `agy["commands"]` what was run."""
    state = {"output": _stream({"structured_output": ANSWER}), "commands": []}

    def execute(command, environment):
        state["commands"].append((command, environment))
        return 0, state["output"], ""

    monkeypatch.setattr(gemini_cli, "is_installed", lambda: True)
    monkeypatch.setattr(gemini_cli, "execute", execute)
    return state


def _no_answer(*_args, **_):
    raise calls.ModelUnavailable("1")


def test_it_answers_only_when_both_other_families_fail(agy, with_model, monkeypatch):
    monkeypatch.setattr(calls, "ask_codex", _no_answer)
    monkeypatch.setattr(calls, "ask_claude", lambda *_, **__: ANSWER)
    assert expansion.suggest("back up photos").family == "claude" and agy["commands"] == []
    monkeypatch.setattr(calls, "ask_claude", _no_answer)
    answer = expansion.suggest("back up my photos")
    assert answer.family == "gemini" and answer.data == ANSWER
    command, environment = agy["commands"][0]
    denied = json.loads(command[command.index("--settings") + 1])["permissions"]["deny"]
    assert {"command(*)", "read_file(*)", "write_file(*)", "read_url(*)"} <= set(denied)
    assert "pattern" not in command[command.index("--json-schema") + 1]  # Go rejects ours
    assert command[-1].startswith("-p=") and not list(environment.directory.glob("*"))


def test_it_never_judges_checks_relevance_or_searches_the_web(agy, monkeypatch):
    assert routing.in_order("suggestion") == ("codex", "claude", "gemini")
    for step in ("web", "judge"):
        assert "gemini" not in routing.in_order(step, {"codex"})
    assert "gemini" not in routing.JUDGE  # the relevance check uses this order
    monkeypatch.setenv("BUILTALREADY_RESERVE", "0")
    assert routing.in_order("suggestion") == ("codex", "claude")


def test_an_answer_after_a_tool_ran_is_dropped_a_refused_tool_is_not(agy):
    agy["output"] = _stream({"structured_output": ANSWER}, "ACTIVE", "ERROR")
    assert calls.ask_gemini("x") == ANSWER
    agy["output"] = _stream({"structured_output": ANSWER}, "ACTIVE", "DONE")
    with pytest.raises(calls.ModelUnavailable, match="called a tool"):
        calls.ask_gemini("x")


def test_a_used_up_quota_marks_the_family_and_other_failures_are_short(agy, monkeypatch):
    agy["output"] = _stream({"status": "ERROR", "error": "boom TOKEN=x"})
    with pytest.raises(calls.ModelUnavailable, match=r"^gemini 0$"):
        calls.ask_gemini("x")
    agy["output"] = _stream({"error": "Individual quota reached. Resets in 15h37m31s"})
    with pytest.raises(calls.ModelUnavailable, match="usage limit reached"):
        calls.ask_gemini("x")
    assert limits.limit_note("gemini") is not None

    def slow(command, environment):
        raise ProcessTimeout(command, environment.timeout)

    monkeypatch.setattr(gemini_cli, "execute", slow)
    assert gemini_cli.ask("x", {}, 5) == (None, "time box used up (5 s)")
