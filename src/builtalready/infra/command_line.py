"""The argument parser of every command: a wrong call gets a short answer."""

import argparse
import difflib
import sys
from collections.abc import Callable, Sequence
from typing import NoReturn

from builtalready.core.safe_text import sanitize
from builtalready.infra import errors

UNKNOWN = "unrecognized arguments: "  # how argparse starts the message on an unknown option
SIMILAR = 0.75  # of 1: how close an option must be to be suggested


class Parser(argparse.ArgumentParser):
    """An argparse parser whose errors say first what is wrong, then where the help is (argparse
    prints every option before the message). They are sanitized before they reach the terminal
    (`sanitize`: no raw ESC or format characters)."""

    def error(self, message: str) -> NoReturn:
        """Print the message, with the option that was probably meant, and exit with code 2. With
        `--json` a program reads it: the object goes to stdout, and the message stays the last
        line on stderr (the MCP server takes that one)."""
        text = sanitize(message) + self._suggestion(message)
        errors.as_json(text, "usage")
        print(f"{self.prog}: error: {text}", file=sys.stderr)
        if not errors.AS_JSON["on"]:
            print(f"for help: {self.prog} --help", file=sys.stderr)
        sys.exit(2)

    def _suggestion(self, message: str) -> str:
        """The known option closest to an unknown one, as the end of the message, else ""."""
        if not message.startswith(UNKNOWN):
            return ""
        options = [name for action in self._actions for name in action.option_strings]
        for word in message.removeprefix(UNKNOWN).split():
            name = word.split("=", maxsplit=1)[0]
            if name.startswith("--") and (
                near := difflib.get_close_matches(name, options, 1, SIMILAR)
            ):
                return f" (did you mean {near[0]}?)"
        return ""


def wants_json(argv: Sequence[str]) -> bool:
    """Tell whether `--json` is an option of this call; after `--` it is a word of the need."""
    options = argv[: argv.index("--")] if "--" in argv else argv
    return "--json" in options


def whole_number(first: int, last: int) -> Callable[[str], int]:
    """An argument type: a whole number in a range. (`choices` would list every number.)"""

    def read(text: str) -> int:
        if not text.isdecimal() or not first <= int(text) <= last:
            raise argparse.ArgumentTypeError(f"give a whole number, {first} to {last}")
        return int(text)

    return read
