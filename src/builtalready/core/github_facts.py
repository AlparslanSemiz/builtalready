"""Conditions that GitHub's own fields decide (pure; used by `judging.proven`): language, way of
building and license. These fields are exact data, so no quote from the README is needed."""

import re
from collections.abc import Sequence

from builtalready.core.evidence import MEANINGFUL_MIN, NEGATED, SUSPECT, Tokens, is_valid, words_of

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


UNKNOWN_LICENSE = frozenset({"", "?", "none", "noassertion", "other"})  # GitHub does not know it


def _named_families(text: str) -> set[str]:
    """Return the license families a text names: GPL, LGPL and AGPL always, the others only next
    to the word "license" ("works with Apache" names a server)."""
    lowered = text.casefold()
    families = {
        found[1] for found in re.finditer(r"(?<![a-z0-9])" + LICENSE_FAMILY.pattern, lowered)
    }
    return families if "licen" in lowered or "copyleft" in lowered else families & EXACT_NAME


def _requested_families(text: str, refusing: bool) -> set[str]:
    """Return the license families a condition names; empty if not about licenses ("Apache").
    Refusing the GPL refuses the AGPL too (it asks for more); allowing it does not allow the
    AGPL."""
    lowered, families = text.casefold(), _named_families(text)
    if ("licen" in lowered or "copyleft" in lowered) and re.search(r"permissive|liberal", lowered):
        families |= FREE
    if "copyleft" in lowered:
        families |= COPYLEFT
    return families | ({"agpl"} if refusing and "gpl" in families else set())


def _refusing(text: str, kind: str) -> bool:
    """A `must_not`, or a negated `must` ("not GPL licensed")."""
    return (kind == "must_not") != bool(NEGATED & set(words_of(text)))


def is_license_condition(text: str) -> bool:
    """Tell whether a condition is about license families (`license_state` decides it)."""
    return bool(_requested_families(text, refusing=False))


def license_state(text: str, kind: str, license_: object) -> str | None:
    """Decide a license condition from GitHub's license: a license of a requested family meets a
    `must`, any other known license breaks it; `must_not` and negated conditions ("not GPL") read
    the other way. None if not about licenses or GitHub does not know the license (NOASSERTION,
    none, ?): then only a quote that names a license decides (`quote_state`)."""
    name = str(license_ or "").casefold()
    family = LICENSE_FAMILY.match(name)
    if family and (OPEN_SOURCE if kind == "must" else CLOSED_SOURCE).search(text):
        return "met"  # a known open license, even if the README does not say "open source"
    requested = _requested_families(text, _refusing(text, kind))
    if not requested or name in UNKNOWN_LICENSE:
        return None
    wanted = family is not None and family[1] in requested  # BSL-1.0, CC-BY-4.0: another one
    return "met" if wanted != _refusing(text, kind) else "violated"


def quote_proof(condition: dict[str, str], quote: str, haystack: Tokens, name: str) -> str | None:
    """The state a judge's quote proves for a license condition (`quote_state`), "" if nothing;
    None if the condition is not about licenses."""
    if (state := quote_state(condition, quote)) is None:
        return None
    return state if state != "unknown" and is_valid(quote, haystack, name) else ""


def quote_state(condition: dict[str, str], quote: str) -> str | None:
    """Decide a license condition from a quote of the README (when GitHub does not know the
    license): the quote must name a license; one of a requested family counts as that license,
    only others as another license. A negated quote ("no GPL code") or one that names no license
    decides nothing ("unknown"). None if the condition is not about licenses."""
    text, kind = condition["text"], condition["kind"]
    if kind == "job" or not is_license_condition(text):
        return None
    named = _named_families(quote)
    if not named or NEGATED & set(words_of(quote)):
        return "unknown"
    requested = _requested_families(text, _refusing(text, kind))
    return license_state(text, kind, min(named & requested or named))
