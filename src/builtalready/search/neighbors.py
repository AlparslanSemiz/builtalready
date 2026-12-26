"""Looking around: tools that share a topic with the first candidates of a query."""

from datetime import UTC, datetime
from typing import NamedTuple

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures
from builtalready.core.need import search_terms
from builtalready.core.selection import ranking
from builtalready.infra import errors
from builtalready.infra.net import NotApplicable
from builtalready.sources import remote_search
from builtalready.sources.local import catalog

NEIGHBOR_MAX = 3  # most neighbor-topic searches


def scan_topic(query: str, topic: str) -> list[Candidate]:
    """Neighbor topic: in the catalog first (no quota), else by GitHub search."""
    try:
        return catalog.search_topic(
            topic, search_terms.parse_terms(query, remote_search.dictionary())[1]
        )
    except NotApplicable:
        return remote_search.search_neighbors(query, topic)


class ScanNotes(NamedTuple):
    """What the scan of one query has noted so far; `scan_neighbors` adds to the first two."""

    examined: list[str]  # sources that answered
    unavailable: Failures  # what failed -> why
    absent: list[str]  # repositories that GitHub does not have


def scan_neighbors(
    query: str,
    candidates: dict[str, Candidate],
    groups: list[set[str]],
    notes: ScanNotes,
) -> list[str]:
    """Look around: up to `NEIGHBOR_MAX` extra searches on the common topics of the first
    candidates (in the local catalog first, else on GitHub: `scan_topic`). Found candidates are
    marked "neighbor (topic:…)". Returns the topics searched. Adds the new rows to
    `candidates` and the source, or its error, to `notes`."""
    first = ranking.rank_all(candidates.values(), groups, datetime.now(UTC).date())[:10]
    topics = ranking.neighbor_topics(
        first, groups, set(remote_search.dictionary()["generic_topics"]), NEIGHBOR_MAX
    )
    try:
        for topic in topics:
            candidate_rows.add_candidates(
                candidates, scan_topic(query, topic), f"neighbor (topic:{topic})"
            )
    except errors.ERRORS as error:
        notes.unavailable["neighbor"] = errors.reason_of(error)[:200]
        return topics
    catalog.fill_from_catalog(
        candidates, notes.absent
    )  # stale measures of neighbors from the catalog
    if topics:
        notes.examined.append("neighbor")
    return topics
