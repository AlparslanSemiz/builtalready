"""Conditions in the need (pure).

Excluded terms are removed from search queries, so "without Docker" does not pull the excluded
tool up. A language gate also sends Turkish queries and short queries with a negative condition
to the model. The word lists hold general Turkish and English function words on purpose (they
parse Turkish queries); no tool or exam query is named. The Turkish dotless i and the typographic
apostrophe are written as escapes only because ruff flags them as confusable.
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
TR_SUFFIX = ("lari", "leri", "lar\u0131", "mas\u0131n", "mesin", "madan", "meden", "iyor", "uyor",
             "abilen", "ebilen", "yacak", "yecek", "s\u0131n\u0131", "sini", "\u0131nda",
             "inde")  # fmt: skip
NEGATING_SUFFIX = ("s\u0131z", "siz", "suz", "süz")  # Turkish "-siz": "dependency-free"
WORD = re.compile(r"[\w.+#'\u2019-]+")


def _root(word: str) -> str:
    """Lower-case a word and drop an apostrophe suffix (Docker'siz) and trailing punctuation."""
    return re.split(r"['\u2019]", word.casefold(), maxsplit=1)[0].strip(".-")


def is_non_english(text: str) -> bool:
    """Tell whether the need is probably not in English: at least a third of its words have a
    non-ASCII letter, or one is a common Turkish word or (6+ letters) has a Turkish suffix. A
    single borrowed word ("naïve bayes classifier library") does not count."""
    words = [_root(s) for s in WORD.findall(text)]
    foreign = sum(any(h.isalpha() and not h.isascii() for h in s) for s in words)
    if foreign * 3 >= max(len(words), 1):
        return True
    return any(s in TR_WORDS or (len(s) >= 6 and s.endswith(TR_SUFFIX)) for s in words)


def is_conditional(text: str) -> bool:
    """Tell whether the text has a negative condition: without, no, a Turkish negation word or
    "-siz" suffix, or "x-free"."""
    for raw in WORD.findall(text):
        s, lower = _root(raw), raw.casefold()
        if (
            s in NEGATED
            or s.endswith("-free")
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
            s = _root(raw)
            parts = [p for p in re.split(r"[.+#-]", s) if len(p) >= 2]
            words |= {s, "".join(parts), *parts}
    return words - {""}


def without_exclusions(text: str, excluded: Iterable[str]) -> str:
    """Remove excluded words and negation markers from the text, so they do not reach a search."""
    forbidden = excluded_phrases(excluded)
    if not forbidden:
        return text
    remaining = [s for s in WORD.findall(text) if _root(s) not in forbidden | NEGATED]
    return " ".join(remaining)


def clean_queries(queries: Iterable[str], excluded: Iterable[str]) -> list[str]:
    """Remove excluded words from the model's queries; drop empty and repeated queries."""
    excluded = list(excluded)
    clean = (" ".join(without_exclusions(q, excluded).split()) for q in queries)
    return list(dict.fromkeys(q for q in clean if q))
