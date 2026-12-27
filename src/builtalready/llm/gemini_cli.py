"""Antigravity CLI adapter (`agy`, Google's official CLI): the reserve family for suggestions.

Its tools cannot all be switched off. Tested on 17 December 2026 with version 1.5.9: `--sandbox`
alone stops nothing; the deny rules below stop reading and writing files, commands, pages and
workflows, but `search_web` ran in spite of its rule. So this family never sees text from outside
(no relevance check, no judge, no web search). It only gets the need that the user wrote, and only
when Codex and Claude give no answer. An answer is dropped if a tool ran."""

import json
import tempfile
from pathlib import Path
from typing import Any

from builtalready.infra import process_tree
from builtalready.infra.limits import ERROR_CAP
from builtalready.infra.outgoing import PROMPT
from builtalready.infra.process import (
    Environment,
    ProcessTimeout,
    execute,
    minimal_env,
    not_started,
)
from builtalready.llm.failures import CALLED_A_TOOL, TIME_BOX

BINARY = "agy"
MODEL = "gemini-4-carbon-low"
DENIED = (
    "command", "read_file", "write_file", "read_url", "execute_url", "mcp", "unsandboxed",
    "list_dir", "grep_search", "find_by_name", "search_web", "browser_subagent",
    "invoke_subagent", "run_workflow", "notebook_execution", "generate_image", "schedule",
)  # fmt: skip
SETTINGS = {"permissions": {"deny": [f"{tool}(*)" for tool in DENIED]}}


def is_installed() -> bool:
    """Is the CLI on this machine?"""
    return process_tree.find(BINARY) is not None


def _plain(schema: Any) -> Any:
    """The schema without text patterns: the CLI is written in Go, whose regular expressions know
    no `\\u` escapes. The caller checks the answer against the full schema."""
    if isinstance(schema, dict):
        return {key: _plain(value) for key, value in schema.items() if key != "pattern"}
    return [_plain(value) for value in schema] if isinstance(schema, list) else schema


def _argv(prompt: str, schema: dict[str, Any]) -> list[str]:
    """One question without a conversation; the prompt must be attached to `-p=`."""
    return [
        BINARY, "--output-format", "stream-json", "--json-schema", json.dumps(_plain(schema)),
        "--model", MODEL, "--disable-slash-commands", "--sandbox",
        "--settings", json.dumps(SETTINGS), f"{PROMPT}{prompt}",
    ]  # fmt: skip


def ask(prompt: str, schema: dict[str, Any], seconds: float) -> tuple[Any, str]:
    """(answer, "") or (None, reason)."""
    with tempfile.TemporaryDirectory(
        prefix="builtalready-gemini-", ignore_cleanup_errors=True
    ) as directory:
        environment = Environment(Path(directory), minimal_env(), "", seconds)
        try:
            code, output, error = execute(_argv(prompt, schema), environment)
        except ProcessTimeout:
            return None, f"{TIME_BOX} ({seconds:g} s)"
        except OSError as error:  # not installed or refused; a shutdown is raised again
            return None, not_started("gemini", error)
        except ValueError:  # the output is not UTF-8
            return None, "gemini output is not UTF-8"
    result, used_tool = _parse(output)
    if used_tool:
        return None, f"gemini {CALLED_A_TOOL}"
    if (answer := result.get("structured_output")) is not None:
        return answer, ""
    reason = str(result.get("error") or error.strip()[-ERROR_CAP:] or "no answer")
    return None, f"gemini {code}: {reason}"[:ERROR_CAP]


def _parse(stream: str) -> tuple[dict[str, Any], bool]:
    """(the `result` event, did a tool run?); broken lines are skipped. A refused tool is an error
    step and does not count."""
    result: dict[str, Any] = {}
    used_tool = False
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        step = event.get("step_update")
        if isinstance(step, dict) and step.get("step_type") == "tool":
            used_tool |= step.get("state") == "DONE"
        if isinstance(event.get("result"), dict):
            result = event["result"]
    return result, used_tool
