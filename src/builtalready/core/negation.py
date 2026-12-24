"""What a sentence says about a thing: it is there, it is denied, or that is unclear (pure; used
by `evidence`).

Words are kept as they stand (`Tokens.phrases`, quotes are searched there) and once more as they
are read (`Tokens.read`): "coming soon" reads as `PLANNED`, and a negation beside a second one
("cannot be disabled", "does not run without") as `UNCLEAR`. Doubt never helps a tool: what speaks
for it is checked with `careful`, where weak denials ("missing", "planned") and unclear ones count
too; what speaks against it with `PLAIN`. The lists are closed on purpose."""

import re
from typing import NamedTuple

NEGATION_WINDOW = 3  # words before a thing in which a negation belongs to it
SUBJECT_MAX = 5  # words from a thing to its negated predicate ("Windows support is currently not")
SHORT = 4  # words of an insertion ("(experimental)") or of a label ("Not yet supported:")
PLANNED, GONE = "planned", "disabled"
UNCLEAR, HAS_NO, WITHOUT = "\x01", "\x02", "\x03"  # no word of a text
# The Turkish words in these negation lists are on purpose: READMEs and quotes can be Turkish.
NEGATED = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "cannot", "olmadan", "gerektirmez", "desteklemez", "içermez",
                     HAS_NO})  # fmt: skip
PREDICATE_NEGATED = frozenset({"not", "never", "cannot", "değil", "yok", "olmadan", "gerektirmez",
                            "desteklemez", "içermez"})  # fmt: skip  # these come AFTER the word
DENIED = frozenset({"unsupported", "unavailable", "missing", "dropped", "removed", "discontinued",
                    "lacks", "lack", "lacking", "unable", "impossible"})  # fmt: skip
WEAK = DENIED | {PLANNED, "roadmap", "todo", "wip", "upcoming", UNCLEAR, WITHOUT}
# what follows one of these words is another statement
SPLITTING = frozenset({"and", "but", "or", "so", "if", "when", "because", "while", "unless", "as",
                       "where", "since", "until", "although", "though", "ve", "ama"})  # fmt: skip
JOINING = SPLITTING | {"that", "which", "who", "you", "we", "it", "they"}
LINKING = frozenset({"is", "are", "was", "were", "has", "have", "will"})
# "cookie-free", "cookie free": these negate the word before them
TRAILING_NEGATED = frozenset({"free", "less"})
# "Windows support: not yet", "Windows (no)": the answer belongs to the clause before it
ANSWER = re.compile(
    r"\s*(?:[:,(\u2014\u2013]|\s-)\s*(?:not?)(?=\s+(?:yet|available|supported|implemented|planned|"
    r"ready|possible)\b|\s*(?:[\n.,;)]|$))", re.I)  # fmt: skip
FIXES = ((ANSWER, " not"), (r"n['\u2019]t\b", " not"), (r"\bnot only\b", "only"),
            (r"\bfree of\b", "without"),
            (r"\bno-(?=frills|nonsense|fuss|hassle)", ""))  # fmt: skip
READINGS = {
    ("coming", "soon"): PLANNED, ("yet", "to"): PLANNED, ("under", "development"): PLANNED,
    ("in", "development"): PLANNED, ("work", "in", "progress"): PLANNED,
    ("no", "longer"): "not", ("has", "no"): HAS_NO, ("have", "no"): HAS_NO,
    ("fail", "to"): "unable", ("fails", "to"): "unable", ("failed", "to"): "unable",
    ("opt", "out"): GONE, ("opted", "out"): GONE, ("opting", "out"): GONE,
}  # fmt: skip
# with a negation these say that the thing is there: "telemetry cannot be disabled"
KEEPING = re.compile(
    r"optional|(?:disabl|deactivat|avoid|skipp?|stopp?|block|prevent|suppress|bypass|omitt?)"
    r"(?:e|ed|ing|able)?"
)
# after "X is not" these say that X is absent; another word ("not anonymous") leaves it open
ABSENCE = frozenset({"required", "needed", "necessary", "mandatory", "available", "supported",
                     "used", "included", "sent", "collected", "enabled", "installed", "implemented",
                     "possible", "present", "there", "tracked", "stored", "shared", "involved",
                     "part", "allowed", "yet", "need", "require", "requirement", "dependency",
                     "planned", "work", "exist"})  # fmt: skip
PASSING = frozenset({"a", "an", "be", "been", "being", "at", "all", "currently", "ever", "even",
                     "strictly", "officially", "really", "longer"})  # fmt: skip
