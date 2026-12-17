"""GitHub repository names in URLs."""

import re
import urllib.parse

GITHUB_REPO = re.compile(r"https://github\.com/((?!.*\.\.)[\w.-]+/[\w.-]+?)(?:\.git)?/?")


REPO_NAME = re.compile(r"(?!.*\.\.)[\w-][\w.-]*/(?!\.$)[\w.-]+")  # no `..`, no lone `.` part


GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})


def repo_name(url: str) -> str | None:
    """Return `owner/name` from a GitHub repository URL, or None if it is not one."""
    m = GITHUB_REPO.fullmatch(url)
    return m.group(1) if m else None


def github_repo(address: object) -> str | None:
    """Return the GitHub repository `owner/name` in an address (case kept), or None. The host is
    checked with `urllib.parse`: only github.com (with or without www.), not `notgithub.com/…` or
    `github.com/…` in another host's path. Accepts https, git+https, git://, ssh://,
    `git@github.com:owner/name` and `github.com/owner/name` without a scheme; a `.git` suffix is
    dropped and a name with `..` is rejected."""
    if not isinstance(address, str):
        return None
    text = address.strip()
    if text.startswith("git@github.com:"):
        text = "ssh://git@github.com/" + text.removeprefix("git@github.com:")
    elif "://" not in text:
        text = f"https://{text}"
    try:
        chunk = urllib.parse.urlsplit(text)
        host = chunk.hostname
    except ValueError:
        return None
    owner, _, remaining = chunk.path.lstrip("/").partition("/")
    name = f"{owner}/{remaining.split('/')[0].removesuffix('.git')}"
    return name if host in GITHUB_HOSTS and REPO_NAME.fullmatch(name) else None
