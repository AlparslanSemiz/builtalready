"""Scorecard and package names of the listed tools, for the final order and the table."""

import functools
from typing import Any

from builtalready.core.view import render
from builtalready.infra import concurrency, errors, progress
from builtalready.sources import enrich
from builtalready.sources.registries import deps_dev, package_names

Result = dict[str, Any]  # output of `pipeline.scan`


def add(result: Result) -> None:
    """deps.dev facts for the final order: Scorecard and package names, at the same time. The
    names that `registry_match.mark` reads next are fetched meanwhile (kept for the run)."""
    progress.progress("scoring: deps.dev, packages")
    candidates, unavailable = result["candidates"], result["unavailable"]
    stale = [tool for tool in candidates[: render.SHOWN] if tool.get("catalog_stale")]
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
        unavailable["packages/names"] = errors.reason_of(error)
