"""npm packages of one scope that a README only lists side by side (pure; for `ownership`)."""

import re
from collections.abc import Iterable

SCOPE = re.compile(r"@[\w.-]+(?=/)")


def listed_parts(links: Iterable[str], commands: Iterable[str], repo: str) -> set[str]:
    """The names among `links` (badges and registry links) that do not say what to install: the
    first of several parts is any part (`@dnd-kit/abstract` stands before `@dnd-kit/react`). A
    scope that the arguments of an install command name does not count, nor does the part that is
    called like the repository."""
    named = {scope for arguments in commands for scope in SCOPE.findall(arguments)}
    scopes: dict[str, set[str]] = {}
    for link in links:
        if link.startswith("@"):
            scopes.setdefault(link.split("/")[0], set()).add(link)
    main = repo.rsplit("/", 1)[-1].lower()
    parts: set[str] = set()
    for scope, names in scopes.items():
        if len(names) > 1 and scope not in named:
            parts |= names - {f"{scope}/{main}"}
    return parts
