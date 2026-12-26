"""Claude CLI adapter: one launcher.

Every run uses flags that shrink the base context (`--setting-sources ""`, `--strict-mcp-config`,
`--disable-slash-commands`) and the `stream-json` output. Usage, quota (`rate_limit_event`) and
the files read become a structured measurement, also on the error path; the raw stream is not
kept. The output is requested with `--json-schema` and checked against the schema again here.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from builtalready.infra.limits import ERROR_CAP
from builtalready.infra.process import Environment, ProcessTimeout, execute, not_started
from builtalready.llm.failures import CALLED_A_TOOL, TIME_BOX

FLAGS = (
    "--output-format", "stream-json", "--verbose", "--permission-mode", "dontAsk",
    "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
    "--no-session-persistence",
)  # fmt: skip
STRUCTURED_OUTPUT = "StructuredOutput"  # answer tool of --json-schema (Claude Code 2.1.346)
READ = "Read"  # read-only profile: only a named file is read (Glob/Grep would scan a directory)
TURN_CAP = 15  # default `--max-turns` (an estimate)


def cli_schema(schema: dict) -> dict:
    """Drop the root meta keys: `--json-schema` rejects `$schema` (2020-12; seen in a real run,
    2.1.346). The rules stay the same, and the output is still checked with the full schema."""
    return {key: value for key, value in schema.items() if key not in {"$schema", "$id"}}


def permission_settings(shared: dict) -> dict:
    """`--settings` from `sandbox.toml` `[common]`: denied reads of secret paths and the
    permission mode. A headless run loads no other settings file (`--setting-sources ""`)."""
    return {
        "permissions": {
            "defaultMode": shared["permission_mode"],
            "deny": list(shared["denied_reads"]),
        }
    }


class ModelError(RuntimeError):
    """The run returned an error or the output broke the schema; the measurement is kept."""


def _quota(event: dict) -> dict | None:
    """Usage percent and reset time of the fullest window in a `rate_limit_event`, or None."""
    windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    valid = [
        (name, window)
        for name, window in windows.items()
        if isinstance(window.get("utilization"), int | float)
    ]
    if not valid:
        return None
    name, window = max(valid, key=lambda pair: pair[1]["utilization"])
    reset = datetime.fromtimestamp(window["resetsAt"], UTC).isoformat()
    return {"percent": round(window["utilization"] * 100, 1), "resets_at": reset, "window": name}


def _read_count(event: dict, directory: Path) -> list[str]:
    """The target of each tool call: a `Read` file relative to the working directory (absolute
    if outside). The answer tool of `--json-schema` (`StructuredOutput`) is not a read; any
    other tool becomes `<name>`."""
    content = (event.get("message") or {}).get("content") or []
    return [
        _target(block.get("input") or {}, directory)
        if block.get("name") == READ
        else f"<{block.get('name')}>"
        for block in content
        if block.get("type") == "tool_use" and block.get("name") != STRUCTURED_OUTPUT
    ]


def _target(tool_input: dict, directory: Path) -> str:
    """The resolved `Read` target (`..` and symlinks followed): relative inside the directory,
    absolute outside it; `<Read>` without a target."""
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        return "<Read>"
    root = directory.resolve()
    resolved = (root / path).resolve()
    return str(resolved.relative_to(root)) if resolved.is_relative_to(root) else str(resolved)


def _context(event: dict) -> int:
    """Context size of one turn: input + cache write + cache read tokens."""
    usage = (event.get("message") or {}).get("usage") or {}
    names = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    return sum(usage.get(name, 0) for name in names if isinstance(usage.get(name, 0), int))


def parse_stream(jsonl: str, directory: Path) -> dict:
    """Measurement from a `stream-json` dump: usage, cost, turns, denied permissions, quota,
    files read and structured output. Without a result event `error` is set."""
    measurement: dict = {"quota": None, "read": [], "error": "no result event"}
    for row in filter(None, jsonl.splitlines()):
        event = json.loads(row)
        kind = event.get("type")
        if kind == "rate_limit_event":
            measurement["quota"] = _quota(event)
        elif kind == "assistant":
            measurement["read"] += _read_count(event, directory)
            measurement.setdefault("first_turn_tokens", _context(event))
        elif kind == "result":
            usage = event.get("usage") or {}
            measurement |= {
                "input_tokens": usage.get("input_tokens", 0)
                + usage.get("cache_creation_input_tokens", 0),
                "cache_tokens": usage.get("cache_read_input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cost_usd": event.get("total_cost_usd"),
                "turns": event.get("num_turns"),
                "denied_permission": len(event.get("permission_denials") or []),
                "output": event.get("structured_output"),
                "error": _result_error(event),
            }
    return measurement


def _result_error(event: dict) -> str | None:
    """Subtype and text of a failed result event, or None. The usage limit and its end time
    only show up in the text ("You've hit your limit · resets 2:10pm")."""
    if not event.get("is_error"):
        return None
    text = event.get("result")
    suffix = f": {text}" if isinstance(text, str) and text else ""
    return f"{event.get('subtype')}{suffix}"[:ERROR_CAP]


@dataclass(frozen=True)
class ClaudeRunner:
    """The one launcher: model, minimal environment, permission settings
    (`permission_settings`) and the list that collects one measurement per call."""

    model: str
    env: Environment
    settings: dict
    measurement: list[dict]
    tools: str = READ  # `--tools`; `reviewer` runs without tools ("")
    wrap: Callable[[list[str], Path], list[str]] | None = None  # sandbox (`sandbox.wrapper`)
    max_turns: int = TURN_CAP  # `--max-turns`; web search needs more turns

    def execute(self, prompt: str, schema: dict, system: str = "") -> dict:
        """Run once and return the structured output; the measurement is kept even on error."""
        command = [
            "claude",
            "-p",
            *("--model", self.model),
            *FLAGS,
            *("--tools", self.tools),
            *("--max-turns", str(self.max_turns)),
            *("--json-schema", json.dumps(cli_schema(schema))),
            *("--settings", json.dumps(self.settings)),
        ]
        if system:
            command += ["--append-system-prompt", system]
        start = monotonic()
        code, measurement = self._run(command, prompt)
        measurement |= {"model": self.model, "duration_s": round(monotonic() - start, 1)}
        self.measurement.append(measurement)
        output = measurement.get("output")
        if code != 0 or measurement.get("error") or not isinstance(output, dict):
            prefix = "" if code is None else f"claude {code}: "  # None: it did not start
            raise ModelError(f"{prefix}{measurement.get('error')}")
        return output

    def reviewer(self, prompt: str, schema: dict) -> tuple[dict | None, dict]:
        """One question without tools: (output or None, measurement). Text in the prompt cannot
        make the model read files; if a tool call shows up anyway, the output is dropped. The
        measurement is returned, not kept; the caller checks the schema."""
        if self.tools:  # wrong setup: the model is not called
            return None, {
                "model": self.model,
                "error": "the runner was built with tools (tools must be empty)",
            }
        try:
            output = self.execute(prompt, schema)
        except ModelError as error:
            return None, self.measurement.pop() | {"error": str(error)[:ERROR_CAP]}
        measurement = self.measurement.pop()
        if measurement.get("read"):
            return None, measurement | {
                "error": f"the model {CALLED_A_TOOL}: {measurement['read'][:3]}"
            }
        return output, measurement

    def _run(self, command: list[str], prompt: str) -> tuple[int | None, dict]:
        """(exit code, measurement); a used-up time box or an unreadable stream sets `error`. A
        program that cannot start (not installed, or refused: a batch file on Windows) has no
        exit code (None)."""
        if self.wrap:
            command = self.wrap(command, self.env.directory)
        try:
            code, dump, error = execute(command, replace(self.env, given=prompt))
        except ProcessTimeout:
            return -1, {"error": f"{TIME_BOX} ({self.env.timeout:g} s)"}
        except OSError as error:  # not installed or refused; a shutdown is raised again
            return None, {"error": not_started("claude", error)}
        if not dump:
            return code, {"error": error[-ERROR_CAP:]}
        try:
            return code, parse_stream(dump, self.env.directory)
        except (ValueError, AttributeError, TypeError, KeyError) as broken:
            return code, {"error": f"cannot read the stream: {broken}"[:ERROR_CAP]}
