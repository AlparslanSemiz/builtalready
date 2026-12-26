"""Does the user send model traffic somewhere else than to the provider's default address?

A company can route Claude or Codex through its own gateway, Bedrock or Vertex, with settings that
builtalready does not hand to the model program (they can hold tokens). Asking anyway would send the
need past that route, so the family is then not asked."""

import os
import urllib.parse

DEFAULT = ("api.anthropic.com", "api.openai.com")  # hosts
ROUTES = {
    "claude": (
        "ANTHROPIC_BASE_URL", "ANTHROPIC_BEDROCK_BASE_URL", "ANTHROPIC_VERTEX_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    ),
    "codex": ("OPENAI_BASE_URL",),
    "gemini": (),  # its CLI signs in by itself and has no such variable
}  # fmt: skip
OFF = ("", "0", "false")


def own_route(family: str) -> str | None:
    """A note if a variable routes this family elsewhere, else None."""
    for name in ROUTES[family]:
        value = os.environ.get(name, "").strip().lower()
        if value not in OFF and urllib.parse.urlsplit(value).hostname not in DEFAULT:
            return f"not asked: {name} is set, and builtalready cannot use that route"
    return None
