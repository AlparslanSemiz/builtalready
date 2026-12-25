"""Adapter for the GitHub CLI (`gh`): it is started without a shell, with a list of arguments, and
without its own telemetry (one usage event with a device id per call)."""

import os

from builtalready.infra.process import run
from builtalready.infra.process_tree import find


def is_installed() -> bool:
    """Whether `gh` is installed on this machine."""
    return find("gh") is not None


def gh(*args: str, timeout: float | None = None, given: str | None = None) -> str:
    """Run `gh` without a shell, with a list of arguments, and return its stdout."""
    environment = {"GH_TELEMETRY": "false", **os.environ}  # a value that the user set stays
    return run(["gh", *args], timeout, given, environment)
