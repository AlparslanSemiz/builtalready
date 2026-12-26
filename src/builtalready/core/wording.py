"""Small pieces of the wording that is printed (pure)."""


def counted(number: int, noun: str) -> str:
    """Return "1 list", "2 lists"."""
    return f"{number:,} {noun}{'' if number == 1 else 's'}"
