"""Model family choice, in one place: step (suggestion, web, judge) → families in order.

If a family does not answer (usage limit, time box, no sandbox, broken answer), the same prompt
goes once to the other (`attempt`). A family that hit its usage limit is skipped until the end,
except for one probe an hour (`limits`); a probe that answers makes it usable again. In deep web
search both families run at once (`paired`): when one passes `LATENESS` s and the other is
ready, the late one's process group is stopped and a note says so. Which family answered each
step, and why others failed, goes to `result["models"]` (`record`).
"""

import os
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, wait

from builtalready.core.result import Result
from builtalready.infra import concurrency, errors
from builtalready.infra.process import cancel, cancellable
from builtalready.llm import gemini_cli, limits

FAMILIES = ("codex", "claude")  # order for the suggestion and the quick web search
RESERVE = "gemini"  # suggestions only, when both families fail (why: `gemini_cli`)
BINARIES = {"codex": "codex", "claude": "claude", RESERVE: gemini_cli.BINARY}  # the CLI of each
OPPOSITE = {"codex": "claude", "claude": "codex"}
JUDGE = ("claude", "codex")  # judge order when both families searched
LATENESS = 150  # seconds; in a paired run the late family is dropped then
TEMP = "called a tool"  # a passing error: the same prompt usually works the second time


def in_order(step: str, searcher: Iterable[str] = ()) -> tuple[str, ...]:
    """The step's families in order: Codex then Claude for suggestion and web (then the reserve
    for the suggestion, if it is installed); for the judge the searcher's opposite first, then the
    `JUDGE` order."""
    reserve = os.environ.get("BUILTALREADY_RESERVE") != "0" and gemini_cli.is_installed()
    if step == "suggestion" and reserve:
        return (*FAMILIES, RESERVE)
    if step != "judge":
        return FAMILIES
    searcher = set(searcher)
    opposites = [
        OPPOSITE[family]
        for family in sorted(searcher)
        if family in OPPOSITE and OPPOSITE[family] not in searcher
    ]
    return tuple(dict.fromkeys([*opposites, *JUDGE]))


def who(step: str) -> tuple[list[str], str]:
    """The families that a step can ask now, and a line that also names those at their limit."""
    order = in_order(step)
    free = [family for family in order if not limits.is_skipped(family)]
    full = [f"{family}: {note}" for family in order if (note := limits.limit_note(family))]
    return free, "; ".join([", then ".join(free) or "no model is free", *full])


def attempt[T](
    families: Sequence[str],
    invoke: Callable[[str], T],
    error_type: type[Exception],
    provided: Callable[[T], bool] | None = None,
) -> tuple[T, str, list[str]]:
    """Try the families in order, skipping full ones (but a full family's hourly probe goes
    through, `limits.claim`; its answer lifts the marker if it came from the provider:
    `provided`, default yes. A cached answer still uses up that hour's probe). If all fail and
    the last failure is a passing one (`TEMP`: the model tried to call a tool, the answer was
    dropped), that family gets one more try. Return (answer, family, "family: reason" notes);
    raise `error_type` with all reasons if it still fails."""
    failed: list[str] = []

    def one(family: str) -> T | None:
        try:
            return invoke(family)
        except error_type as error:
            failed.append(f"{family}: {error}")
            return None

    for family in families:
        note, probe = limits.claim(family)
        if note is not None:
            failed.append(f"{family}: {note}")
        elif (answer := one(family)) is not None:
            if probe and (provided is None or provided(answer)):
                limits.lift(family, probe)
            return answer, family, failed
    last = next((name for name in reversed(families) if not limits.is_skipped(name)), None)
    own = next((note for note in reversed(failed) if note.startswith(f"{last}: ")), "")
    if last and TEMP in own and (answer := one(last)) is not None:
        return answer, last, failed
    raise error_type("; ".join(failed) or "no family")


def paired[T](
    families: Sequence[str],
    invoke: Callable[[str], T],
    error_type: type[Exception],
    provided: Callable[[T], bool] | None = None,
) -> tuple[dict[str, T], list[str]]:
    """Run the families at once (full ones skipped, probes and `provided` as in `attempt`): the
    answers and the failure notes, in family order."""
    failed: dict[str, str] = {}
    probes: dict[str, limits.Marker | None] = {}
    working: list[str] = []
    for family in families:
        note, probes[family] = limits.claim(family)
        if note is None:
            working.append(family)
        else:
            failed[family] = note
    ready = _race(working, invoke, error_type, failed)
    for family, answer in ready.items():
        if (probe := probes[family]) and (provided is None or provided(answer)):
            limits.lift(family, probe)  # the probe answered
    return ready, [f"{family}: {failed[family]}" for family in families if family in failed]


def _race[T](
    families: list[str],
    invoke: Callable[[str], T],
    error_type: type[Exception],
    failed: dict[str, str],
) -> dict[str, T]:  # fmt: skip
    """The answers of the families, asked at once; failure notes go into `failed`. All are
    awaited, but after `LATENESS` s with an answer ready, the process groups of the unfinished
    ones are stopped (`cancel`) and noted as dropped."""
    tokens = {family: threading.Event() for family in families}
    ready: dict[str, T] = {}
    with concurrency.pool(len(families)) as pool:
        futures = {
            pool.submit(_with_token, tokens[family], invoke, family): family for family in families
        }
        for call in _wait(set(futures), ready, time.monotonic() + LATENESS):
            try:
                ready[futures[call]] = call.result()
            except error_type as error:
                failed[futures[call]] = str(error)
            except errors.INTERNAL_ERRORS as error:
                failed[futures[call]] = errors.reason_of(error)
        for call, family in futures.items():
            if family in ready or family in failed:
                continue
            if call.done() and call.exception() is None:  # done in the instant after the wait
                ready[family] = call.result()
                continue
            cancel(tokens[family])
            failed[family] = f"{LATENESS} s was not enough, dropped"
    return ready


def _wait[T](pending: set[Future[T]], ready: dict[str, T], deadline: float) -> Iterator[Future[T]]:
    """Yield calls as they finish; stop waiting after `deadline` once an answer is `ready`."""
    while pending and not (ready and deadline <= time.monotonic()):
        seconds = max(0.0, deadline - time.monotonic()) if ready else None
        finished_jobs, pending = wait(pending, timeout=seconds, return_when=FIRST_COMPLETED)
        yield from finished_jobs


def _with_token[T](token: threading.Event, invoke: Callable[[str], T], family: str) -> T:
    with cancellable(token):
        return invoke(family)


def record(result: Result, step: str, family: str, failed: Sequence[str] = ()) -> None:
    """Write the step's answering family (or "-") and the failure notes to `result["models"]`."""
    models = result.setdefault("models", {})
    models[step] = family or "-"
    if failed:
        models.setdefault("failed", {})[step] = "; ".join(failed)
