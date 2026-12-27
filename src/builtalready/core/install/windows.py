"""The command for Windows that a README gives (pure): winget, Scoop or Chocolatey. Homebrew does
not run there, and these three have no registry API that names the repository."""

import re

COMMANDS = tuple(
    re.compile(
        rf"(?<![\w-]){start}\s+(?:(?:--id|-e|--exact|-y)[ \t=]+)*([\w][\w./+-]*)", re.IGNORECASE
    )
    for start in (r"winget\s+install", r"scoop\s+install", r"choco\s+install")
)
NAMES = ("winget install", "scoop install", "choco install")


def command(readme: str, repo: str) -> str:
    """The first command, in the order of `NAMES`, whose package is called like the repository:
    `winget install Git.Git` in the README of another tool is something that it needs."""
    own = _plain(repo.rsplit("/", 1)[-1])
    for start, pattern in zip(NAMES, COMMANDS, strict=True):
        for match in pattern.finditer(readme):
            name = match[1].rstrip(".")
            if _plain(re.split(r"[./]", name)[-1]) == own:
                return f"{start} {name}"
    return ""


def _plain(name: str) -> str:
    return re.sub(r"[-_]", "", name.lower())
