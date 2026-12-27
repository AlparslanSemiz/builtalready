"""Small pieces of the wording that is printed (pure)."""

INTERRUPTED = (  # standard output of a stopped search: empty output could pass for "no candidate"
    "builtalready: INTERRUPTED, no result "
    "(the scan did not finish; this does not mean that no tool exists)"
)


def cut(text: str, longest: int) -> str:
    """The text in one line, cut after a whole word."""
    text = " ".join(text.split())
    if len(text) <= longest:
        return text
    return f"{text[:longest].rsplit(' ', 1)[0]}…"


def counted(number: int, noun: str) -> str:
    """Return "1 list", "2 lists"."""
    return f"{number:,} {noun}{'' if number == 1 else 's'}"
