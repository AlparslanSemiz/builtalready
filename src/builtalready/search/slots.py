"""Add the extra channels to the product (single gate `add`, called by `pipeline.scan`).

The single slot rule (`channels.QUOTA`: fresh catalog 1, hub index 2) puts candidates into the
last places of the first 10 rows and leaves the first 3 alone. Only a candidate that is verified
live enters a slot (by the rules of the product, `enrich`: a 404 drops it; the archived and stale
notes are made in `registry_match.mark`; a new name that the check returns is deduplicated
again), or a row that is already further down moves up. At most `TO_VERIFY` live reads per
query, concurrent within a round. A candidate that was examined but could not be verified
(network, quota) and a non-GitHub candidate get a separate line under the table. Channel
candidates carry `extra_channel`: the incompleteness of the result is judged on the list before
the extra channels (`render.incomplete_reasons`). In a judged or deep run the channel candidates
(`channels.into_pool`) and the hub neighbors (`add_neighbors`) also go to the judge pool, and in
a deep run the embeddings channel too. With the hub index off (`hub_index.is_enabled`), without
the channel files or without the embeddings package, the result equals one without extra
channels."""

import contextlib
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Literal, NamedTuple

from builtalready.core import hub_text
from builtalready.core.parsing import Candidate, empty_candidate, is_repo
from builtalready.infra.net import NotApplicable
from builtalready.search import channels
from builtalready.sources import catalog, enrich, hub_index

TO_VERIFY = 4  # live reads per query for slot candidates (neighbors are separate: judge pool only)
UNSEEN = 3  # at most in the "unverified" line under the table
NEIGHBORS_OF_TOP, NEIGHBORS_PER = 2, 3  # leading candidates with neighbors; neighbors per candidate
# pool: judged run; deep: pool and the embeddings channel; check: pool of the relevance check
Mode = Literal["", "pool", "deep", "check"]
Scanned = tuple[dict[str, list[Candidate]], dict[str, str]]  # channel lists, notes


class Prepared(NamedTuple):
    """The part that is prepared without touching the product list: channel lists for the pool
    (with the verified new name, none dropped), the candidates for the slots, the unverified
    ones (`{name, url}`), verification notes, repositories not found on GitHub, renames (new
    name -> old names) and channel notes."""

    lists: dict[str, list[Candidate]]
    selected: list[Candidate]
    unverified: list[dict[str, str]]
    notes: dict[str, str]
    absent: list[str]
    alias: dict[str, set[str]]
    not_applicable: dict[str, str]


def identity(candidate: Candidate) -> str:
    """Identity of a candidate for deduplication: the lower-case name of a GitHub repository,
    else the key of its address."""
    return (
        candidate["name"].lower() if is_repo(candidate["name"]) else hub_text.key(candidate["url"])
    )


class Verification:
    """Live verification of one query (at most `max_` reads): old name (lower case) -> verified
    candidate (name and link as GitHub returns them; `old_name` if it moved) or None (404,
    unreadable or budget used up)."""

    def __init__(self, limit: int = TO_VERIFY) -> None:
        self.max_ = limit
        self.result: dict[str, Candidate | None] = {}
        self.unreadable: set[str] = set()
        self.notes: dict[str, str] = {}
        self.absent: list[str] = []
        self.alias: dict[str, set[str]] = {}

    def verify(self, candidates: list[Candidate]) -> None:
        """Read the candidates within the budget concurrently (`enrich.enrich_all`); the rest
        drops without being examined."""
        remaining = max(0, self.max_ - len(self.result))
        examined = {candidate["name"].lower(): candidate for candidate in candidates[:remaining]}
        live = {old: candidate | {"stars": "?"} for old, candidate in examined.items()}
        self.result |= dict.fromkeys((candidate["name"].lower() for candidate in candidates), None)
        self.absent += enrich.enrich_all(live, self.notes)
        for old, candidate in live.items():
            if not isinstance(candidate["stars"], int):
                self.unreadable.add(old)
                continue
            # live metrics came: the stale catalog value is not needed
            candidate.pop("catalog", None)
            if candidate["description"] == "?":  # no description on GitHub: the channel's stays
                candidate["description"] = examined[old].get("description", "?")
            if candidate["name"].lower() != old:
                candidate["old_name"] = old
                self.alias.setdefault(candidate["name"].lower(), set()).add(old)
            self.result[old] = candidate

    def verified_names(self) -> set[str]:
        """Lower-case (new) names of the verified candidates."""
        return {candidate["name"].lower() for candidate in self.result.values() if candidate}

    def apply(self, candidates: list[Candidate], slot: bool, listed: set[str]) -> list[Candidate]:
        """A channel list after verification: an examined candidate in its verified form or
        dropped, the same name once. With `slot`, a non-GitHub candidate that is not in the
        list drops too, because it cannot be verified."""
        output, names = [], set()
        for candidate in candidates:
            examined = candidate["name"].lower() in self.result
            verified = self.result[candidate["name"].lower()] if examined else candidate
            unverifiable = (
                slot and not is_repo(candidate["name"]) and candidate["name"].lower() not in listed
            )
            if verified and not unverifiable and verified["name"].lower() not in names:
                names.add(verified["name"].lower())
                output.append(verified)
        return output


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


