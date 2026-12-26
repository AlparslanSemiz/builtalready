"""A quick search without a model: the semantic index takes the model's place.

Without a model the words of the need are all there is, and "back up" never finds "snapshot tool".
The local embedding index (optional: `setup --embeddings`) compares meanings. Its list is fused
with the main list (RRF, one vote each; the index of curated lists gets half a vote). Measured on
recorded lists without a model: lesser-known tools in the top 10 10 of 22 instead of 6, share of
fitting tools in the first 5 for everyday needs 0.49 instead of 0.37. English only, like the
index."""

import contextlib

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.core.need import query_conditions
from builtalready.core.result import Result
from builtalready.core.selection import ranking
from builtalready.infra.net import NotApplicable
from builtalready.search import channels
from builtalready.sources import enrich
from builtalready.sources.local import catalog, embeddings, hub_index

DEPTH = {"embeddings": 40, "dir": 20}  # first candidates of each list
WEIGHTS = (1.0, 1.0, 0.5)  # main list, embeddings, curated lists


def applies(query: str) -> bool:
    """Is there an index, and is the need in its language?"""
    return embeddings.is_enabled() and not query_conditions.is_non_english(query)


def fuse(result: Result, query: str) -> None:
    """Fuse the semantic list and the curated lists into the candidates; new ones get the stale
    values of the catalog, then today's measures (`enrich.refresh`)."""
    notes: dict[str, str] = {}
    lists = channels.channels(query, notes, deep=True)
    if notes:
        result.setdefault("not_applicable", {}).update(notes)
    ranked = [result["candidates"]]
    for name, depth in DEPTH.items():
        found = [candidate for candidate in lists.get(name, []) if is_repo(candidate["name"])]
        ranked.append([_labelled(candidate, name) for candidate in found[:depth]])
    rows: dict[str, Candidate] = {}
    for candidate in (candidate for part in ranked for candidate in part):
        kept = rows.setdefault(candidate["name"].lower(), candidate)
        if kept is not candidate:
            kept["sources"] = list(dict.fromkeys([*kept["sources"], *candidate["sources"]]))
    absent = set(result.get("not_found", []))
    catalog.fill_from_catalog(rows, absent)
    names = [[candidate["name"].lower() for candidate in part] for part in ranked]
    order = ranking.rrf_order(names, WEIGHTS)
    result["candidates"] = [rows[name] for name in order if name in rows and name not in absent]
    enrich.refresh(result)
    with contextlib.suppress(NotApplicable):
        if hub_index.is_enabled():
            hub_index.list_counts(result["candidates"])
            result["sources_checked"].append("hub-index")


def _labelled(candidate: Candidate, channel: str) -> Candidate:
    return {
        **candidate,
        "sources": [*candidate["sources"], f"{channels.LABEL}: {channel}"],
        "extra_channel": True,
    }
