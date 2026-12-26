"""Channel scans that start while the model's sub-queries run (`Ahead`).

The extra channels are local files and the model's sub-queries wait for the network, so the scans
begin as soon as the model answers. The first model query gets every channel
(`slots.add_channel_candidates` reads it).

In a quick search with the relevance check (`original` set) the keyword channels also read the
user's text and the other model queries (`others`). The first 2 candidates of each of these lists
that are not among the first 25 rows go to the check; those already in the pool are skipped, not
replaced. Measured offline on 124 recorded quick searches: 2 more missed tools come into the check,
for 14 candidates per search, and no tool that was in the check leaves it.

All scans share one executor: at most `AT_ONCE` run at the same time, the first query's first."""

from concurrent.futures import Future, ThreadPoolExecutor

from builtalready.core.candidate import Candidate
from builtalready.infra import errors
from builtalready.search import channels

AT_ONCE = 4  # channel scans at the same time (local files, beside the network sub-queries)
Lists = dict[str, list[Candidate]]  # channel name -> ranked candidates
Scanned = tuple[Lists, dict[str, str]]  # channel lists, notes


class Ahead:
    """The channel lists of the model's queries, computed in the background. Used as a context:
    on leaving, scans that have not begun are cancelled (running ones end by themselves)."""

    def __init__(self, embedded: bool, original: str = "") -> None:
        self.embedded = embedded  # the first query with the embeddings channel
        self.original = original  # the user's text: with it, the other queries are scanned too
        self.running: dict[tuple[str, bool], dict[str, Future[list[Candidate]]]] = {}
        self.queries: list[str] = []
        self.executor: ThreadPoolExecutor | None = None

    def __enter__(self) -> "Ahead":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Cancel the scans that have not begun; do not wait for the running ones."""
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)

    def start(self, queries: list[str]) -> None:
        """Begin in the background: every channel for the first query; with `original`, the
        keyword channels for the user's text and the other model queries. No query: nothing."""
        if not queries:
            return
        self.queries = list(queries)
        self.executor = self.executor or ThreadPoolExecutor(AT_ONCE)
        for query, embedded in [
            (queries[0], self.embedded),
            *((text, False) for text in self._others()),
        ]:
            self.running[query, embedded] = {
                name: self.executor.submit(scan, query)
                for name, scan in channels.scanners(embedded).items()
            }

    def lists(self, query: str) -> Scanned:
        """The lists and notes of the query, waited for or computed now."""
        not_applicable: dict[str, str] = {}
        futures = self.running.get((query, self.embedded))
        if futures is None:
            return channels.channels(query, not_applicable, self.embedded), not_applicable
        return channels.collect(futures, not_applicable), not_applicable

    def others(self) -> list[Lists]:
        """The keyword-channel lists of the user's text and the other model queries, in this
        order. A query that failed is left out (its notes too: the first query names a broken
        channel); nothing was started without a model answer or without `original`."""
        found = []
        for query in self._others():
            try:
                found.append(channels.collect(self.running[query, False], {}))
            except errors.ERRORS:  # also KeyError: not started
                continue
        return found

    def _others(self) -> list[str]:
        """The user's text and the model queries after the first, once each, without the first."""
        if not self.original or not self.queries:
            return []
        texts = [self.original, *self.queries[1:]]
        return [text for text in dict.fromkeys(texts) if text.strip() and text != self.queries[0]]