class Ahead:
    """The channel lists of a query, computed while the model queries still run: the channels are
    local files, the model queries wait for the network."""

    def __init__(self, embedded: bool) -> None:
        self.embedded = embedded  # with the embeddings channel
        self.running: dict[str, Future[Scanned]] = {}

    def start(self, query: str) -> None:
        """Begin in the background."""
        executor = ThreadPoolExecutor(1)
        self.running[query] = executor.submit(_scan, query, self.embedded)
        executor.shutdown(wait=False)  # the job itself still runs

    def lists(self, query: str) -> Scanned:
        """The lists and notes of the query, waited for or computed now."""
        ready = self.running.get(query)
        return ready.result() if ready else _scan(query, self.embedded)


def _scan(query: str, embedded: bool) -> Scanned:
    not_applicable: dict[str, str] = {}
    return channels.channels(query, not_applicable, embedded), not_applicable


def prepare(scanned: Scanned, candidates: list[Candidate]) -> Prepared:
    """Slot selection and verification of the channel lists; `candidates` is the list of the
    product (only read). In the pool lists an unverified catalog candidate gets the stale metrics
    of the catalog (no network)."""
    found, not_applicable = scanned
    lists = {
        channel: [candidate | {"extra_channel": True} for candidate in channel_list]
        for channel, channel_list in found.items()
    }
    listed, verification = {candidate["name"].lower() for candidate in candidates}, Verification()
    top = {candidate["name"].lower() for candidate in candidates[: channels.FIRST]}
    selected = _select(top, listed, lists, verification)
    visible = _visible(lists, verification, {identity(candidate) for candidate in candidates})
    pool = {
        channel: verification.apply(channel_list, False, listed)
        for channel, channel_list in lists.items()
    }
    for channel_list in pool.values():
        catalog.fill_from_catalog(
            {candidate["name"].lower(): candidate for candidate in channel_list}, ()
        )
    return Prepared(
        pool,
        selected,
        visible,
        verification.notes,
        verification.absent,
        verification.alias,
        not_applicable,
    )


def _visible(
    lists: dict[str, list[Candidate]], verification: Verification, identities: set[str]
) -> list[dict[str, str]]:
    """Per channel, up to the last examined candidate: GitHub repositories that could not be
    verified (without a link, because a link only comes from the verification) and non-GitHub
    candidates that are not in the list (only with a safe `https` link, `hub_text.safe_address`);
    at most `UNSEEN`."""
    visible: dict[str, dict[str, str]] = {}
    for candidates in lists.values():
        examined = [
            i
            for i, candidate in enumerate(candidates)
            if candidate["name"].lower() in verification.result
        ]
        for candidate in candidates[: examined[-1] + 1] if examined else []:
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


def add(result: dict[str, Any], query: str, mode: Mode = "", ahead: Ahead | None = None) -> None:
    """Gate of the product: the slots. In `pool` or `deep` mode the channel candidates and the hub
    neighbors also go to the judge pool, in `check` mode the channel candidates go to the pool of
    the relevance check; `deep` and `check` use the embeddings channel too."""
    ahead = ahead or Ahead(mode in ("deep", "check"))
    prepared = prepare(ahead.lists(query), list(result["candidates"]))
    _place(result, prepared)
    if mode:
        channels.into_pool(result, prepared.lists, for_check=mode in ("check", "deep"))
    if mode in ("pool", "deep"):
        add_neighbors(result)


def _place(result: dict[str, Any], prepared: Prepared) -> None:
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


def local_list_counts(candidates: list[Candidate]) -> None:
    """In how many independent awesome lists a candidate appears (`awesome`; a rank score), from
    the local hub index: `ecosystems.add` does not ask the remote site for a filled field
    (measured: one request took 34 s). Without an index nothing changes and the site stays the
    fallback."""
    if not hub_index.is_enabled():
        return
    with contextlib.suppress(NotApplicable):
        hub_index.list_counts(candidates)
        for candidate in candidates:
            candidate["awesome"] = candidate.get("listed_in", 0)


def add_neighbors(result: dict[str, Any]) -> None:
    """Judged or deep run: the hub-index neighbors of the first `NEIGHBORS_OF_TOP` candidates
    (at most `NEIGHBORS_PER` GitHub neighbors each, not yet in the list and verified on GitHub;
    dropped if the new name is in the list) go to the end of the list and to the judge pool
    (`hub_neighbors`). Nothing happens when the index is off or broken."""
    if not hub_index.is_enabled():
        return
    listed, added = {candidate["name"].lower() for candidate in result["candidates"]}, []
    try:
        for leading in result["candidates"][:NEIGHBORS_OF_TOP]:
            tool = leading["name"] if is_repo(leading["name"]) else leading["url"]
            repos = [name for name in hub_index.neighbors(tool) if name not in listed]
            for repo in repos[:NEIGHBORS_PER]:
                listed.add(repo)
                label = f"hub neighbor: {leading['name']}"[:90]
                added.append(
                    empty_candidate(repo, f"https://github.com/{repo}")
                    | {"sources": [label], "extra_channel": True}
                )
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
