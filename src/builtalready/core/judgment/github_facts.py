"""Conditions that GitHub's own fields decide (pure; used by `judging.proven`): language, way of
building and license. These fields are exact data, so no quote from the README is needed."""

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, NamedTuple

from builtalready.core.install import runtimes
from builtalready.core.judgment.clauses import words_of
from builtalready.core.judgment.evidence import MEANINGFUL_MIN, SUSPECT, State
from builtalready.core.judgment.negation_words import NEGATED
from builtalready.core.judgment.topic_proof import topic_is_job, topic_satisfies
from builtalready.core.releases import latest

LANGUAGE_FAMILY = ({"go", "golang"}, {"javascript", "typescript", "node.js", "nodejs", "node"},
              {"python", "jupyter notebook"}, {"shell", "bash"})  # fmt: skip


def _language(name: str) -> object:
    """Return the language's comparison key: its alias family (`LANGUAGE_FAMILY`) or itself."""
    name = name.strip().casefold()
    return next((i for i, family in enumerate(LANGUAGE_FAMILY) if name in family), name)


def language_state(requested: str, language: object) -> State:
    """Decide a language condition from GitHub's `language`: only "met" (same language or alias)
    or "unknown", so a Python tool written in Rust is not eliminated. TypeScript serves a JavaScript
    need, not the other way round (`language_filter`)."""
    if requested.strip().casefold() == "typescript" and str(language).casefold() != "typescript":
        return "unknown"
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


def build_state(text: str, language: object, topics: Sequence[str]) -> State:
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


# "has TypeScript types": code written in TypeScript brings them, and its README rarely says so
TYPED = re.compile(
    r"(?i)\btypescript (?:types?|typings?|definitions?|support)\b|\btyped\b.*\btypescript\b"
)


def weaker_state(
    condition: Mapping[str, str], language: object, topics: Sequence[str], said: State | None
) -> State:
    """The state that GitHub's topics and language give a condition without README proof. They are
    weaker than the judge, who read the text: they prove nothing against what it said
    (`disputes.claims`), even if its quote failed the rules."""
    kind, text = condition["kind"], condition["text"]
    if kind == "must_not":
        state = build_state(text, language, topics)
        return "unknown" if (state, said) == ("violated", "met") else state
    if TYPED.search(text) and str(language).casefold() == "typescript":
        return "met" if said != "violated" else "unknown"
    satisfies = topic_is_job if kind == "job" else topic_satisfies
    return "met" if said != "violated" and satisfies(text, topics) else "unknown"


# "actively maintained": the dates decide, not a README that calls itself so
KINDS = r"(?:(?:external|runtime|third-party|npm|other|python)[\s-]+)*"
NO_DEPENDENCIES = re.compile(
    rf"\W*(?:has\s+|with\s+)?(?:no|zero|0)[\s-]+{KINDS}dependenc(?:y|ies)\W*", re.I
)
HAS_DEPENDENCIES = re.compile(
    rf"\W*(?:has|have|requires?|needs?|with)?\s*(?:any\s+|an?\s+)?{KINDS}dependenc(?:y|ies)"
    r"(?:\s+(?:at|on|during)\s+(?:runtime|installation|install))?\W*",
    re.I,
)
MAINTAINED = re.compile(
    r"\W*(?:(?:must be|is|still|being|currently|recently|actively|regularly|well)\s+)*"
    r"(?:maintained|developed|updated|active(?:ly)?(?: (?:development|maintenance|project))?)\W*",
    re.I,
)
ARCHIVED = re.compile(r"\W*(?:is |be |an? )?archived(?: (?:repo\w*|project))?\W*", re.I)
ACTIVE, STALE = 365, 2 * 365  # days since the last push or release


