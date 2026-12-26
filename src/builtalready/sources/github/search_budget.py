"""Search budget: the most GitHub searches that one need may run.

GitHub allows 30 searches a minute, and agents search several needs at once.

How many:
- With a model and a local catalog: `LOCAL_BUDGET`. The live search is then kept only for
  repositories that are too new for the local files. Measured: on 97 recorded needs the candidates
  that only the live search had held no right tool, on 23 queries of real agents 7 % of them.
- Otherwise: `BUDGET`.

Who gets them (`shares`, `variant_share`):
- The original query and the model's sub-queries get equal shares; the original also gets the
  remainder. Its own variants hardly add a hit, the first variants of the sub-queries do.
- The share always assumes `SUB_MAX` sub-queries, because the original scan starts before the model
  answers. A long sentence gets only its share even without a model.
- A short query without the model may use the whole budget.
- What does not fit is cut from the end of the variant list, which `search_terms.variants` sorts by
  priority. Cutting by kind of variant gave no gain and lost the only hit of a README variant.

A sub-query only collects candidates (`is_light`): READMEs, neighbor topics and ecosyste.ms run
once, in the merge. `RECORD` keeps the searches that ran and those that were skipped."""

import contextlib
import threading
from collections.abc import Iterator, Sequence

from builtalready.core.need import search_terms
from builtalready.infra import paths

DEFAULT = 8  # variants of the original query, at most
SUB_MAX = 3  # queries of the model, at most (schema)
BUDGET = 8  # GitHub searches per need
LOCAL_BUDGET = 4  # the same with a model and a local catalog
Variant = tuple[str, str | None]
# Set for the length of a `with` block, one search at a time:
WITH_MODEL: set[str] = set()  # by `with_model`: original queries that share with sub-queries
SUB: dict[str, int] = {}  # by `sub_queries`: model sub-query → its share of variants
RECORD: dict[str, list[str] | None] = {"used": None, "skipped": None}  # by `record`
LOCK = threading.Lock()
REASONS = {  # why a wording was not searched, as the result says it
    "budget": "left out to save your GitHub allowance",
    "allowance": "not possible (GitHub allowance used up)",
}


def with_model_budget() -> int:
    """The budget of a need that also has model queries."""
    return LOCAL_BUDGET if paths.FILES["catalog"].path().is_file() else BUDGET


def shares(total: int) -> tuple[int, int]:
    """(share of the original sentence, share of each model sub-query) in variants: the budget is
    split equally between the sentence and at most `SUB_MAX` sub-queries; the remainder goes to the
    sentence (at least 1, at most `DEFAULT`)."""
    per_sub_query = max(1, total // (SUB_MAX + 1))
    return max(1, min(DEFAULT, total - SUB_MAX * per_sub_query)), per_sub_query


def variant_share(query: str, term_count: int) -> int:
    """The variant ceiling of a query: the share of a sub-query; the original share for a long
    sentence or one that runs with the model (`WITH_MODEL`); the budget (at most `DEFAULT`) for a
    short query without the model."""
    if query in SUB:
        return SUB[query]
    if query in WITH_MODEL:
        return shares(with_model_budget())[0]
    if term_count > search_terms.LONG:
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
    share_of = dict.fromkeys(queries, shares(with_model_budget())[1])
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
    """Table line: the number of searches that ran and of the wordings that were not searched."""
    reasons: dict[str, int] = {}
    for entry in collected["skipped"]:
        reason = REASONS[entry.rsplit(" · ", 1)[-1]]
        reasons[reason] = reasons.get(reason, 0) + 1
    extra = "".join(f", {count} more wordings {reason}" for reason, count in reasons.items())
    return f"GitHub searches: {len(collected['used'])} run{extra}"


def plan_searches(
    query: str, dictionary: search_terms.Dictionary, variants: Sequence[Variant]
) -> list[Variant]:
    """The variants that fit the budget (`select`); the dropped ones are recorded with "budget"."""
    term_count = len(search_terms.parse_terms(query, dictionary)[0])
    selected, skipped = select(variants, variant_share(query, term_count))
    for variant_query, _ in skipped:
        write("skipped", f"{variant_query} · budget")
    return selected
