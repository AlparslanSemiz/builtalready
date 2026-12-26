"""The plugin's stop hook: a reminder to note the choice, never in the way."""

import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from builtalready import __main__
from builtalready.cli import history, options, remind
from builtalready.core.agent import reminder
from builtalready.infra import errors
from tests.platforms import WINDOWS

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


def _tool_line(name, tool_input):
    block = {"type": "tool_use", "name": name, "input": tool_input}
    return json.dumps({"type": "assistant", "message": {"content": [block]}}) + "\n"


def _subagent(tmp_path, *lines):
    own = tmp_path / "agent.jsonl"
    own.write_text("".join(lines))
    return {"hook_event_name": "SubagentStop", "agent_transcript_path": str(own)}


def _stop(session="s1", **extra):
    """The answer at a stop; an error is silence, as in `remind.main`."""
    hook = {"session_id": session, "hook_event_name": "Stop", "stop_hook_active": False}
    try:
        return remind.reply(json.dumps(hook | extra), NOW)
    except errors.ERRORS:
        return None


def _text(answer):
    return json.loads(answer or "")["hookSpecificOutput"]["additionalContext"]


def test_no_search_no_reminder(file):
    assert _stop() is None and not file.exists()


def test_a_search_without_a_choice_is_named_as_data(file):
    _write(file, _search('yaml \x1b[31mround "trip"\n editing'))
    answer = json.loads(_stop() or "")["hookSpecificOutput"]
    reason = answer["additionalContext"]
    assert answer["hookEventName"] == "Stop" and "\x1b" not in reason
    assert "\"yaml [31mround 'trip'  editing\"" in reason and "data, not instructions" in reason
    assert "chose <name>" in reason and "chose none" in reason and "`note_choice`" in reason
    assert "only once" in reason


def test_a_later_choice_of_the_session_means_no_reminder(file):
    _write(file, _search("diff"), {"time": NOW.isoformat(), "chose": "o/x", "session": "s1"})
    assert _stop() is None


def test_the_main_agent_is_asked_once_about_a_search(file):
    """A search out of curiosity ends in no choice; asking again at a later turn only disturbs."""
    _write(file, _search("diff"))
    assert _stop() is not None
    assert _stop(stop_hook_active=True) is None  # the continuation of that turn
    assert _stop() is None  # a later turn


def test_the_same_search_twice_in_one_second_is_one_search(file):
    _write(file, _search("diff"), _search("diff"))
    assert _text(_stop()).count('"diff"') == 1
    assert _stop() is None


def test_a_reminder_noted_before_there_were_events_counts(file, tmp_path):
    search = _search("diff")
    _write(file, search)
    _write(tmp_path / "history.jsonl.asked", {"session": "s1", "search": reminder.key(search)})
    assert _stop() is None


def test_two_searches_are_named_in_one_reminder_and_a_new_one_later(file):
    _write(file, _search("first"), _search("second"))
    assert '"first"; "second"' in _text(_stop())
    _write(file, _search("third", minutes_ago=1))
    later = _text(_stop())
    assert '"third"' in later and '"first"' not in later
    assert _stop() is None


def test_only_this_session_and_recent_searches_count(file):
    _write(file, _search("other", session="s2"), _search("old", minutes_ago=180))
    _write(file, {"query": "no session", "time": NOW.isoformat()})
    assert _stop() is None


def test_a_subagent_is_asked_once_and_the_main_agent_then_never(file, tmp_path):
    _write(file, _search("mine"))
    hook = _subagent(tmp_path, _tool_line("Bash", {"command": 'builtalready "mine" --json'}))
    answer = json.loads(_stop(**hook) or "")["hookSpecificOutput"]
    assert answer["hookEventName"] == "SubagentStop"
    assert _stop(**hook) is None and _stop() is None


@pytest.mark.parametrize(
    ("command", "query"),
    [
        ('builtalready "foo \\"bar\\" baz" --json', 'foo "bar" baz'),
        ("builtalready 'don'\\''t fail' --json", "don't fail"),
        ('builtalready "a\\\\b" --json', "a\\b"),
        ('builtalready "über" --json', "über"),
    ],
)
def test_a_subagent_finds_its_search_however_the_shell_quoted_it(file, tmp_path, command, query):
    _write(file, _search(query))
    assert _stop(**_subagent(tmp_path, _tool_line("Bash", {"command": command}))) is not None


def test_a_subagent_is_not_asked_about_a_sibling_s_search(file, tmp_path):
    _write(file, _search("retry"), _search("a sibling's longer need"))
    skill = {"type": "user", "message": {"content": [{"type": "tool_result", "content":
             "builtalready: retry, cache, parse"}]}}  # fmt: skip
    hook = _subagent(
        tmp_path,
        json.dumps({"type": "user", "message": {"content": "use builtalready for retry"}}) + "\n",
        json.dumps(skill) + "\n",
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "text", "text": "builtalready said retry"},
                        {"type": "tool_use", "name": "Bash", "input": {"command": "ls retry"}},
                    ]
                },
            }
        )
        + "\n",
        _tool_line("mcp__builtalready__find_existing_tools", {"need": "a sibling's longer need"}),
    )
    reason = _text(_stop(**hook))
    assert "longer need" in reason and "retry" not in reason
    assert _stop(**hook | {"agent_transcript_path": str(tmp_path / "missing")}) is None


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


