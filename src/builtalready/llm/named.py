"""The model's name guesses with a live check: an `owner/name` that the frozen catalog lacks is read
on GitHub (`live_names`, batched, while the model's queries run). A confirmed repository that
passes the gate stands where the model named it, like a catalog hit, so a maintained fork is no
longer swapped for its dead namesake. Every other guess goes the old way
(`need_spec.resolve_names`: with the spec on, a wrong `owner/name` is tried by its bare name), but
one that GitHub does not have or the gate refuses is never taken from the fresh catalog by its
exact name. When the batched read is off (the exam, no `gh`), every guess goes the old way."""

import functools
import re
import urllib.parse
from collections.abc import Sequence
from typing import NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.candidate_rows import is_repo
from builtalready.core.install import ownership
from builtalready.core.selection import ranking
from builtalready.core.texts import github_urls
from builtalready.infra import concurrency, errors, net
from builtalready.infra.net import NotApplicable
from builtalready.llm import need_spec
from builtalready.sources import remote_search
from builtalready.sources.github import live_names
from builtalready.sources.github.live_names import Checked
from builtalready.sources.local import catalog_names
from builtalready.sources.registries import deps_dev

# "@scope/name", or a name that says what it plugs into (`vite-imagetools`, `embla-carousel-react`)
SCOPED = re.compile(
    r"@[a-z0-9][\w.-]*/[a-z0-9][\w.-]*"
    r"|(?:react|vue|svelte|angular|vite|rollup|webpack|eslint|postcss|babel|express|fastify)"
    r"-[a-z0-9][a-z0-9.-]*"
    r"|[a-z0-9][a-z0-9.-]*-(?:react|vue|svelte|angular|vite|webpack)",
    re.IGNORECASE,
)


PYTHON_NAME = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*", re.IGNORECASE)
PYTHON_NAMES = 6  # looked up at most


def unmatched(names: Sequence[str]) -> list[str]:
    """The `owner/name` guesses that the frozen catalog lacks (none without its file). A name only
    the fresh catalog holds is read live too: GitHub gives today's name, the fresh file may hold an
    older one."""
    try:
        return [
            name
            for name in names
            if is_repo(name) and not catalog_names.resolve_names([name], fresh=False)
        ]
    except NotApplicable:
        return []


def check(names: Sequence[str], language: str | None = None) -> Checked:
    """Live check of the unmatched `owner/name` guesses, and of the repositories that npm records
    for the guesses that are scoped packages, or PyPI for bare names if the need asks for Python or
    for no language; a failure checks nothing."""
    try:
        packages = _npm_repositories(names)
        if (language or "python").casefold() == "python":  # drafthorse, for a need without one
            packages |= _python_repositories(names)
        wanted = [*unmatched(names), *(found.name for found in packages.values())]
        checked = live_names.check(wanted) if wanted else live_names.NONE
    except errors.ERRORS:
        return live_names.NONE
    for guess, repository in packages.items():  # `resolve` asks by the name the model gave
        if (candidate := checked.admitted.get(repository.name.lower())) is not None:
            if candidate.get("description") in {None, "", "?"}:  # GitHub has none
                candidate["description"] = repository.description
            checked.admitted[guess.lower()] = candidate
    return checked


class _Repository(NamedTuple):
    name: str
    description: str  # of the package


def _npm_repositories(names: Sequence[str]) -> dict[str, _Repository]:
    """Scoped npm package → the GitHub repository in its record. Only such a name (`SCOPED`)
    says by its form where it lives; a bare word could be a package of any registry, also a
    stranger's."""
    packages = [name for name in names if SCOPED.fullmatch(name)]
    reads = [functools.partial(_npm_repository, name) for name in packages]
    answers = zip(packages, concurrency.run_concurrently(reads), strict=True)
    return {name: repo for name, answer in answers if (repo := answer.result())}


def _python_repositories(names: Sequence[str]) -> dict[str, _Repository]:
    """A name that no local catalog has, as a PyPI package: `patch-ng` is
    conan-io/python-patch-ng. Its repository still has to pass the gate and the check against the
    need, so a stranger's package of that name does no harm."""
    unknown = [
        name
        for name in names
        if PYTHON_NAME.fullmatch(name) and not catalog_names.resolve_names([name])
    ][:PYTHON_NAMES]
    reads = [functools.partial(deps_dev.latest, "pypi", name) for name in unknown]
    found = {}
    for name, answer in zip(unknown, concurrency.run_concurrently(reads), strict=True):
        try:
            repositories = list(ownership.origins(answer.result()))
        except errors.ERRORS:
            continue
        if len(repositories) == 1:
            found[name] = _Repository(repositories[0], "?")
    return found


def repositories_of(package: str) -> dict[str, str]:
    """The repositories that the npm and the PyPI package of this name give as their source, each
    with the registry that says so. Anybody can name any repository: it is a way to find it, no
    proof that the package is its own."""
    found = {}
    npm = _npm_repository(package) if NPM_NAME.fullmatch(package) else None
    if npm:
        found[npm.name] = "the source of the npm package"
    if PYTHON_NAME.fullmatch(package):
        try:
            origins = list(ownership.origins(deps_dev.latest("pypi", package)))
        except errors.ERRORS:
            origins = []
        if len(origins) == 1 and origins[0].lower() not in {name.lower() for name in found}:
            found[origins[0]] = "the source of the PyPI package"
    return found


NPM_NAME = re.compile(r"(?:@[a-z0-9][\w.-]*/)?[a-z0-9][\w.-]*", re.IGNORECASE)


def _npm_repository(package: str) -> _Repository | None:
    address = f"https://registry.npmjs.org/{urllib.parse.quote(package, safe='@')}/latest"
    try:
        record = net.read_json(remote_search.read_https(address))
    except errors.ERRORS:
        return None
    repository = record.get("repository")
    if isinstance(repository, dict):
        repository = repository.get("url")
    name = github_urls.github_repo(repository)
    return _Repository(name, str(record.get("description") or "?")) if name else None


def resolve(
    names: Sequence[str], groups: list[set[str]], loose: bool, checked: Checked
) -> list[Candidate]:
    """Candidates for the guesses in the model's order: an admitted guess as GitHub gave it, the
    others through the catalogs (`need_spec.resolve_names`); a missing or refused one only by its
    bare name with the spec on (the frozen catalog lacks its exact name). Each repository once;
    the rank share follows the order, as in the catalog lookup."""
    found, answered = [], {*checked.missing, *checked.refused}
    for name in names:
        if (candidate := checked.admitted.get(name.lower())) is not None:
            found.append({**candidate, "sources": []})
        elif loose or name.lower() not in answered:
            found += need_spec.resolve_names([name], groups, loose)
    unique: dict[str, Candidate] = {}
    for candidate in found:
        unique.setdefault(candidate["name"].lower(), candidate)
    return [
        {**candidate, "rrf": ranking.rrf(rank)} for rank, candidate in enumerate(unique.values(), 1)
    ]
