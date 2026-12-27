"""What a quick search can tell about exclusions (pure): a tool whose topics or description name
what the need excludes gets a warning and stands behind the others that do the job. That is a
reason to look, no proof: "supports Postgres or Redis" names Redis too. A judge that has a verdict
looked at the exclusions itself."""

import re

from builtalready.core.candidate import Candidate
from builtalready.core.install.package_mentions import install_commands
from builtalready.core.judgment.alternatives import STORES, heading_without, is_optional
from builtalready.core.need import query_conditions
from builtalready.core.result import Result

OWN = frozenset({"sqlite", "memory", "in-memory", "sql"})  # needs no service
README_MAX = 60_000  # characters
LINE_MAX = 400
TO_INSTALL = re.compile(
    r"\b(?:install\w*|quick\s?start|getting\s+started|set\s?up|deploy\w*|docker\w*|usage|run)\b",
    re.I,
)
# what `install_commands` does not know: n8n, gtfs-validator, a program to download
OTHER_WAY = re.compile(
    r"\b(?:npx|bunx|uvx|pipx|java\s+-jar|make\s+install|go\s+install)\b|/releases/(?:latest|download)\b",
    re.I,
)
# "Use Git, Make, OpenSSL and Docker Engine with the Compose plugin."
DOCKER_TOOLS = re.compile(
    r"\s*(?:[-*]\s+)?(?:use|install|have|get)\s[^.]*\bdocker\s+(?:engine|desktop|compose)\b"
    r"(?!.*\b(?:or|optional\w*|if)\b)",
    re.IGNORECASE,
)
DOCKER_RUN = re.compile(r"\s*(?:\$\s*)?(?:sudo\s+)?docker(?:\s+compose|-compose)?\s+(?:run|up)\b")
PREREQUISITES = 15  # lines below the heading
HEADING = re.compile(r"\s{0,3}#{1,6}\s|\s*\*\*[^*]+\*\*:?\s*$")
PREREQUISITE = re.compile(r"\b(?:pre-?requisites?|requirements?)\b", re.IGNORECASE)
ASKED_BEFORE = re.compile(
    r"\b(?:requires?[*_]*:?[*_]*|requirements:|prerequisites?:?|you(?:['\u2019]ll)?\s+(?:will\s+)?need|depends\s+on|must\s+have)\s[^.;]*$",
    re.IGNORECASE,
)
ASKED_AFTER = re.compile(
    r"[^.;]{0,40}\b(?:is|are|be)\s+(?:required|needed|installed)\b", re.IGNORECASE
)
# a way without it, or a sentence about a part
CHOICE = re.compile(
    r"\b(?:no|not|without|optional(?:ly)?|or|either|alternatively|if|instead|recommended|only|tests?|develop\w*|contribut\w*)\b"
    r"|n['\u2019]t\b",
    re.IGNORECASE,
)
# "no Redis", "without needing Redis", "instead of Redis", "a Redis alternative", "Redis-free"
DENIED_BEFORE = re.compile(
    r"\b(?:no|not|non|never|without|instead\s+of|replac\w+|alternatives?\s+(?:to|for)|zero|n['\u2019]t"
    r"|drop-in)\b[\s-]*(?:(?:need\w*|requir\w*|us(?:e|es|ing)|depend\w*|on|for|a|an|any|the)\s+)*$",
    re.IGNORECASE,
)
DENIED_AFTER = re.compile(r"[\s-]*(?:free\b|less\b|alternative|replacement|not\s)", re.IGNORECASE)


def excluded(result: Result) -> frozenset[str]:
    """The things that the need excludes, by name; empty after a verdict."""
    if (result.get("judge") or {}).get("verdict"):
        return frozenset()
    stated = [
        condition["text"]
        for condition in (result.get("spec") or {}).get("must_not", [])
        if condition.get("origin") != "assumed"
    ]
    refused = query_conditions.refused_things(result.get("query", ""))
    names = query_conditions.excluded_names([*stated, *refused])
    return frozenset(names | {name for name in refused if " " in name})


