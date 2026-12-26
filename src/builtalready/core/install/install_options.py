"""The words after an install command that can be packages (pure; used by `package_mentions`):
not the value of an option, and not the sentence around the command
("pip install foo to get started").

The options with a value are kept per registry (`Registry.valued`): `-f` is `--find-links <url>`
for pip and `--force` for npm. Options that name a package (`npx -p`, `uvx --from`,
`uv run --with`) are left out there on purpose. The pip and uv lists follow their `--help`."""

from collections.abc import Iterator

from builtalready.core.install.registries import Registry

# after the first package (or file of packages) these go on with the sentence; no install command
# has them as arguments
PROSE = frozenset(
    {"a", "after", "again", "an", "and", "any", "are", "as", "at", "before", "but", "by",
     "can", "first", "for", "from", "has", "if", "in", "into", "is", "it", "on", "once", "or",
     "so", "that", "the", "then", "this", "to", "using", "via", "when", "where", "which",
     "while", "will", "with", "within", "you", "your"}
)  # fmt: skip


def arguments(registry: Registry, words: list[str]) -> Iterator[str]:
    """The words after an install command up to the sentence around it (`PROSE`), without the
    values of its options. Of joined short options the last one takes the value (`pip install -Ur
    requirements.txt`)."""
    before, named = "", False
    for word in words:
        is_joined = before[:1] == "-" and before[1:].isalpha() and before not in registry.valued
        option = f"-{before[-1]}" if is_joined else before
        if option in registry.valued:
            named = named or option in registry.from_file
        elif named and word.casefold() in PROSE:
            return
        else:
            named = named or not word.startswith("-")
            yield word
        before = word
