"""Checks on the judge's evidence (pure; used by `judging.proven`).

A quote counts only if it appears, on word boundaries, in the candidate's description or README
(in CJK text as a substring of at least `CJK_MIN` letters). It needs two words, and `PHRASE_MIN`
words or `CHARS_MIN` letters unless it names the condition. The tool's name alone is no proof.
Parts cut with "..." need `CHUNK_MIN` words each, in text order. A negation in the `NEGATION_WINDOW`
words before a quote voids it ("Docker required" inside "No Docker required"), and so does a
negated predicate right after it ("Windows support" inside "Windows support is not ready").
Direction follows the condition's own words (`mention`). What GitHub's own fields decide is in
`github_facts`."""

import re
from collections.abc import Sequence
from typing import NamedTuple

SUSPECT = "suspect"  # may be a violation: blocks "use", does not eliminate
CONFLICT = "conflict"  # first look proven, full README says violated: blocks "use", not eliminated
PHRASE_MIN, CHARS_MIN, CHUNK_MIN, NEGATION_WINDOW, MEANINGFUL_MIN, CJK_MIN = 3, 15, 2, 3, 4, 6
SUBJECT_MAX = 5  # words from a thing to its negated predicate ("Windows support is currently not")
# The Turkish words in these negation lists are on purpose: READMEs and quotes can be Turkish.
NEGATED = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "cannot", "olmadan", "gerektirmez", "desteklemez", "içermez"})  # fmt: skip
# "Windows support: not yet", "Windows (no)": the answer belongs to the clause before it
ANSWER = re.compile(
    r"\s*(?:[:,(\u2014\u2013]|\s-)\s*(?:not?)(?=\s+(?:yet|available|supported|implemented|planned|"
    r"ready|possible)\b|\s*(?:[\n.,;)]|$))", re.I)  # fmt: skip
# "cannot run without Docker" requires Docker: the two negations cancel out
DOUBLE = re.compile(
    r"(?:\bcannot|\bnot|n['\u2019]t)\s+((?:be\s+)?(?:run|work|function|start|operate|used?|usable|"
    r"possible)\s+)without\b", re.I)  # fmt: skip
FIXES = ((ANSWER, " not"), (r"n['\u2019]t\b", " not"), (r"\bnot only\b", "only"),
            (r"\bfree of\b", "without"))  # fmt: skip  # "no longer" keeps its "no"
PREDICATE_NEGATED = frozenset({"not", "never", "cannot", "değil", "yok", "olmadan", "gerektirmez",
                            "desteklemez", "içermez"})  # fmt: skip  # these come AFTER the word
# what follows one of these words is another statement
JOINING = frozenset({"and", "but", "or", "so", "if", "when", "that", "which", "who", "because",
                     "while", "unless", "as", "you", "we", "it", "they", "ve", "ama"})  # fmt: skip
# "cookie-free", "cookie free": these negate the word before them
TRAILING_NEGATED = frozenset({"free", "less"})
# words of 4+ letters that carry no meaning, including the predicate ("requires Docker" → Docker)
FILLER = frozenset({"with", "that", "from", "this", "into", "have", "does", "your", "their",
                   "they", "them", "than", "will", "also", "only", "some", "such", "which",
                   "when", "what", "requires", "required", "require", "requiring", "needs", "need",
                   "uses", "using", "built", "based", "running", "runs"})  # fmt: skip
SHORT_FILLER = frozenset({"an", "the", "for", "and", "or", "in", "on", "of", "to", "by", "at",
                         "as", "is", "it", "be", "can", "has", "run", "use", "any", "all", "own",
                         "new", "via", "per", "my", "our", "its", "are", "must",
                         "over", "a", "i", "s"})  # fmt: skip
ENDING = re.compile(rf"(?<=\w{{{MEANINGFUL_MIN}}})(?:s|ed|ing|able)$")  # not in "ios" or "speed"
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]")
CLAUSE = re.compile(r"[,;:!?()\n\u2014\u2013]|\.(?=\s|$)|\s-\s")  # a negation does not cross these
SEPARATOR = "\x00"  # between description and README: a quote cannot span both
ELLIPSIS = re.compile(r"\.\.\.|…")


def eliminates(kind: str) -> bool:
    """Tell whether a proven violation of this stated kind eliminates; the job only demotes."""
    return kind != "job"


def words_of(text: str) -> list[str]:
    """Return the lower-case words. "n't" becomes "not" and "free of" becomes "without" so
    negations show as words; "not only" is not a negation."""
    text = text.casefold()
    for pattern, replacement in FIXES:
        text = re.sub(pattern, replacement, text)
    return re.findall(r"[^\W_]+", text)


class Tokens(NamedTuple):
    """A text's words and, for each word, where its clause starts. A negation does not cross a
    comma or full stop ("no cookies, self-hosted" does not negate self-hosting)."""

    phrases: list[str]
    head: list[int]