def warnings(candidate: Candidate, names: frozenset[str]) -> list[str]:
    """One warning per excluded thing that the topics (asynq: `redis`) or the description name."""
    topics = {str(topic).lower() for topic in candidate.get("topics") or []}
    description = str(candidate.get("description") or "")
    found = []
    read = candidate.get("readme_exclusions") or {}
    looked = "its README does not say whether it is required"
    if "readme_exclusions" not in candidate:
        looked = "nobody checked whether it is required"
    for name in sorted(names):
        if name.replace(" ", "-") == candidate["name"].rsplit("/", 1)[-1].lower():
            found.append(f"it is what you exclude: {name}")
        elif read.get(name) == "needed":
            found.append(f"its README asks for what you exclude: {name} (maybe for one way only)")
        elif read.get(name) == "optional" or _follows(
            name, topics, description, candidate.get("fork_of")
        ):
            continue
        elif name in topics:
            found.append(f"its topics name what you exclude: {name} ({looked})")
        elif _is_named(description, name):
            found.append(f"its description names what you exclude: {name} ({looked})")
    return found


def _follows(name: str, topics: set[str], description: str, parent: str | None) -> bool:
    """Is it the fork or the successor of the excluded tool (hello-pangea/dnd)? Then it names what
    it replaces, not what it needs."""
    if parent and parent.rsplit("/", 1)[-1].lower() == name:
        return True
    if name in topics and topics & {"fork", "forked"}:
        return True
    heir = r"\b(?:fork|successor|replacement|alternative)\s+(?:of|to|for)"
    said = rf"{heir}\s+(?:\S+\s+)?{re.escape(name)}\b"
    return re.search(said, description, re.IGNORECASE) is not None


def counts_against(candidate: Candidate, names: frozenset[str]) -> bool:
    """Does what it names speak against the tool? Not if it names another store too ("Redis,
    Memcached or memory": rate-limiter-flexible): then the excluded one is a choice."""
    if not warnings(candidate, names):
        return False
    if "needed" in (candidate.get("readme_exclusions") or {}).values() or not names <= STORES:
        return True
    topics = " ".join(str(topic) for topic in candidate.get("topics") or [])
    said = f"{candidate.get('description') or ''} {topics}".lower()
    others = (STORES | OWN) - names
    return not any(re.search(rf"(?<!\w){re.escape(other)}(?!\w)", said) for other in others)


def in_readme(readme: str, names: frozenset[str]) -> dict[str, str]:
    """What the README says about each excluded thing: "needed" (a sentence asks for it, or it
    stands under "Prerequisites") or "optional"; a name that is missing here is open."""
    said = {}
    lines = readme[:README_MAX].splitlines()
    for name in names:
        word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.IGNORECASE)
        close = [line[:LINE_MAX] for line in lines if word.search(line)]
        if heading_without(name, readme) or any(
            is_optional(name, line) for line in lines if len(line) <= LINE_MAX
        ):
            said[name] = "optional"
        elif (
            any(_asks_for(line, word) for line in close)
            or _is_prerequisite(lines, word)
            or (name == "docker" and _is_run_in_docker(readme))
        ):
            said[name] = "needed"
    return said


def _is_run_in_docker(readme: str) -> bool:
    """Is a container the only way to run it that the README shows? A command under "Contributing"
    starts what the tests need (pg-boss)."""
    text = readme[:README_MAX]
    if OTHER_WAY.search(readme) or next(iter(install_commands(text)), None):
        return False
    heading = ""
    for line in text.splitlines():
        if HEADING.match(line):
            heading = line
        elif TO_INSTALL.search(heading) and (DOCKER_RUN.match(line) or DOCKER_TOOLS.match(line)):
            return True
    return False


def _asks_for(line: str, word: re.Pattern[str]) -> bool:
    place = word.search(line)
    if not place or CHOICE.search(line):
        return False
    before, after = line[: place.start()][-60:], line[place.end() :][:60]
    return bool(ASKED_BEFORE.search(before) or ASKED_AFTER.match(after))


def _is_prerequisite(lines: list[str], word: re.Pattern[str]) -> bool:
    """Does it stand in the list under a heading "Prerequisites" or "Requirements"?"""
    left = 0
    for line in lines:
        if HEADING.match(line):
            left = PREREQUISITES if PREREQUISITE.search(line) else 0
        elif left:
            left -= 1
            if word.search(line) and not CHOICE.search(line):
                return True
    return False


def _is_named(text: str, name: str) -> bool:
    """Not if the text denies it once: "cgo-free … it beats the cgo driver too"."""
    places = list(re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE))
    return bool(places) and not any(
        DENIED_BEFORE.search(text[: place.start()]) or DENIED_AFTER.match(text[place.end() :])
        for place in places
    )