CLAUSE = re.compile(r"([,;:!?()\n\u2014\u2013]|\.(?=\s|$)|\s-\s)")  # a negation stays inside


class Denials(NamedTuple):
    """The words that deny a thing: shortly before it, after it, and far before it."""

    before: frozenset[str]
    after: frozenset[str]
    far: frozenset[str] = frozenset()


PLAIN = Denials(NEGATED, PREDICATE_NEGATED)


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
        text = re.sub(pattern, replacement, text)
    return re.findall(r"[^\W_]+", text)


def readings(words: list[str]) -> list[str]:
    """Return the words of a clause as they are meant (module docstring)."""
    read = list(words)
    for i, word in enumerate(words):
        for phrase, meaning in READINGS.items():
            if tuple(words[i : i + len(phrase)]) == phrase:
                read[i + (meaning == HAS_NO)] = meaning
        if re.fullmatch(r"(?:turn|switch)(?:ed|ing)?", word) and "off" in words[i + 1 : i + 5]:
            read[i] = GONE
    start = 0
    for end in [i for i, word in enumerate(words) if word in SPLITTING] + [len(words)]:
        part = read[start:end]
        negations = [i for i, word in enumerate(part) if word in NEGATED]
        others = any(word in DENIED or KEEPING.fullmatch(word) for word in part)
        if negations and (others or ("without" in part and len(negations) > 1)):
            hidden = dict.fromkeys(NEGATED | DENIED, UNCLEAR) | {"without": WITHOUT}
            read[start:end] = [hidden.get(word, word) for word in part]
        start = end
    return read


def _is_label(words: list[str]) -> bool:
    """Does a list of what is not there follow ("Not yet supported:", "Roadmap:")?"""
    said = set(words)
    return len(words) <= SHORT and bool(said & WEAK or (said & {"not", "no"} and said & ABSENCE))


def _continued(before: list[_Clause], delimiter: str, words: list[str]) -> _Clause | None:
    """The earlier clause that these words go on with, or None: "Windows support (experimental)
    is not available", "Windows support is, sadly, missing", "Roadmap: Windows"."""
    if not before or not words or re.search(r"[.;!?\n]", delimiter):
        return None
    last, denials = before[-1], PREDICATE_NEGATED | WEAK
    if last.is_label and (":" in delimiter or len(words) <= SHORT):
        return last
    if last.words[-1] in LINKING or (words[0] in WEAK and len(words) <= SHORT):
        return last
    linking = LINKING | ({"does", "do", "can", *PREDICATE_NEGATED} if ")" in delimiter else set())
    if words[0] in linking and denials & set(words[:SHORT]):
        return before[-2] if len(before) > 1 and len(last.words) <= SHORT else last
    is_list = len(last.words) == 1 and words[0] not in LINKING | JOINING | {"does", "do", *NEGATED}
    return last if is_list and denials & set(words[1:SHORT]) else None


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
        if re.search(r"[.;!?\n]", delimiter):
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


def negated_before(haystack: Tokens, i: int, denials: Denials = PLAIN) -> bool:
    """Is there a denial shortly before the word in its clause (`far`: anywhere in the statement;
    "and" right before the word is a list, "macOS and Windows")?"""
    near = max(haystack.head[i], i - NEGATION_WINDOW)
    if denials.before & set(haystack.read[near:i]):
        return True
    start = haystack.head[i]
    if not denials.far or haystack.phrases[i] in SPLITTING:
        return False
    joins = [k for k in range(start, i - 1) if haystack.phrases[k] in JOINING - {"or"}]
    return bool(denials.far & set(haystack.read[joins[-1] if joins else start : i]))


def denied_after(haystack: Tokens, end: int, denials: Denials = PLAIN) -> int | None:
    """Return where the words after `end` in its clause deny what ends there ("... is not"), or
    None. A joining word starts another statement, but not in "Windows and macOS are not"."""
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


def says_absent(haystack: Tokens, at: int) -> bool:
    """Does the negation at `at`, after its subject, say that the subject is not there? "Docker is
    not required" does; "telemetry is not anonymous" does not. The Turkish words need no other."""
    if haystack.read[at] not in {"not", "never", "cannot"}:
        return True
    following = (
        haystack.phrases[i]
        for i in range(at + 1, len(haystack.phrases))
        if haystack.head[i] == haystack.head[at] and haystack.phrases[i] not in PASSING
    )
    word = next(following, None)
    return word is None or word in ABSENCE or word in JOINING
