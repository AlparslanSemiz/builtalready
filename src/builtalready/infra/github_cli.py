"""Adapter for the GitHub CLI (`gh`): it is started without a shell, with a list of arguments."""

import shutil

from builtalready.infra.process import run


def is_installed() -> bool:
    """Whether `gh` is installed on this machine."""
    return shutil.which("gh") is not None


def gh(*arg: str, timeout: float | None = None, given: str | None = None) -> str:
    """Run `gh` without a shell, with a list of arguments, and return its stdout."""
    return run(["gh", *arg], timeout, given)
