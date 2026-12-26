"""The GitHub search quota of this login (30 calls a minute) and the wait budget of a run.

Every search call first takes a unit of the quota (`take_slot`, under `SEARCH_LOCK`, so the calls of
a run take turns). With none left it waits for the window to renew.

Another process with the same login can keep taking the quota, so a search command limits its waits
in total (`limited_waits`, `RUN_BUDGET`, shared by all threads). When that is used up, a call that
would wait fails at once (`UsedUp`, with `USED_UP` in its reason) and the search goes on with what
it has; from the first refusal on, nothing in the run waits any more. Without `limited_waits`
(builders, news, exams) every wait is made."""

import contextlib
import dataclasses
import math
import sys
import threading
import time
from collections.abc import Callable, Iterator

SEARCH_INTERVAL = 2.1  # seconds between calls if the search quota cannot be read (30 calls/minute)
QUOTA_WAIT = 30  # seconds before the single retry after a quota error (the window is a minute)
QUOTA_CAP = 65  # seconds: the longest wait for a quota reset (the window is 60 s)
RUN_BUDGET = 65  # seconds: all quota waits of one search command together (one window and a bit)
USED_UP = "GitHub quota waits of this search used up"
SHARED = "the 30 searches a minute are shared by every process on this login"
SEARCH_LOCK = threading.Lock()
BUDGET_LOCK = threading.Lock()


@dataclasses.dataclass
class Quota:
    """Search quota: the remaining calls the server reported (None: unknown), the reset time
    (epoch) and, while the quota is unknown, the time of the last search (monotonic)."""

    remaining: int | None = None
    reset: float = 0.0
    last: float = 0.0
    unreachable: bool = False  # `rate_limit` failed with a network or server error: no waiting


@dataclasses.dataclass
class Budget:
    """Seconds of quota waits this run may still spend (None: no limit), seconds spent, and
    whether a wait was refused since the last result (that one is incomplete: `take_refusal`)."""

    left: float | None = None
    spent: float = 0.0
    refused: bool = False


SEARCH = Quota()  # `net` fills it from the server, `take_slot` counts it down
BUDGET = Budget()  # opened by `limited_waits` for one search command


class UsedUp(Exception):
    """The wait budget of this run is used up: the call fails at once instead of waiting."""


@contextlib.contextmanager
def limited_waits(seconds: float = RUN_BUDGET) -> Iterator[None]:
    """Inside the block the quota waits of this process together take at most `seconds`; after
    it, the budget that was there before is back."""
    with BUDGET_LOCK:
        before = dataclasses.replace(BUDGET)
        BUDGET.left, BUDGET.spent, BUDGET.refused = seconds, 0.0, False
    try:
        yield
    finally:
        with BUDGET_LOCK:
            BUDGET.left, BUDGET.spent, BUDGET.refused = before.left, before.spent, before.refused


def take_refusal() -> str | None:
    """The one reason for a result if a quota wait was refused while it was made, else None. It is
    taken: the next result of the run (`--in-house`) starts without it; the seconds spent stay."""
    with BUDGET_LOCK:
        refused, BUDGET.refused = BUDGET.refused, False
        return _reason() if refused else None


def _reason() -> str:
    """The reason of a refusal, with the whole seconds waited (63 for 30 waits of 2.1 s)."""
    return f"{USED_UP} (waited {math.ceil(round(BUDGET.spent, 3))} s, {SHARED})"  # no "; "


def _refuse() -> None:
    """Note the refusal, leave nothing to wait for the rest of the run, and fail the call
    (`UsedUp`); the caller holds `BUDGET_LOCK`."""
    BUDGET.refused, BUDGET.left = True, 0.0
    raise UsedUp(_reason())


def wait(seconds: float) -> None:
    """Sleep for a quota wait, after telling stderr why and how long (no silent waiting)."""
    if seconds > 0:
        print(
            f"builtalready: GitHub's search limit, waiting {math.ceil(seconds)} s", file=sys.stderr
        )
        time.sleep(seconds)


def wait_for_quota(seconds: float) -> None:
    """`wait` for the quota, within the budget of the run: a wait longer than what is left raises
    `UsedUp` at once (a shorter wait would end before the quota is back)."""
    if seconds <= 0:
        return
    with BUDGET_LOCK:
        if BUDGET.left is not None:
            if seconds > BUDGET.left:
                _refuse()
            BUDGET.left -= seconds
            BUDGET.spent += seconds
    wait(seconds)


def take_slot(read_quota: Callable[[], None]) -> None:
    """Take one unit of the search quota. A renewed window means the quota is read again
    (`read_quota` sets `SEARCH`); with none left, wait for the reset (at most `QUOTA_CAP`, within
    the budget; under a budget a quota still empty after the wait fails the call instead of
    sending it); with the quota unknown, wait the old interval (within the budget; not at all if
    the quota endpoint cannot be reached). Every sleep prints a line to stderr first (`wait`)."""
    with SEARCH_LOCK:
        if time.time() >= SEARCH.reset:
            read_quota()
        if _empty():  # a reset time already past (clocks differ): the wait of a quota error
            seconds = SEARCH.reset - time.time() + 1
            wait_for_quota(min(QUOTA_CAP, seconds if seconds > 0 else QUOTA_WAIT))
            read_quota()
            _refuse_if_empty()
        if SEARCH.remaining is not None:
            SEARCH.remaining -= 1
        elif not SEARCH.unreachable:
            wait_for_quota(max(0.0, SEARCH.last + SEARCH_INTERVAL - time.monotonic()))
            SEARCH.last = time.monotonic()


def _empty() -> bool:
    """Has the server said that no search call is left in this window?"""
    return SEARCH.remaining is not None and SEARCH.remaining <= 0


def _refuse_if_empty() -> None:
    """Under a budget, a quota still empty after its wait fails the call: sending it would only
    bring a quota error and one more wait."""
    with BUDGET_LOCK:
        if BUDGET.left is not None and _empty():
            _refuse()
