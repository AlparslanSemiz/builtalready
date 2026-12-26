"""Adapter for the GitHub CLI (`gh`): it is started without a shell, with a list of arguments, and
without its own telemetry (one usage event with a device id per call). It always asks github.com."""

import os

from builtalready.infra.process import run
from builtalready.infra.process_tree import find

HOST = "github.com"


def is_installed() -> bool:
    """Whether `gh` is installed on this machine."""
    return find("gh") is not None


def gh(*args: str, timeout: float | None = None, given: str | None = None) -> str:
    """Run `gh` without a shell, with a list of arguments, and return its stdout. Without `GH_HOST`
    it would ask the company's own GitHub server of a user who works with one: what is "public"
    there is internal, and must not become a candidate."""
    environment = {"GH_TELEMETRY": "false", **os.environ, "GH_HOST": HOST}
    return run(["gh", *args], timeout, given, environment)
