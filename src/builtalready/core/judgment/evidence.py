"""Checks on the judge's evidence (pure; used by `judging.proven`).

A quote counts only if it appears, on word boundaries, in the candidate's description or README
(in CJK text as a substring of at least `CJK_MIN` letters). It needs two words, and `PHRASE_MIN`
words or `CHARS_MIN` letters unless it names the condition. The tool's name alone is no proof.
Parts cut with "..." need `CHUNK_MIN` words each, in text order. A denial around the quote in the
text voids it ("Docker required" inside "No Docker required", "Windows support" inside "Windows
support is not ready"; `negation`). Direction follows the condition's own words (`mention`). What
GitHub's own fields decide is in `github_facts`."""

import re
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

from builtalready.core.judgment.negation import (
    NEGATED,
    NONE,
    PLAIN,
    TRAILING_NEGATED,
    Tokens,
    View,
    against,
    careful,
    denied_after,
    negated_before,
    says_absent,
    tokens,
    view,
    words_of,
)

TEXT_FIELDS = ("description", "readme", "homepage_and_lists", "docs")  # quotes: only from these
SUSPECT = "suspect"  # may be a violation: blocks "use", does not eliminate
CONFLICT = "conflict"  # first look proven, full README says violated: blocks "use", not eliminated
PHRASE_MIN, CHARS_MIN, CHUNK_MIN, MEANINGFUL_MIN, CJK_MIN = 3, 15, 2, 4, 6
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
SEPARATOR = "\x00"  # between description and README: a quote cannot span both
ELLIPSIS = re.compile(r"\.\.\.|…")


def eliminates(kind: str) -> bool:
    """Tell whether a proven violation of this stated kind eliminates; the job only demotes."""
    return kind != "job"


def text(*chunks: str) -> Tokens:
    """Build the words a quote is searched in: description, README and extra evidence only (not
    name, topics or language), joined by `SEPARATOR` so a quote cannot span two parts."""
    result = Tokens([], [], [])
    for chunk in chunks:
        offset, part = len(result.phrases), tokens(chunk)
        result.phrases.extend([*part.phrases, SEPARATOR])
        result.read.extend([*part.read, SEPARATOR])
        result.head.extend([*(start + offset for start in part.head), offset + len(part.phrases)])
    return result


def _find(chunk: list[str], seen: View, start: int) -> int | None:
    """Return where the chunk's first match from `start` without a denial around it begins."""
    n, words = len(chunk), seen.text.phrases
    for i in range(start, len(words) - n + 1):
        if words[i : i + n] == chunk and not (
            negated_before(seen, i) or denied_after(seen, i + n) is not None
        ):
            return i
    return None


def _places(quote: str, seen: View) -> list[int] | None:
    """Return the places of the quote's words in the text (none for CJK, which is searched as a
    substring), or None if the quote is not there."""
    if CJK.search(quote):
        return [] if "".join(words_of(quote)) in "".join(seen.text.phrases) else None
    places: list[int] = []
    for chunk in filter(None, map(words_of, ELLIPSIS.split(quote))):
        first = _find(chunk, seen, places[-1] + 1 if places else 0)
        if first is None:
            return None
        places += range(first, first + len(chunk))
    return places


def _says_enough(quote: str, name: str, conditional: bool) -> bool:
    """Is the quote long enough, and more than the tool's name (module docstring)?"""
    chunks = [part for part in (words_of(part) for part in ELLIPSIS.split(quote)) if part]
    everything = [word for part in chunks for word in part]
    if CJK.search(quote):
        return len("".join(everything)) >= CJK_MIN
    short = len(everything) < PHRASE_MIN and len("".join(everything)) < CHARS_MIN
    if len(everything) < 2 or (short and not conditional):
        return False
    cut_short = len(chunks) > 1 and any(len(part) < CHUNK_MIN for part in chunks)
    return not cut_short and not set(everything) <= set(words_of(name))


def is_valid(quote: str, haystack: Tokens, name: str = "", conditional: bool = False) -> bool:
    """Tell whether a quote is evidence (module docstring); `conditional`: names the condition."""
    return (
        _says_enough(quote, name, conditional) and _places(quote, view(haystack, PLAIN)) is not None
    )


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


def _is_affixed(haystack: Tokens, i: int) -> bool:
    """Does the word deny itself: "-less", or "free"/"less" right after it ("cookie-free")?"""
    word, after = haystack.phrases[i], haystack.phrases[i + 1 : i + 2]
    is_free = bool(TRAILING_NEGATED & set(after)) and haystack.head[i + 1] == haystack.head[i]
    return _stem(word) != word or is_free


