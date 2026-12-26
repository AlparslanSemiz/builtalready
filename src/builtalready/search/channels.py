"""Extra channels for small and new tools, and their places in the list (no network).

The main list (GitHub, catalog bm25 x log stars, model) buries small and new tools. Three extra
channels only add candidates: the main catalog without stars (`catalog`), the fresh catalog
(`fresh`: repositories with 10+ stars that the frozen catalog lacks) and the hub index (`dir`).

- Places in the list (`QUOTA`, `select`, `place`): the last ones of the first `FIRST` rows; the
  first 3 rows do not change. A candidate that several channels bring takes one place and goes
  first. The place of a channel without candidates stays with the main list.
- Judge pool, in a quick search with the judge (`into_pool`): the first `POOL_PER_CHANNEL` new
  candidates of every channel, at most `POOL_MAX`.
- Relevance check, in a quick search without the judge and in a deep search, where it comes before
  the judge: more of the embeddings (`CHECK_PER_CHANNEL`), so up to 45 candidates of one query; in a
  quick search also some from the other queries (`prescan`). At most `relevance.EXTRA` in all.

Live verification, incompleteness and the product gate are in `slots`. A channel without its file is
empty and never makes a query unmeasurable."""

import functools
import pathlib
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from datetime import UTC, date, datetime

from builtalready.core.candidate import Candidate
from builtalready.core.judgment import judging
from builtalready.core.need import search_terms
from builtalready.core.result import Result
from builtalready.core.selection import small_tool_score
from builtalready.infra import concurrency, errors
from builtalready.infra.net import NotApplicable
from builtalready.llm import relevance
from builtalready.sources import remote_search
from builtalready.sources.local import catalog, embeddings, hub_index

QUOTA = {"catalog": 0, "fresh": 1, "dir": 2}  # slots per channel (measured); order breaks ties
# The slots take the last places of the first FIRST rows. Measured with 10, so it does not follow
# `result.FIRST_ROWS`: more rows on the screen are no reason to move the slots.
FIRST = 10
POOL_PER_CHANNEL = 5  # new candidates per channel that enter the judge pool
POOL_MAX = 20  # new candidates of all extra channels together, without a relevance check
# The relevance check looks at names and descriptions only, so it can see more.
# Measured: with 30 of the embeddings a lesser-known tool is first 38 times of 45 instead of 36.
CHECK_PER_CHANNEL = {"embeddings": 30}  # at most `relevance.EXTRA` rows in all
# The keyword channels also read the user's text and the other model queries (`prescan`): their
# first names outside the main part go after the lists of the first query (at most 45 rows).
CHECK_OTHERS = 2
LABEL = "extra channel"
NOTE_NAME = {
    "dir": "hub-index"
}  # key of the channel in `not_applicable` (others: "channel <name>")
FRESH_AGE = 90  # days: an older fresh catalog gets a renewal warning (the tool works without it)


def _list(query: str, path: pathlib.Path | None) -> list[Candidate]:
    """Search one catalog file without stars, ranked by the small-tool score
    (`small_tool_score`; recency counts from the day the file froze or its last snapshot).
    A missing or broken file gives an empty list."""
    dictionary = remote_search.dictionary()
    language = search_terms.parse_terms(query, dictionary)[1]
    groups = search_terms.term_groups(query, dictionary)
    try:
        candidates = catalog.search_catalog(groups, language, path, catalog.STARLESS)
    except NotApplicable:
        return []
    snapshot = catalog.snapshot_day(path) if path else None
    frozen = snapshot or date.fromisoformat(catalog.FROZEN)
    return small_tool_score.rank_all(candidates, groups, frozen)


def channels(
    query: str, not_applicable: dict[str, str], deep: bool = False
) -> dict[str, list[Candidate]]:
    """Channel name -> ranked candidate list (in `QUOTA` order); no `dir` when the hub index is
    off. A deep run adds the embeddings channel (judge pool only). A broken or missing channel
    goes to `not_applicable` with a note (the hub index as "hub-index")."""
    found = scanners(deep)
    futures = concurrency.run_concurrently(
        [functools.partial(scan, query) for scan in found.values()]
    )
    return collect(dict(zip(found, futures, strict=True)), not_applicable)


def scanners(deep: bool = False) -> dict[str, Callable[[str], list[Candidate]]]:
    """The scan of every open channel, in `QUOTA` order (`deep`: with the embeddings channel)."""
    found: dict[str, Callable[[str], list[Candidate]]] = {
        "catalog": lambda text: _list(text, None),
        "fresh": lambda text: _list(text, catalog.fresh_path()),
    }
    if hub_index.is_enabled():
        found["dir"] = hub_index.candidate_list
    if deep and embeddings.is_enabled():
        found["embeddings"] = lambda text: embeddings.scan(text, FIRST + judging.POOL)
    return found


def collect(
    futures: dict[str, Future[list[Candidate]]], not_applicable: dict[str, str]
) -> dict[str, list[Candidate]]:
    """The lists of the channel scans, waited for; a channel that says `NotApplicable` or
    fails is left out with a note: the list of the main sources is worth more than one channel."""
    lists = {}
    for name, future in futures.items():
        try:
            lists[name] = future.result()
        except NotApplicable as error:
            not_applicable[NOTE_NAME.get(name, f"channel {name}")] = str(error)[:120]
        except errors.ERRORS as error:
            reason = f"failed: {errors.reason_of(error)}"
            not_applicable[NOTE_NAME.get(name, f"channel {name}")] = reason[:120]
    return lists


