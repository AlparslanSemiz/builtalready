"""The English words of a need in another language (pure), searched when no model answers.

Many needs in other languages carry the technical terms in English ("docker olmadan yedekleme
arac\u0131"). Without a word list of the other language, the local catalog is the measure of
what is a word of the field: `counts(words)` gives, per word, how many catalog rows hold the word
itself (not its stem: "cliente" is no "client"; passed in, empty without a catalog). A word
written as a name (KeePass, S3, PDF, or a capital in mid-sentence where capitals are no grammar:
Subsonic) needs `NAME_MIN` rows; any other word needs `COMMON_MIN` rows and three letters. A word
with + or # (C++, C#) is left out: the index cannot count it and the search would look for "c".
The words that count are the terms that `ranking.parse_terms` really searches (no filler, no
"open source"); fewer than two are too little ("Java" for a Subsonic server, or "video" when a
rare name is missed): then nothing is returned and the need is searched as before. Measured on
90 needs in Turkish, German and Spanish against a catalog of 787,554 repositories.
"""

import re
from collections.abc import Callable, Collection, Iterator, Mapping
from typing import NamedTuple

from builtalready.core import ranking
from builtalready.core.query_conditions import (
    AMBIGUOUS,
    GERMAN_WORDS,
    NEGATED,
    OTHER_WORDS,
    TR_WORDS,
    WORD,
)

NAME_MIN = 20
COMMON_MIN = 1000
WORDS_MAX = 40  # words counted per need
WORDS_MIN = 2  # one word alone is too little: the need is searched as written
# German words that tell German apart (capitals are grammar there) and, in lower case, are no
# English term in a need of another language (MIT is the license); words that are English but
# in such a need mostly Spanish: base of "base de datos", real of "tiempo real"
GERMAN_HINTS = frozenset({"ein", "der", "die", "das", "mit", "von", "über"})
HOMOGRAPHS = frozenset({"base", "real"})
FUNCTION_WORDS = NEGATED | OTHER_WORDS | TR_WORDS | AMBIGUOUS | HOMOGRAPHS
SENTENCE_END = (".", "!", "?", ":")
OPENING = " \t\n\"'([{\u00ab\u201c\u201e"  # an opening quote or bracket before a sentence
APOSTROPHE = re.compile(r"['\u2019]")
# French and Italian elisions: the word after the apostrophe counts (l'API, d'audio, un'app)
ELISIONS = frozenset(
    {"l", "d", "j", "m", "n", "s", "t", "c", "qu", "un", "dell", "nell", "sull", "all", "dall"}
)  # fmt: skip
Counts = Callable[[list[str]], Mapping[str, int]]


class Word(NamedTuple):
    """A word of the need, lower-case, and whether it is written as a name."""

    text: str
    named: bool


def english_words(text: str, counts: Counts, dictionary: ranking.Dictionary) -> list[str]:
    """Return the English words of `text` in their order, lower-case and once each: ASCII words
    that are no function word and that enough catalog rows hold, as far as the search uses them
    (`_searched`). A word is cut at an apostrophe (Linux'ta → linux; l'API → api) and split at
    hyphens (Python-Bibliothek → python). Empty if fewer than `WORDS_MIN` terms are left."""
    words = _candidates(text, set(dictionary["filler"]))
    counted = counts([word.text for word in words])
    return _searched([word.text for word in words if _enough(word, counted)], dictionary)


def _searched(words: list[str], dictionary: ranking.Dictionary) -> list[str]:
    """The words whose terms the search really uses (`ranking.parse_terms` of all of them: a
    language name is the filter, "open source" and filler go); [] below `WORDS_MIN` terms."""
    terms, language = ranking.parse_terms(" ".join(words), dictionary)
    if len(terms) + bool(language) < WORDS_MIN:
        return []
    used = {*terms, *([language] if language else [])}
    return [word for word in words if _uses(word, used, dictionary)]


def _uses(word: str, used: set[str], dictionary: ranking.Dictionary) -> bool:
    terms, language = ranking.parse_terms(word, dictionary)
    return bool(used & {*terms, *([language] if language else [])})


def _enough(word: Word, counted: Mapping[str, int]) -> bool:
    if word.named:
        return counted.get(word.text, 0) >= NAME_MIN
    return len(word.text) >= 3 and counted.get(word.text, 0) >= COMMON_MIN


def _candidates(text: str, filler: Collection[str]) -> list[Word]:
    """The words that may be English, once each, at most `WORDS_MAX`."""
    found: dict[str, Word] = {}
    for word in _words(text):
        if word.text in found or word.text in filler or word.text in FUNCTION_WORDS:
            continue
        if word.text in GERMAN_HINTS and not word.named:
            continue
        if any(char.isalpha() for char in word.text) and not set(word.text) & set("+#"):
            found[word.text] = word
    return list(found.values())[:WORDS_MAX]


def _words(text: str) -> Iterator[Word]:
    """Every part of every word of the text, with its name mark."""
    grammar, shouting = _capitals(text)
    for match in WORD.finditer(text):
        before = text[: match.start()].rstrip(OPENING)
        start = not before or before.endswith(SENTENCE_END)
        head, *tail = APOSTROPHE.split(match.group(), maxsplit=1)
        stem = tail[0] if tail and head.casefold() in ELISIONS else head
        for piece in stem.split("-"):
            part = piece.strip(".")
            if len(part) >= 2 and part.isascii():  # before case-folding: ß would become ss
                yield Word(part.lower(), _named(part, start or grammar, shouting))


def _named(part: str, start: bool, shouting: bool) -> bool:
    """Written as a name: a digit; from three letters on (KI, IA, DE are words) mixed case
    (KeePass), capitals unless the whole text is in capitals (PDF), or a capital first letter in
    mid-sentence where capitals are no grammar (`start`)."""
    if any(char.isdigit() for char in part):
        return any(char.isalpha() for char in part)
    if len(part) < 3 or part[1:] == part[1:].lower():
        return not start and len(part) >= 3 and part[0].isupper()
    return not part.isupper() or not shouting


def _capitals(text: str) -> tuple[bool, bool]:
    """(capitals are grammar, the text is in capitals): German, where every noun has a capital,
    or a title with most words capitalised; most words in capitals."""
    words = WORD.findall(text)
    capital = sum(word[:1].isupper() for word in words)
    shouting = sum(word.isupper() for word in words) * 2 > len(words)
    german = bool({word.casefold() for word in words} & GERMAN_WORDS | set(words) & GERMAN_HINTS)
    return german or capital * 2 > len(words), shouting
