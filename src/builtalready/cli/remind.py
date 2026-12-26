"""`builtalready remind`: the plugin's Stop and SubagentStop hook. It reads the hook's input on
standard input and asks the agent to note its choice (`reminder`), once per search: a subagent
about its own searches, the main agent about those that no subagent was asked about.

It is never in the way: no search, the history switched off, a broken or unreadable file or
input, or any other failure means no output and exit code 0, and so does a turn that a stop hook
already continued."""

import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from builtalready.core.agent import reminder
from builtalready.infra import errors, jsonl, paths

TRANSCRIPT_MAX = 64 * 1024 * 1024  # bytes of a subagent's transcript that are read at most
# Only the end of the history and of the state is read: far more than two hours of heavy use
# (a search record is about 400 bytes), and a stop without a search stays fast however old the
# history grows.
TAIL = 256 * 1024


def _transcript(path: object) -> str:
    """The first `TRANSCRIPT_MAX` bytes of a subagent's own transcript; "" if it is unreadable."""
    if not isinstance(path, str) or not path:
        return ""
    try:
        with Path(path).expanduser().open("rb") as file:
            return file.read(TRANSCRIPT_MAX).decode(errors="replace")
    except OSError:
        return ""


def _subagent_running(hook: dict[str, Any]) -> bool:
    """Whether a background subagent is still at work; it gets its own reminder when it stops."""
    tasks = hook.get("background_tasks") or []
    return any(
        isinstance(task, dict) and (task.get("type"), task.get("status")) == ("subagent", "running")
        for task in tasks
    )


def _attributed(hook: dict[str, Any], searches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A subagent is asked only about the searches in its own tool calls (several run at once
    and share the session); the main agent about all, unless a subagent is still running."""
    if hook.get("hook_event_name") == reminder.SUBAGENT:
        calls = reminder.tool_calls(_transcript(hook.get("agent_transcript_path")))
        return [search for search in searches if reminder.mentions(calls, search)]
    return [] if _subagent_running(hook) else searches


def _state(path: Path) -> list[dict[str, Any]]:
    """The reminder state; empty if there is none yet. One that cannot be read raises: then
    nothing is known, and no reminder is given (it could repeat at every stop)."""
    try:
        return jsonl.tail(path, TAIL)
    except FileNotFoundError:
        return []


def reply(raw: str, now: datetime) -> str | None:
    """The hook's JSON answer to its input `raw`, or None for no reminder."""
    hook = json.loads(raw)
    session = hook.get("session_id") if isinstance(hook, dict) else None
    if not isinstance(session, str) or not session or hook.get("stop_hook_active"):
        return None
    event = reminder.SUBAGENT if hook.get("hook_event_name") == reminder.SUBAGENT else reminder.STOP
    history = paths.FILES["history"].path()
    # until 0.17 this file held the queries themselves
    history.with_name(history.name + ".reminded").unlink(missing_ok=True)
    state_path = history.with_name(history.name + ".asked")  # not in the history: old readers
    reminded = reminder.asked(_state(state_path), session)
    mine = [record for record in jsonl.tail(history, TAIL) if record.get("session") == session]
    searches = _attributed(hook, reminder.due(mine, reminded, now))
    if not searches:
        return None
    for search in searches:  # noted first: a reminder that cannot be noted is not given
        line = {"session": session, "search": reminder.key(search), "event": event}
        if jsonl.append(state_path, line):
            return None
    # Non-error feedback that continues the turn; `decision: block` would show the user a problem.
    context = {"hookEventName": event, "additionalContext": reminder.message(searches)}
    return json.dumps({"hookSpecificOutput": context})


def main(argv: Sequence[str]) -> None:
    """Print the hook's answer, if any. Only for the plugin's hook, so not in `--help`. The hook
    passes `--stop-hook`: a version without this command takes it for an unknown search option
    and stops (exit 2) instead of searching for "remind" at every stop."""
    del argv
    try:
        raw = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
        if answer := reply(raw, datetime.now(UTC)):
            print(answer)
    except errors.ERRORS:
        return