def select(
    top_names: set[str], lists: dict[str, list[Candidate]], quota: dict[str, int]
) -> list[Candidate]:
    """Slot candidates: the first `quota` candidates of every channel that are not in
    `top_names` (the top of the main list). A candidate that another channel already took uses
    no new place (the channel fills its quota with the next candidate). Candidates from several
    channels come first; ties keep channel order and own rank. `sources` names the channels."""
    selected: dict[str, tuple[Candidate, list[str]]] = {}
    for channel, candidates in lists.items():
        taken = 0
        for candidate in candidates:
            key = candidate["name"].lower()
            if taken == quota.get(channel, 0):
                break
            if key in selected:
                selected[key][1].append(channel)
            elif key not in top_names:
                selected[key] = (candidate, [channel])
                taken += 1
    ranked = sorted(selected.values(), key=lambda pair: -len(pair[1]))  # stable sort
    return [
        {**candidate, "sources": [*candidate["sources"], f"{LABEL}: {', '.join(channel_names)}"]}
        for candidate, channel_names in ranked
    ]


def place(in_order: list[Candidate], slot: list[Candidate]) -> list[Candidate]:
    """Put the slot candidates into the last places of the first `FIRST` rows (at the end if the
    list is shorter). A candidate that is already further down moves up with its richer row and
    gets the channel note in `sources`."""
    below = {candidate["name"].lower(): candidate for candidate in in_order[FIRST:]}
    moved = []
    for candidate in slot:
        found = below.get(candidate["name"].lower())
        moved.append(
            {**found, "sources": [*found["sources"], candidate["sources"][-1]]}
            if found
            else candidate
        )
    names = {candidate["name"].lower() for candidate in slot}
    remaining = [candidate for candidate in in_order if candidate["name"].lower() not in names]
    spot = min(len(remaining), FIRST - len(slot))
    return remaining[:spot] + moved + remaining[spot:]


def into_pool(
    result: Result,
    lists: dict[str, list[Candidate]],
    for_check: bool = False,
    others: Sequence[dict[str, list[Candidate]]] = (),
) -> None:
    """Add the best candidates of every channel to the end of the list and to the judge pool.

    - Only candidates outside the main part of the pool (the first `judging.POOL` rows) count.
    - Each channel gives its first `POOL_PER_CHANNEL`; more if a relevance check reads them first
      (`for_check`: a quick search without the judge, and a deep search).
    - Their names go to `channel_pool`, those of the other queries (`others`) to `channel_others`.
    - A candidate that is already further down the list keeps its row.
    - Above the maximum the added tail is cut, never the main list.

    A repo in `not_found` may come back here; `enrich.refresh`, which follows, takes it out."""
    share, most = (CHECK_PER_CHANNEL, relevance.EXTRA) if for_check else ({}, POOL_MAX)
    main = {candidate["name"].lower() for candidate in result["candidates"][: judging.POOL]}
    listed = {candidate["name"].lower() for candidate in result["candidates"]}
    in_pool = set(main)
    extras = _new_to_pool(lists, share, in_pool)[:most]
    more = _from_others(others, main, in_pool)[: most - len(extras)]
    added: list[Candidate] = [
        {**candidate, "sources": [*candidate["sources"], LABEL]}
        for candidate in [*extras, *more]
        if candidate["name"].lower() not in listed
    ]
    result["candidates"] += added
    if extras:  # no candidate: the result equals one without extra channels
        result["channel_pool"] = [candidate["name"] for candidate in extras]
    if more:
        result["channel_others"] = [candidate["name"] for candidate in more]


def _new_to_pool(
    lists: dict[str, list[Candidate]], share: dict[str, int], in_pool: set[str]
) -> list[Candidate]:
    """Channel by channel, the first candidates that are not in the pool yet (`share`, else
    `POOL_PER_CHANNEL` of a channel); their names are added to `in_pool`."""
    extras: list[Candidate] = []
    for channel, candidates in lists.items():
        new = [candidate for candidate in candidates if candidate["name"].lower() not in in_pool]
        new = new[: share.get(channel, POOL_PER_CHANNEL)]
        in_pool |= {candidate["name"].lower() for candidate in new}
        extras += new
    return extras


def _from_others(
    others: Sequence[dict[str, list[Candidate]]], main: set[str], taken: set[str]
) -> list[Candidate]:
    """The first `CHECK_OTHERS` candidates of every list of the other queries that are not in
    the main part of the pool (the replayed rule), without those that are taken already."""
    more: list[Candidate] = []
    for candidates in (candidates for other in others for candidates in other.values()):
        first = [candidate for candidate in candidates if candidate["name"].lower() not in main]
        for candidate in first[:CHECK_OTHERS]:
            if candidate["name"].lower() not in taken:
                taken.add(candidate["name"].lower())
                more.append(candidate)
    return more


def fresh_note(today: date | None = None) -> list[str]:
    """Table line with the day and age of the data in the fresh catalog (the source's latest
    snapshot, not the build), with a warning when the build is older than `FRESH_AGE` days: a new
    build helps only then. If the source (ClickHouse play) closes, the tool keeps working
    with the old file. No file, no line."""
    try:
        built = date.fromisoformat(catalog.metadata(catalog.fresh_path()).get("date", ""))
    except ValueError:
        return []
    today = today or datetime.now(UTC).date()
    warning = (
        f"; built {built}, over {FRESH_AGE} days ago, renew it: builtalready build-fresh-catalog"
        if (today - built).days > FRESH_AGE
        else ""
    )
    snapshot = catalog.snapshot_day(catalog.fresh_path())
    data = f"data of {snapshot} ({(today - snapshot).days} days old)" if snapshot else "age unknown"
    return [f"Fresh catalog: {data}{warning}; source: {catalog.FRESH_ATTRIBUTION}"]
