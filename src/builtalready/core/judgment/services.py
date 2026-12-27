"""Does a tool start what the need excludes (pure)? A README rarely says "requires ClickHouse", but
the project's compose file starts one."""

import re

from builtalready.core.judgment import evidence
from builtalready.core.judgment.evidence import States
from builtalready.core.need.spec_rules import Condition, shown
from builtalready.core.output_types import Evidence, EvidenceSource

COMPOSE: EvidenceSource = "compose file"
BLOCK = re.compile(r"```[^\n`]*\n([^`]{1,20000})```")
IMAGE = re.compile(r"^[ \t-]{0,40}image:[ \t]{0,20}[\"']?([^\s\"'#]{1,300})", re.MULTILINE)
WORD = re.compile(r"[a-z][a-z0-9]+")
FILE_DEFAULT = re.compile(
    r"\b(?:by default|default (?:configuration|database|storage|backend)|defaults? to)\b[^.]{0,80}"
    r"\b(?:sqlite|duckdb|in-memory|flat files?)\b"
    r"|\bsqlite\b[^.]{0,40}\b(?:by default|is the default)\b",
    re.IGNORECASE,
)
SHORT_NAMES = {"postgresql": "postgres", "mongodb": "mongo", "elastic": "elasticsearch"}


def image_of(exclusion: str, compose_files: list[str]) -> str:
    """The first image in the compose files whose owner or name is a word of the exclusion
    ("requires ClickHouse": `clickhouse/clickhouse-server`), or an empty text. The registry's host
    says nothing (`docker.io/…`), and a part of a name neither ("a server")."""
    words = set(WORD.findall(exclusion.lower()))
    words |= {SHORT_NAMES[word] for word in words if word in SHORT_NAMES}
    words |= {"valkey"} if "redis" in words else set()  # its fork, started in its place
    for text in compose_files:
        for reference in IMAGE.findall(text):
            parts = reference.lower().split("@")[0].split("/")
            if len(parts) > 1 and re.search(r"[.:]", parts[0]):
                parts = parts[1:]
            if words & {part.split(":")[0] for part in parts}:
                return reference
    return ""


def place(source: EvidenceSource) -> str:
    """How a verdict calls the place where a service is started."""
    return "its compose file" if source == COMPOSE else "the compose example in its README"


def compose_examples(readme: str) -> list[str]:
    """The compose files that stand in a README as code blocks."""
    return [block for block in BLOCK.findall(readme) if re.search(r"(?m)^services:", block)]


def compose_paths(readme: str, repo: str) -> list[str]:
    """Paths in this repository that the README links to and that speak of compose, a folder or a
    file: `docker/compose` of paperless-ngx."""
    own = rf"(?:https?://github\.com/{re.escape(repo)}/(?:tree|blob)/[\w.-]+/|\./)?"
    link = rf"\]\({own}((?:[\w-][\w.-]*/)*[\w.-]*compose[\w.-]*)/?\)"
    return list(dict.fromkeys(re.findall(link, readme, re.IGNORECASE)))


def open_exclusions(conditions: list[Condition], states: States) -> list[int]:
    """The stated exclusions that no text settles."""
    return [
        i
        for i, condition in enumerate(conditions, 1)
        if (condition["kind"], condition["origin"]) == ("must_not", "stated")
        and states[i] == "unknown"
    ]


def has_other_default(readme: str) -> bool:
    """Does the README say that it stores its data without a server unless told otherwise? Then an
    example that starts PostgreSQL says little (healthchecks)."""
    return FILE_DEFAULT.search(" ".join(re.sub(r"[*_`]", "", readme).split())) is not None


def suspect(
    conditions: list[Condition],
    states: States,
    compose_files: list[str],
    source: EvidenceSource = COMPOSE,
) -> list[Evidence]:
    """Turn each open exclusion that a compose file starts into `evidence.SUSPECT` (in `states`):
    the service can be optional, so it does not eliminate. Returns the proofs."""
    found: list[Evidence] = []
    for i in open_exclusions(conditions, states):
        if image := image_of(conditions[i - 1]["text"], compose_files):
            states[i] = evidence.SUSPECT
            found.append(
                {
                    "condition": shown(conditions[i - 1]),
                    "kind": "must_not",
                    "state": "suspect",
                    "quote": f"image: {image}"[:240],
                    "source": source,
                }
            )
    return found
