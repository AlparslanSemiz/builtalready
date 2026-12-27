"""The last look before something leaves the machine: `net` and `process` ask here, whatever step
built the text. The early check (`config.refuse_private`) gives the clear message; this one also
stops what no step has thought of (0.39 to 0.41 each had such a way out)."""

import re
import urllib.parse
from pathlib import PurePath

from builtalready.core.need import private_words

PROMPT = "-p="  # Antigravity takes its prompt as an argument, the others from stdin
REASON = "not sent: it contains a word that your configuration marks as private"
_STATE: dict[str, re.Pattern[str] | None] = {"words": None}


class NotSent(OSError):  # not an error of the system: the callers survive an OSError
    """A process was not started, because its input contains a private word."""

    def __init__(self) -> None:
        super().__init__(1, REASON)


def guard(words: list[str]) -> None:
    """The private words from now on (`config.load`)."""
    _STATE["words"] = private_words.pattern(words)


def is_refused(address: str) -> bool:
    """Does an address contain a private word?"""
    words = _STATE["words"]
    return words is not None and private_words.is_in(words, urllib.parse.unquote_plus(address))


def check_process(command: list[str], given: str | None) -> None:
    """Raises `NotSent` for a request of `gh` or a prompt with a private word. The other arguments
    of a model CLI are paths and settings of this machine."""
    if (words := _STATE["words"]) is None:
        return
    is_gh = PurePath(command[0]).stem.lower() == "gh"
    texts = [given or "", *(text for text in command[1:] if is_gh or text.startswith(PROMPT))]
    if any(private_words.is_in(words, text) for text in texts):
        raise NotSent