def maintenance_state(
    condition: Mapping[str, str], candidate: Mapping[str, Any], today: date | None
) -> State | None:
    """Decide "actively maintained" from GitHub's dates and flags; None if the condition is about
    something else or no date is known."""
    if ARCHIVED.fullmatch(condition["text"]) and "archived" in candidate:
        return "met" if bool(candidate["archived"]) == (condition["kind"] == "must") else "violated"
    if condition["kind"] != "must" or not today or not MAINTAINED.fullmatch(condition["text"]):
        return None
    last = latest(candidate.get("last_release"), candidate.get("last_push"))
    if candidate.get("archived"):
        return "violated"
    if last is None:
        return None
    age = (today - last).days
    return "met" if age <= ACTIVE else "violated" if age > STALE else "unknown"


# License conditions come from GitHub's license field (SPDX identifier) and from nothing else.
FAMILIES = "agpl|lgpl|gpl|mit|apache|bsd|mpl|isc|unlicense|zlib|0bsd|cc0|wtfpl|eupl|epl"
LATER = "or-later"
LICENSE = re.compile(  # "Apache-2.0", "apache license 2", "3-clause BSD", "GPLv2 or later"
    rf"(?<![a-z0-9])(?:(?P<clauses>\d)[ -]clause )?(?P<family>{FAMILIES})(?=v?\d|[^a-z]|$)"
    r"(?: licen[cs]e)?(?:[ -]?(?:version |v)?(?P<version>\d+(?:\.\d+)*))?(?:[ -]clause)?"
    r"(?P<suffix>\+|[ -]or[ -]later|-[a-z][\w-]*)?"
)
COMPOUND = re.compile(r"\b(?:AND|WITH)\b")  # SPDX operators, always in capitals
PACKAGE_RECORD = " (package record)"  # the license comes from the package, not from GitHub
LICENSE_FILE = " (license file)"  # read from the file, which GitHub does not recognize
FREE = frozenset({"mit", "apache", "bsd", "isc", "unlicense", "zlib", "0bsd", "cc0", "wtfpl"})
COPYLEFT = frozenset({"agpl", "gpl", "lgpl", "eupl"})
WEAK_COPYLEFT = re.compile(r"\b(?:mpl|epl|cddl|osl|ms-rl|cecill)\b", re.I)  # copyleft for some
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
     "version", "clause", "later", "itself", *NEGATED}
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


class License(NamedTuple):
    """A license as named: "gpl", (3,), "-only"."""

    family: str
    version: tuple[int, ...]  # () if none is named; "2" is (2,), as is "2.0"
    suffix: str


def _named(text: str) -> list[License]:
    """Return the licenses a text or GitHub's field names."""
    found = []
    for match in LICENSE.finditer(text.casefold()):
        family, version, suffix = match["family"], match["clauses"] or match["version"], ""
        if version:
            suffix = (match["suffix"] or "").strip().replace(" ", "-")
        numbers = tuple(map(int, version.removesuffix(".0").split("."))) if version else ()
        found.append(License(family, numbers, LATER if suffix == "+" else suffix.strip("-")))
    return found


def _requested(text: str, refusing: bool) -> list[License]:
    """Return the licenses a condition names: GPL, LGPL and AGPL always, the others only next to
    the word "license" ("works with Apache" names a server); empty if it is not about licenses.
    Refusing the GPL refuses the AGPL too (it asks for more); allowing it does not allow the
    AGPL."""
    lowered = text.casefold()
    is_license = "licen" in lowered or "copyleft" in lowered
    named = [item for item in _named(text) if is_license or item.family in EXACT_NAME]
    families: set[str] = set()
    if is_license and re.search(r"permissive|liberal", lowered):
        families |= FREE
    if "copyleft" in lowered:
        families |= COPYLEFT
    if refusing and "gpl" in {item.family for item in named} | families:
        families.add("agpl")
    return [*named, *(License(family, (), "") for family in sorted(families))]


