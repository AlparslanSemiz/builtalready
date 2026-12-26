"""One model question with a schema, and its cache.

The question goes to the official Codex CLI (`CodexRunner.ask`: empty temporary directory,
read-only, `--ephemeral`, prompt written to stdin and closed, minimal environment, time box), to
Claude without tools (`ask_claude`) or to a given asker. Family order and fallback live in
`routing`. The answer is untrusted data: items that break the pattern are dropped
(`filter_rows`), the rest is checked against the schema and kept in the user cache (outside the
repo; the key carries the family, Codex keeps the old key format). Entries older than `TTL` are
asked again; `fresh` skips the cache. `BUILTALREADY_NO_MODEL` turns the model off.
"""

import dataclasses
import functools
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NamedTuple

from builtalready.infra import disk_cache, json_schema, paths
from builtalready.infra.files import read_toml
from builtalready.infra.net import Unavailable, read_json
from builtalready.infra.process import minimal_env
from builtalready.llm import gemini_cli, launcher, limits, routing
from builtalready.llm.claude_cli import ClaudeRunner
from builtalready.llm.codex_cli import CodexRunner

DEFAULT_TIMEOUT = 60  # time box (s): a sentence query should finish within 60 s
TTL = 30 * 24 * 3600  # seconds: an older cache entry is a miss (the model is asked again)
CLAUDE_MODEL, CLAUDE_TIMEOUT = "sonnet", 45  # defaults for Claude without tools (suggest, judge)
Asker = Callable[[str], dict]


class ModelUnavailable(Exception):
    """The model path could not be used in this run (reason in the message); search goes on
    without it."""


def filter_rows(data: dict, schema_name: str = "suggestion") -> dict:
    """Drop text items that break the schema's item pattern or hold no letter or digit (Unicode,
    so "café" counts): control characters, a `:` GitHub qualifier, empty or punctuation only.
    Other schema problems (type, count, length) stay, so the schema rejects the answer."""
    if not isinstance(data, dict):
        return data
    filtered, properties = dict(data), json_schema.read(schema_name)["properties"]
    for field in ("queries", "names"):
        if field not in properties:  # schema without queries and names (judge)
            continue
        pattern = re.compile(properties[field]["items"]["pattern"])
        if isinstance(items := data.get(field), list):
            filtered[field] = [
                item for item in items if not isinstance(item, str) or _valid(item, pattern)
            ]
    return filtered


def _valid(item: str, pattern: re.Pattern[str]) -> bool:
    """The item matches the schema pattern and holds at least one Unicode letter or digit."""
    return bool(pattern.search(item)) and any(char.isalnum() for char in item)


def _validator(schema_name: str = "suggestion") -> Callable[[dict], list[str]]:
    """Schema problems of the filtered answer (runner, cache and `suggest` apply the same rule)."""
    validate = json_schema.validator(schema_name)
    return lambda data: validate(filter_rows(data, schema_name))


def codex_runner(
    schema_name: str, seconds: float = DEFAULT_TIMEOUT, extra_flags: tuple[str, ...] = ()
) -> CodexRunner:
    """The one Codex setup (model path, judge, web): `codex exec` directly. `extra_flags` go
    before `exec` (web search: `--search`)."""
    return CodexRunner(
        "codex", json_schema.read(schema_name), _validator(schema_name), minimal_env(), [],
        seconds, parent_flags=extra_flags,
    )  # fmt: skip


def claude_runner(directory: Path, tools: str, model: str, seconds: float) -> ClaudeRunner:
    """The one Claude setup (judge and web), built by `launcher.claude_runner`: settings, minimal
    environment, denied secret paths and sandbox. Without a sandbox only reading tools are
    allowed (`SandboxError` otherwise). Only the web run has tools; on macOS it runs in Seatbelt."""
    settings = read_toml("settings.toml")
    runner = launcher.claude_runner(settings, directory, [], web=bool(tools), tools=tools)
    env = dataclasses.replace(runner.env, timeout=seconds)
    return dataclasses.replace(runner, model=model, env=env)


def ask_codex(
    prompt: str, schema_name: str = "suggestion", seconds: float = DEFAULT_TIMEOUT
) -> dict:
    """Ask Codex one question within `seconds`; without an answer raise `ModelUnavailable`."""
    runner = codex_runner(schema_name, seconds)
    measurement = runner.measurement
    data = runner.ask(prompt)
    if data is None:  # the raw error never reaches the table: only its class ("codex 3")
        raise ModelUnavailable(
            limits.reason_of("codex", str(measurement[-1].get("error", "no answer")))
        )
    return data


def ask_claude(
    prompt: str,
    schema_name: str = "suggestion",
    model: str = CLAUDE_MODEL,
    seconds: float = CLAUDE_TIMEOUT,
) -> dict:
    """Ask Claude one question without tools (`ClaudeRunner.reviewer` drops the output if a tool
    is called, so no sandbox is needed); without an answer raise `ModelUnavailable` (only the
    error class, or the usage limit and its end)."""
    with tempfile.TemporaryDirectory(prefix="builtalready-claude-") as directory:
        runner = claude_runner(Path(directory), "", model, seconds)
        output, measurement = runner.reviewer(prompt, json_schema.read(schema_name))
    if output is None:
        raise ModelUnavailable(
            limits.reason_of(
                "claude", str(measurement.get("error") or "no answer"), measurement.get("quota")
            )
        )
    return output


