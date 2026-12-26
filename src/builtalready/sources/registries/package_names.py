"""The packages that install the first candidates, and whether each is confirmed (network).

`packages` of a candidate is a list of {manager, name, confirmed_by}; `confirmed_by` is None when
the repository does not name the package and its origin is not signed. The rules are in
`ownership`; manifests and READMEs come from GitHub, the registry's side from deps.dev or,
for the registries it does not know, from the registry itself (`registry_records`)."""

import functools
import time
from collections.abc import Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from builtalready.core import candidate_rows, releases
from builtalready.core.candidate import Candidate
from builtalready.core.install import ownership, package_mentions
from builtalready.core.install.ownership import Package, Stated
from builtalready.core.result import FIRST_ROWS
from builtalready.infra import concurrency, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_batch, github_files
from builtalready.sources.registries import container_images, deps_dev, ecosystems, homebrew

CHECKED = FIRST_ROWS  # first candidates
# ecosystem: address of the downloads of the last month, path to the number (keys, positions)
DOWNLOADS: dict[str, tuple[str, tuple[str | int, ...]]] = {
    "npm": ("https://api.npmjs.org/downloads/point/last-month/{}", ("downloads",)),
    "pypi": ("https://pypistats.org/api/packages/{}/recent?period=month", ("data", "last_month")),
    "pub": ("https://pub.dev/api/packages/{}/score", ("downloadCount30Days",)),
}


def add(candidates: Sequence[Candidate], unavailable: dict[str, str]) -> None:
    """Write `packages` to the first `CHECKED` candidates; their confirmed package also renews
    the release date, known vulnerabilities and downloads. Their container images are found at
    the same time (`container_images`); the packages are written without waiting for them. A read
    that fails is a note."""
    chosen = [
        candidate
        for candidate in candidates[:CHECKED]
        if candidate_rows.is_repo(candidate["name"]) and "packages" not in candidate
    ]
    names = [candidate["name"] for candidate in chosen]
    if not chosen:
        return
    with concurrency.pool(4) as pool:
        files = pool.submit(github_files.read_files, names, tuple(package_mentions.MANIFESTS))
        readmes = pool.submit(github_batch.prefetch_readmes, names)
        pictured = _images(pool, chosen, readmes)
        brewed = homebrew.repo_packages()
        manifests = files.result()
        if unread := github_files.unread(names, manifests):
            unavailable["packages/manifests"] = github_files.unread_note(unread)
        readmes.result()
        answers = concurrency.run_concurrently(
            [
                functools.partial(_registered, candidate, manifests.get(candidate["name"], {}))
                for candidate in chosen
            ]
        )
        _write(chosen, answers, brewed, unavailable)
        try:
            unavailable.update(pictured.result())
        except errors.ERRORS as error:  # images never hold up the package names
            unavailable["images/step"] = errors.reason_of(error)[:120]


def _write(
    chosen: list[Candidate],
    answers: list[Future[list[Package]]],
    brewed: dict[str, Package],
    unavailable: dict[str, str],
) -> None:
    """Write the packages of each candidate; a failed read is a note."""
    for candidate, answer in zip(chosen, answers, strict=True):
        found: list[Package] = [brewed[key]] if (key := candidate["name"].lower()) in brewed else []
        try:
            found += answer.result()
        except errors.ERRORS as error:
            unavailable[f"packages/{candidate['name']}"] = errors.reason_of(error)[:120]
        if found:
            candidate["packages"] = ownership.in_order(found, candidate["name"])


def _images(
    pool: ThreadPoolExecutor, chosen: list[Candidate], readmes: Future[None]
) -> Future[dict[str, str]]:
    """Start the image step at once, next to the package names: compose files in their own
    batch, READMEs once the prefetch has put them into the run memory."""
    started = time.monotonic()
    names = [c["name"] for c in chosen if not c.get(container_images.DONE)]
    texts = pool.submit(container_images.repository_texts, names)

    def readme(name: str) -> str:
        readmes.result()
        return _readme(name)

    return pool.submit(container_images.add, chosen, texts, started, readme)


def built_from() -> dict[str, list[str]]:
    """A registry package (`npm:likec4`, `brew_search.source_package`) → the formulas built from
    it, most installed first (for `brew_search.one_row`)."""
    try:
        records, _ = homebrew.brew_index()
    except Unavailable:
        return {}
    formulas: dict[str, list[str]] = {}
    for record in sorted(records, key=lambda record: -record.installs):
        if record.source:
            formulas.setdefault(record.source, []).append(record.name)
    return formulas


def _registered(candidate: Candidate, manifests: dict[str, str]) -> list[Package]:
    """One package per ecosystem that the repository states and its registry confirms; without
    any, the best package that claims the repository (`_claimed`)."""
    confirmed = _confirmed(candidate, manifests)
    if not confirmed:
        return _claimed(candidate)
    _renew(candidate, *next(iter(confirmed.values())))
    return [
        {"manager": item.ecosystem, "name": item.name, "confirmed_by": item.source}
        for item, _ in confirmed.values()
    ]


