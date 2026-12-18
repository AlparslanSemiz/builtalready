"""The English words of a need in another language (pure), searched when no model answers.

Many needs in other languages carry the technical terms in English ("docker olmadan yedekleme
arac\u0131"). Without a word list of the other language, the local catalog is the measure of
what is a word of the field: `rows(word)` is the number of catalog rows that hold it (passed in;
0 without a catalog). A word written as a name (KeePass, S3, C#, or a capital in mid-sentence:
Subsonic) needs `NAME_MIN` rows; any other word needs `COMMON_MIN` rows and three letters, which
keeps "linux" and "streaming" and drops the function words that many catalog rows in other
languages hold ("de", "en", "un"). Measured on 90 needs in Turkish, German and Spanish against a
catalog of 787,554 repositories; a word that the catalog's stemmer ties to an English one
("cliente") still passes, and a rare name written in lower case ("ffmpeg") does not.
"""

import re
from collections.abc import Callable, Collection, Iterator

from builtalready.core.query_conditions import NEGATED, OTHER_WORDS, TR_WORDS, WORD

NAME_MIN = 50
COMMON_MIN = 3000
FUNCTION_WORDS = NEGATED | OTHER_WORDS | TR_WORDS
SENTENCE_END = (".", "!", "?", ":", ";")


def english_words(text: str, rows: Callable[[str], int], filler: Collection[str] = ()) -> list[str]:
    """Return the English words of `text` in their order, lower-case and once each: ASCII words
    that are no function word (`filler`: the English ones of the dictionary) and that enough
    catalog rows hold. A word is cut at an apostrophe (Linux'ta → linux) and split at hyphens
    (Python-Bibliothek → python). Empty if none is left."""
    words: list[str] = []
    for word, named in _words(text):
        if word in words or word in filler or word in FUNCTION_WORDS:
            continue
        if not word.isascii() or not any(char.isalpha() for char in word):
            continue
        if (named or len(word) >= 3) and rows(word) >= (NAME_MIN if named else COMMON_MIN):
            words.append(word)
    return words


def _words(text: str) -> Iterator[tuple[str, bool]]:
    """(lower-case word, written as a name) for every part of every word of the text."""
    for match in WORD.finditer(text):
        before = text[: match.start()].rstrip()
        start = not before or before.endswith(SENTENCE_END)
        stem = re.split(r"['\u2019]", match.group(), maxsplit=1)[0]
        for piece in stem.split("-"):
            part = piece.strip(".")
            if len(part) >= 2:
                yield part.casefold(), _named(part, start)


def _named(part: str, start: bool) -> bool:
    """Written as a name: a digit, + or #, a capital after the first letter, or a capital first
    letter in mid-sentence."""
    if any(char.isdigit() or char in "+#" for char in part) or part[1:] != part[1:].lower():
        return True
    return part[0].isupper() and not start