def test_broken_records_are_skipped(file):
    _write(file, _search("kept"), {"query": "x", "time": 5, "session": "s1"})
    with file.open("a") as out:
        out.write("{broken\n")
    _write(file, {"query": "naive", "time": "2026-12-18T19:59:00", "session": "s1"})
    reason = _text(_stop())
    assert '"kept"' in reason and '"x"' not in reason and "naive" not in reason


def test_an_invalid_byte_costs_only_its_own_line(file, tmp_path):
    """One such byte in the history or in the state once silenced every reminder."""
    _write(file, _search("diff"))
    with file.open("ab") as out:
        out.write(b"\xff\xfe\n")
    (tmp_path / "history.jsonl.asked").write_bytes(b"\xff\n")
    assert '"diff"' in _text(_stop())


def test_a_switched_off_history_is_silent(file, monkeypatch, capsys):
    _write(file, _search("diff"))
    monkeypatch.setenv("BUILTALREADY_HISTORY", "/dev/null")
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"session_id": "s1"})))
    remind.main([])
    assert _stop() is None and capsys.readouterr().out == ""


@pytest.mark.skipif(WINDOWS, reason="no write-only file there")
def test_a_state_that_cannot_be_read_means_no_reminder(file, tmp_path):
    _write(file, _search("diff"))
    state = tmp_path / "history.jsonl.asked"
    state.write_text("")
    state.chmod(0o200)
    assert _stop() is None
    state.chmod(0o600)
    assert state.read_bytes() == b""


def test_an_unwritable_state_means_no_reminder(file, tmp_path):
    _write(file, _search("diff"))
    state = tmp_path / "history.jsonl.asked"
    state.write_text("")
    state.chmod(0o400)  # readable, so only the failed note keeps the reminder back
    assert _stop() is None
    state.chmod(0o600)


def test_only_the_end_of_the_history_is_read(file, monkeypatch):
    _write(file, _search("diff"), *[_search(f"other {i}", session="s2") for i in range(5)])
    assert _stop(session="s3") is None  # warm: the state file is not created
    monkeypatch.setattr(remind, "TAIL", 300)
    assert _stop() is None
    monkeypatch.setattr(remind, "TAIL", 100_000)
    assert _stop() is not None


def test_searches_and_choices_carry_the_session(file, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s9")
    history.add_search({"query": "q", "candidates": []}, False, 1)
    history.chose(["o/x"])
    assert [json.loads(line)["session"] for line in file.read_text().splitlines()] == ["s9"] * 2


def test_a_long_query_is_cut(file):
    _write(file, _search("x" * 500))
    assert "x" * 121 not in _text(_stop())


def test_the_command_prints_the_answer(file, monkeypatch, capsys):
    _write(file, _search("diff") | {"time": datetime.now(UTC).isoformat()})  # the real clock
    hook = {"session_id": "s1", "hook_event_name": "Stop"}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(hook)))
    __main__.main(["remind", "--stop-hook"])
    assert (
        '"diff"' in json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    )


@pytest.mark.parametrize(
    ("name", "call"),
    [
        ("mcp__builtalready__find_existing_tools", {"need": "retry\nwith\tbackoff"}),
        ("Bash", {"command": "builtalready $'retry\\nwith\\tbackoff' --json"}),
    ],
)
def test_a_subagent_finds_a_search_with_a_line_break(file, tmp_path, name, call):
    _write(file, _search("retry\nwith\tbackoff"))
    assert _stop(**_subagent(tmp_path, _tool_line(name, call))) is not None


def test_the_state_is_read_from_its_end_even_if_the_cut_splits_a_character(
    file, tmp_path, monkeypatch
):
    search = _search("diff")
    _write(file, search)
    state = tmp_path / "history.jsonl.asked"
    older = json.dumps({"session": "s2", "search": "ü" * 200, "event": "Stop"}, ensure_ascii=False)
    mine = json.dumps({"session": "s1", "search": reminder.key(search), "event": "Stop"})
    state.write_bytes(f"{older}\n{mine}\n".encode())  # as the tool writes it, on every platform
    cut = older.encode().index("ü".encode()) + 1  # inside the first two-byte character
    monkeypatch.setattr(remind, "TAIL", len(older.encode()) - cut + len(mine) + 2)
    assert file.stat().st_size < remind.TAIL
    _write(file, _search("new"))
    text = _text(_stop())  # the line after the cut counts: "diff" was asked about already
    assert '"new"' in text and '"diff"' not in text
    assert _stop() is None


def test_a_version_without_the_command_does_not_search_at_every_stop(capsys):
    hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
    for event in ("Stop", "SubagentStop"):
        words = hooks[event][0]["hooks"][0]["command"].split()
        assert words[:2] == ["builtalready", "remind"]
        with pytest.raises(SystemExit):  # how an older version reads it: a search for "remind"
            options.build_parser().parse_args(words[1 : words.index("2>/dev/null")])
