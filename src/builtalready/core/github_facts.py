"""Conditions that GitHub's own fields decide (pure; used by `judging.proven`): language, way of
building and license. These fields are exact data, so no quote from the README is needed."""

import re
from collections.abc import Sequence

from builtalready.core.evidence import MEANINGFUL_MIN, NEGATED, SUSPECT, words_of

LANGUAGE_FAMILY = ({"go", "golang"}, {"javascript", "typescript", "node.js", "nodejs", "node"},
              {"python", "jupyter notebook"}, {"shell", "bash"})  # fmt: skip


def _language(name: str) -> object:
    """Return the language's comparison key: its alias family (`LANGUAGE_FAMILY`) or itself."""
    name = name.strip().casefold()
    return next((i for i, family in enumerate(LANGUAGE_FAMILY) if name in family), name)


def language_state(requested: str, language: object) -> str:
    """Decide a language condition from GitHub's `language`: only "met" (same language or alias)
    or "unknown", so a Python tool written in Rust is not eliminated."""
    return "met" if _language(str(language or "")) == _language(requested) else "unknown"


# Build exclusions ("built with Electron", "written in Python"): the README rarely says, GitHub's
# language and topic fields do. "requires Docker" is not one: a docker topic does not mean required.
BUILD = re.compile(
    r"\b(?:written|implemented|coded|built|based|made|developed)\s+(?:in|with|on|using)\b", re.I
)
LANGUAGES = frozenset(
    {"python", "rust", "go", "golang", "java", "javascript", "typescript", "node", "node.js",
     "nodejs", "ruby", "php", "c", "c++", "c#", "swift", "kotlin", "scala", "perl", "lua",
     "haskell", "elixir", "dart", "shell", "bash"}
)  # fmt: skip


def build_state(text: str, language: object, topics: Sequence[str]) -> str:
    """Decide an excluded way of building. A named framework (not a language) in the GitHub
    topics is "violated". A named language equal to GitHub's language is only `SUSPECT`: GitHub
    says Python for pyright and ty, yet neither is written in Python. Otherwise "unknown". Language
    names are not looked up in topics: a Python checker written in Rust has the topic "python"."""
    if not (build := BUILD.search(text)):
        return "unknown"
    following = {word.strip(".,;") for word in text[build.end() :].casefold().split()}
    if {word for word in following - LANGUAGES if len(word) >= MEANINGFUL_MIN} & {
        topic.casefold() for topic in topics
    }:
        return "violated"
    same_language = any(
        _language(word) == _language(str(language or "")) for word in following & LANGUAGES
    )
    return SUSPECT if same_language else "unknown"


# License conditions come from GitHub's license field (SPDX identifier).
LICENSE_FAMILY = re.compile(
    r"(agpl|lgpl|gpl|mit|apache|bsd|mpl|isc|unlicense|zlib|0bsd|cc0|wtfpl|eupl|epl)(?=v?\d|[^a-z]|$)"
)
FREE = frozenset({"mit", "apache", "bsd", "isc", "unlicense", "zlib", "0bsd", "cc0", "wtfpl"})
COPYLEFT = frozenset({"agpl", "gpl", "lgpl", "eupl"})
OPEN_SOURCE = re.compile(r"\b(?:open[- ]source|foss|libre)\b", re.I)
CLOSED_SOURCE = re.compile(r"\b(?:proprietary|closed[- ]source)\b", re.I)
EXACT_NAME = frozenset({"agpl", "gpl", "lgpl"})  # mean a license even without the word "license"


def _requested_families(text: str) -> set[str]:
    """Return the license families a condition names; empty if not about licenses ("Apache")."""
    lowered = text.casefold()
    families = {
        found[1] for found in re.finditer(r"(?<![a-z0-9])" + LICENSE_FAMILY.pattern, lowered)
    }
    if "licen" not in lowered and "copyleft" not in lowered:
        families &= EXACT_NAME
    elif re.search(r"permissive|liberal", lowered):
        families |= FREE
    if "copyleft" in lowered:
        families |= COPYLEFT
    return families | ({"agpl"} if "gpl" in families else set())  # no GPL means no AGPL either


def names_a_license(name: str) -> bool:
    """Tell whether a license id or word ("Apache-2.0", "copyleft") names a license family that
    `license_state` can check."""
    return bool(_requested_families(f"license {name}"))


def license_state(text: str, kind: str, license_: object) -> str | None:
    """Decide a license condition from GitHub's license: a matching `must` is met, else violated;
    `must_not` and negated conditions ("not GPL") read the other way. None if not about licenses
    or the license is unknown (NOASSERTION, none, ?): then the quote rule applies."""
    family = LICENSE_FAMILY.match(str(license_ or "").casefold())
    if family and (OPEN_SOURCE if kind == "must" else CLOSED_SOURCE).search(text):
        return "met"  # a known open license, even if the README does not say "open source"
    requested = _requested_families(text)
    if not requested or family is None:
        return None
    opposite = (kind == "must_not") != bool(NEGATED & set(words_of(text)))
    return "met" if (family[1] in requested) != opposite else "violated"
