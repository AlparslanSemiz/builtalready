"""The command for Windows that a README gives (pure): winget or Scoop. A README is no proof, so the
command counts only if the package's own record downloads from the repository
(`sources.registries.windows_packages`). Chocolatey has no record that shows this."""

import json
import re
from collections.abc import Iterator

from builtalready.core.install import denials

# "winget install --id sharkdp.bat -e", "scoop install bat"
COMMAND = re.compile(
    r"(?<![\w-])(winget|scoop)\s+install\s+(?:(?:--id|-e|--exact)[ \t=]+)*([\w][\w.+-]*)",
    re.IGNORECASE,
)
# exact and from the list that was read: a bare name could find another package
FORMS = {
    "winget": "winget install --id {} -e --source winget",
    "scoop": "scoop install main/{}",
}
NAME = re.compile(r"(?:--id |main/)(\S+)")
WINGET_URL = re.compile(r"(?m)^\s*(?:-\s+)?InstallerUrl:\s*[\"']?(\S+?)[\"']?\s*$")


def commands(readme: str, repo: str) -> list[str]:
    """The commands whose package is called like the repository, winget first: `winget install
    Git.Git` in the README of another tool is something that it needs. None that the README warns
    against."""
    own = _plain(repo.rsplit("/", 1)[-1])
    found = [
        FORMS[match[1].lower()].format(name)
        for match in COMMAND.finditer(readme)
        if _plain((name := match[2].rstrip(".")).rsplit(".", 1)[-1]) == own
        and not denials.is_denied(readme, match.start(), match.end())
    ]
    return sorted(dict.fromkeys(found), reverse=True)


def _plain(name: str) -> str:
    return re.sub(r"[-_]", "", name.lower())


def newest(versions: list[str]) -> str:
    """The highest of the version folders of a winget package, else empty."""
    numbered = [name for name in versions if re.match(r"v?\d", name)]
    return max(
        numbered, key=lambda name: [int(part) for part in re.findall(r"\d+", name)], default=""
    )


def winget_is_of(manifest: str, repo: str) -> bool:
    """Does every installer of a winget manifest come from the releases of the repository?"""
    return _all_from(WINGET_URL.findall(manifest), repo)


def scoop_is_of(manifest: str, repo: str) -> bool:
    """The same for a manifest of Scoop's main bucket (JSON)."""
    try:
        return _all_from(list(_urls(json.loads(manifest))), repo)
    except (ValueError, RecursionError):
        return False


def _urls(part: object) -> Iterator[str]:
    """Every download that stands under a key "url"; that of `autoupdate` has placeholders."""
    if not isinstance(part, dict):
        return
    for key, value in part.items():
        if key == "url":
            yield from value if isinstance(value, list) else [str(value)]
        elif key == "architecture":
            yield from (url for one in dict(value).values() for url in _urls(one))


def _all_from(urls: list[str], repo: str) -> bool:
    start = f"https://github.com/{repo.lower()}/releases/"
    return bool(urls) and all(str(url).lower().startswith(start) for url in urls)