def ask_gemini(
    prompt: str, schema_name: str = "suggestion", seconds: float = DEFAULT_TIMEOUT
) -> dict:
    """Ask the reserve family one question (only text of the user); without an answer raise
    `ModelUnavailable`."""
    data, reason = gemini_cli.ask(prompt, json_schema.read(schema_name), seconds)
    if data is None or _validator(schema_name)(data):
        reason = reason or "gemini: the answer does not match the schema"
        raise ModelUnavailable(limits.reason_of(routing.RESERVE, reason))
    return data


def asker(
    family: str, schema_name: str, seconds: float | None = None, model: str = CLAUDE_MODEL
) -> Asker:
    """The family's one-question function for `schema_name`; the family's default time box
    unless `seconds` is given."""
    if family == "codex":
        return functools.partial(
            ask_codex, schema_name=schema_name, seconds=seconds or DEFAULT_TIMEOUT
        )
    if family == routing.RESERVE:
        return functools.partial(
            ask_gemini, schema_name=schema_name, seconds=seconds or DEFAULT_TIMEOUT
        )
    return functools.partial(
        ask_claude, schema_name=schema_name, model=model, seconds=seconds or CLAUDE_TIMEOUT
    )


def _read_cache(path: Path, validate: Callable[[dict], list[str]]) -> dict | None:
    """The cached answer (`disk_cache.read` does not follow links). An entry older than `TTL` is
    a miss; a broken or off-schema entry (poisoned, old) is deleted and counts as a miss."""

    def valid(text: str) -> bool:
        try:
            return not validate(read_json(text))
        except Unavailable:
            return False

    record = disk_cache.read(path, TTL, valid)
    return None if record is None else read_json(record[0])


class Question(NamedTuple):
    """One model question: cache key text (its hash is the file name), prompt, answer schema."""

    key: str
    prompt: str
    schema: str


class Answer(NamedTuple):
    """Answer from the families: data, diagnostic note, answering family, "family: reason" of
    the families that failed."""

    data: dict
    note: str
    family: str
    failed: list[str]


def family_question(question: Question, family: str) -> Question:
    """The cache key for the family: Codex keeps the old format (existing entries and exam
    history stay valid), other families get their name in front."""
    return question if family == "codex" else question._replace(key=f"{family}\n{question.key}")


def _path(question: Question) -> Path:
    digest = hashlib.sha256(question.key.encode()).hexdigest()[:32]
    return paths.cache_dir() / "model" / f"{digest}.json"


def from_cache(question: Question) -> dict | None:
    """The question's fresh cached answer (filtered), or None."""
    data = _read_cache(_path(question), _validator(question.schema))
    return None if data is None else filter_rows(data, question.schema)


def cached(
    question: Question, ask: Callable[[str], dict] | None = None, fresh: bool = False
) -> tuple[dict, str]:
    """One schema-checked model answer and a note (empty, or that the cache could not be
    written). The cache comes first (`fresh` skips it; the answer is still written), else one
    call to `ask` (Codex with the question's schema if none is given)."""
    if os.environ.get("BUILTALREADY_NO_MODEL"):
        raise ModelUnavailable("off (BUILTALREADY_NO_MODEL)")
    if not fresh and (data := from_cache(question)) is not None:
        return data, ""
    if ask in (None, ask_codex):  # Codex needs the question's schema
        ask = functools.partial(ask_codex, schema_name=question.schema)
    data = filter_rows(ask(question.prompt), question.schema)
    if _validator(question.schema)(data):
        raise ModelUnavailable("the answer does not match the schema")
    return data, disk_cache.write(_path(question), json.dumps(data, ensure_ascii=False))


def ask_family(
    families: Sequence[str], question: Callable[[str], Question], ask: Callable[[str], Asker],
    fresh: bool = False,
) -> Answer:  # fmt: skip
    """The first answer from the families in order. `question` and `ask` give each family's
    question (its key carries the family, e.g. `family_question`) and asker. Every family's
    cache is read first, so a fresh answer from one calls no family (`fresh` skips this). Then
    `routing.attempt`. Raise `ModelUnavailable` if all fail."""
    if os.environ.get("BUILTALREADY_NO_MODEL"):
        raise ModelUnavailable("off (BUILTALREADY_NO_MODEL)")
    for family in () if fresh else families:
        if (data := from_cache(question(family))) is not None:
            return Answer(data, "", family, [])

    def invoke(family: str) -> tuple[dict, str]:
        return cached(question(family), ask(family), fresh=True)

    (data, note), family, failed = routing.attempt(families, invoke, ModelUnavailable)
    return Answer(data, note, family, failed)
