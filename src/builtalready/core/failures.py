"""What failed in a search (pure). The kind of a failure decides whether a result is incomplete, so
it is the type of the key; the texts made here are for display and nobody reads them back."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Part:
    """One query to a source failed, wholly or in some wordings; the source counts as missing."""

    source: str
    detail: str
    query: str  # keeps two queries apart whose `detail` is the same


@dataclass(frozen=True)
class Side:
    """A note about one candidate or side data: shown, but it makes no result incomplete."""

    topic: str  # the service or step: "repos", "packages"
    subject: str


# A plain text is the name of a source that failed as a whole, so a forgotten kind is never hidden.
Failure = str | Part | Side
Failures = dict[Failure, str]  # what failed -> why


def source_of(failure: Failure) -> str:
    """Return the source that failed, or the topic of a side note."""
    if isinstance(failure, Part):
        return failure.source
    return failure.topic if isinstance(failure, Side) else failure


def label(failure: Failure) -> str:
    """Return the text that a reader sees for a failure."""
    if isinstance(failure, Part):
        return f"{failure.source} ({failure.detail})"
    return f"{failure.topic}/{failure.subject}" if isinstance(failure, Side) else failure


def labels(failed: Iterable[Failure]) -> list[str]:
    """Return the texts of several failures; the same text comes once."""
    return list(dict.fromkeys(map(label, failed)))


def shown(failed: Failures) -> dict[str, str]:
    """Return text -> reason for the output. Failures with the same text share one entry with all
    their different reasons."""
    reasons: dict[str, list[str]] = {}
    for failure, reason in failed.items():
        reasons.setdefault(label(failure), []).append(reason)
    return {text: "; ".join(dict.fromkeys(found)) for text, found in reasons.items()}
