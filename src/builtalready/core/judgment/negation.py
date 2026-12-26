"""What a sentence says about a thing: it is there, it is denied, or that is unclear (pure; used
by `evidence`).

Doubt never helps a tool: what speaks for it is checked with `careful`, where weak denials
("missing", "planned") and unclear ones count too; what speaks against it with `PLAIN`. The words
are in `negation_words`, the splitting of a text into clauses in `clauses`."""

from typing import NamedTuple

from builtalready.core.judgment.clauses import KEEPING, Tokens, words_of
from builtalready.core.judgment.negation_words import (
    ABSENCE,
    DENIED,
    HAS_NO,
    JOINING,
    LACKING,
    NEGATED,
    PASSING,
    PREDICATE_NEGATED,
    SPLITTING,
    UNCLEAR,
    WEAK,
    WITHOUT,
)

NEGATION_WINDOW = 3  # words before a thing in which a negation belongs to it
SUBJECT_MAX = 5  # words from a thing to its negated predicate ("Windows support is currently not")


class Denials(NamedTuple):
    """The words that deny a thing: shortly before it, after it, and far before it."""

    before: frozenset[str]
    after: frozenset[str]
    far: frozenset[str] = frozenset()


PLAIN = Denials(NEGATED, PREDICATE_NEGATED)
NONE = Denials(frozenset(), frozenset())  # only find the quote


def against(condition_text: str) -> Denials:
    """The denials for what speaks against a tool: only a condition that is itself about switching
    off ("telemetry cannot be disabled") is broken by an `UNCLEAR` one."""
    unclear = {UNCLEAR} if any(map(KEEPING.fullmatch, words_of(condition_text))) else set()
    return Denials(NEGATED | DENIED | unclear, PREDICATE_NEGATED | DENIED | unclear)


def careful(condition_text: str) -> Denials:
    """Every denial, for what speaks for a tool; the condition's own words are none ("finds
    missing translations")."""
    weak = WEAK - set(words_of(condition_text))
    before = NEGATED | weak
    after = PREDICATE_NEGATED | (weak - {WITHOUT}) | {HAS_NO}
    return Denials(before, after, far=before - {"without", WITHOUT})


class View(NamedTuple):
    """A text as seen with certain denials; `far` tells for each word whether a denial stands
    anywhere before it in its statement (worked out once: asking per word is quadratic)."""

    text: Tokens
    denials: Denials
    far: list[bool]


def view(haystack: Tokens, denials: Denials) -> View:
    """See a text with these denials. "and" right before a word is a list ("no macOS and Windows"),
    another joining word starts a new statement."""
    far: list[bool] = []
    denied, statement = -1, 0  # the last denial; where the statement of the word starts
    for i, word in enumerate(haystack.phrases if denials.far else ()):
        if i > 1 and (before := haystack.phrases[i - 2]) in JOINING and before != "or":
            statement = i - 2
        since = max(statement, haystack.head[i])
        far.append(denied >= since and word not in SPLITTING)
        if haystack.read[i] in denials.far:
            denied = i
    return View(haystack, denials, far)


def negated_before(seen: View, i: int) -> bool:
    """Is there a denial shortly before the word in its clause, or a `far` one?"""
    near = max(seen.text.head[i], i - NEGATION_WINDOW)
    return not seen.denials.before.isdisjoint(seen.text.read[near:i]) or (
        bool(seen.far) and seen.far[i]
    )


def denied_after(seen: View, end: int) -> int | None:
    """Return where the words after `end` in its clause deny what ends there ("... is not"), or
    None. A joining word starts another statement, but not in "Windows and macOS are not"."""
    haystack, denials, _ = seen
    joined = False
    for i in range(end, min(end + SUBJECT_MAX, len(haystack.phrases))):
        word = haystack.phrases[i]
        if haystack.head[i] != haystack.head[end - 1]:
            return None
        if haystack.read[i] in denials.after:
            is_list = joined and {"are", "support"} & set(haystack.phrases[end:i])
            return i if not joined or is_list else None
        if word in JOINING - {"and", "or"}:
            return None
        joined = joined or word in {"and", "or"}
    return None


def says_absent(haystack: Tokens, at: int, broken: int | None = None) -> bool:
    """Does the negation at `at` say that its subject is not there? "Docker is not required" does;
    "telemetry is not anonymous" does not. The Turkish words need no other. `broken`: the place of
    a thing that a tool must have; for that more words will do ("Windows is not ready", "does not
    natively support Windows"), and so does the thing itself ("not self-hosted")."""
    if haystack.read[at] not in {"not", "never", "cannot"}:
        return True
    wanted = ABSENCE if broken is None else LACKING
    for i in range(at + 1, len(haystack.phrases)):
        if haystack.head[i] != haystack.head[at] or i == broken:
            break
        word = haystack.phrases[i]
        if word not in PASSING and (broken is None or not word.endswith("ly")):
            return word in wanted or word in JOINING
    return True