def _is_negated(seen: View, i: int) -> bool:
    """Tell whether a word is denied in its clause: before it ("no tracking cookies"), after it
    ("Docker is not required", Turkish "Docker kurulumu gerektirmez") or in itself."""
    return (
        _is_affixed(seen.text, i)
        or negated_before(seen, i)
        or denied_after(seen, i + 1) is not None
    )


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
    """Tell whether all meaningful job words (two or more) appear undenied in the text: a second
    witness when the judge said "met" but copied the quote badly."""
    wanted, seen = meaningful(job_text), view(haystack, careful(job_text))
    return len(wanted) >= 2 and all(
        any(
            _same_stem(wanted_word, _stem(word)) and not _is_negated(seen, i)
            for i, word in enumerate(haystack.phrases)
        )
        for wanted_word in wanted
    )


class Mention(NamedTuple):
    """How a quote mentions the condition: `existing` at least once undenied; `absent` mentioned
    with a denial that is clear enough (`_is_absent`). A long quote can have both."""

    existing: bool
    absent: bool


def _is_absent(seen: View, i: int, helps: bool) -> bool:
    """Does the clause say that the thing named at `i` is not there? A negation far before the word
    counts, but not of something else ("Windows support is not slow", `says_absent`). What stands
    before the word and helps the tool is taken as it is."""
    said = seen.text
    if _is_affixed(said, i):
        return True
    after = denied_after(seen, i + 1)
    if after is not None and says_absent(said, after, None if helps else i):
        return True
    before = (k for k in range(said.head[i], i) if said.read[k] in seen.denials.before)
    return any(helps or says_absent(said, k, i) for k in before)


def _mention(
    condition_text: str, said: Tokens, places: Sequence[int], helps: bool
) -> Mention | None:
    """Return how the words at `places` mention the condition (stem-tolerant), None if they do
    not. `helps`: it would speak for the tool, so every doubt counts against it (`careful`)."""
    wanted = meaningful(condition_text)
    found = [i for i in places if any(_same_stem(w, _stem(said.phrases[i])) for w in wanted)]
    if not found:
        return None
    there = view(said, careful(condition_text) if helps else PLAIN)
    gone = view(said, PLAIN if helps else against(condition_text))
    return Mention(
        not all(_is_negated(there, i) for i in found),
        any(_is_absent(gone, i, helps) for i in found),
    )


def mention(condition_text: str, quote: str, helps: bool) -> Mention | None:
    """Return how the quote alone mentions the condition, None if not (in CJK by substring)."""
    said = tokens(quote)
    if CJK.search(quote):
        joined, negated = "".join(said.phrases), bool(NEGATED & set(said.phrases))
        found = any(word in joined for word in meaningful(condition_text))
        return Mention(not negated, negated) if found else None
    return _mention(condition_text, said, range(len(said.phrases)), helps)


def names(condition_text: str, quote: str, data: Mapping[str, Any]) -> bool:
    """Does the quote stand in the candidate's text and name the condition, whatever it says?"""
    haystack = text(*(data.get(field, "") for field in TEXT_FIELDS))
    return (
        mention(condition_text, quote, helps=True) is not None
        and _says_enough(quote, data["name"], conditional=True)
        and _places(quote, view(haystack, NONE)) is not None
    )


def directed(condition: dict[str, str], check: dict[str, str], haystack: Tokens, name: str) -> bool:
    """Tell whether the judge's met/violated is proven: a valid quote (`is_valid`) pointing the
    right way, both alone and with the rest of its sentence in the text. Must "met" and must_not
    "violated" need a quote saying what the condition says, the other two the opposite. A quote
    not naming the condition proves only a positive must or the job, without a negation. A job
    "violated" (another kind of tool) needs only a valid quote."""
    kind, state, quote, wanted = condition["kind"], check["s"], check["q"], condition["text"]
    if state not in ("met", "violated"):
        return False
    if (kind, state) == ("job", "violated"):
        return is_valid(quote, haystack, name)
    helps = state == "met"
    denials = careful(wanted) if helps else PLAIN
    positive, mentioned = positive_condition(wanted), mention(wanted, quote, helps)
    side = int(positive != ((kind != "must_not") == helps))  # 0: existing, 1: absent
    # a denial that is to break a condition may stand under another one ("Not supported: ...")
    is_denial = side == 1 and not helps
    places = _places(quote, view(haystack, NONE if is_denial else denials))
    if places is None or not _says_enough(quote, name, conditional=mentioned is not None):
        return False
    if mentioned is None:
        simple = positive and not (denials.before | denials.after) & set(tokens(quote).read)
        return kind != "must_not" and helps and simple
    in_text = _mention(wanted, haystack, places, helps) if places else mentioned
    return mentioned[side] and in_text is not None and in_text[side]