def tokens(text: str) -> Tokens:
    """Split a text into words with `CLAUSE` boundaries."""
    words: list[str] = []
    clause_starts: list[int] = []
    for chunk in CLAUSE.split(ANSWER.sub(" not", text)):
        clause_words = words_of(chunk)
        clause_starts += [len(words)] * len(clause_words)
        words += clause_words
    return Tokens(words, clause_starts)


def text(*chunks: str) -> Tokens:
    """Build the words a quote is searched in: description, README and extra evidence only (not
    name, topics or language), joined by `SEPARATOR` so a quote cannot span two parts."""
    result = Tokens([], [])
    for chunk in chunks:
        offset, part = len(result.phrases), tokens(chunk)
        result.phrases.extend([*part.phrases, SEPARATOR])
        result.head.extend([*(start + offset for start in part.head), offset + len(part.phrases)])
    return result


def _negated(haystack: Tokens, i: int) -> bool:
    return bool(NEGATED & set(haystack.phrases[max(haystack.head[i], i - NEGATION_WINDOW) : i]))


def _clause_negated(haystack: Tokens, i: int) -> bool:
    """Is there a negation anywhere before the word in its clause?"""
    return bool(NEGATED & set(haystack.phrases[haystack.head[i] : i]))


def _denied_after(haystack: Tokens, end: int) -> bool:
    """Is what ends before `end` negated by the words after it in its clause ("... is not")? A
    joining word starts another statement, but not in "Windows and macOS are not supported"."""
    joined = False
    for i in range(end, min(end + SUBJECT_MAX, len(haystack.phrases))):
        word = haystack.phrases[i]
        if haystack.head[i] != haystack.head[end - 1]:
            return False
        if word in PREDICATE_NEGATED:
            return not joined or haystack.phrases[i - 1] == "are"
        joined = joined or word in JOINING
    return False


def _find(chunk: list[str], haystack: Tokens, start: int) -> int | None:
    """Return where the chunk's first match from `start` without a negation around it ends."""
    n = len(chunk)
    for i in range(start, len(haystack.phrases) - n + 1):
        if haystack.phrases[i : i + n] == chunk and not (
            _negated(haystack, i) or _denied_after(haystack, i + n)
        ):
            return i + n
    return None


def is_valid(quote: str, haystack: Tokens, name: str = "", conditional: bool = False) -> bool:
    """Tell whether a quote is evidence (module docstring); `conditional`: names the condition."""
    if CJK.search(quote):
        joined = "".join(words_of(quote))
        return len(joined) >= CJK_MIN and joined in "".join(haystack.phrases)
    chunks = [part for part in (words_of(part) for part in ELLIPSIS.split(quote)) if part]
    everything = [word for part in chunks for word in part]
    short = len(everything) < PHRASE_MIN and len("".join(everything)) < CHARS_MIN
    if len(everything) < 2 or (short and not conditional):
        return False
    if set(everything) <= set(words_of(name)) or (
        len(chunks) > 1 and any(len(part) < CHUNK_MIN for part in chunks)
    ):
        return False
    position = 0
    for chunk in chunks:
        if (last := _find(chunk, haystack, position)) is None:
            return False
        position = last
    return True


def topic_satisfies(condition_text: str, topics: Sequence[str]) -> bool:
    """Tell whether every word of a must condition that is no filler, short ones too ("PDF export"),
    is in the GitHub topics, up to an ending ("runs on Linux" → linux). The repository owner sets
    topics, so they are proof for a tool with a short README; a topic never proves an absence ("no
    Docker"). Not used for the job."""
    ignored = FILLER | {word for word in SHORT_FILLER if len(word) < MEANINGFUL_MIN}
    wanted = set(words_of(condition_text)) - ignored
    if not positive_condition(condition_text):
        return False
    topic_words = {word for tag in topics for word in words_of(tag)}
    return any(len(word) >= MEANINGFUL_MIN for word in wanted) and all(
        any(_same_word(word, tag) for tag in topic_words) for word in wanted
    )


def _same_word(left: str, right: str) -> bool:
    """Tell whether two words differ at most in an ending ("self-hosting", "self-hosted"): stricter
    than `_same_stem`, which lets "Java" pass for "javascript". Windows is not a window."""
    if left == right or "windows" in (left, right):
        return left == right
    return _same_stem(left, right) and ENDING.sub("", left) == ENDING.sub("", right)


def topic_is_job(job_text: str, topics: Sequence[str]) -> bool:
    """Tell whether all meaningful words of the job (at least two) are in ONE GitHub topic:
    "static site generation" → `static-site-generator`. Words spread over topics are no proof."""
    wanted = meaningful(job_text)
    return len(wanted) >= 2 and any(
        all(any(_same_stem(word, tag) for tag in words_of(topic)) for word in wanted)
        for topic in topics
    )


