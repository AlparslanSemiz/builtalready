"""The last step of a quick search: little-used rows last inside their group (`core/use_order.py`),
after the package facts are read, so it sees the final measures (`pipeline` calls `apply`); a
formula's own row leaves when a repository row installs with it (`packages.one_row`)."""

import functools
from datetime import UTC, date, datetime
from typing import Any

from builtalready.core import packages, parsing, use_order
from builtalready.core.parsing import Candidate
from builtalready.infra import concurrency, errors
from builtalready.sources import deps_dev, enrich, package_names

Result = dict[str, Any]
TOP = 10  # the rows a reader sees first


def apply(result: Result, depsdev: bool) -> None:
    """Little-used rows last inside their group (`use_order`). A row that this moves up into the
    first rows gets the facts that `pipeline._score` gave the rows there (Scorecard, packages,
    images); rows that were there already are not asked again. No second pass is needed: only
    rows that are not little used move up, and new facts can only add signs of use."""
    before, today = result["candidates"], datetime.now(UTC).date()
    result["candidates"] = use_order.little_used_last(before, today)
    _read_live(result, before, today)
    result["candidates"] = packages.one_row(result["candidates"])  # needs the package facts
    after = result["candidates"]
    if not depsdev:
        return
    scored = _newcomers(deps_dev.first_repos(after), deps_dev.first_repos(before))
    named = _newcomers(after[: package_names.CHECKED], before[: package_names.CHECKED])
    notes: dict[str, str] = {}  # a failure here does not make the whole source unavailable
    answers = concurrency.run_concurrently(
        [
            functools.partial(deps_dev.score_all, scored, [], notes),
            functools.partial(package_names.add, named, result["unavailable"]),
        ]
    )
    for answer in answers:
        try:
            answer.result()
        except errors.ERRORS as error:
            result["unavailable"]["packages/names"] = errors.reason_of(error)
    result["unavailable"] |= {key: note for key, note in notes.items() if key != "deps.dev"}


def _read_live(result: Result, before: list[Candidate], today: date) -> None:
    """A repo row that the order moved into the first `TOP` without a live read (it stood after
    the rows `enrich.refresh` reads) is read now: one batched request, only then. One that GitHub
    has not leaves and the order is made again, as the next row moves up."""
    seen = {id(row) for row in before[:TOP]}
    while names := [
        row["name"]
        for row in result["candidates"][:TOP]
        if id(row) not in seen and parsing.is_repo(row["name"]) and not enrich.was_read(row["name"])
    ]:
        seen |= {id(row) for row in result["candidates"][:TOP]}
        enrich.refresh(result, names, first=0)
        result["candidates"] = use_order.little_used_last(result["candidates"], today)


def _newcomers(rows: list[Candidate], earlier: list[Candidate]) -> list[Candidate]:
    """The rows that are not among `earlier` (the same row object, not an equal one)."""
    seen = {id(row) for row in earlier}
    return [row for row in rows if id(row) not in seen]
