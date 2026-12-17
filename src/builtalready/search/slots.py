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
import functools
from collections.abc import Callable
from typing import Any, Literal, NamedTuple, cast

from builtalready.core import hub_text
from builtalready.core.parsing import Candidate, empty_candidate, is_repo
from builtalready.infra import concurrency
from builtalready.infra.net import NotApplicable
from builtalready.search import channels
from builtalready.sources import catalog, enrich, hub_index

TO_VERIFY = 4  # live reads per query for slot candidates (neighbors are separate: judge pool only)
UNSEEN = 3  # at most in the "unverified" line under the table
NEIGHBORS_OF_TOP, NEIGHBORS_PER = 2, 3  # leading candidates with neighbors; neighbors per candidate
Mode = Literal["", "pool", "deep"]  # pool: judged run; deep: pool and the embeddings channel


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


def identity(a: Candidate) -> str:
    """Identity of a candidate for deduplication: the lower-case name of a GitHub repository,
    else the key of its address."""
    return a["name"].lower() if is_repo(a["name"]) else hub_text.key(a["url"])


class Verification:
    """Live verification of one query (at most `max_` reads): old name (lower case) -> verified
    candidate (name and link as GitHub returns them; `old_name` if it moved) or None (404,
    unreadable or budget used up)."""

    def __init__(self, max_: int = TO_VERIFY) -> None:
        self.max_ = max_
        self.result: dict[str, Candidate | None] = {}
        self.unreadable: set[str] = set()
        self.notes: dict[str, str] = {}
        self.absent: list[str] = []
        self.alias: dict[str, set[str]] = {}

    def verify(self, candidates: list[Candidate]) -> None:
        """Read the candidates within the budget concurrently (`enrich.enrich_all`); the rest
        drops without being examined."""
        remaining = max(0, self.max_ - len(self.result))
        examined = {a["name"].lower(): a for a in candidates[:remaining]}
        live = {old: a | {"stars": "?"} for old, a in examined.items()}
        self.result |= dict.fromkeys((a["name"].lower() for a in candidates), None)
        self.absent += enrich.enrich_all(live, self.notes)
        for old, a in live.items():
            if not isinstance(a["stars"], int):
                self.unreadable.add(old)
                continue
            a.pop("catalog", None)  # live metrics came: the stale catalog value is not needed
            if a["description"] == "?":  # no description on GitHub: the channel's stays
                a["description"] = examined[old].get("description", "?")
            if a["name"].lower() != old:
                a["old_name"] = old
                self.alias.setdefault(a["name"].lower(), set()).add(old)
            self.result[old] = a

    def verified_names(self) -> set[str]:
        """Lower-case (new) names of the verified candidates."""
        return {a["name"].lower() for a in self.result.values() if a}

    def apply(self, list_: list[Candidate], slot: bool, listed: set[str]) -> list[Candidate]:
        """A channel list after verification: an examined candidate in its verified form or
        dropped, the same name once. With `slot`, a non-GitHub candidate that is not in the
        list drops too, because it cannot be verified."""
        output, names = [], set()
        for a in list_:
            examined = a["name"].lower() in self.result
            new = self.result[a["name"].lower()] if examined else a
            remote = slot and not is_repo(a["name"]) and a["name"].lower() not in listed
            if new and not remote and new["name"].lower() not in names:
                names.add(new["name"].lower())
                output.append(new)
        return output


def _select(
    extra_flags: set[str],
    listed: set[str],
    lists: dict[str, list[Candidate]],
    verification: Verification,
) -> list:
    """The selection of the single slot rule (`channels.select`) with verified or listed
    candidates only: verify round by round until the selection holds no unexamined candidate."""
    while True:
        fits = {k: verification.apply(v, True, listed) for k, v in lists.items()}
        choice = channels.select(extra_flags, fits, channels.QUOTA)
        complete = listed | verification.verified_names()
        to_examine = [a["name"].lower() for a in choice if a["name"].lower() not in complete]
        if not to_examine:
            return choice
        # the selected rows carry a channel label: verify the original rows
        from_channel = {a["name"].lower(): a for v in fits.values() for a in v}
        verification.verify([from_channel[name] for name in to_examine])