def _same_stem(left: str, right: str) -> bool:
    """Tell whether two words share a prefix of `MEANINGFUL_MIN`+ letters, shorter word minus 2.
    Shorter words must be equal."""
    if left == right:
        return True
    shared = next(
        (
            i
            for i, (left_char, right_char) in enumerate(zip(left, right, strict=False))
            if left_char != right_char
        ),
        min(len(left), len(right)),
    )
    return shared >= max(MEANINGFUL_MIN, min(len(left), len(right)) - 2)


def _stem(word: str) -> str:
    """Strip a negating "-less": "cookieless" → "cookie" (not in short words)."""
    return word[:-4] if word.endswith("less") and len(word) >= MEANINGFUL_MIN + 4 else word


def _is_negated(haystack: Tokens, i: int) -> bool:
    """Tell whether a word is negated in its clause: a negation in the window before it ("no
    tracking cookies"), "free"/"less" right after it ("cookie-free"), a negated predicate after
    it ("Docker is not required", Turkish "Docker kurulumu gerektirmez") or "-less"."""
    word, after = haystack.phrases[i], haystack.phrases[i + 1 : i + 2]
    is_free = bool(TRAILING_NEGATED & set(after)) and haystack.head[i + 1] == haystack.head[i]
    return _stem(word) != word or is_free or _negated(haystack, i) or _denied_after(haystack, i + 1)


def meaningful(condition_text: str) -> list[str]:
    """Return the condition's meaningful words, stemmed. Words shorter than `MEANINGFUL_MIN` count
    only if there is no longer one ("requires GPU", "uses S3")."""
    ignored = FILLER | NEGATED | TRAILING_NEGATED | SHORT_FILLER
    words = [word for word in words_of(condition_text) if len(word) > 1 and word not in ignored]
    return [_stem(word) for word in words if len(word) >= MEANINGFUL_MIN] or words


def positive_condition(condition_text: str) -> bool:
    """Tell whether the condition wants something present ("no telemetry" wants absence)."""
    words = words_of(condition_text)
    return not (NEGATED & set(words)) and not any(
        _stem(word) != word or TRAILING_NEGATED & set(words[i + 1 : i + 2])
        for i, word in enumerate(words)
    )


def text_mentions(job_text: str, haystack: Tokens) -> bool:
    """Tell whether all meaningful job words (two or more) appear un-negated in the text: a second
    witness when the judge said "met" but copied the quote badly."""
    wanted = meaningful(job_text)
    return len(wanted) >= 2 and all(
        any(
            _same_stem(wanted_word, _stem(word)) and not _is_negated(haystack, i)
            for i, word in enumerate(haystack.phrases)
        )
        for wanted_word in wanted
    )


class Mention(NamedTuple):
    """How a quote mentions the condition: `existing` at least once un-negated; `absent` mentioned
    with a negation in the quote. A long quote can have both; no mention gives neither."""

    existing: bool
    absent: bool


def mention(condition_text: str, quote: str) -> Mention:
    """Return how the quote mentions the condition's words (stem-tolerant; substring in CJK)."""
    quote_tokens, wanted = tokens(DOUBLE.sub(r"\1with", quote)), meaningful(condition_text)
    negated = bool(NEGATED & set(quote_tokens.phrases))
    if CJK.search(quote):
        found = any(word in "".join(quote_tokens.phrases) for word in wanted)
        return Mention(found and not negated, found and negated)
    found = [
        i
        for i, word in enumerate(quote_tokens.phrases)
        if any(_same_stem(wanted_word, _stem(word)) for wanted_word in wanted)
    ]
    # a negation far before the word counts, but not one in another clause
    absent = any(_is_negated(quote_tokens, i) or _clause_negated(quote_tokens, i) for i in found)
    return Mention(not all(_is_negated(quote_tokens, i) for i in found), absent)


def directed(condition: dict[str, str], check: dict[str, str], haystack: Tokens, name: str) -> bool:
    """Tell whether the judge's met/violated is proven: a valid quote (`is_valid`) pointing the
    right way. Must "met" and must_not "violated" need a quote saying what the condition says, the
    other two the opposite. A quote not naming the condition proves only a positive must or the
    job, without a negation. A job "violated" (another kind of tool) needs only a valid quote."""
    kind, state, quote = condition["kind"], check["s"], check["q"]
    if state not in ("met", "violated"):
        return False
    if (kind, state) == ("job", "violated"):
        return is_valid(quote, haystack, name)
    positive, mentioned = positive_condition(condition["text"]), mention(condition["text"], quote)
    if mentioned == Mention(existing=False, absent=False):
        simple = positive and not NEGATED & set(words_of(quote))
        return kind != "must_not" and state == "met" and simple and is_valid(quote, haystack, name)
    same_direction = positive == ((kind != "must_not") == (state == "met"))
    return (mentioned.existing if same_direction else mentioned.absent) and is_valid(
        quote, haystack, name, conditional=True
    )
