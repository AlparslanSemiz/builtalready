"""Is a channel candidate real and what is its name today? (`slots` uses the answer.)

A candidate from a local file may be gone or renamed, so it is read on GitHub before it takes a
place in the list: a 404 drops it, a new name replaces the old one."""

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.core.failures import Failures
from builtalready.sources import enrich


class Verification:
    """The live reads of one query (at most `limit`). `result`: old name (lower case) -> verified
    candidate (name and link as GitHub returns them; `old_name` if it moved) or None (404 or
    unreadable). `skipped`: names that the budget left unread; nothing speaks against them."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.result: dict[str, Candidate | None] = {}
        self.unreadable: set[str] = set()
        self.skipped: set[str] = set()
        self.notes: Failures = {}
        self.absent: list[str] = []
        self.alias: dict[str, set[str]] = {}

    def verify(self, candidates: list[Candidate]) -> None:
        """Read the candidates within the budget concurrently (`enrich.enrich_all`); the rest
        gets no place in the list but stays in the pool."""
        remaining = max(0, self.limit - len(self.result))
        examined = {candidate["name"].lower(): candidate for candidate in candidates[:remaining]}
        live: dict[str, Candidate] = {
            old: {**candidate, "stars": "?"} for old, candidate in examined.items()
        }
        self.result |= dict.fromkeys(examined, None)
        self.skipped |= {candidate["name"].lower() for candidate in candidates[remaining:]}
        self.absent += enrich.enrich_all(live, self.notes)
        for old, candidate in live.items():
            if not isinstance(candidate["stars"], int):
                self.unreadable.add(old)
                continue
            # live metrics came: the stale catalog value is not needed
            candidate.pop("catalog", None)
            if candidate["name"].lower() != old:
                candidate["old_name"] = old
                self.alias.setdefault(candidate["name"].lower(), set()).add(old)
            self.result[old] = candidate

    def verified_names(self) -> set[str]:
        """Lower-case (new) names of the verified candidates."""
        return {candidate["name"].lower() for candidate in self.result.values() if candidate}

    def apply(self, candidates: list[Candidate], slot: bool, listed: set[str]) -> list[Candidate]:
        """A channel list after verification: an examined candidate in its verified form or, if it
        is gone, dropped; the same name once. With `slot`, everything that nobody could verify
        drops too: an unreadable or skipped one, a non-GitHub candidate that is not in the list."""
        output, names = [], set()
        for candidate in candidates:
            name = candidate["name"].lower()
            unread = name in self.unreadable or name in self.skipped
            verified = candidate if unread else self.result.get(name, candidate)
            unverifiable = slot and (
                unread or (not is_repo(candidate["name"]) and name not in listed)
            )
            if verified and not unverifiable and verified["name"].lower() not in names:
                names.add(verified["name"].lower())
                output.append(verified)
        return output
