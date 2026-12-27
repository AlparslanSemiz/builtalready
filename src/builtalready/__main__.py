"""The `builtalready` command. `builtalready "<need>" [options]` searches (same as `builtalready
find`); every other command is listed in `COMMANDS` and loaded only when it is called. Import only
what every command needs here: it delays each of them."""

import importlib
import io
import re
import signal
import sqlite3
import sys

from builtalready.core.edit_distance import is_one_typo
from builtalready.core.safe_text import sanitize
from builtalready.core.wording import INTERRUPTED
from builtalready.infra import command_line, errors
from builtalready.infra.net_errors import NotApplicable, Unavailable

FIND = ("builtalready.cli.find", "main")
COMMANDS = {  # name: (module, function)
    "find": FIND,
    "exam": FIND,  # `builtalready exam <file>` is `builtalready find --exam <file>`
    "setup": ("builtalready.cli.setup", "setup"),
    "check": ("builtalready.cli.check_tool", "main"),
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


INTERNAL = {"find", "remind", "embedding-search"}  # not in the list of commands in --help
WITH_WORDS = {"help", "chose", "exam", "init"}  # commands that words can follow
# English words one letter away from those: "close window manager" is a need
ORDINARY = {"chase", "chore", "chosen", "close", "exams", "helps", "hose", "int", "those", "whose"}


def nearest(argv: list[str]) -> str:
    """The command that the first word was probably meant to be, else "". A single bare word can be
    any command; before more words only one that takes words counts, so "stats dashboard" and "new
    editor" are needs."""
    if not argv or not argv[0].isalpha() or argv[0] in COMMANDS:
        return ""
    alone = _is_alone(argv)
    if not alone and argv[0] in ORDINARY:
        return ""
    names = [name for name in ("help", *COMMANDS) if name not in INTERNAL]
    names = names if alone else [name for name in names if name in WITH_WORDS]
    return next((name for name in names if is_one_typo(argv[0], name)), "")


def _is_alone(argv: list[str]) -> bool:
    return all(word.startswith("-") for word in argv[1:])


def warn_mistyped(argv: list[str]) -> None:
    """Say that the first word is nearly a command. It is searched for all the same, because it may
    be the name of a tool; only a person who typed nothing else is asked first, as a search takes
    long. A program that runs the command gets its search."""
    if {"-h", "--help"} & set(argv) or not (command := nearest(argv)):
        return
    word = argv[0]
    if command == "check" and len(argv) == 2 and re.fullmatch(r"[\w.-]+/[\w.-]+", argv[1]):
        errors.stop(f'"{word}" is not a command; did you mean `builtalready check {argv[1]}`?')
    if not _is_alone(argv):
        print(
            f'builtalready: searching for these words; did you mean the command "{command}"?',
            file=sys.stderr,
        )
    elif sys.stdout.isatty() and sys.stderr.isatty():
        errors.stop(
            f'"{word}" is not a command; did you mean `builtalready {command}`?\n'
            f"To search for the name: builtalready find {word}"
        )
    else:
        print(
            f'builtalready: searching for the name "{word}"; did you mean the command "{command}"?',
            file=sys.stderr,
        )


def spell_out_help(argv: list[str]) -> list[str]:
    """`help` and `help <command>` as the `--help` they stand for. Two words are nearly always a
    question about a command, and a search takes long: the need "help desk" goes in quotes."""
    if argv[:1] == ["help"] and (argv == ["help", "help"] or _is_alone(argv)):
        return ["--help"]
    if len(argv) != 2 or argv[0] != "help":
        return argv
    if argv[1] in ("search", "find"):
        return ["--help"]
    if argv[1] in COMMANDS:
        return [argv[1], "--help"]
    if near := "search" if is_one_typo(argv[1], "search") else nearest([argv[1]]):
        errors.stop(f'"{argv[1]}" is not a command; did you mean `builtalready help {near}`?')
    return errors.stop(
        f'"{argv[1]}" is not a command; all commands: builtalready --help\n'
        f'To search for these words: builtalready "help {argv[1]}"'
    )


def _is_need(rest: list[str]) -> bool:
    """Is `check links in markdown` a need? The command takes one name, owner/name."""
    words = rest[:2]
    return len(words) == 2 and not any(word.startswith("-") or "/" in word for word in words)


def route(argv: list[str]) -> tuple[str, str, list[str]]:
    """(module, function, arguments) of a command line."""
    first, rest = (argv[0], argv[1:]) if argv else ("", [])
    if first not in COMMANDS or (first == "check" and _is_need(rest)):
        return *FIND, argv
    if first == "exam":
        if not rest:
            errors.stop("exam needs a file of questions\nfor help: builtalready exam --help")
        rest = rest if "--golden" in rest else ["--exam", *rest]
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
    errors.AS_JSON["on"] = command_line.wants_json(argv)
    argv = spell_out_help(argv)
    warn_mistyped(argv)
    module, function, rest = route(argv)
    is_search = (module, function) == FIND
    try:
        if is_search:
            importlib.import_module("builtalready.cli.options").check(rest)
        getattr(importlib.import_module(module), function)(rest)
    except KeyboardInterrupt:  # a search handles it itself (`cli.find`) once it is loaded
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if is_search:
            print(INTERRUPTED, flush=True)
        print("builtalready: interrupted", file=sys.stderr)
        sys.exit(130)
    except (NotApplicable, Unavailable) as error:  # a missing file or extra, or no network
        errors.stop(sanitize(error), "failed")
    except (OSError, sqlite3.Error) as error:  # a full disk, no permission, a damaged file
        errors.stop(sanitize(f"{errors.reason_of(error)}: {error}"), "failed")


if __name__ == "__main__":
    main()
