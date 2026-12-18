"""Package names in the texts of Elixir, Erlang and Dart projects (pure): `mix.exs`,
`pubspec.yaml` and the `pubspec.yaml` blocks that a README shows.

A name read here is looked up in its registry and confirmed if the registry points back to the
repository. Anybody can publish a package under any free name and point it at a well-known
repository, so only places where the project itself names a package are read: the `app` and
`package` keys of the project list in `mix.exs` (comments and nested lists do not count), the
top-level `name` of `pubspec.yaml`, and the direct entries of a `dependencies:` or
`dev_dependencies:` block in a README (`sdk: ^3.5.0` under `environment:` is no package). Every
scanner is one linear pass over the text."""

import re

STRING = r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''  # Elixir strings and charlists
STRINGS = re.compile(f"(?s){STRING}")
COMMENTS = re.compile(f"(?s)({STRING})|#[^\n]*")  # `#` inside a string is no comment
OPEN, CLOSE = "[{(", "]})"
MIX_PROJECT = re.compile(r"\bdef\s+project(?:\(\))?\s+do\s*\[")
MIX_PACKAGE = re.compile(r"\bdefp?\s+package(?:\(\))?\s+do\s*\[")
MIX_PACKAGE_KEY = re.compile(r"(?:^|,)\s*package:\s*\[")
MIX_APP = re.compile(r"(?:^|,)\s*app:\s*:(\w+)")  # the Hex name, unless `package` names another
MIX_NAME = re.compile(r"(?:^|,)\s*name:\s*\"(\w+)\"")
PUB_NAME = re.compile(r"""(?m)^(["']?)name\1:[ \t]*["']?([a-z]\w*)""")
PUB_PRIVATE = re.compile(r"""(?m)^(["']?)publish_to\1:[ \t]*["']?none\b""")  # never published
PUB_BLOCK = re.compile(r"[ \t]*(?:dev_)?dependencies:[ \t]*")
PUB_ENTRY = re.compile(r"([a-z]\w*):[ \t]*[\"']?\^\d")  # `dio: ^5.9.0`


def mix_names(text: str) -> list[str]:
    """The Hex name a `mix.exs` states: `name` of the package list, else `app` of the project."""
    plain = COMMENTS.sub(lambda found: found[1] or "", text)
    masked = STRINGS.sub(
        lambda found: found[0][0] + "_" * (len(found[0]) - 2) + found[0][-1], plain
    )
    project = MIX_PROJECT.search(masked)
    if not project:
        return []
    top, children = _top_level(plain, masked, project.end() - 1)
    start = None
    if inline := MIX_PACKAGE_KEY.search(top):
        start = next((index for place, index in children if place == inline.end() - 1), None)
    elif function := MIX_PACKAGE.search(masked):
        start = function.end() - 1
    package = _top_level(plain, masked, start)[0] if start is not None else ""
    found = MIX_NAME.search(package) or MIX_APP.search(top)
    return [found[1]] if found else []


def _top_level(text: str, masked: str, start: int) -> tuple[str, list[tuple[int, int]]]:
    """The text of the list that opens at `start` without its nested parts (their brackets stay),
    and (place in that text, place in `text`) of each nested list. `masked` is `text` with the
    insides of its strings blanked, so a bracket in a string does not count."""
    depth, kept, children = 0, [], []
    for index in range(start, len(masked)):
        char = masked[index]
        if char in CLOSE:
            depth -= 1
            if depth == 0:
                break
        if depth == 1:
            children += [(len(kept), index)] if char == "[" else []
            kept.append(text[index])
        depth += char in OPEN
    return "".join(kept), children


def pub_names(text: str) -> list[str]:
    """The name a `pubspec.yaml` states, unless it is never published (`publish_to: none`)."""
    if PUB_PRIVATE.search(text) or not (found := PUB_NAME.search(text)):
        return []
    return [found[2]]


def pub_dependencies(readme: str) -> list[str]:
    """The packages in the `dependencies:` and `dev_dependencies:` blocks that a README shows:
    only the lines directly under such a header."""
    names: list[str] = []
    header: int | None = None
    child: int | None = None
    for line in readme.splitlines():
        indent = len(line) - len(line.lstrip(" \t"))
        if not line.strip():
            continue
        if header is not None and indent <= header:
            header = None
        if header is None:
            header, child = (indent, None) if PUB_BLOCK.fullmatch(line) else (None, None)
            continue
        child = indent if child is None else child
        if indent == child and (entry := PUB_ENTRY.match(line, indent)):
            names.append(entry[1])
    return names
