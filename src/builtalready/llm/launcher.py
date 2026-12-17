"""Builds the sandboxed Claude runner in one place: sandbox choice from `sandbox.toml`, minimal
environment and permission settings."""

import sys
from pathlib import Path
from typing import Any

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


def claude_runner(
    settings: dict, directory: Path, measurement: list[dict], *, web: bool = False, **extra: Any
) -> ClaudeRunner:
    """A Claude runner with the default model in an empty directory and a minimal environment.
    With a sandbox the whole process is wrapped (`select_wrapper`). Tools other than reading
    ones (Bash, Edit, Write…) are refused without a sandbox: `SandboxError`, no model call."""
    profile, env = read_toml("sandbox.toml"), minimal_env()
    model = settings["model"]["default"]
    permission, wrap = (
        permission_settings(profile["common"]),
        select_wrapper(profile, env.get("HOME", ""), web=web),
    )
    runner = ClaudeRunner(
        model, Environment(directory, env), permission, measurement, wrap=wrap, **extra
    )
    if wrap is None and not set(runner.tools.split(",")) <= READING_TOOLS:
        raise SandboxError(f"without a sandbox only reading tools are allowed: {runner.tools!r}")
    return runner
