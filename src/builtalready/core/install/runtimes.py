"""The oldest runtime that a project says it runs on (pure): `requires-python`, `engines` of npm and
`rust-version`. An install fails on an older one, and no README has to mention it."""

import json
import re
import tomllib
from collections.abc import Mapping
from typing import Any, Literal

Version = tuple[int, int]
LOWEST = re.compile(r"(?:>=?|\^|~=?|=|^|\|\|)\s*v?(\d+)(?:\.(\d+))?")
# "needs Python 3.10 or newer", "works with Node.js 18"
NAMED = re.compile(
    r"\b(python|node|rust)(?:\.?js)?\s*(?:version\s+)?(?:>=\s*)?v?(\d+)(?:\.(\d+))?", re.I
)
ASKS = re.compile(r"\s*(?:it\s+)?(?:needs?|requires?|only)\b", re.I)
RUNS = re.compile(r"\b(?:works?|runs?|supports?|compatible|usable|installs?)\b", re.I)


def stated(manifests: Mapping[str, str]) -> dict[str, str]:
    """Runtime → what the manifests in the root of the repository ask for: {"python": ">=3.10"}."""
    found = {}
    for file, read in (("pyproject.toml", _python), ("package.json", _node), ("Cargo.toml", _rust)):
        try:
            found |= read(manifests.get(file, ""))
        except (ValueError, AttributeError, TypeError, RecursionError):
            continue
    return {runtime: text for runtime, text in found.items() if isinstance(text, str) and text}


def _python(text: str) -> dict[str, Any]:
    data = tomllib.loads(text)
    poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
    return {"python": (data.get("project") or {}).get("requires-python") or poetry.get("python")}


def _node(text: str) -> dict[str, Any]:
    return {"node": (json.loads(text).get("engines") or {}).get("node")} if text else {}


def _rust(text: str) -> dict[str, Any]:
    return {"rust": (tomllib.loads(text).get("package") or {}).get("rust-version")}


def state(text: str, kind: str, runtimes: Mapping[str, str]) -> Literal["met", "violated"] | None:
    """Decide "must not need Python 3.10 or newer" and "works with Node 18"; None if the condition
    is about something else or the project states no version."""
    if not (named := NAMED.search(text)) or not (asked := runtimes.get(named[1].lower())):
        return None
    if (oldest := _oldest(asked)) is None:
        return None
    version = _version(named[2], named[3])
    if kind == "must_not" and ASKS.match(text):
        return "violated" if oldest >= version else "met"
    if kind == "must" and RUNS.search(text):
        # an upper bound ("<3.13") is not read: only what is too old is certain
        return "violated" if oldest > version else (None if "<" in asked else "met")
    return None


def _oldest(asked: str) -> Version | None:
    """The lowest version of ">=3.10,<4" or "^18 || >=20"."""
    return min((_version(*match.groups()) for match in LOWEST.finditer(asked)), default=None)


def _version(major: str, minor: str | None) -> Version:
    return int(major), int(minor or 0)
