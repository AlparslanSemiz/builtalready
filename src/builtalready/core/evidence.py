"""Checks on the judge's evidence (pure; used by `judging.proven`).

A quote counts only if it appears, on word boundaries, in the candidate's description or README
(in CJK text as a substring of at least `CJK_MIN` letters). It needs two words, and `PHRASE_MIN`
words or `CHARS_MIN` letters unless it names the condition. The tool's name alone is no proof.
Parts cut with "..." need `CHUNK_MIN` words each, in text order. A negation in the `NEGATION_WINDOW`
words before a quote voids it ("Docker required" inside "No Docker required"). Direction follows
the condition's own words (`mention`). Language comes from GitHub's `language` field and license
from GitHub's license (`license_state`), not from quotes."""

import re
from collections.abc import Sequence
from typing import NamedTuple

PHRASE_MIN, CHARS_MIN, CHUNK_MIN, NEGATION_WINDOW, MEANINGFUL_MIN, CJK_MIN = 3, 15, 2, 3, 4, 6
# The Turkish words in these negation lists are on purpose: READMEs and quotes can be Turkish.
NEGATED = frozenset({"no", "not", "without", "never", "none", "neither", "nor", "değil", "yok",
                     "olmadan", "gerektirmez", "desteklemez", "içermez"})  # fmt: skip
FIXES = ((r"n['\u2019]t\b", " not"), (r"\bnot only\b", "only"),
            (r"\bfree of\b", "without"))  # fmt: skip  # "no longer" keeps its "no"
PREDICATE_NEGATED = frozenset({"not", "never", "değil", "yok", "olmadan", "gerektirmez",
                            "desteklemez", "içermez"})  # fmt: skip  # these come AFTER the word
# "cookie-free", "cookie free": these negate the word before them
TRAILING_NEGATED = frozenset({"free", "less"})
# words of 4+ letters that carry no meaning, including the predicate ("requires Docker" → Docker)
FILLER = frozenset({"with", "that", "from", "this", "into", "have", "does", "your", "their",
                   "they", "them", "than", "will", "also", "only", "some", "such", "which",
                   "when", "what", "requires", "required", "require", "requiring", "needs", "need",
                   "uses", "using", "built", "based", "running", "runs"})  # fmt: skip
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
    for pattern, into_place in FIXES:
        text = re.sub(pattern, into_place, text)
    return re.findall(r"[^\W_]+", text)


class Tokens(NamedTuple):
    """A text's words and, for each word, where its clause starts. A negation does not cross a
    comma or full stop ("no cookies, self-hosted" does not negate self-hosting)."""

    phrases: list[str]
    head: list[int]


def tokens(text: str) -> Tokens:
    """Split a text into words with `CLAUSE` boundaries."""
    phrases: list[str] = []
    head: list[int] = []
    for chunk in CLAUSE.split(text):
        new = words_of(chunk)
        head += [len(phrases)] * len(new)
        phrases += new
    return Tokens(phrases, head)


def text(*chunks: str) -> Tokens:
    """Build the words a quote is searched in: description, README and extra evidence only (not
    name, topics or language), joined by `SEPARATOR` so a quote cannot span two parts."""
    result = Tokens([], [])
    for p in chunks:
        n, d = len(result.phrases), tokens(p)
        result.phrases.extend([*d.phrases, SEPARATOR])
        result.head.extend([*(b + n for b in d.head), n + len(d.phrases)])
    return result


def _negated(d: Tokens, i: int) -> bool:
    return bool(NEGATED & set(d.phrases[max(d.head[i], i - NEGATION_WINDOW) : i]))


def _find(chunk: list[str], d: Tokens, head: int, window: bool) -> int | None:
    """Return where the chunk's first match from `head` ends (un-negated if `window`), or None."""
    n = len(chunk)
    for i in range(head, len(d.phrases) - n + 1):
        if d.phrases[i : i + n] == chunk and not (window and _negated(d, i)):
            return i + n
    return None


def is_valid(quote: str, d: Tokens, name: str = "", conditional: bool = False) -> bool:
    """Tell whether a quote is evidence (module docstring); `conditional`: names the condition."""
    if CJK.search(quote):
        joined = "".join(words_of(quote))
        return len(joined) >= CJK_MIN and joined in "".join(d.phrases)
    chunks = [p for p in (words_of(p) for p in ELLIPSIS.split(quote)) if p]
    everything = [s for p in chunks for s in p]
    short = len(everything) < PHRASE_MIN and len("".join(everything)) < CHARS_MIN
    if len(everything) < 2 or (short and not conditional):
        return False
    if set(everything) <= set(words_of(name)) or (
        len(chunks) > 1 and any(len(p) < CHUNK_MIN for p in chunks)
    ):
        return False
    position, window = 0, not NEGATED & set(everything)
    for chunk in chunks:
        if (last := _find(chunk, d, position, window)) is None:
            return False
        position = last
    return True