def _is_one_of(license_: License, requested: list[License]) -> bool | None:
    """Is the tool's license one of these? A version that is named must be the same one; None if
    that cannot be told: GitHub's "GPL-2.0" does not say "only" or "or later"."""
    answers = [_is_same(license_, other) for other in requested]
    return True if True in answers else None if None in answers else False


def _is_same(given: License, asked: License) -> bool | None:
    if given.family != asked.family:
        return False
    if not asked.version:
        return True
    if not given.version:
        return None
    if given.version == asked.version:
        is_plain = not asked.suffix and given.suffix in ("", "only", LATER)
        return True if is_plain or given.suffix == asked.suffix else None
    older = min(given, asked, key=lambda item: item.version)
    return None if older.suffix == LATER else False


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


def _decided(given: list[License | None], requested: list[License], refusing: bool) -> State:
    """Compare. "MIT OR GPL-3.0" (`given` has two) is a choice: it meets a wish for the MIT license,
    but whether it breaks a refusal of the GPL is open."""
    answers = {_is_one_of(item, requested) if item else False for item in given}
    if True in answers and not refusing:
        return "met"
    if len(answers) > 1 or None in answers:
        return "unknown"
    return "violated" if answers == {refusing} else "met"


def license_state(text: str, kind: str, license_: object) -> State | None:
    """Decide a license condition from GitHub's license: a license of a requested family meets a
    `must`, any other known license breaks it; `must_not` and negated conditions ("not GPL") read
    the other way. If GitHub does not know the license (NOASSERTION, none, ?), "unknown": no
    quote and no topic decides a license condition. A version that the condition names must be the
    same ("Apache-2.0" is not Apache-1.1). None if it is not a license statement: the
    tool's own text decides "detects GPL dependencies"."""
    name = str(license_ or "").removesuffix(PACKAGE_RECORD).removesuffix(LICENSE_FILE)
    refusing = _refusing(text, kind)
    if not _is_statement(text):
        return None
    if "copyleft" in text.casefold() and WEAK_COPYLEFT.search(name):
        return "unknown"
    given = [_named(part)[:1] for part in name.split(" OR ")]
    if all(given) and (CLOSED_SOURCE if refusing else OPEN_SOURCE).search(text):
        return "met"  # a known open license, even if the README does not say "open source"
    requested = _requested(text, refusing)
    if not requested:
        return None
    if (
        name.casefold() in UNKNOWN_LICENSE
        or COMPOUND.search(name)
        or ", " in name
        or COMPOUND.search(text)
    ):
        return "unknown"
    # BSL-1.0, CC-BY-4.0: another license
    return _decided([part[0] if part else None for part in given], requested, refusing)


REQUIRED = re.compile(
    r"(?:requires?|needs?|depends\s+on)\s+(?:(?:an?|the)\s+)?([\w.+-]+)(?:\s+(?:package|library))?",
    re.I,
)
PACKAGES = {  # how a thing is called as a package, if not like itself
    "pytorch": {"torch"},
    "redis": {"redis", "ioredis"},
    "postgres": {"pg", "psycopg", "psycopg2", "psycopg2-binary", "asyncpg"},
    "postgresql": {"pg", "psycopg", "psycopg2", "psycopg2-binary", "asyncpg"},
    "mongodb": {"mongodb", "pymongo", "mongoose"},
    "docker": {"docker", "dockerode"},
}
# the package is only the client: a tool that installs it may still run without the service
CLIENTS = frozenset(PACKAGES) - {"pytorch"}


def _depends_on(text: str, candidate: Mapping[str, Any]) -> bool | None:
    """Does the project's own package install the thing of "requires X"? None: not such a
    condition, or nobody read the list."""
    asked, names = REQUIRED.fullmatch(text.strip()), candidate.get("runtime_dependencies")
    if not asked or names is None:
        return None
    wanted = PACKAGES.get(asked[1].casefold(), {asked[1].casefold()})
    return not wanted.isdisjoint(name.casefold() for name in names)


