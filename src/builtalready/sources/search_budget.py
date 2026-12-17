"""Search budget: the most GitHub searches one need may run (`BUDGET`). Measured: the top 10 did
not change and GitHub calls halved. With a sentence, each model sub-query gets `shares` variants
and the original sentence the rest (at most `SUB_MAX` sub-queries count, since the original scan
starts before the model answers); a short query alone stays within the budget. A sub-query only
collects candidates (`is_light`: README, neighbor and ecosyste.ms run once in the merge). The end
of the variant list drops (`ranking.variants` sets the priority; dropping by kind gave no gain and
lost a README variant's only hit). The original sentence's own variants hardly add a hit; the
sub-queries' first variants carry it, so the share is equal. `RECORD` keeps run/skipped searches."""

import contextlib
import threading
from collections.abc import Iterator, Sequence

from builtalready.core import ranking

DEFAULT, SUB_MAX = 8, 3  # ceiling of original variants; the model gives at most 3 queries (schema)
BUDGET = 8  # GitHub searches per need (measured: top 10 29/45 with 19 searches, 30/45 with 8)
Variant = tuple[str, str | None]
WITH_MODEL: set[str] = set()  # original queries that run together with the model (sentence share)
SUB: dict[str, int] = {}  # model sub-query text -> variant share (while it is being expanded)
RECORD: dict[str, list[str] | None] = {"used": None, "skipped": None}
LOCK = threading.Lock()


def shares(total: int) -> tuple[int, int]:
    """(share of the original sentence, share of each model sub-query) in variants: the budget is
    split equally between the sentence and at most `SUB_MAX` sub-queries; the remainder goes to the
    sentence (at least 1, at most `DEFAULT`)."""
    lower = max(1, total // (SUB_MAX + 1))
    return max(1, min(DEFAULT, total - SUB_MAX * lower)), lower


def variant_share(query: str, term_count: int) -> int:
    """The variant ceiling of a query: the share of a sub-query; the original share for a long
    sentence or one that runs with the model (`WITH_MODEL`); the budget (at most `DEFAULT`) for a
    short query without the model."""
    if query in SUB:
        return SUB[query]
    if term_count > ranking.LONG or query in WITH_MODEL:
        return shares(BUDGET)[0]
    return min(DEFAULT, BUDGET)


def is_light(query: str) -> bool:
    """True for a model sub-query: it only collects candidates; README, neighbor and ecosyste.ms
    run once in the merge."""
    return query in SUB


def select(variants: Sequence[Variant], share: int) -> tuple[list[Variant], list[Variant]]:
    """(to search, skipped for budget): the first `share` variants of the list are searched."""
    return list(variants[:share]), list(variants[share:])


@contextlib.contextmanager
def sub_queries(queries: Sequence[str]) -> Iterator[None]:
    """During the block the model sub-queries are known: their share and light scan (`is_light`)."""
    share_of = dict.fromkeys(queries, shares(BUDGET)[1])
    with LOCK:
        SUB.update(share_of)
    try:
        yield
    finally:
        with LOCK:
            for sub_query in share_of:
                SUB.pop(sub_query, None)


@contextlib.contextmanager
def with_model(query: str) -> Iterator[None]:
    """During the block the original query runs with its model sub-queries and shares the budget."""
    with LOCK:
        WITH_MODEL.add(query)
    try:
        yield
    finally:
        with LOCK:
            WITH_MODEL.discard(query)


@contextlib.contextmanager
def record() -> Iterator[dict[str, list[str]]]:
    """The GitHub searches that ran and that were skipped during the block (if nested, the outer
    one stays)."""
    previous = dict(RECORD)
    if RECORD["used"] is None:
        RECORD.update(used=[], skipped=[])
    collected = {field: queries for field, queries in RECORD.items() if queries is not None}
    try:
        yield collected
    finally:
        RECORD.update(previous)


def skipped_count() -> int:
    """Number of searches left out of the budget in the open record (0 if no record is open)."""
    return len(RECORD["skipped"] or [])


def write(field: str, query: str) -> None:
    """Add a search to the open record: `field` is "used" or "skipped" (`query · reason`)."""
    with LOCK:
        if (queries := RECORD[field]) is not None:
            queries.append(query)


def summary(collected: dict[str, list[str]]) -> str:
    """Table line: the number of searches that ran and that were skipped (with the reasons)."""
    reasons: dict[str, int] = {}
    for entry in collected["skipped"]:
        reason = entry.rsplit(" · ", 1)[-1]
        reasons[reason] = reasons.get(reason, 0) + 1
    extra = ", ".join(f"{count} {reason}" for reason, count in reasons.items())
    return f"GitHub searches: {len(collected['used'])} run" + (
        f", {len(collected['skipped'])} skipped ({extra})" if extra else ""
    )


def plan_searches(
    query: str, dictionary: ranking.Dictionary, variants: Sequence[Variant]
) -> list[Variant]:
    """The variants that fit the budget (`select`); the dropped ones are recorded with "budget"."""
    term_count = len(ranking.parse_terms(query, dictionary)[0])
    selected, skipped = select(variants, variant_share(query, term_count))
    for variant_query, _ in skipped:
        write("skipped", f"{variant_query} · budget")
    return selected
