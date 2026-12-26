"""What GitHub topics prove about a condition (pure; used by `github_facts`).

The repository owner sets topics, so they are proof for a tool with a short README."""

import re
from collections.abc import Sequence

from builtalready.core.judgment.clauses import words_of
from builtalready.core.judgment.evidence import (
    FILLER,
    MEANINGFUL_MIN,
    SHORT_FILLER,
    meaningful,
    positive_condition,
    same_stem,
)

ENDING = re.compile(rf"(?<=\w{{{MEANINGFUL_MIN}}})(?:s|ed|ing|able)$")  # not in "ios" or "speed"


def topic_satisfies(condition_text: str, topics: Sequence[str]) -> bool:
    """Tell whether every word of a must condition that is no filler, short ones too ("PDF export"),
    is in the GitHub topics, up to an ending ("runs on Linux" → linux). The repository owner sets
    topics, so they are proof for a tool with a short README; a topic never proves an absence ("no
    Docker"). Not used for the job."""
    ignored = FILLER | {word for word in SHORT_FILLER if len(word) < MEANINGFUL_MIN}
    wanted = set(words_of(condition_text)) - ignored
    if not positive_condition(condition_text):
        return False
    topic_words = {word for tag in topics for word in words_of(tag)}
    return any(len(word) >= MEANINGFUL_MIN for word in wanted) and all(
        any(_same_word(word, tag) for tag in topic_words) for word in wanted
    )


def _same_word(left: str, right: str) -> bool:
    """Tell whether two words differ at most in an ending ("self-hosting", "self-hosted"): stricter
    than `same_stem`, which lets "Java" pass for "javascript". Windows is not a window."""
    if left == right or "windows" in (left, right):
        return left == right
    return same_stem(left, right) and ENDING.sub("", left) == ENDING.sub("", right)


def topic_is_job(job_text: str, topics: Sequence[str]) -> bool:
    """Tell whether all meaningful words of the job (at least two) are in ONE GitHub topic:
    "static site generation" → `static-site-generator`. Words spread over topics are no proof."""
    wanted = meaningful(job_text)
    return len(wanted) >= 2 and any(
        all(any(same_stem(word, tag) for tag in words_of(topic)) for word in wanted)
        for topic in topics
    )
