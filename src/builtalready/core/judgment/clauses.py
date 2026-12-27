"""A text as words in clauses (pure; used by `negation` and `evidence`).

Words are kept as they stand (`Tokens.phrases`, quotes are searched there) and once more as they
are read (`Tokens.read`): "coming soon" reads as `PLANNED`, and a negation beside a second one
("cannot be disabled", "does not run without") as `UNCLEAR`."""

import re
from typing import NamedTuple

from builtalready.core.judgment.negation_words import (
    ABSENCE,
    AFTER,
    DENIED,
    GONE,
    HAS_NO,
    INSERTED,
    LINKING,
    NEGATED,
    NO_LIST,
    PASSING,
    PLANNED,
    SPLITTING,
    UNCLEAR,
    WEAK,
    WITHOUT,
)

SHORT = 4  # words of an insertion ("(experimental)") or of a label ("Not yet supported:")
# "Windows support: not yet", "Windows (no)": the answer belongs to the clause before it
ANSWER = re.compile(
    r"(?:[:,(\u2014\u2013]|\s-)\s*(?:not?)(?=\s+(?:yet|available|supported|implemented|planned|"
    r"ready|possible)\b|\s*(?:[\n.,;)]|$))", re.I)  # fmt: skip
FIXES = ((ANSWER, " not"), (re.compile(r"n['\u2019]t\b"), " not"),
         (re.compile(r"\bnot only\b"), "only"), (re.compile(r"\bfree of\b"), "without"),
         (re.compile(r"\bno-(?=frills|nonsense|fuss|hassle)"), ""),
         # "finds images which are not exactly the same" (czkawka) says what is found
         (re.compile(r"\bnot (?:exactly|quite|entirely|completely|fully) "
                     r"(?=(?:the )?(?:same|identical|equal)\b)"), "nearly "))  # fmt: skip
WORD = re.compile(r"[^\W_]+")
READINGS = {
    ("coming", "soon"): PLANNED, ("yet", "to"): PLANNED, ("under", "development"): PLANNED,
    ("in", "development"): PLANNED, ("work", "in", "progress"): PLANNED,
    ("out", "of", "scope"): "unsupported", ("beyond", "the", "scope"): "unsupported",
    ("no", "longer"): "not", ("has", "no"): HAS_NO, ("have", "no"): HAS_NO,
    ("fail", "to"): "unable", ("fails", "to"): "unable", ("failed", "to"): "unable",
    ("opt", "out"): GONE, ("opted", "out"): GONE, ("opting", "out"): GONE,
}  # fmt: skip
PHRASES = {  # the readings by their first word
    first: [item for item in READINGS.items() if item[0][0] == first] for first, *_ in READINGS
}
SWITCHING = frozenset({"turn", "turned", "turning", "switch", "switched", "switching"})
# with a negation these say that the thing is there: "telemetry cannot be disabled"
KEEPING = re.compile(
    r"optional|(?:disabl|deactivat|avoid|skipp?|stopp?|block|prevent|suppress|bypass|omitt?)"
    r"(?:e|ed|ing|able)?"
)
STOP = re.compile(r"[.;!?\n]")  # ends a sentence
CLAUSE = re.compile(r"([,;:!?()\n\u2014\u2013]|\.(?=\s|$)|\s-\s)")  # a negation stays inside


class Tokens(NamedTuple):
    """A text's words, for each word where its clause starts, and the words as read. A negation
    does not cross a comma or full stop ("no cookies, self-hosted" does not negate
    self-hosting)."""

    phrases: list[str]
    head: list[int]
    read: list[str]


class _Clause(NamedTuple):
    start: int
    head: int
    words: list[str]  # as read
    is_label: bool


def words_of(text: str) -> list[str]:
    """Return the lower-case words. "n't" becomes "not" and "free of" becomes "without" so
    negations show as words; "not only" is not a negation."""
    text = text.casefold()
    for pattern, replacement in FIXES:
        text = pattern.sub(replacement, text)
    return WORD.findall(text)


