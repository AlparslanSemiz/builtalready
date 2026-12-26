"""Model family choice (no network, no model; fake askers): the end time of a limit message is
parsed, a full family is marked in the process and on disk and skipped, a broken marker is
ignored; when Codex fails the suggestion goes to Claude with the same prompt and the cache key
carries the family; in deep web search both families run at once and the late one's process
group is stopped; the models line."""

import json
import sys
import threading
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from builtalready.core.view import json_view, render
from builtalready.infra import paths
from builtalready.infra.process import run
from builtalready.llm import calls, claude_cli, codex_cli, expansion, limits, routing, web_search

LOCAL = timezone(timedelta(hours=3))
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=LOCAL)
SENTENCE = "I need a web server that sits in front of my apps and gets TLS certificates on its own"
SUGGESTION = {"queries": ["reverse proxy"], "names": ["caddy"]}
LIMIT = "You've hit your usage limit. Upgrade to Pro or try again at 4:17 PM."


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (LIMIT, datetime(2026, 12, 16, 16, 17, tzinfo=LOCAL)),
        ("usage limit, try again at 2:10 PM.", datetime(2026, 12, 17, 14, 10, tzinfo=LOCAL)),
        ("You've hit your limit · resets 2:10pm", datetime(2026, 12, 17, 14, 10, tzinfo=LOCAL)),
        ("usage limit, try again at 3:00 PM.", NOW + timedelta(minutes=1)),  # this minute: ends now
        ("usage limit, try again at 2:56 PM.", NOW + timedelta(minutes=1)),  # the answer came late
        ("usage limit, try again at 2:55 PM.", datetime(2026, 12, 17, 14, 55, tzinfo=LOCAL)),
        ("hit your limit · resets 4pm (Europe/Istanbul)",
         datetime(2026, 12, 16, 13, 0, tzinfo=UTC)),
        ("try again at Dec 17th, 2026 4:17 PM.", datetime(2026, 12, 17, 16, 17, tzinfo=LOCAL)),
        ("try again in 2 hours 5 minutes", NOW + timedelta(hours=2, minutes=5)),
        ("try again in 245ms", NOW + timedelta(seconds=1)),
        ("Please try again in 11.054s. Visit", NOW + timedelta(seconds=12)),
        ("try again in 1.5 hours", NOW + timedelta(minutes=90)),
        ("resets in 1h 30m", NOW + timedelta(minutes=90)),
        ("try again in 2 moons", None),
        ("limit reached|1797440400", datetime.fromtimestamp(1797440400, UTC)),
        ("usage limit; resets 2", None),  # bare number
        ("usage limit; try again at 13:75", None),
        ("usage limit; try again at 23:59", datetime(2026, 12, 16, 23, 59, tzinfo=LOCAL)),
        ("usage limit; try again at 24:00", None),
        ("usage limit; try again at 15:60", None),
        ("usage limit; try again at 1am", datetime(2026, 12, 17, 1, 0, tzinfo=LOCAL)),
        ("usage limit; try again at 12pm", datetime(2026, 12, 17, 12, 0, tzinfo=LOCAL)),
        ("usage limit; try again at 13pm", None),
        ("usage limit; try again at Jan 1st, 2020 1:00 PM", None),  # past
        ("usage limit reached", None),
    ],
)  # fmt: skip
def test_end_time_is_parsed_or_none(message, expected):
    assert limits.parse_reset(message, NOW) == expected


