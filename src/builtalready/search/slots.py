"""Adds the extra channels to the result (one gate, `add_channel_candidates`, called by
`pipeline.scan`).

- Places (`channels.QUOTA`: fresh catalog 1, hub index 2): the last ones of the first 10 rows; the
  first 3 rows do not change. A slot goes only to a candidate that is verified live, or to a row
  that is already further down and moves up.
- Verification (`live_check`): at most `TO_VERIFY` live reads per query, concurrent within a round.
  A 404 drops the candidate, and a new name that the check returns is deduplicated again. The
  archived and stale notes are made in `own_registry_match.mark`.
- A candidate that could not be verified (network, quota) and one outside GitHub get a separate line
  under the table.
- In a judged or deep run the channel candidates (`channels.into_pool`) and the hub neighbors
  (`add_neighbors`) also go to the judge pool, in a deep run those of the embeddings channel too.

Channel candidates carry `extra_channel`: whether the result is incomplete is judged on the list
before the extra channels (`result.incomplete_reasons`). With the hub index off
(`hub_index.is_enabled`), without the channel files or without the embeddings package, the result
equals one without extra channels."""

from collections.abc import Sequence
from typing import Literal, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import empty_candidate, is_repo
from builtalready.core.failures import Failures
from builtalready.core.need import search_terms
from builtalready.core.output_types import Unverified
from builtalready.core.result import Result
from builtalready.core.selection import ranking
from builtalready.core.texts import hub_text
from builtalready.infra.net import NotApplicable
from builtalready.search import channels, prescan
from builtalready.search.live_check import Verification
from builtalready.sources import remote_search
from builtalready.sources.local import catalog, hub_index

TO_VERIFY = 4  # live reads per query for slot candidates (neighbors are separate: judge pool only)
UNSEEN = 3  # at most in the "unverified" line under the table
NEIGHBORS_OF_TOP = 2  # leading candidates that get neighbors
# Of the need's words, in a search without a model. 20 sentences: the right tool in the top 10 for
# 14 instead of 12, none lost; no change for short queries.
FITTING = 0.5
NEIGHBORS_PER = 3  # neighbors per candidate
# pool: judged run; deep: pool and the embeddings channel; check: pool of the relevance check
Mode = Literal["", "pool", "deep", "check"]


class Prepared(NamedTuple):
    """The part that is prepared without touching the product list: channel lists for the pool
    (with the verified new name, none dropped), the candidates for the slots, the unverified
    ones (`{name, url}`), verification notes, repositories not found on GitHub, renames (new
    name -> old names), channel notes and the pool lists of the other queries."""

    lists: dict[str, list[Candidate]]
    selected: list[Candidate]
    unverified: list[Unverified]
    notes: Failures
    absent: list[str]
    alias: dict[str, set[str]]
    not_applicable: dict[str, str]
    others: tuple[prescan.Lists, ...] = ()  # pool lists of the other queries (`prescan`)


def identity(candidate: Candidate) -> str:
    """Identity of a candidate for deduplication: the lower-case name of a GitHub repository,
    else the key of its address."""
    return (
        candidate["name"].lower() if is_repo(candidate["name"]) else hub_text.key(candidate["url"])
    )


def _select(
    top_names: set[str],
    listed: set[str],
    lists: dict[str, list[Candidate]],
    verification: Verification,
) -> list:
    """The selection of the single slot rule (`channels.select`) with verified or listed
    candidates only: verify round by round until the selection holds no unexamined candidate."""
    while True:
        verified_lists = {
            channel: verification.apply(candidates, True, listed)
            for channel, candidates in lists.items()
        }
        selection = channels.select(top_names, verified_lists, channels.QUOTA)
        complete = listed | verification.verified_names()
        to_examine = [
            candidate["name"].lower()
            for candidate in selection
            if candidate["name"].lower() not in complete
        ]
        if not to_examine:
            return selection
        # the selected rows carry a channel label: verify the original rows
        from_channel = {
            candidate["name"].lower(): candidate
            for candidates in verified_lists.values()
            for candidate in candidates
        }
        verification.verify([from_channel[name] for name in to_examine])


def prepare(
    scanned: prescan.Scanned, candidates: list[Candidate], others: Sequence[prescan.Lists] = ()
) -> Prepared:
    """Slot selection and verification of the channel lists; `candidates` is the list of the
    product (only read). The lists of the other queries (`others`) only go to the pool."""
    found, not_applicable = scanned
    lists = _tagged(found)
    listed = {candidate["name"].lower() for candidate in candidates}
    verification = Verification(TO_VERIFY)
    top = {candidate["name"].lower() for candidate in candidates[: channels.FIRST]}
    selected = _select(top, listed, lists, verification)
    visible = _visible(lists, verification, {identity(candidate) for candidate in candidates})
    pool = [_for_pool(each, verification, listed) for each in (lists, *map(_tagged, others))]
    return Prepared(
        pool[0],
        selected,
        visible,
        verification.notes,
        verification.absent,
        verification.alias,
        not_applicable,
        tuple(pool[1:]),
    )


def _tagged(found: prescan.Lists) -> prescan.Lists:
    """Channel candidates carry `extra_channel` (see the module text)."""
    return {
        channel: [{**candidate, "extra_channel": True} for candidate in channel_list]
        for channel, channel_list in found.items()
    }


