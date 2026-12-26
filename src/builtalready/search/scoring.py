"""Scorecard and package names of the listed tools, for the final order and the table."""

import functools

from builtalready.core.failures import Side
from builtalready.core.result import TABLE_ROWS, Result
from builtalready.infra import concurrency, errors, progress
from builtalready.sources import enrich
from builtalready.sources.registries import deps_dev, package_names


def add_scorecard_and_packages(result: Result) -> None:
    """deps.dev facts for the final order: Scorecard and package names, at the same time. The
    names that `own_registry_match.mark` reads next are fetched meanwhile (kept for the run)."""
    progress.progress("scoring: deps.dev, packages")
    candidates, unavailable = result["candidates"], result["unavailable"]
    stale = [tool for tool in candidates[:TABLE_ROWS] if tool.get("catalog_stale")]
    scores, names, _ = concurrency.run_concurrently(
        [
            functools.partial(
                deps_dev.score_all, candidates, result["sources_checked"], unavailable
            ),
            functools.partial(package_names.add, candidates, unavailable),
            functools.partial(enrich.moved_repos, stale),
        ]
    )
    scores.result()
    try:
        names.result()
    except errors.ERRORS as error:
        unavailable[Side("packages", "names")] = errors.reason_of(error)
