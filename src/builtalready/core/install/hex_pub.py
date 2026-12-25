"""Package names in the texts of Elixir, Erlang and Dart projects (pure): `mix.exs`,
`pubspec.yaml` and the `pubspec.yaml` blocks that a README shows.

Every pattern is anchored or bounded so that it runs in linear time on hostile text, and the scan
is one forward pass over the lines."""

import re

NAMES = 3  # candidates of one mix.exs
MIX_NAME = re.compile(r"\bname:[ \t]*\"([a-z][a-z0-9_]*)\"")
MIX_APP = re.compile(r"\bapp:[ \t]*:([a-z][a-z0-9_]*)\b")
PUB_NAME = re.compile(r"""(?m)^(["']?)name\1:[ \t]*["']?([a-z]\w*)""")
PUB_PRIVATE = re.compile(r"""(?m)^(["']?)publish_to\1:[ \t]*["']?none\b""")  # never published
FENCE = re.compile(r"[ \t]*(?:```|~~~)")
PUB_BLOCK = re.compile(r"[ \t]*(?:dev_)?dependencies:[ \t]*(?:#.*)?")
PUB_ENTRY = re.compile(r"([a-z]\w*):[ \t]*[\"']?\^\d")  # `dio: ^5.9.0`


def mix_names(text: str) -> list[str]:
    """Candidates for the Hex name in a `mix.exs`: every `name: "x"`, then every `app: :x` that
    no `#` precedes on its line. A candidate counts only if the Hex record points back to this
    repository, so one from a string or another function is harmless: it is no package of this
    repository and stays unconfirmed, or it is one (an old name) and is right to show."""
    names: list[str] = []
    apps: list[str] = []
    for line in text.splitlines():
        code = line.split("#", 1)[0]
        names += MIX_NAME.findall(code)
        apps += MIX_APP.findall(code)
    return list(dict.fromkeys(names + apps))[:NAMES]


def pub_names(text: str) -> list[str]:
    """The name a `pubspec.yaml` states, unless it is never published (`publish_to: none`)."""
    if PUB_PRIVATE.search(text) or not (found := PUB_NAME.search(text)):
        return []
    return [found[2]]


def pub_dependencies(readme: str) -> list[str]:
    """The packages directly under a `dependencies:` or `dev_dependencies:` header that a README
    shows (`sdk: ^3.5.0` under `environment:` is no package). Blank and comment lines change
    nothing; a code fence, or a line not indented deeper than the header, ends the block."""
    names: list[str] = []
    header: int | None = None
    child: int | None = None
    for line in readme.splitlines():
        code = line.lstrip(" \t")
        indent = len(line) - len(code)
        if not code or code.startswith("#"):
            continue
        if FENCE.match(line) or (header is not None and indent <= header):
            header = None
        if header is None:
            header, child = (indent, None) if PUB_BLOCK.fullmatch(line) else (None, None)
            continue
        child = indent if child is None else child
        if indent == child and (entry := PUB_ENTRY.match(code)):
            names.append(entry[1])
    return names
