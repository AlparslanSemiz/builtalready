"""Which GitHub repository an address names (pure).

`repo_name` asks whether the address is the page of a repository; `github_repo` also takes an
address of something inside one, and the other forms that package registries write."""

import re
import urllib.parse

from builtalready.core.candidate_rows import REPO_NAME

# a `.git` suffix, a query and an anchor may follow, a deeper path not
REPO_PAGE = re.compile(r"https?://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?(?:[#?].*)?")
GITHUB_HOSTS = frozenset({"github.com", "www.github.com"})


def repo_name(url: str) -> str | None:
    """Return `owner/name` if the address is the page of a GitHub repository, else None. A page
    inside it (`/tree/main/part`) is not the repository: a list can name a part of one."""
    found = REPO_PAGE.fullmatch(url)
    return found.group(1) if found and REPO_NAME.fullmatch(found.group(1)) else None


def github_repo(address: object) -> str | None:
    """Return the GitHub repository `owner/name` in an address (case kept), or None. The host is
    checked with `urllib.parse`: only github.com (with or without www.), not `notgithub.com/…` or
    `github.com/…` in another host's path. Accepts https, git+https, git://, ssh://,
    `git@github.com:owner/name` and `github.com/owner/name` without a scheme; a `.git` suffix is
    dropped and a name with `..` is rejected."""
    if not isinstance(address, str):
        return None
    url = address.strip()
    if url.startswith("git@github.com:"):
        url = "ssh://git@github.com/" + url.removeprefix("git@github.com:")
    elif "://" not in url:
        url = f"https://{url}"
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    owner, _, rest = parts.path.lstrip("/").partition("/")
    name = f"{owner}/{rest.split('/')[0].removesuffix('.git')}"
    return name if host in GITHUB_HOSTS and REPO_NAME.fullmatch(name) else None
