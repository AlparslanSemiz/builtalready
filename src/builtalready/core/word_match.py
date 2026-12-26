"""Matching the words of a query against a text (pure): lower case, rough word roots, a count of
the query words that a text holds."""

import re
from collections.abc import Iterable


def small(text: str) -> str:
    """Lower-case for search: the Turkish capital dotted I (U+0130) becomes a plain i. Python's
    `lower` adds a combining dot (U+0307) that the word pattern splits off ('Izmir' would become
    'zmir'), so the dot is dropped. I is not mapped to the dotless i (English queries would
    break)."""
    return text.lower().replace("\u0307", "")


def words(query: str) -> list[str]:
    """Return the query's words of three or more letters, unique and in order, or the query
    itself if there are none."""
    long_words = [word for word in re.findall(r"\w+", small(query)) if len(word) >= 3]
    return list(dict.fromkeys(long_words)) or [small(query).strip()]


SUFFIX = re.compile(r"(?:ies|es|s|y|ing|ers|er)$")  # rough root: vulnerability ~ vulnerabilities
ROOT_MIN = 4  # a shorter root matches wrongly: string → str (streaming), water → wat (watch)


def root(word: str) -> str:
    """Return the word's rough root: merges → merg. A root has at least `ROOT_MIN` letters (five
    when y drops: proxy → prox would match proximity); ss, us and is are not plurals (class →
    clas would match clash)."""
    suffix = SUFFIX.search(word)
    if not suffix or word.endswith(("ss", "us", "is")):
        return word
    root_length = len(word) - len(suffix.group())
    return word[: suffix.start()] if root_length >= ROOT_MIN + (suffix.group() == "y") else word


def matched(terms: Iterable[str], text: str) -> int:
    """Count the query words whose root starts a word in the text: hook in hooks, code in
    qr-code, vulnerability in vulnerabilities."""
    return sum(bool(re.search(rf"\b{re.escape(root(term))}", small(text))) for term in terms)
