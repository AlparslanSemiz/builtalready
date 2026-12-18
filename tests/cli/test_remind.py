"""The plugin's stop hook: one reminder per search to note the choice, never in the way."""

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from builtalready.cli import history, options, remind

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 12, 18, 20, 0, tzinfo=UTC)


@pytest.fixture
def file(tmp_path, monkeypatch):
    path = tmp_path / "history.jsonl"
    monkeypatch.setenv("BUILTALREADY_HISTORY", str(path))
    return path


def _write(path, *records):
    with path.open("a") as out:
        out.writelines(json.dumps(record) + "\n" for record in records)


def _search(query, minutes_ago=5, session="s1"):
    time = (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return {"time": time, "query": query, "top": [], "session": session}


def _stop(session="s1", **extra):
    hook = {"session_id": session, "hook_event_name": "Stop", "stop_hook_active": False}
    return remind.reply(json.dumps(hook | extra), NOW)


def _text(answer):
    return json.loads(answer or "")["hookSpecificOutput"]["additionalContext"]


def test_no_search_no_reminder(file):
    assert _stop() is None and not file.exists()


def test_a_search_without_a_choice_is_named_once(file):
    _write(file, _search("yaml \x1b[31mround trip\n editing"))
    answer = json.loads(_stop() or "")["hookSpecificOutput"]
    reason = answer["additionalContext"]
    assert answer["hookEventName"] == "Stop"
    assert '"yaml [31mround trip  editing"' in reason and "\x1b" not in reason
    assert "chose <owner/name>" in reason and "chose none" in reason
    assert _stop() is None  # the second stop after the reminder


def test_a_later_choice_of_the_session_means_no_reminder(file):
    _write(file, _search("diff"), {"time": NOW.isoformat(), "chose": "o/x", "session": "s1"})
    assert _stop() is None


def test_a_continued_turn_gets_no_reminder(file):
    _write(file, _search("diff"))
    assert _stop(stop_hook_active=True) is None
    assert _stop() is not None


def test_two_searches_are_named_in_one_reminder_and_a_new_one_later(file):
    _write(file, _search("first"), _search("second"))
    reason = _text(_stop())
    assert '"first"; "second"' in reason
    _write(file, _search("third", minutes_ago=1))
    assert '"third"' in _text(_stop())


def test_only_this_session_and_recent_searches_count(file):
    _write(file, _search("other", session="s2"), _search("old", minutes_ago=180))
    _write(file, {"query": "no session", "time": NOW.isoformat()})
    assert _stop() is None


def test_a_subagent_is_asked_only_about_its_own_searches(file, tmp_path):
    own = tmp_path / "agent.jsonl"
    own.write_text(json.dumps({"command": 'builtalready "mine, with a comma" --json'}) + "\n")
    _write(file, _search("mine, with a comma"), _search("a sibling's"))
    hook = {"hook_event_name": "SubagentStop", "agent_transcript_path": str(tmp_path / "missing")}
    assert _stop(**hook) is None
    answer = json.loads(_stop(**hook | {"agent_transcript_path": str(own)}) or "")
    assert answer["hookSpecificOutput"]["hookEventName"] == "SubagentStop"
    reason = answer["hookSpecificOutput"]["additionalContext"]
    assert "mine" in reason and "sibling" not in reason


def test_the_main_agent_waits_for_a_running_subagent(file):
    _write(file, _search("diff"))
    running = [{"id": "1", "type": "subagent", "status": "running"}]
    assert _stop(background_tasks=running) is None
    assert _stop(background_tasks=[]) is not None


@pytest.mark.parametrize("raw", ["", "not json", "[1]", '{"stop_hook_active": false}'])
def test_malformed_input_is_silent(file, monkeypatch, capsys, raw):
    _write(file, _search("diff"))
    monkeypatch.setattr("sys.stdin", io.StringIO(raw))
    remind.main([])
    assert capsys.readouterr().out == ""


def test_a_broken_or_switched_off_history_is_silent(file, monkeypatch, capsys):
    file.write_bytes(b'{"query": "x", "time": 5, "session": "s1"}\n\xff\xfe{broken\n')
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"session_id": "s1"})))
    remind.main([])
    monkeypatch.setenv("BUILTALREADY_HISTORY", "/dev/null")
    assert _stop() is None and capsys.readouterr().out == ""


def test_an_unwritable_state_means_no_reminder(file, tmp_path):
    _write(file, _search("diff"))
    (tmp_path / "history.jsonl.reminded").mkdir()
    assert _stop() is None


def test_searches_and_choices_carry_the_session(file, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s9")
    history.add_search({"query": "q", "candidates": []}, False, 1)
    history.chose(["o/x"])
    assert [json.loads(line)["session"] for line in file.read_text().splitlines()] == ["s9"] * 2


def test_a_long_query_is_cut(file):
    _write(file, _search("x" * 500))
    assert "x" * 121 not in _text(_stop())


def test_a_version_without_the_command_does_not_search_at_every_stop(capsys):
    hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
    for event in ("Stop", "SubagentStop"):
        words = hooks[event][0]["hooks"][0]["command"].split()
        assert words[:2] == ["builtalready", "remind"]
        with pytest.raises(SystemExit):  # how an older version reads it: a search for "remind"
            options.build_parser().parse_args(words[1 : words.index("2>/dev/null")])
