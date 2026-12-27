"""The last step of a quick search: little-used rows last inside their group (`use_order`),
after the package facts are read, so it sees the final measures (`pipeline` calls `apply`); a
formula's own row leaves when a repository row installs with it (`brew_search.one_row`)."""

import contextlib
import functools
from collections.abc import Callable
from datetime import UTC, datetime

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Side
from builtalready.core.install import brew_search
from builtalready.core.need import language_words, search_terms
from builtalready.core.result import FIRST_ROWS, TABLE_ROWS, Result
from builtalready.core.selection import exclusions, use_order
from builtalready.infra import concurrency, errors
from builtalready.sources import enrich, remote_search
from builtalready.sources.registries import deps_dev, ecosystems, package_claims, package_names


def apply(result: Result, depsdev: bool) -> None:
    """Little-used rows last inside their group (`use_order`). A row that this moves up into the
    first rows gets the facts that `scoring.add_scorecard_and_packages` gave the rows there
    (Scorecard, packages, images); rows that were there already are not asked again. Then a
    formula's own row leaves when a repository row installs with it (`brew_search.one_row`, which
    needs the final packages); a row that this moves up gets the facts too, and the join looks
    again. Only rows that are not little used move up in the order, and new facts can only add signs
    of use."""
    before, today = result["candidates"], datetime.now(UTC).date()
    _, language = search_terms.parse_terms(result.get("query", ""), remote_search.dictionary())
    excluded = exclusions.excluded(result)
    if language in excluded or language_words.is_of_a_client(result.get("query", ""), language):
        language = None
    order = functools.partial(
        use_order.little_used_last,
        today=today,
        language=language,
        excluded=excluded,
    )
    _read_exclusions(result, excluded)
    result["candidates"] = order(before)
    built = package_names.built_from()
    while True:
        _read_live(result, before, order)
        if depsdev:
            _facts(result, before)
        joined = brew_search.one_row(result["candidates"], built)
        if len(joined) == len(result["candidates"]):
            return
        before, result["candidates"] = result["candidates"], joined


def _read_exclusions(result: Result, excluded: frozenset[str]) -> None:
    """What the READMEs of the first rows say about the things that the need excludes. The package
    step has read most of these READMEs already."""
    rows = [
        row
        for row in result["candidates"][:TABLE_ROWS]
        if candidate_rows.is_repo(row["name"]) and row.get("match") in use_order.HELPFUL
    ]
    if not excluded or not rows:
        return
    reads = [functools.partial(package_claims.readme_of, row["name"]) for row in rows]
    for row, answer in zip(rows, concurrency.run_concurrently(reads), strict=True):
        with contextlib.suppress(*errors.ERRORS):  # not read: the general line says "not checked"
            row["readme_exclusions"] = exclusions.in_readme(answer.result(), excluded)


def count_use(result: Result) -> None:
    """Downloads and dependents for the first rows that joined the list after the others were
    counted (from the web, a registry or an extra channel)."""
    late = [
        row
        for row in result["candidates"][:FIRST_ROWS]
        if candidate_rows.is_repo(row["name"]) and "usage_unread" not in row
    ]
    if late:
        ecosystems.add_package_facts(late, result["unavailable"])


def _facts(result: Result, before: list[Candidate]) -> None:
    """Scorecard and packages of the rows that came into the first rows since `before`."""
    after = result["candidates"]
    scored = _newcomers(deps_dev.first_repos(after), deps_dev.first_repos(before))
    named = _newcomers(after[: package_names.CHECKED], before[: package_names.CHECKED])
    notes: Failures = {}  # a failure here does not make the whole source unavailable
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
            result["unavailable"][Side("packages", "names")] = errors.reason_of(error)
    if reason := notes.pop("deps.dev", None):  # all of these rows failed, not the whole source
        notes |= {Side("deps.dev", row["name"]): reason for row in scored}
    result["unavailable"] |= notes


def _read_live(
    result: Result, before: list[Candidate], order: Callable[[list[Candidate]], list[Candidate]]
) -> None:
    """A repo row that the order moved into the `FIRST_ROWS` without a live read (it stood after the
    rows `enrich.refresh` reads) is read now: one batched request, only then. One that GitHub
    has not leaves and the order is made again, as the next row moves up."""
    seen = {id(row) for row in before[:FIRST_ROWS]}
    while names := [
        row["name"]
        for row in result["candidates"][:FIRST_ROWS]
        if id(row) not in seen
        and candidate_rows.is_repo(row["name"])
        and not enrich.was_read(row["name"])
    ]:
        seen |= {id(row) for row in result["candidates"][:FIRST_ROWS]}
        enrich.refresh(result, names, first=0)
        result["candidates"] = order(result["candidates"])


def _newcomers(rows: list[Candidate], earlier: list[Candidate]) -> list[Candidate]:
    """The rows that are not among `earlier` (the same row object, not an equal one)."""
    seen = {id(row) for row in earlier}
    return [row for row in rows if id(row) not in seen]
