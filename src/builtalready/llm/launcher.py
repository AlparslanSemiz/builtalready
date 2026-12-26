"""Builds the Claude runner of every call in one place: sandbox choice and permission settings
from `data/sandbox.toml`, minimal environment. The caller names the model."""

import sys
from pathlib import Path

from builtalready.infra.files import read_toml
from builtalready.infra.process import Environment, minimal_env
from builtalready.infra.sandbox import SandboxError, Wrapper, mac_wrapper, wrapper
from builtalready.llm.claude_cli import ClaudeRunner, permission_settings

READING_TOOLS = {"", "Read", "Grep", "Glob"}  # the only tools allowed without a sandbox


def select_wrapper(profile: dict, home: str, *, web: bool) -> Wrapper | None:
    """Pick the sandbox: on macOS only the web run uses Seatbelt (`[macos]`); every other run
    and Linux use bubblewrap (`[linux]`)."""
    if web and sys.platform == "darwin":
        return mac_wrapper(profile["macos"], home)
    return wrapper(profile["linux"], home)


def claude_runner(directory: Path, tools: str, model: str, seconds: float) -> ClaudeRunner:
    """A Claude runner in the empty `directory`, with a time box of `seconds`. `tools` is a list
    with commas: empty, or the web tools of the web search, the only run with a sandbox on macOS.
    With a sandbox the whole process is wrapped (`select_wrapper`). Tools other than reading ones
    (web, Bash, Edit…) are refused without a sandbox: `SandboxError`, no model call."""
    profile, env = read_toml("sandbox.toml"), minimal_env()
    wrap = select_wrapper(profile, env.get("HOME", ""), web=bool(tools))
    if wrap is None and not set(tools.split(",")) <= READING_TOOLS:
        raise SandboxError(f"without a sandbox only reading tools are allowed: {tools!r}")
    return ClaudeRunner(
        model,
        Environment(directory, env, timeout=seconds),
        permission_settings(profile["common"]),
        measurement=[],
        tools=tools,
        wrap=wrap,
    )
