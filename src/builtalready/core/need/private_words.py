"""Words that the user marks as private in the configuration file (pure): is one of them in a text?

`first` is broad and reads what the user wrote; `pattern` is narrower and reads what is about to be
sent, where the word "arc" must not stop every address with "search" in it."""

import re
import unicodedata

CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
ESCAPED = re.compile(r"\\u([0-9a-fA-F]{4})")  # JSON inside a prompt or a request
# what candidates say of themselves in a prompt is public
PUBLIC = re.compile(r"<<<DATA (\w+)>>>.*?<<<END \1>>>", re.DOTALL)


def _plain(text: str) -> str:
    """One form for "Ş" as one character or two, and for full-width letters."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())


def _joined(text: str) -> str:
    return re.sub(r"[\W_]+", "", _plain(text))


def first(words: list[str], texts: list[str]) -> str:
    """The first word that one of the texts contains, else empty. "Acme-Vault" is found in "acme
    vault" and "AcmeVaults" too."""
    said = " ".join(map(_joined, texts))
    return next((word for word in words if (part := _joined(word)) and part in said), "")


def pattern(words: list[str]) -> re.Pattern[str] | None:
    """What finds the words in outgoing text (`is_in`), None without words."""
    forms = []
    for word in words:
        parts = [part for part in re.split(r"[\W_]+", _plain(CAMEL.sub(" ", word))) if part]
        if parts:
            forms.append(r"[\W_]*".join(map(re.escape, parts)))
    return re.compile(rf"(?<![^\W_])(?:{'|'.join(forms)})s?(?![^\W_])") if forms else None


def is_in(found: re.Pattern[str], text: str) -> bool:
    """Does the outgoing text contain one of the words, outside what candidates say?"""
    text = ESCAPED.sub(lambda code: chr(int(code[1], 16)), PUBLIC.sub(" ", text))
    return found.search(_plain(text)) is not None
