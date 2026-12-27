"""Heavy prerequisites of a tool, read from its README: a database server, a message broker, a
container runtime, a GPU, a Java runtime or an account elsewhere. They are shown as a risk next to
the verdict, because a tool can meet every stated condition and still be too heavy to run.

Only clear statements count: a sentence that says something is required, or a list entry under a
"Requirements" heading. Alternatives ("SQLite or PostgreSQL"), options and negations do not."""

import re
from collections.abc import Iterator

from builtalready.core.texts.readme_text import without_comments

COMPONENTS = {  # shown name: how a README writes it
    "PostgreSQL": r"postgres(?:ql)?",
    "MySQL": r"mysql|mariadb",
    "MongoDB": r"mongo(?:db)?",
    "Redis": r"redis|valkey",
    "Elasticsearch": r"elasticsearch|opensearch",
    "ClickHouse": r"clickhouse",
    "Kafka": r"kafka",
    "RabbitMQ": r"rabbitmq",
    "Docker": r"docker(?: compose|-compose)?",
    "Kubernetes": r"kubernetes|k8s",
    "Java": r"java|jvm|jre|jdk|openjdk",
    "a GPU": r"gpu|cuda|nvidia",
    "an API key": r"api[ -]keys?|access ?keys?",
}
WORDS = {
    name: re.compile(rf"(?<![\w.-])(?:{pattern})(?![\w-])", re.I)
    for name, pattern in COMPONENTS.items()
}
REQUIRED = re.compile(
    r"\b(?:requires?|required|depends on|you(?:'ll| will)? need)\b|^\W*prerequisites?:", re.I
)
WEAK = re.compile(  # alternatives, options, negations, other tools, steps for contributors
    r"\b(?:or|either|if|optional(?:ly)?|recommended|alternatively|instead|e\.g|for example|not|no|"
    r"without|never|like|unlike|existing|traditional(?:ly)?|other|doesn['\u2019]t|don['\u2019]t|supports?|tests?|develop(?:ment|ing)?|"
    r"build(?:ing)?|contribut\w+)\b|^\W*using\b",
    re.I,
)
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
REQUIREMENTS = re.compile(
    r"^\W*(?:system |minimum |runtime )?(?:requirements?|prerequisites?|dependencies)\W*$", re.I
)
LINK = "]("
OPTION = re.compile(r"^\W*--?\w[\w-]*(?:[ =]\S+)?\W*$")  # a line with nothing but a flag
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE = re.compile(r"(?<=[.;!?])\s")
README_MAX = 60_000  # characters that are looked at
LINE_MAX = 400  # characters of one line


MATURITY = re.compile(
    r"\b(?:is|in|still|currently|now) (?:in )?(?:an? )?(?:early |active |public |private )?"
    r"(alpha|beta)\b(?! channel)|\b(?:pre-)?(alpha|beta) (?:software|stage|quality|state|status)\b"
    r"|\b(?:not (?:yet )?(?:ready for production|production[- ]ready))\b"
    r"|\bstatus\s?[:\u2013-]\s?(?:[\w.-]+ ){0,2}(alpha|beta)\b(?! channel)"  # office-kit/xlsx
    r"|(?:^|\.\s)(experimental)\b(?! support)"
    r"|\b(?:is|still|currently) (?:highly |very )?(experimental)\b"
    # "The v4.0 series is provided as a pre-release": the README is ahead of what gets installed
    r"|\b(?:is|are) (?:still |currently )?(?:(?:provided|available) as |in )?"
    r"(?:an? )?(pre-?release)\b"
    r"|\b(?:do not|don['\u2019]t) use (?:it|this(?: \w+)?|v?\d[\w.]*) in production\b",
    re.I,
)
AHEAD = "its README describes a pre-release: the version that gets installed may lack what it says"
NOTICE_MAX = 3000  # characters: such a notice stands near the top


def unfinished(text: str) -> str:
    """What the project says of its own maturity, such as "alpha", "experimental" or "not ready for
    production"; empty if it says nothing."""
    plain = " ".join(re.sub(r"[*_`#>]", " ", text[:NOTICE_MAX]).split())
    if not (found := MATURITY.search(plain)):
        return ""
    return (next(filter(None, found.groups()), "") or "not ready for production").lower()


def maturity_note(said: str) -> str:
    """`unfinished` as a sentence. A README of 4.0 proves nothing about the 3.11 that `pip install
    APScheduler` brings, however well known the project is."""
    return AHEAD if said.replace("-", "") == "prerelease" else f"the project calls itself {said}"


def heavy(readme: str) -> list[str]:
    """The heavy components that the README clearly requires, in the order of `COMPONENTS`. What
    stands under a heading about the component itself ("Docker" > "Requirements") belongs to that
    way of running the tool and does not count."""
    found: set[str] = set()
    option = False  # does the line describe an option (`--faiss-cuda`) that stands before it?
    for headings, line in _lines(without_comments(readme)[:README_MAX]):
        if OPTION.match(line):
            option = True
            continue
        if option and line.strip():
            option = False
            continue
        listed = bool(headings and REQUIREMENTS.match(headings[-1][1]) and ITEM.match(line))
        if ITEM.match(line) and LINK in line and not listed:
            continue  # an entry about another page or product: "[Desktop app](…) (needs Docker)"
        for sentence in SENTENCE.split(line[:LINE_MAX]):
            if (listed or REQUIRED.search(sentence)) and not WEAK.search(sentence):
                found |= {
                    name
                    for name, pattern in WORDS.items()
                    if pattern.search(sentence)
                    and not any(pattern.search(title) for level, title in headings if level > 1)
                }
    return [name for name in COMPONENTS if name in found]


def _lines(readme: str) -> Iterator[tuple[list[tuple[int, str]], str]]:
    """Text lines outside code blocks, each with the (level, title) of the headings above it."""
    headings: list[tuple[int, str]] = []
    fenced = False
    for line in readme.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif fenced:
            continue
        elif found := HEADING.match(line):
            level = len(found[1])
            headings = [heading for heading in headings if heading[0] < level] + [(level, found[2])]
        else:
            yield headings, line
