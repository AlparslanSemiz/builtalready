"""The model's tool names that no candidate stands for (pure).

In a quick search a name guess is looked up in the local catalog only; a name that is not there
would vanish. `unresolved` keeps a few of them, as the model wrote them, so that a user or an
agent can search for them by name. They are never candidates and take no part in the ranking."""

import re
from collections.abc import Iterable

MOST = 5  # names at most
# plain text, at most 60 characters: letters and digits of any script, `@ # + . _ / -` and spaces;
# nothing that means something in Markdown, HTML or a terminal (`render` escapes it anyway)
SHOWN_NAME = re.compile(r"(?:[^\W_]|@)(?:[^\W_]|[ @#+._/-]){0,59}")


def key(name: str) -> str:
    """A name the way the catalog looks it up: lower case, spaces as dashes."""
    return "-".join(name.lower().split())


def _keys(name: str) -> set[str]:
    """`owner/name` stands for itself and for its repository name, each also without dashes,
    dots and underscores ("String Manipulation" is `StringManipulation`)."""
    whole = key(name).rstrip("/")  # a non-GitHub candidate's visible name ends in "/"
    keys = {whole, whole.rsplit("/", 1)[-1]}
    return keys | {re.sub(r"[-._]", "", part) for part in keys}


def unresolved(guesses: Iterable[object], known: Iterable[str], most: int = MOST) -> list[str]:
    """The guesses (in the model's order, cleaned, each once, at most `most`) that match none of
    the `known` names (candidates, their packages and new names, names already listed, and
    repositories that GitHub does not have) by full name or by repository name. Two guesses are
    the same only by full name (`alice/core` and `bob/core` are two). A guess that is not plain
    text of at most 60 characters is left out."""
    stands_for = {part for name in known for part in _keys(name)}
    names, listed = [], set()
    for guess in guesses:
        name = " ".join(str(guess).split())
        if not SHOWN_NAME.fullmatch(name) or _keys(name) & stands_for:
            continue
        whole = re.sub(r"[-._]", "", key(name))
        if whole not in listed:
            listed.add(whole)
            names.append(name)
    return names[:most]
