"""Does a word of the need name a programming language, or is it an ordinary word? (pure)

"Go back" is no Go tool, and a node can stand in a graph. The language filter hides every tool in
another language, so a wrong filter costs more than a missing one: a word in doubt is no filter.

- Go and Node are a filter only with a sign that the language is meant. For both: a word such as
  "in" or "for" before it, a thing made of code after it ("go package"), or a capital letter
  inside a sentence. For Go also: it starts the need, or the need is a bare list of words ("http
  router go"). For Node these two prove nothing: nouns stand beside "node" in any list ("node
  graph editor").
- Every other word of the dictionary is the language, unless a word of `OTHER_SENSE` is there.
- A language that the need excludes ("a wiki without java") is no filter and is not searched for."""

import re
from collections.abc import Sequence
from typing import Literal

Sense = Literal[
    "language", "verb", "word"
]  # "verb": says nothing, or is excluded; "word": worth searching for

NEGATIONS = frozenset({"no", "non", "not", "without"})
NEGATIONS_AFTER = frozenset(
    {"gerektirmesin", "gerektirmeyen", "olmas\u0131n", "olmasin", "olmadan", "istemeden",
     "kullanmas\u0131n", "kullanmadan", "istemesin", "hariç", "değil"}
)  # fmt: skip
ARTICLES = frozenset({"a", "an", "any", "the"})
MARKERS = frozenset({"in", "for", "using", "with"})
CODE_THINGS = frozenset(
    {"app", "application", "applications", "apps", "backend", "code", "js", "lib", "libraries",
     "library", "module", "modules", "package", "packages", "program", "programs", "project",
     "projects", "runtime", "script", "scripts", "sdk", "struct", "structs"}
)  # fmt: skip
# words that follow the verb "go"
AFTER_VERB = frozenset(
    {"across", "ahead", "along", "around", "away", "back", "backward", "beyond", "directly", "down",
     "faster", "forward", "home", "into", "live", "missing", "off", "offline", "online", "out",
     "over", "stale", "straight", "there", "through", "under", "up", "viral", "without", "wrong"}
)  # fmt: skip
# "go to typescript" can be a converter, "go game engine" the board game or a library
DOUBTFUL_AFTER_GO = frozenset({"from", "game", "games", "to"})
# one of these makes a need a sentence, where a lone "go" may be the verb
SENTENCE_WORDS = frozenset(
    {"a", "an", "and", "are", "can", "do", "does", "how", "i", "if", "is", "it", "let", "lets",
     "make", "my", "of", "on", "or", "our", "should", "so", "that", "the", "their", "them", "they",
     "this", "to", "we", "what", "when", "where", "which", "will", "you", "your"}
)  # fmt: skip
# anywhere in the need, these say that the word means something else
OTHER_SENSE = {
    "go": frozenset({"baduk", "board", "sgf", "weiqi"}),
    "node": frozenset({"cluster", "graph", "k8s", "kubernetes"}),
    "ruby": frozenset({"furigana", "gemstone", "kanji", "pinyin"}),
    "rust": frozenset({"corrosion", "stain", "stains", "steel"}),
}


def written_as_names(need: str) -> set[str]:
    """Return the words (lower case) that have a capital letter inside a sentence: "a Go linter".
    The first word of a sentence does not count, nor does a need written in title case."""
    inner = re.findall(r"(?<![.!?:]\s)(?<!^)\b[^\W\d_][\w-]*", need)
    names = {word.lower() for word in inner if word[0].isupper()}
    return names if sum(word[0].islower() for word in inner) * 2 > len(inner) else set()


def sense(words: Sequence[str], place: int, names: set[str]) -> Sense:
    """Tell what the word at `place` means. `words` are all words of the need in lower case,
    `names` those that are `written_as_names`."""
    word = words[place]
    if _is_excluded(words, place):
        return "verb"
    before = words[place - 1] if place else ""
    after = words[place + 1] if place + 1 < len(words) else ""
    if word == "node" and after == "js":
        return "language"
    if not OTHER_SENSE.get(word, frozenset()).isdisjoint(words):
        return "word"
    if word == "go":
        return _sense_of_go(words, before, after, names)
    if word == "node":
        # "for node failures" is about a machine: the need or its part must end with the word
        ends = before in MARKERS and (not after or after in SENTENCE_WORDS | MARKERS)
        return "language" if ends or after in CODE_THINGS or word in names else "word"
    return "language"


def is_of_a_client(need: str, language: str | None) -> bool:
    """Does the language say only what a client is written in ("a flag service with a Go SDK")?"""
    if not language:
        return False
    after = r"\s+(?:sdks?|clients?|bindings?|agents?|api)\b"
    return (
        re.search(rf"\b(?:with|and|has)\b[^,.;]*\b{re.escape(language)}{after}", need, re.I)
        is not None
    )


def _is_excluded(words: Sequence[str], place: int) -> bool:
    """Tell whether a negation stands before the word ("without java", "not in java") or, in
    Turkish, after it ("java gerektirmesin")."""
    if words[place + 1 : place + 2] and words[place + 1] in NEGATIONS_AFTER:
        return True
    start = place - 1
    if start > 0 and words[start] in MARKERS | ARTICLES:
        start -= 1
    return start >= 0 and words[start] in NEGATIONS


def _sense_of_go(words: Sequence[str], before: str, after: str, names: set[str]) -> Sense:
    if after in AFTER_VERB or before == "one":  # "in one go"
        return "verb"
    if after in DOUBTFUL_AFTER_GO:
        return "word"
    is_marked = before in MARKERS or after in CODE_THINGS or "go" in names
    is_bare_list = SENTENCE_WORDS.isdisjoint(words)
    return "language" if is_marked or not before or is_bare_list else "word"