def prepare(query: str, candidates: list[Candidate], deep: bool = False) -> Prepared:
    """Channels (`channels.channels`), slot selection and verification; `candidates` is the list
    of the product (only read). In the pool lists an unverified catalog candidate gets the stale
    metrics of the catalog (no network)."""
    not_applicable: dict[str, str] = {}
    lists = {
        k: [a | {"extra_channel": True} for a in v]
        for k, v in channels.channels(query, not_applicable, deep).items()
    }
    listed, verification = {a["name"].lower() for a in candidates}, Verification()
    top = {a["name"].lower() for a in candidates[: channels.FIRST]}
    selected = _select(top, listed, lists, verification)
    visible = _visible(lists, verification, {identity(a) for a in candidates})
    pool = {k: verification.apply(v, False, listed) for k, v in lists.items()}
    for v in pool.values():
        catalog.fill_from_catalog({a["name"].lower(): a for a in v}, ())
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
    for list_ in lists.values():
        examined = [i for i, a in enumerate(list_) if a["name"].lower() in verification.result]
        for a in list_[: examined[-1] + 1] if examined else []:
            if a["name"].lower() in verification.unreadable:
                visible.setdefault(a["name"].lower(), {"name": a["name"], "url": ""})
            elif _outside(a, identities):
                visible.setdefault(identity(a), {"name": a["name"], "url": a["url"]})
    return list(visible.values())[:UNSEEN]


def _outside(a: Candidate, identities: set[str]) -> bool:
    """A non-GitHub candidate that is not in the list, with a safe `https` link."""
    return (
        not is_repo(a["name"]) and identity(a) not in identities and hub_text.safe_address(a["url"])
    )


def add(
    result: dict[str, Any], query: str, mode: Mode = "", beside: Callable[[], object] | None = None
) -> None:
    """Gate of the product: the slots (the preparation runs together with `beside`, another
    enrichment of the product; its error goes to the caller). In `pool` or `deep` mode the
    channel candidates and the hub neighbors also go to the judge pool, and in `deep` mode the
    embeddings channel too."""
    ready_, side = concurrency.run_concurrently(
        [
            functools.partial(prepare, query, list(result["candidates"]), mode == "deep"),
            beside or _empty,
        ]
    )
    side.result()
    ready = cast("Prepared", ready_.result())  # the two jobs share only the type `object`
    _place(result, ready)
    if mode:
        channels.into_pool(result, ready.lists)
        add_neighbors(result)


def _empty() -> None:
    """Nothing to run beside."""


def _place(result: dict[str, Any], ready: Prepared) -> None:
    """Put the selected candidates into the list (`channels.place`) and the notes into the
    result; if the hub index was read, add "listed in N lists" to every candidate."""
    result["unavailable"].update(ready.notes)
    if ready.absent:
        result["not_found"] = sorted({*result.get("not_found", []), *ready.absent})
    if ready.unverified:
        result["unverified"] = ready.unverified
    not_applicable = dict(ready.not_applicable)
    result["candidates"] = channels.place(result["candidates"], ready.selected)
    if "dir" in ready.lists:
        try:
            hub_index.list_counts(result["candidates"], alias=ready.alias)
            result["sources_checked"].append("hub-index")
        except NotApplicable as e:
            not_applicable["hub-index"] = str(e)[:120]
    if not_applicable:
        result.setdefault("not_applicable", {}).update(not_applicable)


def local_list_counts(candidates: list[Candidate]) -> None:
    """In how many independent awesome lists a candidate appears (`awesome`; a rank score), from
    the local hub index: `enrich.ecosystem` does not ask the remote site for a filled field
    (measured: one request took 34 s). Without an index nothing changes and the site stays the
    fallback."""
    if not hub_index.is_enabled():
        return
    with contextlib.suppress(NotApplicable):
        hub_index.list_counts(candidates)
        for a in candidates:
            a["awesome"] = a.get("listed_in", 0)


def add_neighbors(result: dict[str, Any]) -> None:
    """Judged or deep run: the hub-index neighbors of the first `NEIGHBORS_OF_TOP` candidates
    (at most `NEIGHBORS_PER` GitHub neighbors each, not yet in the list and verified on GitHub;
    dropped if the new name is in the list) go to the end of the list and to the judge pool
    (`hub_neighbors`). Nothing happens when the index is off or broken."""
    if not hub_index.is_enabled():
        return
    existing, added = {a["name"].lower() for a in result["candidates"]}, []
    try:
        for leading in result["candidates"][:NEIGHBORS_OF_TOP]:
            tool = leading["name"] if is_repo(leading["name"]) else leading["url"]
            repos = [d for d in hub_index.neighbors(tool) if d not in existing]
            for repo in repos[:NEIGHBORS_PER]:
                existing.add(repo)
                label = f"hub neighbor: {leading['name']}"[:90]
                added.append(
                    empty_candidate(repo, f"https://github.com/{repo}")
                    | {"sources": [label], "extra_channel": True}
                )
    except NotApplicable:
        return
    verification = Verification(len(added))
    verification.verify(added)
    identities = {identity(a) for a in result["candidates"]}
    proven = [a for a in verification.apply(added, True, set()) if identity(a) not in identities]
    result["unavailable"].update(verification.notes)
    result["not_found"] = sorted({*result.get("not_found", []), *verification.absent})
    result["candidates"] += proven
    result["hub_neighbors"] = [a["name"] for a in proven]
