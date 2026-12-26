"""The last step of a quick search: little-used rows last inside their group (`use_order`),
after the package facts are read, so it sees the final measures (`pipeline` calls `apply`); a
formula's own row leaves when a repository row installs with it (`brew_search.one_row`)."""

import functools
from datetime import UTC, date, datetime

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.install import brew_search
from builtalready.core.result import Result
from builtalready.core.selection import use_order
from builtalready.infra import concurrency, errors
from builtalready.sources import enrich
from builtalready.sources.registries import deps_dev, package_names

TOP = 10  # the rows a reader sees first


def apply(result: Result, depsdev: bool) -> None:
    """Little-used rows last inside their group (`use_order`). A row that this moves up into the
    first rows gets the facts that `scoring.add_scorecard_and_packages` gave the rows there
    (Scorecard, packages, images); rows that were there already are not asked again. Then a
    formula's own row leaves when a repository row installs with it (`brew_search.one_row`, which
    needs the final packages); a row that this moves up gets the facts too, and the join looks
    again. Only rows that are not little used move up in the order, and new facts can only add signs
    of use."""
    before, today = result["candidates"], datetime.now(UTC).date()
    result["candidates"] = use_order.little_used_last(before, today)
    built = package_names.built_from()
    while True:
        _read_live(result, before, today)
        if depsdev:
            _facts(result, before)
        joined = brew_search.one_row(result["candidates"], built)
        if len(joined) == len(result["candidates"]):
            return
        before, result["candidates"] = result["candidates"], joined


def _facts(result: Result, before: list[Candidate]) -> None:
    """Scorecard and packages of the rows that came into the first rows since `before`."""
    after = result["candidates"]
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
    if reason := notes.pop("deps.dev", None):  # all of these rows failed, not the whole source
        notes |= {f"deps.dev/{row['name']}": reason for row in scored}
    result["unavailable"] |= notes


def _read_live(result: Result, before: list[Candidate], today: date) -> None:
    """A repo row that the order moved into the first `TOP` without a live read (it stood after
    the rows `enrich.refresh` reads) is read now: one batched request, only then. One that GitHub
    has not leaves and the order is made again, as the next row moves up."""
    seen = {id(row) for row in before[:TOP]}
    while names := [
        row["name"]
        for row in result["candidates"][:TOP]
        if id(row) not in seen
        and candidate_rows.is_repo(row["name"])
        and not enrich.was_read(row["name"])
    ]:
        seen |= {id(row) for row in result["candidates"][:TOP]}
        enrich.refresh(result, names, first=0)
        result["candidates"] = use_order.little_used_last(result["candidates"], today)


def _newcomers(rows: list[Candidate], earlier: list[Candidate]) -> list[Candidate]:
    """The rows that are not among `earlier` (the same row object, not an equal one)."""
    seen = {id(row) for row in earlier}
    return [row for row in rows if id(row) not in seen]