def test_family_at_limit_is_marked_full_skipped_and_read_from_disk_broken_marker_ignored():
    assert limits.reason_of("codex", "codex 1: auth failed TOKEN=x") == "codex 1"  # not a limit
    assert limits.limit_note("codex") is None
    note = limits.reason_of("codex", "codex 1: You've hit your usage limit.")  # no time: 15 min
    assert note.startswith("usage limit reached (until ") and limits.limit_note("codex") == note
    assert (marker := limits.current("codex")) and 14 * 60 < marker.end - time.time() <= 15 * 60
    called = []
    result = routing.attempt(
        ("codex", "claude"), lambda a: called.append(a) or a, expansion.ModelUnavailable
    )
    assert called == ["claude"] and result == ("claude", "claude", [f"codex: {note}"])
    free, line = routing.who("suggestion")
    assert free == ["claude"] and line == f"claude; codex: {note}"
    assert limits.limit_note("codex") == note
    path = paths.cache_dir() / "family" / "codex.json"
    for broken in ("{broken", '{"end": "tomorrow"}'):
        path.write_text(broken)
        assert limits.limit_note("codex") is None and not path.exists()  # broken: deleted
    path.write_text(json.dumps({"end": time.time() - 5}))  # expired
    assert limits.limit_note("codex") is None
    quota = {"percent": 100.0, "resets_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    limits.reason_of("claude", "claude 1: success", quota)  # Claude's quota event is a limit too
    assert (marker := limits.current("claude")) and 3500 < marker.end - time.time() <= 3600


def test_stream_message_carries_the_limit_text():
    event = {"type": "turn.failed", "error": {"message": LIMIT}}
    assert codex_cli.stream_error(f"broken\n{json.dumps(event)}\n") == LIMIT
    result = {"type": "result", "is_error": True, "subtype": "success", "result": "resets 2:10pm"}
    assert claude_cli.parse_stream(json.dumps(result), paths.cache_dir())["error"] == (
        "success: resets 2:10pm"
    )


@pytest.fixture
def askers(with_model, monkeypatch):
    """Codex fails at its limit (real message format), Claude answers; returns the prompts."""
    asked = []

    def codex(prompt, schema_name, seconds):
        asked.append(("codex", prompt))
        raise expansion.ModelUnavailable(limits.reason_of("codex", f"codex 1: {LIMIT}"))

    def claude(prompt, schema_name, model, seconds):
        asked.append(("claude", prompt))
        return SUGGESTION

    monkeypatch.setattr(expansion.calls, "ask_codex", codex)
    monkeypatch.setattr(expansion.calls, "ask_claude", claude)
    return asked


def test_suggestion_goes_to_claude_with_same_prompt_and_family_cache_key(askers):
    answer = expansion.suggest(SENTENCE)
    assert answer.data == SUGGESTION and answer.family == "claude"
    assert [a for a, _ in askers] == ["codex", "claude"]
    assert askers[0][1] == askers[1][1] == expansion.PROMPT + SENTENCE
    assert answer.failed[0].startswith("codex: usage limit reached (until ")
    (paths.cache_dir() / "family" / "codex.json").unlink()
    assert expansion.suggest(SENTENCE).family == "claude" and len(askers) == 2  # cached
    claude_path = expansion.calls._path(
        expansion.calls.family_question(
            expansion.calls.Question(f"1\n{SENTENCE}", "", ""), "claude"
        )
    )
    codex_path = expansion.calls._path(
        expansion.calls.Question(f"{expansion.VERSION}\n{SENTENCE}", "", "")
    )
    assert claude_path.exists() and not codex_path.exists()
    codex_path.write_text(json.dumps(SUGGESTION | {"names": ["old"]}))  # old-format Codex entry
    assert expansion.suggest(SENTENCE)[:3] == (SUGGESTION | {"names": ["old"]}, "", "codex")


def test_expand_records_models_and_the_table_line(askers):
    s = {"query": SENTENCE, "candidates": [], "sources_checked": [], "unavailable": {},
         "not_applicable": {}, "registry_matches": []}  # fmt: skip
    expansion.expand(SENTENCE, lambda q: s if q == SENTENCE else s | {"candidates": []})
    assert "model (claude)" in s["model"] and s["models"]["suggestion"] == "claude"
    assert render.models(s) == s["models"]  # a failure: shown
    routing.record(s, "web", "claude+codex", ["codex: 90 s was not enough, dropped"])
    routing.record(s, "judge", "claude")
    row = render.models_line(s["models"])
    assert " suggestion claude · web claude+codex · judge claude · failed: " in row
    assert (
        "web (codex: 90 s was not enough" in row and json_view.build(s).get("models") == s["models"]
    )
    only = {
        "candidates": [],
        "unavailable": {},
        "models": {"suggestion": "codex"},
    }  # nothing failed: no line
    assert render.models(only) is None and "models" not in json_view.build(only)


def test_paired_runs_both_at_once_and_stops_the_late_process(monkeypatch):
    monkeypatch.setattr(routing, "LATENESS", 0.3)
    done = threading.Event()

    def invoke(a):
        if a == "codex":
            return "fast"
        try:
            run([sys.executable, "-c", "import time; time.sleep(30)"], 60)  # a real process group
        finally:
            done.set()
        return "late"

    head = time.monotonic()
    ready, failed = routing.paired(("codex", "claude"), invoke, web_search.WebUnavailable)
    assert ready == {"codex": "fast"} and time.monotonic() - head < 5
    assert failed == ["claude: 0.3 s was not enough, dropped"]
    assert done.wait(3)  # the process group was stopped: no 30 s wait


def test_paired_one_failing_is_enough_and_both_are_awaited(monkeypatch):
    def invoke(a):
        if a == "codex":
            raise web_search.WebUnavailable("codex 1")
        time.sleep(0.1)
        return "late but alone"

    assert routing.paired(("codex", "claude"), invoke, web_search.WebUnavailable) == (
        {"claude": "late but alone"}, ["codex: codex 1"])  # fmt: skip


def test_real_path_codex_at_limit_claude_answers_codex_not_tried_again(with_model, monkeypatch):
    """CLI fakes: a limit message in Codex's `--json` stream, Claude's structured output."""
    codex, claude = [], []
    event = json.dumps({"type": "turn.failed", "error": {"message": LIMIT}})
    monkeypatch.setattr(codex_cli, "execute", lambda k, o: codex.append(o.given) or (1, event, ""))
    result = json.dumps({"type": "result", "structured_output": SUGGESTION, "num_turns": 1})
    monkeypatch.setattr(claude_cli, "execute", lambda k, o: claude.append(k) or (0, result, ""))
    answer = expansion.suggest(SENTENCE)
    assert (answer.data, answer.family) == (SUGGESTION, "claude") and len(codex) == 1
    assert "usage limit reached (until " in answer.failed[0] and LIMIT not in answer.failed[0]
    command = claude[0]
    assert (
        command[command.index("--tools") + 1] == ""
        and command[command.index("--model") + 1] == "sonnet"
    )
    assert expansion.suggest(SENTENCE + " too").family == "claude" and len(codex) == 1  # full
    with pytest.raises(web_search.WebUnavailable, match="usage limit reached"):  # web marks too
        web_search._codex("need", 5)


@pytest.mark.parametrize(
    ("message", "call"), [("runner called a tool", 3), ("claude 1", 2), ("time box used up", 2)]
)
def test_after_all_fail_only_a_passing_error_gets_one_more_try(message, call):
    """Seen in a real run: Codex was full, Claude tried a tool call once, and the judge gave no
    verdict. A lasting error (login, time) is not retried."""
    called = []

    def invoke(a):
        called.append(a)
        if len(called) < 3:
            raise expansion.ModelUnavailable(message)
        return "answer"

    if call == 3:
        assert routing.attempt(("codex", "claude"), invoke, expansion.ModelUnavailable)[:2] == (
            "answer",
            "claude",
        )
    else:
        with pytest.raises(expansion.ModelUnavailable):
            routing.attempt(("codex", "claude"), invoke, expansion.ModelUnavailable)
    assert len(called) == call


def test_an_unknown_family_is_an_error_and_never_another_family():
    """A family that is only half added got the answers of Claude under its own name."""
    for family in (*routing.FAMILIES, routing.RESERVE):
        assert callable(calls.asker(family, "suggestion"))
    with pytest.raises(ValueError, match="unknown model family: mistral"):
        calls.asker("mistral", "suggestion")


def test_a_passing_error_is_retried_on_the_last_family_that_was_really_called():
    """The last family in the order is full and skipped: the retry goes to the one before it."""
    limits.reason_of("claude", "claude 1: You've hit your usage limit. Try again in 4 days.")
    called = []

    def invoke(family):
        called.append(family)
        if len(called) == 1:
            raise expansion.ModelUnavailable("runner called a tool")
        return "answer"

    answer, family, _ = routing.attempt(("codex", "claude"), invoke, expansion.ModelUnavailable)
    assert (answer, family, called) == ("answer", "codex", ["codex", "codex"])


def test_a_date_without_a_year_after_new_year_is_in_the_next_year():
    now = datetime(2026, 12, 30, 12, tzinfo=LOCAL)
    end = datetime(2027, 1, 2, 9, 30, tzinfo=LOCAL)
    assert limits.parse_reset("try again at Jan 2nd 9:30 AM", now) == end


def test_a_time_just_before_midnight_has_passed_just_after_it():
    now = datetime(2026, 12, 17, 0, 1, tzinfo=LOCAL)
    assert limits.parse_reset("resets 11:58pm", now) == now + timedelta(minutes=1)
    assert limits.parse_reset("resets 11:50pm", now) == now.replace(hour=23, minute=50)


def test_a_leap_day_that_the_next_year_has_not_is_no_time():
    now = datetime(2028, 3, 1, 12, 0, tzinfo=UTC)
    assert limits.parse_reset("try again at Feb 29th 9:30 AM", now) is None
