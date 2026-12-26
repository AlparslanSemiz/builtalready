"""Files of a repository in a GraphQL answer (pure): the fields that ask for them, their texts, and
which errors mean that GitHub did not read them.

GitHub gives a symbolic link as the path of its target, so the mode is asked with the text."""

import json
from collections.abc import Sequence

SYMBOLIC_LINK = 0o120000
PATH_MAX = 4096  # characters: no path is longer
NOT_IN_A_PATH = frozenset("#<>[]{}()*`|!?,;:\"'=")


def fields(files: Sequence[str]) -> str:
    """The fields of a repository node that read `files` (alias `f<i>`) from its default branch.
    A file that does not exist is null, with a NOT_FOUND error."""
    each = " ".join(
        f"f{i}: file(path: {json.dumps(file)}) {{ mode object {{ ... on Blob {{ text }} }} }}"
        for i, file in enumerate(files)
    )
    return f'head: object(expression: "HEAD") {{ ... on Commit {{ {each} }} }}'


def unix_lines(text: str) -> str:
    """The text with line feeds only. The readers join commands over several lines and split
    paragraphs; a file with Windows line ends would lose both."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def texts(node: object, files: Sequence[str]) -> dict[str, str | None]:
    """{file: text} of the files that a node of `fields(files)` holds (`unix_lines`); None for a
    symbolic link."""
    head = node.get("head") if isinstance(node, dict) else None
    found: dict[str, str | None] = {}
    for i, file in enumerate(files):
        entry = (head or {}).get(f"f{i}") or {}
        text = (entry.get("object") or {}).get("text")
        if entry.get("mode") == SYMBOLIC_LINK:
            found[file] = None
        elif isinstance(text, str):
            found[file] = unix_lines(text)
    return found


def failed(errors: object, alias: str) -> bool:
    """Did GitHub fail to read something of the repository with this alias? NOT_FOUND is an answer;
    an error without a path may concern any repository of the request."""
    return any(
        error.get("type") != "NOT_FOUND" and (error.get("path") or [alias])[0] == alias
        for error in (errors if isinstance(errors, list) else [])
        if isinstance(error, dict)
    )


def looks_like_link(text: str) -> bool:
    """Is a stored README only one line that could be a path? Earlier versions kept the target of
    a symbolic link as the text, without the mode."""
    line = text.strip()
    if not 0 < len(line) <= PATH_MAX or line.endswith(".") or ". " in line:
        return False
    if " " in line and not {"/", "."} & set(line):
        return False  # a few words
    return line.isprintable() and not NOT_IN_A_PATH & set(line)