def topic_satisfies(condition_text: str, topics: Sequence[str]) -> bool:
    """Tell whether every meaningful word of a must condition is in the GitHub topics ("runs on
    Linux" → linux). The repository owner sets topics, so they are proof for a tool with a short
    README. Not used for the job."""
    phrases = [s for s in words_of(condition_text) if len(s) >= MEANINGFUL_MIN and s not in FILLER]
    topic = {s for k in topics for s in words_of(k)}
    return bool(phrases) and all(any(_same_stem(s, k) for k in topic) for s in phrases)


def topic_is_job(job_text: str, topics: Sequence[str]) -> bool:
    """Tell whether all meaningful words of the job (at least two) are in ONE GitHub topic:
    "static site generation" → `static-site-generator`. Words spread over topics are no proof."""
    phrases = _meaningful(job_text)
    return len(phrases) >= 2 and any(
        all(any(_same_stem(s, k) for k in words_of(topic)) for s in phrases) for topic in topics
    )


def _same_stem(a: str, b: str) -> bool:
    """Tell whether two words share a prefix of `MEANINGFUL_MIN`+ letters, shorter word minus 2."""
    n = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return n >= max(MEANINGFUL_MIN, min(len(a), len(b)) - 2)


def _stem(phrase: str) -> str:
    """Strip a negating "-less": "cookieless" → "cookie" (not in short words)."""
    return phrase[:-4] if phrase.endswith("less") and len(phrase) >= MEANINGFUL_MIN + 4 else phrase


def _is_negated(d: Tokens, i: int) -> bool:
    """Tell whether a word is negated in its clause: a negation in the window before it ("no
    tracking cookies"), "free"/"less" right after it ("cookie-free"), a negated predicate within
    two words ("Docker is not required", Turkish "Docker kurulumu gerektirmez") or "-less"."""
    following = [s for s, b in zip(d.phrases[i + 1 : i + 3], d.head[i + 1 : i + 3], strict=True)
           if b == d.head[i]]  # fmt: skip
    extra = _stem(d.phrases[i]) != d.phrases[i] or bool(TRAILING_NEGATED & set(following[:1]))
    return extra or _negated(d, i) or bool(PREDICATE_NEGATED & set(following))


def _meaningful(condition_text: str) -> list[str]:
    """Return the condition's meaningful words, stemmed."""
    ignored = FILLER | NEGATED | TRAILING_NEGATED
    return [
        _stem(s) for s in words_of(condition_text) if len(s) >= MEANINGFUL_MIN and s not in ignored
    ]


def positive_condition(condition_text: str) -> bool:
    """Tell whether the condition wants something present ("no telemetry" wants absence)."""
    phrases = words_of(condition_text)
    return not (NEGATED & set(phrases)) and not any(
        _stem(s) != s or TRAILING_NEGATED & set(phrases[i + 1 : i + 2])
        for i, s in enumerate(phrases)
    )


def text_mentions(job_text: str, d: Tokens) -> bool:
    """Tell whether all meaningful job words (two or more) appear un-negated in the text: a second
    witness when the judge said "met" but copied the quote badly."""
    wanted = _meaningful(job_text)
    return len(wanted) >= 2 and all(
        any(_same_stem(a, _stem(s)) and not _is_negated(d, i) for i, s in enumerate(d.phrases))
        for a in wanted
    )


class Mention(NamedTuple):
    """How a quote mentions the condition: `existing` at least once un-negated; `absent` mentioned
    with a negation in the quote. A long quote can have both; no mention gives neither."""

    existing: bool
    absent: bool


def mention(condition_text: str, quote: str) -> Mention:
    """Return how the quote mentions the condition's words (stem-tolerant; substring in CJK)."""
    d, wanted = tokens(quote), _meaningful(condition_text)
    negated = bool(NEGATED & set(d.phrases))
    if CJK.search(quote):
        passes = any(s in "".join(d.phrases) for s in wanted)
        return Mention(passes and not negated, passes and negated)
    matched = [_is_negated(d, i) for i, s in enumerate(d.phrases)
             if any(_same_stem(a, _stem(s)) for a in wanted)]  # fmt: skip
    return Mention(not all(matched), bool(matched) and (negated or any(matched)))


def directed(condition: dict[str, str], check: dict[str, str], d: Tokens, name: str) -> bool:
    """Tell whether the judge's met/violated is proven: a valid quote (`is_valid`) pointing the
    right way. Must "met" and must_not "violated" need a quote saying what the condition says, the
    other two the opposite. A quote not naming the condition proves only a positive must or the
    job, without a negation. A job "violated" (another kind of tool) needs only a valid quote."""
    kind, state, quote = condition["kind"], check["s"], check["q"]
    if state not in ("met", "violated"):
        return False
    if (kind, state) == ("job", "violated"):
        return is_valid(quote, d, name)
    positive, a = positive_condition(condition["text"]), mention(condition["text"], quote)
    if a == Mention(existing=False, absent=False):
        simple = positive and not NEGATED & set(words_of(quote))
        return kind != "must_not" and state == "met" and simple and is_valid(quote, d, name)
    has_need = positive == ((kind != "must_not") == (state == "met"))
    return (a.existing if has_need else a.absent) and is_valid(quote, d, name, conditional=True)


