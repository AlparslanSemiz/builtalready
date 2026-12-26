"""Small pieces of the wording that is printed (pure)."""

INTERRUPTED = (  # standard output of a stopped search: empty output could pass for "no candidate"
    "builtalready: INTERRUPTED, no result "
    "(the scan did not finish; this does not mean that no tool exists)"
)


def counted(number: int, noun: str) -> str:
    """Return "1 list", "2 lists"."""
    return f"{number:,} {noun}{'' if number == 1 else 's'}"
