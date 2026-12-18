"""Channel scans that start while the model's sub-queries run (`Ahead`).

The extra channels are local files, the model's sub-queries wait for the network, so the scans
begin as soon as the model answers. The first model query gets every channel (`slots.add` reads
it). In a quick search with the relevance check (`original` set) the keyword channels also read
the user's text and the other model queries (`others`): measured offline on 124 recorded quick
searches, their first 2 new names per channel bring 2 more missed tools into the check, about 14
candidates per search, and no tool that was in the check leaves it."""

from concurrent.futures import Future, ThreadPoolExecutor

from builtalready.core.parsing import Candidate
from builtalready.infra import errors
from builtalready.search import channels

Lists = dict[str, list[Candidate]]  # channel name -> ranked candidates
Scanned = tuple[Lists, dict[str, str]]  # channel lists, notes


class Ahead:
    """The channel lists of the model's queries, computed in the background."""

    def __init__(self, embedded: bool, original: str = "") -> None:
        self.embedded = embedded  # the first query with the embeddings channel
        self.original = original  # the user's text: with it, the other queries are scanned too
        self.running: dict[tuple[str, bool], Future[Scanned]] = {}
        self.queries: list[str] = []

    def start(self, queries: list[str]) -> None:
        """Begin in the background: every channel for the first query; with `original`, the
        keyword channels for the user's text and the other model queries."""
        self.queries = list(queries)
        jobs = [(queries[0], self.embedded), *((query, False) for query in self._others())]
        for query, embedded in jobs:
            executor = ThreadPoolExecutor(1)
            self.running[query, embedded] = executor.submit(_scan, query, embedded)
            executor.shutdown(wait=False)  # the job itself still runs

    def lists(self, query: str) -> Scanned:
        """The lists and notes of the query, waited for or computed now."""
        ready = self.running.get((query, self.embedded))
        return ready.result() if ready else _scan(query, self.embedded)

    def others(self) -> list[Lists]:
        """The keyword-channel lists of the user's text and the other model queries, in this
        order. A query that failed is left out (its notes too: the first query names a broken
        channel); nothing was started without a model answer or without `original`."""
        found = []
        for query in self._others():
            try:
                found.append(self.running[query, False].result()[0])
            except errors.ERRORS:  # also KeyError: not started
                continue
        return found

    def _others(self) -> list[str]:
        """The user's text and the model queries after the first, once each, without the first."""
        if not self.original or not self.queries:
            return []
        texts = [self.original, *self.queries[1:]]
        return [text for text in dict.fromkeys(texts) if text.strip() and text != self.queries[0]]


def _scan(query: str, embedded: bool) -> Scanned:
    not_applicable: dict[str, str] = {}
    return channels.channels(query, not_applicable, embedded), not_applicable
