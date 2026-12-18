"""Conditions in the need (pure).

Excluded terms are removed from search queries, so "without Docker" does not pull the excluded tool
up. A language gate also sends queries in other languages and short queries with a negative
condition to the model. The word lists hold general Turkish and English function words on purpose
(they parse Turkish queries); no tool or exam query is named. The Turkish dotless i and the
typographic apostrophe are written as escapes only because ruff flags them as confusable.
"""

import re
from collections.abc import Iterable

NEGATED = frozenset(
    {"without", "no", "not", "except", "excluding", "non", "avoid", "olmas\u0131n", "olmasin",
     "olmadan", "kullanmadan", "gerektirmeyen", "istemeden", "hariç", "haric", "değil", "degil"}
)  # fmt: skip
TR_WORDS = frozenset(  # words that are also English ("her", "de") are left out
    {"ve", "ile", "için", "icin", "bir", "şu", "olan", "gibi", "veya", "laz\u0131m", "lazim",
     "istiyorum", "ar\u0131yorum", "ariyorum", "yapan", "eden", "araç", "arac", "arac\u0131",
     "araci", "kütüphane", "kutuphane", "bana", "nas\u0131l", "nasil", "hangi", "tüm", "tum",
     "çok", "cok", "olmal\u0131", "olmali", "yerel", "dosya", "otomatik", "kendi"}
)  # fmt: skip
# German function words and "tool", "library": capitals there are grammar, not names
GERMAN_WORDS = frozenset(
    {"für", "und", "zum", "zur", "eine", "einen", "einem", "eigenen", "nicht", "ohne", "oder",
     "werkzeug", "bibliothek", "ich", "wir", "brauche", "suche", "möchte"}
)  # fmt: skip
# function words and "tool", "library" of other languages; words that are also English are left out
OTHER_WORDS = GERMAN_WORDS | frozenset(
    {"avec", "dans", "une", "outil", "logiciel", "bibliothèque", "una", "herramienta",
     "biblioteca", "della", "strumento", "libreria", "senza", "uma", "ferramenta",
     # how a request starts in Spanish and Portuguese
     "busco", "buscamos", "quiero", "queremos", "necesito", "necesita", "necesitamos", "quero",
     "preciso"}
)  # fmt: skip
# Spanish function words that are also English words, formats or names (".las" files, LOS, CON,
# the que gem, Las Vegas): two of them count, and only next to a word with a non-ASCII letter
AMBIGUOUS = frozenset({"para", "que", "los", "las", "con"})
TR_SUFFIX = ("lari", "leri", "lar\u0131", "mas\u0131n", "mesin", "madan", "meden", "iyor", "uyor",
             "abilen", "ebilen", "yacak", "yecek", "s\u0131n\u0131", "sini", "\u0131nda",
             "inde")  # fmt: skip
NEGATING_SUFFIX = ("s\u0131z", "siz", "suz", "süz")  # Turkish "-siz": "dependency-free"
WORD = re.compile(r"[\w.+#'\u2019-]+")


def _root(word: str) -> str:
    """Lower-case a word and drop an apostrophe suffix (Docker'siz) and trailing punctuation."""
    return re.split(r"['\u2019]", _fold(word), maxsplit=1)[0].strip(".-")


def _fold(word: str) -> str:
    """Case-fold; the Turkish capital dotted I (U+0130) becomes a plain i, not i + U+0307."""
    return word.casefold().replace("\u0307", "")


def is_non_english(text: str) -> bool:
    """Tell whether the need is probably not in English: at least a third of its words have a
    non-ASCII letter, or one is a common Turkish, German, French, Spanish, Italian or Portuguese
    word or (6+ letters) has a Turkish suffix. A single borrowed word ("naïve bayes classifier
    library") does not count, nor do `AMBIGUOUS` words without a non-ASCII letter ("Las Vegas and
    Los Angeles")."""
    words = [_root(word) for word in WORD.findall(text)]
    foreign = sum(any(char.isalpha() and not char.isascii() for char in word) for word in words)
    if foreign * 3 >= max(len(words), 1):
        return True
    if foreign and sum(word in AMBIGUOUS for word in words) >= 2:
        return True
    common = TR_WORDS | OTHER_WORDS
    return any(word in common or (len(word) >= 6 and word.endswith(TR_SUFFIX)) for word in words)


def is_conditional(text: str) -> bool:
    """Tell whether the text has a negative condition: without, no, a Turkish negation word or
    "-siz" suffix, or "x-free"."""
    for raw in WORD.findall(text):
        base, lower = _root(raw), _fold(raw)
        if (
            base in NEGATED
            or base.endswith("-free")
            or (len(lower) >= 6 and lower.endswith(NEGATING_SUFFIX))
        ):
            return True
    return False


def excluded_phrases(excluded: Iterable[str]) -> set[str]:
    """Return the words of the excluded items, the parts of dotted names and the joined form
    (node.js → node.js, node, js, nodejs)."""
    words: set[str] = set()
    for item in excluded:
        for raw in WORD.findall(item):
            base = _root(raw)
            parts = [part for part in re.split(r"[.+#-]", base) if len(part) >= 2]
            words |= {base, "".join(parts), *parts}
    return words - {""}


def without_exclusions(text: str, excluded: Iterable[str]) -> str:
    """Remove excluded words and negation markers from the text, so they do not reach a search."""
    forbidden = excluded_phrases(excluded)
    if not forbidden:
        return text
    remaining = [word for word in WORD.findall(text) if _root(word) not in forbidden | NEGATED]
    return " ".join(remaining)


def clean_queries(queries: Iterable[str], excluded: Iterable[str]) -> list[str]:
    """Remove excluded words from the model's queries; drop empty and repeated queries."""
    excluded = list(excluded)
    clean = (" ".join(without_exclusions(query, excluded).split()) for query in queries)
    return list(dict.fromkeys(query for query in clean if query))
