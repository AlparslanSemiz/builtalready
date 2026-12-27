"""Is this very package used by many? The counts of a row can belong to another package of the
repository (the crate `safetensors`, not the one on PyPI), and a command to copy needs the proof
for the package that it names (`view.brief`)."""

import functools
from collections.abc import Mapping
from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership
from builtalready.core.output_types import Package
from builtalready.core.result import FIRST_ROWS
from builtalready.core.view import render
from builtalready.infra import concurrency, errors
from builtalready.sources.registries import deps_dev, ecosystems

STILL_WRITTEN = 365  # days between the last release and the last push

PAGES = ("https://www.npmjs.com/package/", "https://crates.io/crates/")  # of a registry row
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


def count_installed(candidates: list[Candidate]) -> None:
    """The use of the package that a reader installs, in the first rows: the crate `jiter` was
    counted, `pip install jiter` was the command. Without an answer the other count stays, and
    `view.render.usage` says whose it is."""
    for row in candidates[:FIRST_ROWS]:
        _drop_side_package(row)
    wrong = [
        (row, package)
        for row in candidates[:FIRST_ROWS]
        if (package := ownership.installed(row)) and not _is_counted(row, package)
    ]
    answers = concurrency.run_concurrently(
        [functools.partial(ecosystems.facts_of, one["manager"], one["name"]) for _, one in wrong]
    )
    for (row, package), answer in zip(wrong, answers, strict=True):
        try:
            facts = answer.result()
        except errors.ERRORS:
            continue
        if facts.get("monthly_downloads") is None and facts.get("dependents") is None:
            continue
        if _is_under_its_own_name(row, package, facts):
            continue
        row["monthly_downloads"] = facts.get("monthly_downloads")
        row["dependents"] = facts.get("dependents")
        row["package"], row["ecosystem"] = facts["package"], package["manager"]
        row.pop("total_downloads", None)
        row["downloads_of"] = package["name"]


def _is_under_its_own_name(row: Candidate, package: Package, facts: Mapping[str, Any]) -> bool:
    """Do most people take the project by the repository's own name? `@daypicker/react`, 7 million
    downloads, only passes `react-day-picker`, 230 million, on."""
    counted = str((row.get("package") or ("",))[0]).lower()
    is_own = counted == row["name"].rsplit("/", 1)[-1].lower()
    more = (row.get("monthly_downloads") or 0) > (facts.get("monthly_downloads") or 0)
    return is_own and more and row.get("ecosystem") == package["manager"]


def _drop_side_package(row: Candidate) -> None:
    """If the project's package is known by name alone (`filepond`), the count and the date of
    another package (`filepond-empty-folders`) say nothing about it."""
    package = next(iter(row.get("packages") or []), None)
    counted = str((row.get("package") or ("",))[0]).lower()
    repo = row["name"].rsplit("/", 1)[-1].lower()
    if not package and counted and counted != repo and row.get("github_release", "?") == "?":
        stars, downloads = row.get("stars"), row.get("monthly_downloads")
        if isinstance(stars, int) and downloads is not None and downloads < stars:
            # `zop-react-phone-number-input`, somebody's copy: 104 downloads beside 977 stars
            row["monthly_downloads"] = row["dependents"] = None
            row["last_release"] = "?"
        if "counted for" in render.usage(row):
            row["last_release"] = "?"  # that of `@openstatus/react`, not of openstatus
        return
    if not package or package["confirmed_by"] or not counted:
        return
    if package["name"].lower() == repo != counted and row.get("ecosystem") == package["manager"]:
        row["monthly_downloads"] = row["dependents"] = None
        row.pop("total_downloads", None)
        # GitHub's own can be years old too: many stop to write them
        row["last_release"] = _recent(row.get("github_release", "?"), row["last_push"])


def _recent(released: str, pushed: str) -> str:
    """GitHub's release date if the project still writes releases, else "?"."""
    release, push = releases.as_date(released), releases.as_date(pushed)
    return released if release and push and (push - release).days <= STILL_WRITTEN else "?"


def _is_counted(row: Candidate, package: Package) -> bool:
    """Are the row's counts there, and of this very package?"""
    counted = str((row.get("package") or ("",))[0])
    manager = package["manager"]
    is_same = row.get("ecosystem") == manager and ownership.is_same_package(
        manager, counted, package["name"]
    )
    known = row.get("monthly_downloads") is not None or row.get("dependents") is not None
    return is_same and known and " " not in (row.get("downloads_of") or "")


def add_registry_facts(candidates: list[Candidate]) -> None:
    """License and last release of the first rows that are a package without a GitHub repository."""
    rows = [
        row
        for row in candidates[:FIRST_ROWS]
        if row["url"].startswith(PAGES) and row.get("ecosystem")
    ]
    reads = [
        functools.partial(ecosystems.facts_of, str(row.get("ecosystem")), row["name"])
        for row in rows
    ]
    for row, answer in zip(rows, concurrency.run_concurrently(reads), strict=True):
        row["only_package"] = True
        try:
            facts = answer.result()
        except errors.ERRORS:
            continue
        if row.get("license", "?") == "?" and facts.get("package_license"):
            row["license"] = facts["package_license"]
        if row.get("last_release", "?") == "?" and facts.get("last_release"):
            row["last_release"] = facts["last_release"]


def _counts(row: Candidate, package: Package) -> Mapping[str, object]:
    """The row's own counts if they are of this package, else what ecosyste.ms has for it."""
    if _is_counted(row, package):
        return row
    return ecosystems.facts_of(package["manager"], package["name"])


def count_dependencies(row: Candidate) -> None:
    """`runtime_dependencies` of the project's own package, if the registry tells."""
    own = (
        package
        for package in row.get("packages") or []
        if package["confirmed_by"]
        and package["manager"] in deps_dev.RESOLVED
        and not {"one_of_several", "outdated"} & set(package)
    )
    if (package := next(own, None)) is None:
        return
    try:
        names = deps_dev.direct_dependencies(package["manager"], package["name"])
    except errors.ERRORS:
        return
    if names is not None:
        row["runtime_dependencies"] = names