def dependency_note(condition: str, candidate: Mapping[str, Any]) -> str:
    """What the registry says about an exclusion that the text leaves open. It is no proof: a
    program can be needed without being a package."""
    text = condition.removeprefix("not: ")
    notes = ["its package does not install it"] if _depends_on(text, candidate) is False else []
    if others := _other_databases(text, candidate):
        notes.append(f"its text names {', '.join(others)}")
    return f" ({'; '.join(notes)})" if notes else ""


DATABASES = {
    "postgres": "PostgreSQL", "mysql": "MySQL", "mariadb": "MariaDB", "sqlite": "SQLite",
    "mongo": "MongoDB", "mssql": "MSSQL", "redis": "Redis",
}  # fmt: skip


def _other_databases(condition: str, candidate: Mapping[str, Any]) -> list[str]:
    """The databases that the text names if the exclusion is about another one, which it does not
    name: "MySQL, PostgreSQL" beside "requires MongoDB" (LimeSurvey)."""
    read = " ".join(str(candidate.get(field) or "") for field in ("judge_readme", "docs"))
    found = [name for word, name in DATABASES.items() if re.search(rf"\b{word}", read, re.I)]
    asked = [name for word, name in DATABASES.items() if re.search(rf"\b{word}", condition, re.I)]
    return [] if not asked or set(asked) & set(found) or asked == ["Redis"] else found


def written_state(text: str, language: str) -> State | None:
    """Decide "written in Go" from GitHub's language. Another one is only `SUSPECT`: GitHub says
    Python for ty, which is written in Rust."""
    found = re.fullmatch(r"(?:is\s+)?(?:written|implemented|coded)\s+in\s+([\w+#.]+)", text, re.I)
    known = LANGUAGES & {language.casefold()}
    if not found or not known or found[1].casefold() not in LANGUAGES:
        return None
    return "met" if _language(found[1]) == _language(language) else SUSPECT


def runtime_state(condition: Mapping[str, str], candidate: Mapping[str, Any]) -> State | None:
    """Decide "needs Python 3.10 or newer" from the project's own manifest (`runtimes`)."""
    return runtimes.state(condition["text"], condition["kind"], candidate.get("runtimes") or {})


def way_without(condition: Mapping[str, str], candidate: Mapping[str, Any]) -> str:
    """The README heading that answers the exclusion "requires Docker", else empty."""
    asked = REQUIRED.fullmatch(condition["text"].strip())
    if condition["kind"] != "must_not" or not asked:
        return ""
    return (candidate.get("ways_without") or {}).get(asked[1].lower(), "")


def dependencies_state(condition: Mapping[str, str], candidate: Mapping[str, Any]) -> State | None:
    """Decide "no dependencies" and "must not require X" from what the project's
    own package installs; None if the condition is about something else or nobody counted."""
    names = candidate.get("runtime_dependencies")
    if condition["kind"] == "must_not" and _depends_on(condition["text"], candidate):
        thing = REQUIRED.fullmatch(condition["text"].strip())
        return SUSPECT if thing and thing[1].casefold() in CLIENTS else "violated"
    wants_none = NO_DEPENDENCIES if condition["kind"] == "must" else HAS_DEPENDENCIES
    if names is None or condition["kind"] == "job" or not wants_none.fullmatch(condition["text"]):
        return None
    return "violated" if names else "met"


def by_field(candidate: Mapping[str, Any], condition: Mapping[str, str]) -> bool:
    """Does an exact field of GitHub (language, license, dates) decide the condition, whatever the
    README says?"""
    kind, text = condition["kind"], condition["text"]
    return (
        condition.get("field") == "language"
        or ("archived" in candidate and ARCHIVED.fullmatch(text) is not None)
        or (kind == "must" and MAINTAINED.fullmatch(text) is not None)
        or (kind != "job" and license_state(text, kind, candidate.get("license")) is not None)
    )