LANGUAGE_FAMILY = ({"go", "golang"}, {"javascript", "typescript", "node.js", "nodejs", "node"},
              {"python", "jupyter notebook"}, {"shell", "bash"})  # fmt: skip


def _language(name: str) -> object:
    """Return the language's comparison key: its alias family (`LANGUAGE_FAMILY`) or itself."""
    name = name.strip().casefold()
    return next((i for i, family in enumerate(LANGUAGE_FAMILY) if name in family), name)


def language_state(requested: str, language: object) -> str:
    """Decide a language condition from GitHub's `language`: only "met" (same language or alias)
    or "unknown", so a Python tool written in Rust is not eliminated."""
    return "met" if _language(str(language or "")) == _language(requested) else "unknown"


# Build exclusions ("built with Electron", "written in Python"): the README rarely says, GitHub's
# language and topic fields do. "requires Docker" is not one: a docker topic does not mean required.
SUSPECT = "suspect"  # may be a violation: blocks "use", does not eliminate
CONFLICT = "conflict"  # first look proven, full README says violated: blocks "use", not eliminated
BUILD = re.compile(
    r"\b(?:written|implemented|coded|built|based|made|developed)\s+(?:in|with|on|using)\b", re.I
)
LANGUAGES = frozenset(
    {"python", "rust", "go", "golang", "java", "javascript", "typescript", "node", "node.js",
     "nodejs", "ruby", "php", "c", "c++", "c#", "swift", "kotlin", "scala", "perl", "lua",
     "haskell", "elixir", "dart", "shell", "bash"}
)  # fmt: skip


def build_state(text: str, language: object, topics: Sequence[str]) -> str:
    """Decide an excluded way of building. A named framework (not a language) in the GitHub
    topics is "violated". A named language equal to GitHub's language is only `SUSPECT`: GitHub
    says Python for pyright and ty, yet neither is written in Python. Otherwise "unknown". Language
    names are not looked up in topics: a Python checker written in Rust has the topic "python"."""
    if not (m := BUILD.search(text)):
        return "unknown"
    phrases = {s.strip(".,;") for s in text[m.end() :].casefold().split()}
    if {s for s in phrases - LANGUAGES if len(s) >= MEANINGFUL_MIN} & {
        k.casefold() for k in topics
    }:
        return "violated"
    same = any(_language(s) == _language(str(language or "")) for s in phrases & LANGUAGES)
    return SUSPECT if same else "unknown"


# License conditions come from GitHub's license field (SPDX), not from text: that is exact data.
LICENSE_FAMILY = re.compile(
    r"(agpl|lgpl|gpl|mit|apache|bsd|mpl|isc|unlicense|zlib|0bsd|cc0|wtfpl|eupl|epl)(?=v?\d|[^a-z]|$)"
)
FREE = frozenset({"mit", "apache", "bsd", "isc", "unlicense", "zlib", "0bsd", "cc0", "wtfpl"})
COPYLEFT = frozenset({"agpl", "gpl", "lgpl", "eupl"})
OPEN_SOURCE = re.compile(r"\b(?:open[- ]source|foss|libre)\b", re.I)
CLOSED_SOURCE = re.compile(r"\b(?:proprietary|closed[- ]source)\b", re.I)
EXACT_NAME = frozenset({"agpl", "gpl", "lgpl"})  # mean a license even without the word "license"


def _requested_families(text: str) -> set[str]:
    """Return the license families a condition names; empty if not about licenses ("Apache")."""
    small = text.casefold()
    families = {m[1] for m in re.finditer(r"(?<![a-z0-9])" + LICENSE_FAMILY.pattern, small)}
    if "licen" not in small and "copyleft" not in small:
        families &= EXACT_NAME
    elif re.search(r"permissive|liberal", small):
        families |= FREE
    if "copyleft" in small:
        families |= COPYLEFT
    return families | ({"agpl"} if "gpl" in families else set())  # no GPL means no AGPL either


def license_state(text: str, kind: str, license_: object) -> str | None:
    """Decide a license condition from GitHub's license: a matching `must` is met, else violated;
    `must_not` and negated conditions ("not GPL") read the other way. None if not about licenses
    or the license is unknown (NOASSERTION, none, ?): then the quote rule applies."""
    family = LICENSE_FAMILY.match(str(license_ or "").casefold())
    if family and (OPEN_SOURCE if kind == "must" else CLOSED_SOURCE).search(text):
        return "met"  # a known open license, even if the README does not say "open source"
    requested = _requested_families(text)
    if not requested or family is None:
        return None
    opposite = (kind == "must_not") != bool(NEGATED & set(words_of(text)))
    return "met" if (family[1] in requested) != opposite else "violated"