def readings(words: list[str]) -> list[str]:
    """Return the words of a clause as they are meant (module docstring)."""
    read = list(words)
    for i, word in enumerate(words):
        for phrase, meaning in PHRASES.get(word, ()):
            if tuple(words[i : i + len(phrase)]) == phrase:
                # "has no telemetry": "has" stays a verb, the reading takes the place of "no"
                place = i + 1 if meaning == HAS_NO else i
                read[place] = meaning
        if word in SWITCHING and "off" in words[i + 1 : i + 5]:
            read[i] = GONE
    if NEGATED.isdisjoint(read):
        return read
    start = 0
    for end in [i for i, word in enumerate(words) if word in SPLITTING] + [len(words)]:
        read[start:end] = _undoubled(read[start:end])
        start = end
    return read


def _undoubled(part: list[str]) -> list[str]:
    """Two negations that belong together become `UNCLEAR`: "cannot be disabled", "cannot run
    without", "is not missing"; not "is not available due to missing drivers"."""
    negations = [i for i, word in enumerate(part) if word in NEGATED]
    if not negations:
        return part
    denials = len(negations) + sum(word in DENIED for word in part)
    if any(map(KEEPING.fullmatch, part)) or ("without" in part and denials > 1):
        hidden = dict.fromkeys(NEGATED | DENIED, UNCLEAR) | {"without": WITHOUT}
        return [hidden.get(word, word) for word in part]
    read = list(part)
    for i in negations:
        governed = next((k for k in range(i + 1, len(part)) if part[k] not in PASSING), i)
        if part[governed] in DENIED:
            read[i] = read[governed] = UNCLEAR
    return read


def _is_label(words: list[str]) -> bool:
    """Does a list of what is not there follow ("Not yet supported:", "Roadmap:")?"""
    said = set(words)
    return len(words) <= SHORT and bool(said & WEAK or (said & {"not", "no"} and said & ABSENCE))


def _continued(before: list[_Clause], delimiter: str, words: list[str]) -> _Clause | None:
    """The earlier clause of the sentence that these words go on with, or None."""
    if not before or not words or STOP.search(delimiter):
        return None
    last = before[-1]
    is_short = len(words) <= SHORT
    # a label and what it is about: "Roadmap: Windows"
    if last.is_label and (":" in delimiter or is_short):
        return last
    # "Windows support is, sadly, missing": the clause before ends in the middle of its predicate
    if last.words[-1] in LINKING:
        return last
    # "Windows support, planned"
    if words[0] in WEAK and is_short:
        return last
    # "Windows support (experimental) is not available": skip the insertion, take its subject
    starts_predicate = words[0] in (INSERTED if ")" in delimiter else LINKING)
    if starts_predicate and AFTER & set(words[:SHORT]):
        last_is_insertion = len(before) > 1 and len(last.words) <= SHORT
        return before[-2] if last_is_insertion else last
    # "Windows, macOS not supported": a list of single words shares one predicate
    is_list_item = len(last.words) == 1 and words[0] not in NO_LIST
    return last if is_list_item and AFTER & set(words[1:SHORT]) else None


def tokens(text: str) -> Tokens:
    """Split a text into words with `CLAUSE` boundaries."""
    result = Tokens([], [], [])
    parts = CLAUSE.split(ANSWER.sub(" not", text))
    sentence: list[_Clause] = []
    delimiter = ""
    for mark, chunk in zip(["", *parts[1::2]], parts[::2], strict=True):
        delimiter += mark
        if not (words := words_of(chunk)):
            continue
        start, read = len(result.phrases), readings(words)
        subject = _continued(sentence, delimiter, read)
        if STOP.search(delimiter):
            sentence = []
        head = subject.head if subject else start
        result.phrases.extend(words)
        result.read.extend(read)
        result.head.extend([start] * len(words))
        if subject:  # an insertion between the two belongs to the clause as well
            result.head[subject.start :] = [head] * (len(result.head) - subject.start)
        is_label = _is_label(read) or bool(subject and subject.is_label)
        sentence.append(_Clause(start, head, read, is_label))
        delimiter = ""
    return result