def _for_pool(lists: prescan.Lists, verification: Verification, listed: set[str]) -> prescan.Lists:
    """Pool lists: an examined candidate in its verified form or dropped; an unverified catalog
    candidate gets the stale metrics of the catalog (no network)."""
    pool = {
        channel: verification.apply(channel_list, False, listed)
        for channel, channel_list in lists.items()
    }
    for channel_list in pool.values():
        catalog.fill_from_catalog(
            {candidate["name"].lower(): candidate for candidate in channel_list}, ()
        )
    return pool


def _visible(
    lists: dict[str, list[Candidate]], verification: Verification, identities: set[str]
) -> list[Unverified]:
    """Per channel, up to the last examined candidate: GitHub repositories that could not be
    verified (without a link, because a link only comes from the verification) and non-GitHub
    candidates that are not in the list (only with a safe `https` link, `hub_text.safe_address`);
    at most `UNSEEN`."""
    visible: dict[str, Unverified] = {}
    for candidates in lists.values():
        examined = [
            position
            for position, candidate in enumerate(candidates)
            if candidate["name"].lower() in verification.result
        ]
        if not examined:
            continue
        for candidate in candidates[: examined[-1] + 1]:
            if candidate["name"].lower() in verification.unreadable:
                visible.setdefault(
                    candidate["name"].lower(), {"name": candidate["name"], "url": ""}
                )
            elif _outside(candidate, identities):
                visible.setdefault(
                    identity(candidate), {"name": candidate["name"], "url": candidate["url"]}
                )
    return list(visible.values())[:UNSEEN]


def _outside(candidate: Candidate, identities: set[str]) -> bool:
    """A non-GitHub candidate that is not in the list, with a safe `https` link."""
    return (
        not is_repo(candidate["name"])
        and identity(candidate) not in identities
        and hub_text.safe_address(candidate["url"])
    )


def add_channel_candidates(
    result: Result, query: str, mode: Mode = "", ahead: prescan.Ahead | None = None
) -> None:
    """Gate of the product: the slots. In `pool` or `deep` mode the channel candidates and the hub
    neighbors also go to the judge pool, in `check` mode the channel candidates go to the pool of
    the relevance check, then those of the other queries (`prescan.Ahead.others`); `deep` and
    `check` use the embeddings channel too."""
    ahead = ahead or prescan.Ahead(mode in ("deep", "check"))
    scanned = ahead.lists(query)
    if not mode:  # no model reads them afterwards
        scanned = (_fitting(scanned[0], query), scanned[1])
    prepared = prepare(scanned, list(result["candidates"]), ahead.others())
    _place(result, prepared)
    if mode:
        channels.into_pool(result, prepared.lists, mode in ("check", "deep"), prepared.others)
    if mode in ("pool", "deep"):
        add_neighbors(result)


def _fitting(lists: prescan.Lists, query: str) -> prescan.Lists:
    """Without a model only candidates that have at least `FITTING` of the need's words get a place:
    one shared word of a long sentence says nothing."""
    groups = search_terms.term_groups(query, remote_search.dictionary())
    return {
        channel: [found for found in rows if ranking.relevance(found, groups) >= FITTING]
        for channel, rows in lists.items()
    }


def _place(result: Result, prepared: Prepared) -> None:
    """Put the selected candidates into the list (`channels.place`) and the notes into the
    result; if the hub index was read, add "listed in N lists" to every candidate."""
    result["unavailable"].update(prepared.notes)
    if prepared.absent:
        result["not_found"] = sorted({*result.get("not_found", []), *prepared.absent})
    if prepared.unverified:
        result["unverified"] = prepared.unverified
    not_applicable = dict(prepared.not_applicable)
    result["candidates"] = channels.place(result["candidates"], prepared.selected)
    if "dir" in prepared.lists:
        try:
            hub_index.list_counts(result["candidates"], alias=prepared.alias)
            result["sources_checked"].append("hub-index")
        except NotApplicable as error:
            not_applicable["hub-index"] = str(error)[:120]
    if not_applicable:
        result.setdefault("not_applicable", {}).update(not_applicable)


def add_neighbors(result: Result) -> None:
    """Judged or deep run: the hub-index neighbors of the first `NEIGHBORS_OF_TOP` candidates
    (at most `NEIGHBORS_PER` GitHub neighbors each, not yet in the list and verified on GitHub;
    dropped if the new name is in the list) go to the end of the list and to the judge pool
    (`hub_neighbors`). Nothing happens when the index is off or broken."""
    if not hub_index.is_enabled():
        return
    listed = {candidate["name"].lower() for candidate in result["candidates"]}
    added = []
    try:
        for leading in result["candidates"][:NEIGHBORS_OF_TOP]:
            tool = leading["name"] if is_repo(leading["name"]) else leading["url"]
            repos = [name for name in hub_index.neighbors(tool) if name not in listed]
            for repo in repos[:NEIGHBORS_PER]:
                listed.add(repo)
                label = f"hub neighbor: {leading['name']}"[:90]
                empty = empty_candidate(repo, f"https://github.com/{repo}")
                added.append({**empty, "sources": [label], "extra_channel": True})
    except NotApplicable:
        return
    verification = Verification(len(added))
    verification.verify(added)
    identities = {identity(candidate) for candidate in result["candidates"]}
    proven = [
        candidate
        for candidate in verification.apply(added, True, set())
        if identity(candidate) not in identities
    ]
    result["unavailable"].update(verification.notes)
    result["not_found"] = sorted({*result.get("not_found", []), *verification.absent})
    result["candidates"] += proven
    result["hub_neighbors"] = [candidate["name"] for candidate in proven]
