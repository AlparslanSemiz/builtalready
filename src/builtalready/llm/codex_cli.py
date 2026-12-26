"""Codex CLI adapter.

Codex never sees a working copy: everything it needs is text in the prompt. It runs in an empty
temporary directory with `-s read-only --ephemeral`, the prompt comes from stdin (written, then
closed) and the environment is minimal. The user's Codex configuration is not loaded, so its MCP
servers, plugins and hooks do not exist in the run, and an answer is dropped if a tool ran on the
way. We check the output against the schema again; a run that
fails or an answer that breaks the schema gives no answer.
"""

import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from builtalready.infra.limits import ERROR_CAP
from builtalready.infra.process import Environment, ProcessTimeout, execute, not_started
from builtalready.llm.failures import CALLED_A_TOOL, OFF_SCHEMA, TIME_BOX

WEB_SEARCH = "--search"  # flag before `exec`: only the web role searches
TEXT_ITEMS = {"agent_message", "reasoning", "todo_list", "error"}  # stream items without a tool
# Built-in tools that a question never needs. `-c` and not `--disable`: Codex ignores a name that
# it does not know, so older and newer versions both start.
SWITCHED_OFF = (
    "shell_tool", "unified_exec", "view_image", "apps", "plugins", "hooks", "multi_agent",
    "browser_use", "in_app_browser", "computer_use", "image_generation",
)  # fmt: skip


def usage(jsonl: str) -> dict:
    """Token counters from the `turn.completed` events of the `--json` stream; bad lines are
    skipped."""
    input_tokens = output_tokens = cache_tokens = 0
    for row in jsonl.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue
        counters = (
            event.get("usage")
            if isinstance(event, dict) and event.get("type") == "turn.completed"
            else None
        )
        if isinstance(counters, dict):
            input_tokens += _number(counters.get("input_tokens"))
            cache_tokens += _number(counters.get("cached_input_tokens"))
            output_tokens += _number(counters.get("output_tokens"))
    return {
        "input_tokens": input_tokens - cache_tokens,
        "cache_tokens": cache_tokens,
        "output_tokens": output_tokens,
    }


def stream_error(jsonl: str) -> str:
    """The last error message of the `--json` stream (`error` or `turn.failed`), or empty.
    The usage limit and its end time only show up here."""
    last = ""
    for row in jsonl.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        error = event.get("error") if event.get("type") == "turn.failed" else event
        if event.get("type") in ("error", "turn.failed") and isinstance(error, dict):
            last = str(error.get("message") or last)
    return last


def tools_used(jsonl: str) -> set[str]:
    """Kinds of the stream items that are not text (`mcp_tool_call`, `web_search`, …). A kind that
    we do not know counts as a tool."""
    kinds = set()
    for row in jsonl.splitlines():
        try:
            event = json.loads(row)
        except ValueError:
            continue
        item = event.get("item") if isinstance(event, dict) else None
        if isinstance(item, dict):
            kinds.add(str(item.get("type")))
    return kinds - TEXT_ITEMS


def _number(value: object) -> int:
    """A token counter that is not an integer counts as 0, so it cannot break the measurement."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _argv(codex: str, workdir: str, schema_file: str, answer_file: str) -> list[str]:
    """The single Codex call: read-only, in an empty directory, prompt from stdin (`-`),
    without the user's configuration and rules, built-in tools off."""
    off = [part for name in SWITCHED_OFF for part in ("-c", f"features.{name}=false")]
    return [
        codex, "exec", "-s", "read-only", "--skip-git-repo-check", "--ephemeral",
        "--ignore-user-config", "--ignore-rules",
        *off, "-C", workdir, "--output-schema", schema_file,
        "-o", answer_file, "--json", "-",
    ]  # fmt: skip


@dataclass(frozen=True)
class CodexRunner:
    """Runs one schema-checked question through `codex exec` and records a measurement per call.
    `family` comes from the configuration, never from what the model says about itself."""

    family: str
    schema: dict
    validate: Callable[[dict], list[str]]
    variables: dict[str, str]
    measurement: list[dict]
    timeout: float = 600
    parent_flags: tuple[str, ...] = ()  # flags before `exec` (web search: `--search`)

    def ask(self, prompt: str) -> dict | None:
        """One question; the answer is checked against the schema. Return None if the run
        fails or the answer breaks the schema; the reason is in the last `measurement` entry."""
        try:
            data, measurement = self._run(prompt)
        except OSError as error:  # codex could not start, temp dir not writable; not a shutdown
            data, measurement = None, {"error": not_started("codex", error)}
        except ValueError:  # the output is not valid UTF-8 (cannot decode in text mode)
            data, measurement = None, {"error": "cannot read the output: invalid UTF-8"}
        if data is not None and (problems := self.validate(data)):
            measurement["error"], data = f"{OFF_SCHEMA}: {problems[:3]}", None
        self.measurement.append(measurement)
        return data

    def _run(self, prompt: str) -> tuple[dict | None, dict]:
        """(answer data or None, measurement). The output is parsed only here."""
        try:
            code, jsonl, text, error = self._execute(prompt)
        except ProcessTimeout:
            return None, {"error": f"{TIME_BOX} ({self.timeout:g} s)"}
        measurement = usage(jsonl)
        allowed = {"web_search"} if WEB_SEARCH in self.parent_flags else set()
        if used := tools_used(jsonl) - allowed:
            return None, measurement | {"error": f"{CALLED_A_TOOL}: {sorted(used)[:3]}"}
        if code != 0 or text is None:
            reason = stream_error(jsonl)[:ERROR_CAP] or error[-ERROR_CAP:]
            return None, measurement | {"error": f"codex {code}: {reason}"}
        try:
            data = json.loads(text)
        except ValueError as broken:
            return None, measurement | {"error": f"cannot read the output: {broken}"[:ERROR_CAP]}
        if data is None:
            return None, measurement | {"error": "empty output: null"}
        return data, measurement

    def _execute(self, prompt: str) -> tuple[int, str, str | None, str]:
        """Run `codex exec` in an empty directory; schema and output sit in another temp dir."""
        with (
            tempfile.TemporaryDirectory(
                prefix="builtalready-codex-", ignore_cleanup_errors=True
            ) as workdir,
            tempfile.TemporaryDirectory(
                prefix="builtalready-codex-out-", ignore_cleanup_errors=True
            ) as out_dir,
        ):
            schema_file, answer_file = Path(out_dir) / "schema.json", Path(out_dir) / "answer.json"
            schema_file.write_text(json.dumps(self.schema), encoding="utf-8")
            # The prompt goes through stdin (`-`), so the argv size limit (Linux 128 KB, E2BIG)
            # does not apply; stdin is closed after writing, so `codex exec` does not wait.
            command = _argv("codex", workdir, str(schema_file), str(answer_file))
            if WEB_SEARCH not in self.parent_flags:
                command[-1:-1] = ("-c", "web_search=disabled")
            command[1:1] = self.parent_flags
            code, jsonl, error = execute(
                command, Environment(Path(workdir), self.variables, prompt, self.timeout)
            )
            try:
                text = answer_file.read_text(encoding="utf-8") if answer_file.exists() else None
            except (OSError, ValueError) as broken:  # disk, permission, invalid UTF-8
                return code, jsonl, None, f"cannot read the output: {broken}"
        return code, jsonl, text, error
