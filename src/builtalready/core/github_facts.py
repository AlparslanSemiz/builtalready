"""Conditions that GitHub's own fields decide (pure; used by `judging.proven`): language, way of
building and license. These fields are exact data, so no quote from the README is needed."""

import re
from collections.abc import Mapping, Sequence

from builtalready.core.evidence import (
    MEANINGFUL_MIN,
    NEGATED,
    SUSPECT,
    topic_is_job,
    topic_satisfies,
    words_of,
)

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

# the named thing after "built with": one name ("Electron", "the Electron framework"), not a
# description of a kind of thing ("a cloud service", "another database"); after "a" only a
# capital letter tells the two apart ("an Electron shell")
FRAMEWORK = re.compile(
    r"\s*(?:top of\s+)?(?:the\s+|an?\s+(?=[A-Z]))?([\w.-]+?)"
    r"(?:\s+(?:framework|library|toolkit|runtime|engine|platform|shell|wrapper))?[\s.;]*"
)


def _frameworks(text: str) -> set[str]:
    """Return the names in "Electron, Tauri and the Qt framework": each one breaks an exclusion."""
    parts = map(FRAMEWORK.fullmatch, re.split(r"(?:,\s|\b(?:and|or)\s)+", text))
    names = {part[1].casefold() for part in parts if part}
    return {name for name in names if len(name) >= MEANINGFUL_MIN} - LANGUAGES


def build_state(text: str, language: object, topics: Sequence[str]) -> str:
    """Decide an excluded way of building. A named framework (not a language) in the GitHub
    topics is "violated". A named language equal to GitHub's language is only `SUSPECT`: GitHub
    says Python for pyright and ty, yet neither is written in Python. Otherwise "unknown". Language
    names are not looked up in topics: a Python checker written in Rust has the topic "python"."""
    if not (build := BUILD.search(text)):
        return "unknown"
    following = {word.strip(".,;") for word in text[build.end() :].casefold().split()}
    if _frameworks(text[build.end() :]) & {topic.casefold() for topic in topics}:
        return "violated"
    same_language = any(
        _language(word) == _language(str(language or "")) for word in following & LANGUAGES
    )
    return SUSPECT if same_language else "unknown"


def weaker_state(
    condition: Mapping[str, str], language: object, topics: Sequence[str], denied: bool
) -> str:
    """The state that GitHub's topics and language give a condition without README proof. They are
    weaker than the judge, who read the text: if the judge said "violated" (`denied`), they prove
    nothing, even if its quote failed the rules. The other way round an excluded framework in the
    topics counts whatever the judge said (`build_state`): READMEs hardly ever deny one."""
    kind, text = condition["kind"], condition["text"]
    if kind == "must_not":
        return build_state(text, language, topics)
    satisfies = topic_is_job if kind == "job" else topic_satisfies
    return "met" if not denied and satisfies(text, topics) else "unknown"


# License conditions come from GitHub's license field (SPDX identifier) and from nothing else.
FAMILIES = "agpl|lgpl|gpl|mit|apache|bsd|mpl|isc|unlicense|zlib|0bsd|cc0|wtfpl|eupl|epl"
LICENSE_FAMILY = re.compile(rf"({FAMILIES})(?=v?\d|[^a-z]|$)")
FREE = frozenset({"mit", "apache", "bsd", "isc", "unlicense", "zlib", "0bsd", "cc0", "wtfpl"})
COPYLEFT = frozenset({"agpl", "gpl", "lgpl", "eupl"})
OPEN_SOURCE = re.compile(r"\b(?:open[- ]source|foss|libre)\b", re.I)
CLOSED_SOURCE = re.compile(r"\b(?:proprietary|closed[- ]source)\b", re.I)
# A condition is a license statement only if it has no other words: "supports open source models",
# "requires a proprietary API key" and "detects GPL dependencies" are not about the tool's license.
STATEMENT_WORDS = frozenset(
    {"license", "licensed", "licenses", "licence", "licenced", "licences", "under", "a", "an",
     "the", "or", "and", "any", "no", "not", "is", "be", "must", "only", "free", "open", "source",
     "foss", "libre", "osi", "approved", "closed", "proprietary", "permissive", "liberal",
     "copyleft", "strong", "weak", "such", "as", "like", "software", "project", "tool", "code",
     "released", "distributed", "available", "usable", "in", "product", "products", "gnu", "style",
     "version", "clause", "later", *NEGATED}
)  # fmt: skip
REQUIRING = frozenset(
    {"require", "requires", "required", "requiring", "need", "needs", "needed", "mandatory"}
)
# with these words it is a license ("GPL license required"), not a thing that the tool needs
# ("requires a proprietary license", "requires GPL software"): there the README decides
THINGS = frozenset(
    {"open", "closed", "proprietary", "software", "project", "tool", "code", "product", "products"}
)
WITH_LICENSE = frozenset(  # only next to the word "license": "has an MIT license"
    {"has", "have", "with", "for", "allows", "allowing", "commercial", "use"}
)
STATEMENT_WORD = re.compile(rf"(?:{FAMILIES})?v?\d*")  # "gplv3", "2", "v2"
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


def _is_statement(text: str) -> bool:
    """Tell whether a condition says something about a license and nothing else."""
    words = set(words_of(text))
    allowed = STATEMENT_WORDS | (WITH_LICENSE if "licen" in text.casefold() else frozenset())
    if REQUIRING & words:
        allowed = (allowed | REQUIRING) - THINGS
    return all(word in allowed or STATEMENT_WORD.fullmatch(word) for word in words)


def _refusing(text: str, kind: str) -> bool:
    """A `must_not`, or a negated `must` ("not GPL licensed")."""
    return (kind == "must_not") != bool(NEGATED & set(words_of(text)))


def license_state(text: str, kind: str, license_: object) -> str | None:
    """Decide a license condition from GitHub's license: a license of a requested family meets a
    `must`, any other known license breaks it; `must_not` and negated conditions ("not GPL") read
    the other way. If GitHub does not know the license (NOASSERTION, none, ?), "unknown": no
    quote and no topic decides a license condition. None if it is not a license statement: the
    tool's own text decides "detects GPL dependencies"."""
    name = str(license_ or "").casefold()
    family = LICENSE_FAMILY.match(name)
    if not _is_statement(text):
        return None
    if family and (CLOSED_SOURCE if _refusing(text, kind) else OPEN_SOURCE).search(text):
        return "met"  # a known open license, even if the README does not say "open source"
    requested = _requested_families(text, _refusing(text, kind))
    if not requested:
        return None
    if name in UNKNOWN_LICENSE:
        return "unknown"
    wanted = family is not None and family[1] in requested  # BSL-1.0, CC-BY-4.0: another one
    return "met" if wanted != _refusing(text, kind) else "violated"
