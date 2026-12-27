"""The npm package of a repository that fits the framework in the need: `embla-carousel-react` for
"a carousel for React", not `embla-carousel`; `vite-imagetools` for a Vite plugin. A project often
publishes one core and one package per framework, and the core is the most used one."""

import functools
import re

from builtalready.core import candidate_rows
from builtalready.core.candidate import Candidate
from builtalready.core.output_types import Package
from builtalready.core.result import FIRST_ROWS
from builtalready.infra import concurrency, errors
from builtalready.sources.registries import ecosystems, package_claims
from builtalready.sources.registries.package_claims import Reads

FRAMEWORKS = frozenset(
    {"react", "vue", "svelte", "angular", "solid", "preact", "lit", "astro", "nuxt", "vite",
     "rollup", "webpack", "esbuild", "express", "fastify"}
)  # fmt: skip
WORDS = frozenset({"solid", "lit"})  # English words too: only with a capital letter
USUAL = ("react", "vue", "svelte", "angular", "solid")
NOT_ASKED = re.compile(r"\b(?:not|no|without|except|ohne|nicht)\s+(?:using\s+)?$", re.IGNORECASE)


def choose(candidates: list[Candidate], need: str) -> None:
    """For the first rows: the proven package of the framework that the need names goes first."""
    wanted = frameworks(need)
    rows = [
        row
        for row in candidates[:FIRST_ROWS]
        if wanted and candidate_rows.is_repo(row["name"]) and _main(row) is not None
    ]
    answers = concurrency.run_concurrently(
        [functools.partial(_fitting, row, wanted) for row in rows]
    )
    for row, answer in zip(rows, answers, strict=True):
        try:
            found = answer.result()
        except errors.ERRORS:
            continue  # the package that is there stays, with what is known about it
        if found:
            _count(row, found)
            others = [one for one in row.get("packages") or [] if one["name"] != found["name"]]
            row["packages"] = [found, *others]


def add_adapters(row: Candidate) -> None:
    """Without a need: the packages for the usual frameworks, if the first one is a part of the
    project (`@tanstack/query-core`) or was left behind."""
    main = next(iter(row.get("packages") or []), None)
    if not main or main["manager"] != "npm" or not ("outdated" in main or "one_of_several" in main):
        return
    jobs = [functools.partial(_fitting, row, [framework]) for framework in USUAL]
    found = []
    for answer in concurrency.run_concurrently(jobs):
        try:
            found.append(answer.result())
        except errors.ERRORS:
            continue
    known = {one["name"] for one in row.get("packages") or []}
    adapters = [one for one in found if one and one["name"] not in known]
    for one in adapters if len(adapters) > 1 else []:
        one["one_of_several"] = True
    row["packages"] = [*(row.get("packages") or []), *adapters]


def frameworks(need: str) -> list[str]:
    """The frameworks that the need names and does not exclude."""
    words = [
        place[0].lower().removesuffix(".js").removesuffix("js")
        for place in re.finditer(r"[A-Za-z][\w.]*", need)
        if not NOT_ASKED.search(need[: place.start()]) and place[0] not in WORDS
    ]
    return [word for word in dict.fromkeys(words) if word in FRAMEWORKS]


def _main(row: Candidate) -> str | None:
    """The first npm package of the row. It may be one that the project left behind for the package
    looked for here (`@dnd-kit/core` for `@dnd-kit/react`)."""
    packages = [one for one in row.get("packages") or [] if one["manager"] == "npm"]
    return packages[0]["name"] if packages else None


def _count(row: Candidate, package: Package) -> None:
    """The use of this package, if nothing is known about the use of the project."""
    if row.get("monthly_downloads") is not None or row.get("dependents") is not None:
        return
    try:
        facts = ecosystems.facts_of(package["manager"], package["name"])
    except errors.ERRORS:
        return
    if facts:
        row["monthly_downloads"] = facts.get("monthly_downloads")
        row["dependents"] = facts.get("dependents")
        row["package"], row["ecosystem"] = facts["package"], package["manager"]
        row["downloads_of"] = package["name"]


def names(row: Candidate, framework: str) -> list[str]:
    """What the package for this framework may be called: a known one, else the usual forms."""
    main, repo = _main(row) or "", row["name"].rsplit("/", 1)[-1].lower()
    known = [name for name in row.get("top_packages") or [] if framework in _parts(name)]
    if main.startswith("@"):
        scope = main.split("/")[0]
        usual = [f"{scope}/{framework}", f"{scope}/{framework}-{repo}"]
    else:
        usual = [f"{main}-{framework}", f"{framework}-{main}", f"@{main}/{framework}"]
        usual += [f"{framework}-{repo}"] if repo != main else []
    return list(dict.fromkeys([*known, *usual]))


def _parts(name: str) -> list[str]:
    return re.split(r"[^a-z0-9]+", name.lower())


def _fitting(row: Candidate, wanted: list[str]) -> Package | None:
    if set(wanted) & set(_parts(f"{_main(row)} {row['name']}")):
        return None  # react-slick
    reads = Reads()
    for framework in wanted:
        for name in names(row, framework):
            if found := package_claims.sibling(row, name, reads):
                return found
    return None
