"""Is this very package used by many? The counts of a row can belong to another package of the
repository (the crate `safetensors`, not the one on PyPI), and a command to copy needs the proof
for the package that it names (`view.brief`)."""

import functools
from collections.abc import Mapping

from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.output_types import Package
from builtalready.core.result import FIRST_ROWS
from builtalready.infra import concurrency, errors
from builtalready.sources.registries import deps_dev, ecosystems

LOOKED_AT = 2  # the first packages of a row: one of them gives the command


def note(candidates: list[Candidate]) -> None:
    """Write `much_used` to the first unsigned packages of the first rows; without an answer it
    stays away, which means "not known"."""
    open_ones = [
        (row, package)
        for row in candidates[:FIRST_ROWS]
        for package in (row.get("packages") or [])[:LOOKED_AT]
        if package["confirmed_by"] and package.get("signed") is False
    ]
    answers = concurrency.run_concurrently(
        [functools.partial(_counts, row, package) for row, package in open_ones]
    )
    for (_, package), answer in zip(open_ones, answers, strict=True):
        try:
            package["much_used"] = ownership.is_much_used(answer.result())
        except errors.ERRORS:
            continue


def _counts(row: Candidate, package: Package) -> Mapping[str, object]:
    """The row's own counts if they are of this package, else what ecosyste.ms has for it."""
    counted = (row.get("ecosystem"), str((row.get("package") or ("",))[0]))
    is_same = counted == (package["manager"], package["name"]) and " " not in (
        row.get("downloads_of") or ""
    )
    return row if is_same else ecosystems.facts_of(package["manager"], package["name"])


def count_dependencies(row: Candidate) -> None:
    """`runtime_dependencies` of the project's own package, if the registry tells."""
    package = next(iter(row.get("packages") or []), None)
    if not package or not package["confirmed_by"] or "one_of_several" in package:
        return
    try:
        count = deps_dev.direct_dependencies(package["manager"], package["name"])
    except errors.ERRORS:
        return
    if count is not None:
        row["runtime_dependencies"] = count
