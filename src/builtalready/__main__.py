"""The `builtalready` command. `builtalready "<need>" [options]` searches (same as `builtalready
find`); every other command is listed in `COMMANDS` and loaded only when it is called."""

import difflib
import importlib
import io
import sqlite3
import sys

from builtalready.core.safe_text import sanitize
from builtalready.infra import errors
from builtalready.infra.net import NotApplicable, Unavailable

FIND = ("builtalready.cli.find", "main")
FORMAT = "https://github.com/AlparslanSemiz/builtalready/blob/main/docs/evaluation.md"
COMMANDS = {  # name: (module, function)
    "find": FIND,
    "exam": FIND,  # `builtalready exam <file>` is `builtalready find --exam <file>`
    "setup": ("builtalready.cli.setup", "setup"),
    "status": ("builtalready.cli.setup", "status"),
    "init": ("builtalready.cli.init", "main"),
    "chose": ("builtalready.cli.history", "chose"),
    "history": ("builtalready.cli.history", "show"),
    "remind": ("builtalready.cli.remind", "main"),  # the plugin's stop hook, not in --help
    "mcp": ("builtalready.cli.mcp_server", "main"),
    "schema": ("builtalready.cli.schema", "main"),
    "news": ("builtalready.news.scan", "main"),
    "build-repositories": ("builtalready.builders.repositories", "main"),
    "build-catalog": ("builtalready.builders.catalog_builder", "main"),
    "build-fresh-catalog": ("builtalready.builders.fresh_builder", "main"),
    "build-needs": ("builtalready.builders.needs_builder", "main"),
    "build-hubs": ("builtalready.builders.hub_builder", "main"),
    "build-embeddings": ("builtalready.builders.embedding_builder", "main"),
    "embedding-search": (
        "builtalready.sources.local.embedding_worker",
        "main",
    ),  # internal
}


INTERNAL = {"find", "remind", "embedding-search"}  # not in --help


def mistyped(argv: list[str]) -> str:
    """The line for a single bare word that is nearly a command, else "": it is searched for all
    the same, because it may be the name of a tool."""
    if not argv or not argv[0].isalpha() or not all(word.startswith("-") for word in argv[1:]):
        return ""
    commands = [name for name in COMMANDS if name not in INTERNAL]
    if argv[0] in COMMANDS or not (near := difflib.get_close_matches(argv[0], commands, 1, 0.75)):
        return ""
    return (
        f'builtalready: searching for the name "{argv[0]}"; did you mean the command "{near[0]}"?'
    )


def route(argv: list[str]) -> tuple[str, str, list[str]]:
    """(module, function, arguments) of a command line."""
    first, rest = (argv[0], argv[1:]) if argv else ("", [])
    if first not in COMMANDS:
        return *FIND, argv
    if first == "exam":
        if not rest or rest[0] in ("-h", "--help"):
            errors.stop(f"usage: builtalready exam <file> [--details] [--no-model]; see {FORMAT}")
        rest = ["--exam", *rest]
    return *COMMANDS[first], rest


def utf8_streams() -> None:
    """Windows: standard input and output in UTF-8. A pipe would get the code page, which cannot
    print every name or description (and JSON readers expect UTF-8); a console has UTF-8."""
    if sys.platform == "win32":
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    """Console entry point. An argument with an invalid byte carries a lone surrogate, which no
    output could write: it becomes `?` here, before anything reads it."""
    utf8_streams()
    given = sys.argv[1:] if argv is None else argv
    argv = [arg.encode("utf-8", "replace").decode() for arg in given]
    if hint := mistyped(argv):
        print(hint, file=sys.stderr)
    module, function, rest = route(argv)
    try:
        getattr(importlib.import_module(module), function)(rest)
    except KeyboardInterrupt:  # a search handles it itself (`cli.find`)
        print("builtalready: interrupted", file=sys.stderr)
        sys.exit(130)
    except (NotApplicable, Unavailable) as error:  # a missing file or extra, or no network
        errors.stop(sanitize(error))
    except (OSError, sqlite3.Error) as error:  # a full disk, no permission, a damaged file
        errors.stop(sanitize(f"{errors.reason_of(error)}: {error}"))


if __name__ == "__main__":
    main()
