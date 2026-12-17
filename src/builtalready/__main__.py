"""The `builtalready` command. `builtalready "<need>" [options]` searches (same as `builtalready
find`); every other command is listed in `COMMANDS` and loaded only when it is called."""

import importlib
import sys

from builtalready.infra import errors
from builtalready.infra.net import NotApplicable, Unavailable

FIND = ("builtalready.cli.find", "main")
COMMANDS = {  # name: (module, function)
    "find": FIND,
    "exam": FIND,  # `builtalready exam <file>` is `builtalready find --exam <file>`
    "setup": ("builtalready.cli.setup", "setup"),
    "status": ("builtalready.cli.setup", "status"),
    "news": ("builtalready.news.scan", "main"),
    "build-catalog": ("builtalready.builders.catalog_builder", "main"),
    "build-fresh-catalog": ("builtalready.builders.catalog_builder", "fresh"),
    "build-needs": ("builtalready.builders.needs_builder", "main"),
    "build-hubs": ("builtalready.builders.hub_builder", "main"),
    "build-embeddings": ("builtalready.builders.embedding_builder", "main"),
    "embedding-search": ("builtalready.sources.embedding_worker", "main"),  # internal, own process
}


def route(argv: list[str]) -> tuple[str, str, list[str]]:
    """(module, function, arguments) of a command line."""
    first, rest = (argv[0], argv[1:]) if argv else ("", [])
    if first not in COMMANDS:
        return *FIND, argv
    return *COMMANDS[first], ["--exam", *rest] if first == "exam" else rest


def main(argv: list[str] | None = None) -> None:
    """Console entry point."""
    module, function, rest = route(sys.argv[1:] if argv is None else argv)
    try:
        getattr(importlib.import_module(module), function)(rest)
    except (NotApplicable, Unavailable) as error:  # a missing file or extra, or no network
        errors.stop(str(error))


if __name__ == "__main__":
    main()