def _confirmed(
    candidate: Candidate, manifests: dict[str, str]
) -> dict[str, tuple[Stated, dict[str, Any]]]:
    """Ecosystem → the first stated package that its registry confirms, with its record (empty
    for a module path of the repository). A read error counts only if nothing is confirmed."""
    repo = candidate["name"]
    confirmed: dict[str, tuple[Stated, dict[str, Any]]] = {}
    failure: Unavailable | None = None
    for item in ownership.stated(manifests, _readme(repo), repo):
        if item.ecosystem in confirmed:
            continue
        if ownership.is_module_of(item, repo):
            confirmed[item.ecosystem] = (item, {})
            continue
        try:
            record = deps_dev.latest(item.ecosystem, item.name)
        except Unavailable as error:
            failure = error
            continue
        if _origin(record, repo) is not None:
            confirmed[item.ecosystem] = (item, record)
        elif _moved(item, record, repo):
            confirmed[item.ecosystem] = (item, record)
            candidate["dependents"] = None  # counted for packages that still name GitHub: forks
    if failure and not confirmed:
        raise failure
    return confirmed


def _moved(item: Stated, record: dict[str, Any], repo: str) -> bool:
    """Did the project move to another forge? Then the newest version names the same `owner/name`
    there and an older version names this repository. A published version cannot be changed, so
    somebody who takes the owner's name on GitHub later and copies the project has no such proof.
    A read that fails is no proof."""
    if not ownership.on_other_forge(record, repo):
        return False
    try:
        older = deps_dev.earlier(item.ecosystem, item.name)
        return any(_origin(version, repo) is not None for version in older)
    except Unavailable:
        return False


def _claimed(candidate: Candidate) -> list[Package]:
    """The package that claims the repository: one with a likely name (`ownership.likely_names`),
    else the most downloaded one. It counts as confirmed only if its origin is signed."""
    system = candidate.get("ecosystem") or ecosystems.SYSTEMS.get(candidate.get("language") or "")
    if not system:
        return []
    known = _known_name(candidate)
    for name in dict.fromkeys([*ownership.likely_names(system, candidate["name"]), known]):
        if not name:  # no known package
            continue
        record = deps_dev.latest(system, name)
        if (signed := _origin(record, candidate["name"])) is not None:
            _warnings(candidate, record)
            package: Package = {
                "manager": system,
                "name": name,
                "confirmed_by": "attestation" if signed else None,
            }
            return [package]
    return []


def _known_name(candidate: Candidate) -> str | None:
    """The name of the package that the candidate already has facts of, if any."""
    return (candidate.get("package") or (None,))[0]


def _readme(repo: str) -> str:
    try:
        return remote_search.read_github(f"repos/{repo}/readme", raw=True)
    except Unavailable as error:
        if enrich.is_not_found(error):
            return ""
        raise


def _origin(record: dict[str, Any], repo: str) -> bool | None:
    """Is the repository the signed origin of the version (None: the record does not name it)? An
    old name of the repository counts, if GitHub redirects it."""
    origins = ownership.origins(record)
    if (signed := origins.get(repo.lower())) is not None:
        return signed
    parts = set(repo.lower().split("/"))
    for other, is_signed in origins.items():
        if parts & set(other.split("/")) and enrich.current_name(other).lower() == repo.lower():
            return is_signed
    return None


def _warnings(candidate: Candidate, record: dict[str, Any]) -> None:
    """Ids of the known vulnerabilities in this version (deps.dev, from OSV), and whether the
    registry has retired the version or discontinued the package (`status`)."""
    candidate["advisories"] = [entry["id"] for entry in record.get("advisoryKeys") or []]
    if status := record.get("status"):
        candidate["package_status"] = status


def _renew(candidate: Candidate, item: Stated, record: dict[str, Any]) -> None:
    """Facts of the confirmed package. The downloads are asked only if the known ones are missing
    or belong to another package of the repository; the larger number stays."""
    if record:
        _warnings(candidate, record)
        if published := record.get("publishedAt"):  # the confirmed package's date replaces
            releases.from_package(candidate, published)
    known = _known_name(candidate)
    same = known and (
        ownership.normal(item.ecosystem, known) == ownership.normal(item.ecosystem, item.name)
    )
    if same and candidate.get("monthly_downloads") is not None:
        return
    count = _downloads(item)
    if count is not None and count > (candidate.get("monthly_downloads") or 0):
        candidate["monthly_downloads"] = count


def _downloads(item: Stated) -> int | None:
    """Downloads of the last month from the registry's own statistics; None if not available."""
    if item.ecosystem not in DOWNLOADS:
        return None
    address, path = DOWNLOADS[item.ecosystem]
    try:
        # any JSON: some statistics answer with a list, and `path` may start with a position in it
        data: Any = read_json(remote_search.read_https(address.format(item.name)), object)
        for key in path:
            data = data[key]
    except (*errors.ERRORS, LookupError, TypeError):
        return None
    return data if isinstance(data, int) else None
