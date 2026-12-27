"""Does a tool's own text name what the need asks for (pure)? A model says "does the job" for a
general UI kit too; the reader gets the line of the README that names the thing, or hears that
nothing there does."""

import math
import re
from collections import Counter
from typing import NamedTuple

from builtalready.core.judgment.evidence import FILLER, SHORT_FILLER, meaningful, same_stem
from builtalready.core.need import query_conditions
from builtalready.core.texts.readme_text import without_comments

# words of nearly every need; they do not say which thing is wanted
GENERAL = frozenset(
    {"library", "libraries", "tool", "tools", "component", "components", "package", "plugin",
     "framework", "module", "program", "software", "application", "simple", "small", "fast",
     "light", "lightweight", "modern", "good", "best", "open", "source", "free", "easy", "python",
     "javascript", "typescript", "react", "angular", "svelte", "rust", "golang", "java", "kotlin",
     "swift", "ruby", "node", "nodejs", "project", "website", "existing", "make", "makes",
     "side", "server", "client", "generation", "based", "support", "system", "service",
     "using", "generate", "generates", "generator", "create", "creates", "convert",
     "work", "works", "working", "handle", "handling", "accessible", "browser"}
)  # fmt: skip
# "a cookie banner | that blocks analytics until the visitor agrees": the rest is what it does
QUALITIES = frozenset({"accessible", "lightweight"})  # general, but somebody asked for them
UNSAID, STEM = 3, 5  # words that are named; letters that have to stand in the text
COMPARED = 4  # tools whose READMEs were read, at least
# how a need is put, not what a tool can do; the texts have other words for it or none
WORDING = frozenset({"before", "after", "inside", "hosted", "self", "written", "detect", "find",
                     "failed", "compute", "files", "incoming", "stores", "two",
                     "report"})  # fmt: skip
SAID_OTHERWISE = (FILLER | SHORT_FILLER | GENERAL | WORDING) - QUALITIES
CLAUSE = re.compile(r"\s(?:that|which|who|until|when|while|before|after|so|even)\s", re.IGNORECASE)
LINE_MIN, LINE_MAX = 12, 220  # characters of a line that is quoted
LINES = 400  # of the README
ENOUGH = 0.6  # share of the words that a line must name
MARKS = re.compile(r"!?\[([^\]\n]{0,200})\]\([^)\n]{0,500}\)|<[^>\n]{0,300}>|[*_`#>|]+|^\s*[-+]\s+")


class Named(NamedTuple):
    """`line`: the README line that names the thing, if the description does not; `missing`: the
    words that neither the description nor the README has, if they are half of the need or more."""

    line: str
    missing: list[str]


def words(need: str) -> list[str]:
    """The words of the need that name the thing, without its conditions."""
    for phrase in query_conditions.stated(need):
        need = " ".join(need.split()).replace(phrase, " ")
    head = _wanted(CLAUSE.split(need, maxsplit=1)[0])
    return head if len(head) > 1 else _wanted(need)


def _wanted(text: str) -> list[str]:
    return [word for word in dict.fromkeys(meaningful(text)) if word not in GENERAL]


def find(need: str, about: str, readme: str) -> Named:
    """What the description (`about`) and the README say about the thing."""
    wanted = words(need)
    open_ones = _missing(wanted, about)
    if not wanted or len(open_ones) * 2 < len(wanted):
        return Named("", [])
    enough = max(1, math.ceil(len(wanted) * ENOUGH))
    best, most = "", enough - 1
    readme = without_comments(readme)
    for raw in readme.splitlines()[:LINES]:
        line = " ".join(MARKS.sub(r" \1 ", raw[:1000]).split())
        if LINE_MIN <= len(line) <= LINE_MAX and "://" not in line:
            count = len(wanted) - len(_missing(wanted, line))
            if count > most:
                best, most = line, count
    if best:
        return Named(best, [])
    absent = _missing(open_ones, readme)
    is_most = len(absent) * 2 >= len(wanted) and (len(absent) > 1 or len(wanted) == 1)
    return Named("", absent if is_most else [])  # one word alone may only be worded otherwise


def _missing(wanted: list[str], text: str) -> list[str]:
    said = set(re.findall(r"[^\W_]+", text.lower()))
    return [word for word in wanted if not any(same_stem(word, other) for other in said)]


def unsaid(need: str, about: str, readme: str) -> list[str]:
    """The words of the need that stand nowhere in the description and the README: "webp" for an
    image optimizer that keeps the format. Its conditions are named elsewhere."""
    for phrase in query_conditions.stated(need):
        need = " ".join(need.split()).replace(phrase, " ")
    said = f"{about} {without_comments(readme)}".lower()
    words = dict.fromkeys(re.findall(r"[^\W_]{3,}", need.lower()))
    asked = [word for word in words if word not in SAID_OTHERWISE]
    return [word for word in asked if word[:STEM] not in said]


def only_here(unsaid_ones: list[list[str]]) -> list[list[str]]:
    """For each tool, at most `UNSAID` of its unsaid words that most of the others do say: a word
    that no tool has is the need's own way to put it."""
    if len(unsaid_ones) < COMPARED:
        return [[] for _ in unsaid_ones]
    absent = Counter(word for unsaid_words in unsaid_ones for word in unsaid_words)
    most = (len(unsaid_ones) - 1) / 2
    return [
        [word for word in unsaid_words if absent[word] - 1 < most][:UNSAID]
        for unsaid_words in unsaid_ones
    ]
