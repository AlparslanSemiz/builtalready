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
from builtalready.sources.registries import package_claims
from builtalready.sources.registries.package_claims import Reads

FRAMEWORKS = frozenset(
    {"react", "vue", "svelte", "angular", "solid", "preact", "lit", "astro", "nuxt", "vite",
     "rollup", "webpack", "esbuild", "express", "fastify"}
)  # fmt: skip
WORDS = frozenset({"solid", "lit"})  # English words too: only with a capital letter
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
            others = [one for one in row.get("packages") or [] if one["name"] != found["name"]]
            row["packages"] = [found, *others]


def frameworks(need: str) -> list[str]:
    """The frameworks that the need names and does not exclude."""
    words = [
        place[0].lower().removesuffix(".js").removesuffix("js")
        for place in re.finditer(r"[A-Za-z][\w.]*", need)
        if not NOT_ASKED.search(need[: place.start()]) and place[0] not in WORDS
    ]
    return [word for word in dict.fromkeys(words) if word in FRAMEWORKS]


def _main(row: Candidate) -> str | None:
    """The first npm package of the row, if it was not left behind."""
    packages = [one for one in row.get("packages") or [] if one["manager"] == "npm"]
    return packages[0]["name"] if packages and "outdated" not in packages[0] else None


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
