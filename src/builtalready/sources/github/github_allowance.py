"""Protection of the GitHub core (REST) allowance. At the start of a run the command reads the
remaining allowance once (`read`; the `rate_limit` call costs none). Below `ALLOWANCE_CAP` the tool
throttles itself (`is_throttled`: READMEs are not read, model sub-queries are not enriched) and
says so in one line, which leaves some allowance for other jobs that use `gh`. If the allowance
runs out during the run (`is_exhausted`: GitHub's primary quota message), the "unavailable" notes
of one candidate after another shrink to one reason (`collapse_exhausted_notes`): "GitHub allowance
used up, resets at HH:MM". The result is incomplete."""

import time

from builtalready.core.failures import source_of
from builtalready.core.result import Result
from builtalready.infra import github_quota
from builtalready.infra.github_quota import USED_UP
from builtalready.infra.net import FORMAT_ERRORS, Unavailable, github, read_json, time_limit

READ_MAX = 5  # seconds: the search waits for this answer before it starts
ALLOWANCE_CAP = 500  # below this remaining core allowance the throttled mode is on
STATE: dict[str, float | None] = {"remaining": None, "reset": None}  # None if unknown


def read() -> None:
    """Read the core allowance (remaining, reset epoch); unreadable means unknown: no throttling."""
    try:
        with time_limit(READ_MAX):
            core = read_json(github("rate_limit"))["resources"]["core"]
        STATE.update(remaining=float(core["remaining"]), reset=float(core["reset"]))
    except (Unavailable, *FORMAT_ERRORS):
        STATE.update(remaining=None, reset=None)


def is_throttled() -> bool:
    """Is the remaining core allowance below `ALLOWANCE_CAP`? Unknown: no."""
    remaining = STATE["remaining"]
    return remaining is not None and remaining < ALLOWANCE_CAP


def throttled_line() -> str:
    """The stderr line of the throttled mode."""
    return (
        f"builtalready: GitHub allowance is low (remaining {STATE['remaining']:.0f} < "
        f"{ALLOWANCE_CAP}): throttled mode, READMEs are not read, sub-queries are not enriched"
    )


def is_exhausted(note: str) -> bool:
    """Is the note GitHub's primary quota message ("API rate limit exceeded")? The message of the
    secondary limit ("exceeded a secondary rate limit") does not count: that one waits briefly and
    `builtalready.infra.net` retries."""
    return "rate limit exceeded" in note.lower()


def reset_note() -> str:
    """Local time (HH:MM) when the allowance opens; if unknown it is read again, else "?"."""
    if STATE["reset"] is None:
        read()
    reset = STATE["reset"]
    return "?" if reset is None else time.strftime("%H:%M", time.localtime(reset))


def collapse_exhausted_notes(result: Result) -> None:
    """Delete the notes that come from an exhausted core allowance (repo, README, list) and put one
    reason in their place (`result["extra_incomplete"]`). The search allowance is separate
    (30/min): `remote_search.search_github` waits for it, and if it is skipped the note
    "github-search unavailable" stays; when the run's waits for it are used up,
    `collapse_refused_quota_notes`."""
    exhausted = [
        name for name, note in result["unavailable"].items()
        if source_of(name) != "github-search" and is_exhausted(str(note))
    ]  # fmt: skip
    if not exhausted:
        return
    for name in exhausted:
        del result["unavailable"][name]
    result.setdefault("extra_incomplete", []).append(
        f"GitHub allowance used up, resets at {reset_note()}"
    )


def collapse_refused_quota_notes(result: Result) -> None:
    """If a quota wait was refused while this result was made (`github_quota.take_refusal`, on
    any path: search, repository, README), the result is incomplete with that one reason
    (`result["extra_incomplete"]`); the copies of it in "unavailable" notes go (a note with
    nothing else goes too)."""
    if (reason := github_quota.take_refusal()) is None:
        return
    for name, note in list(result["unavailable"].items()):
        if kept := [part for part in str(note).split("; ") if USED_UP not in part]:
            result["unavailable"][name] = "; ".join(kept)
        else:
            del result["unavailable"][name]
    result.setdefault("extra_incomplete", []).append(reason)
