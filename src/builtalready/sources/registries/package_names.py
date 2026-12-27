"""The packages that install the first candidates, and whether each is confirmed (network).

`packages` of a candidate is a list of {manager, name, confirmed_by}; `confirmed_by` is None when
the repository does not name the package and its origin is not signed. The rules are in
`ownership`; manifests and READMEs come from GitHub, the registry's side from deps.dev or,
for the registries it does not know, from the registry itself (`registry_records`)."""

import functools
import re
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from types import MappingProxyType
from typing import Any

from builtalready.core import candidate_rows, releases
from builtalready.core.candidate import Candidate
from builtalready.core.failures import Failures, Side
from builtalready.core.install import denials, ownership, package_mentions, runtimes, windows
from builtalready.core.install.brew_search import BrewRecord
from builtalready.core.install.ownership import Package, Stated
from builtalready.core.install.project_files import GO_MODULE
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.judgment import github_facts, prerequisites
from builtalready.core.result import FIRST_ROWS
from builtalready.core.texts import given_up, readme_text
from builtalready.infra import concurrency, errors
from builtalready.infra.net import Unavailable, read_json
from builtalready.sources import enrich, remote_search
from builtalready.sources.github import github_batch, github_files
from builtalready.sources.registries import (
    container_images,
    deps_dev,
    ecosystems,
    homebrew,
    package_claims,
)
from builtalready.sources.registries.package_claims import Reads

CHECKED = FIRST_ROWS  # first candidates
Answer = tuple[list[Package], list[BaseException]]  # what was found, and the reads that failed


def add(candidates: Sequence[Candidate], unavailable: Failures) -> None:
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
        brewed = homebrew.repo_formulas()
        manifests = files.result()
        if unread := github_files.unread(names, manifests):
            unavailable[Side("packages", "manifests")] = github_files.unread_note(unread)
        readmes.result()
        answers = concurrency.run_concurrently(
            [
                functools.partial(_checked, candidate, manifests.get(candidate["name"], {}))
                for candidate in chosen
            ],
            "scoring",
        )
        _write(chosen, answers, brewed, unavailable)
        try:
            unavailable.update(pictured.result())
        except errors.ERRORS as error:  # images never hold up the package names
            unavailable[Side("images", "step")] = errors.reason_of(error)[:120]


def _write(
    chosen: list[Candidate],
    answers: list[Future[Answer]],
    brewed: dict[str, BrewRecord],
    unavailable: Failures,
) -> None:
    """Write the packages of each candidate; a failed read is a note."""
    licenses = homebrew.repo_licenses()
    for candidate, answer in zip(chosen, answers, strict=True):
        key, found = candidate["name"].lower(), list[Package]()
        try:
            packages, unread = answer.result()
            found += packages
        except errors.ERRORS as error:
            unread = [error]
        if key in brewed:
            found = _with_formula(candidate, brewed[key], found)
        if unread:  # what was found stays, and the reader learns that it may not be all
            unavailable[Side("packages", candidate["name"])] = errors.reason_of(unread[0])[:120]
        if key in licenses and not candidate.get("package_license"):
            candidate["package_license"] = licenses[key]
        if found:
            candidate["packages"] = ownership.mark_parts(
                ownership.in_order(found, candidate["name"]), candidate["name"]
            )
            _note_main(candidate, candidate["packages"])


def _note_main(candidate: Candidate, packages: list[Package]) -> None:
    """The one that the README calls the preferred package is no part among several."""
    try:
        readme = package_claims.readme_of(candidate["name"])  # from memory
    except errors.ERRORS:
        return
    for package in packages:
        if ownership.is_called_main(package["name"], readme):
            package.pop("one_of_several", None)
            candidate["main_package"] = package["name"]


def _with_formula(candidate: Candidate, formula: BrewRecord, found: list[Package]) -> list[Package]:
    """The packages with the project's formula or cask. The row gets the installs of this one: the
    search may have found another (grafana/loki: `logcli`). A deprecated one, which Homebrew will
    remove, is named only if nothing else is proven, and the row says so."""
    if "brew_installs" in candidate:
        candidate["brew_installs"] = formula.installs
        candidate["packaged_in"] = [f"brew {formula.kind}"]
    if formula.deprecated:
        if any(package["confirmed_by"] and "outdated" not in package for package in found):
            return found
        candidate.setdefault("package_status", "deprecated")
    package = homebrew.package_of(formula)
    if candidate["name"].lower() in homebrew.side_products():
        package["one_of_several"] = True
    return [package, *found]


def _images(
    pool: ThreadPoolExecutor, chosen: list[Candidate], readmes: Future[None]
) -> Future[Failures]:
    """Start the image step at once, next to the package names: compose files in their own
    batch, READMEs once the prefetch has put them into the run memory."""
    started = time.monotonic()
    names = [c["name"] for c in chosen if not c.get(container_images.DONE)]
    texts = pool.submit(container_images.repository_texts, names)

    def readme(name: str) -> str:
        readmes.result()
        return package_claims.readme_of(name)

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


# RustSec also publishes a notice for a crate that nobody maintains; it is no vulnerability
NO_MAINTENANCE = re.compile(
    r"unmaintained|maintenance mode|no longer maintained|abandoned|deprecated", re.I
)


def _checked(candidate: Candidate, manifests: dict[str, str]) -> Answer:
    """The packages (`_registered`), with the notices of RustSec told apart from vulnerabilities."""
    answer = _registered(candidate, manifests)
    for advisory in list(candidate.get("advisories") or []):
        if not advisory.startswith("RUSTSEC-"):
            continue
        try:
            title = deps_dev.advisory_title(advisory)
        except errors.ERRORS:
            continue  # it stays a vulnerability
        if NO_MAINTENANCE.search(title):
            candidate["advisories"] = [
                other for other in candidate.get("advisories") or [] if other != advisory
            ]
            candidate["package_status"] = "unmaintained"
    return answer


def _read_notices(candidate: Candidate, readme: str) -> None:
    """What the README says about the state of the project and about its license."""
    if given_up.readme_says_so(readme):
        candidate["given_up"] = True
    home = given_up.new_home(readme)
    if not home.lower().startswith(f"https://github.com/{candidate['name'].lower()}"):
        candidate["new_home"] = home
    candidate["maturity"] = prerequisites.unfinished(readme)
    candidate["in_maintenance"] = given_up.is_in_maintenance(readme)
    candidate["weights_license"] = readme_text.has_weights_license(readme)
    is_copyleft = "GPL" in str(candidate.get("license"))
    candidate["is_dual"] = is_copyleft and readme_text.is_dual_licensed(readme)
    candidate["no_commerce"] = readme_text.restricts_commerce(readme)
    candidate["windows_said"] = windows.commands(readme, candidate["name"])
    is_unclear = str(candidate.get("license")).lower() in github_facts.UNKNOWN_LICENSE
    candidate["is_sold"] = is_unclear and readme_text.is_sold(readme)
    if candidate.get("license") == "none":
        candidate["readme_license"] = readme_text.stated_license(readme)


def _registered(candidate: Candidate, manifests: dict[str, str]) -> Answer:
    """One package per ecosystem that the repository states and its registry confirms; without
    any, the best package that claims the repository (`package_claims.claimed`), unless a stated
    one could not be read. With it, the errors of the reads."""
    reads = Reads()
    readme = reads.attempt(functools.partial(package_claims.readme_of, candidate["name"]), "")
    _read_notices(candidate, readme)
    candidate["runtimes"] = runtimes.stated(manifests)
    confirmed = _confirmed(candidate, manifests, readme, reads)
    if not confirmed:
        found = [] if reads.unread else package_claims.claimed(candidate, reads)
        found = _with_own_path(candidate, found, manifests, reads)
        found = found or _silent(candidate, (manifests, readme), reads)
        if not found and (elsewhere := package_claims.continued_at(candidate, reads)):
            candidate["continued_at"] = elsewhere
        return found or ownership.main_part(candidate), reads.unread
    current = [
        pair for pair in confirmed.values() if not package_claims.outdated(candidate, pair[1])
    ]
    if current:
        main = _main(candidate, current)
        _renew(candidate, *main)
        for pair in current:
            if pair is not main:
                package_claims.add_advisories(candidate, pair[1])
    packages = [
        package_claims.package_row(candidate, record, item.ecosystem, item.name, item.source)
        for item, record in confirmed.values()
    ]
    _mark_families(
        packages, [item for item, _ in confirmed.values()], (manifests, readme, candidate)
    )
    if (
        not current
    ):  # the README still names what the project has left (tiptap): is there a newer one?
        claims = package_claims.claimed(candidate, reads)
        newer = [package for package in claims if "outdated" not in package]
        if not newer:
            package_claims.forget_use(candidate)
        packages = newer + packages
    packages += _silent(candidate, (manifests, readme), reads, confirmed)
    return sorted(packages, key=lambda package: "outdated" in package), reads.unread


def _with_own_path(
    candidate: Candidate, found: list[Package], manifests: dict[str, str], reads: Reads
) -> list[Package]:
    """`go get` takes a module only by the path in its go.mod: modernc-org/sqlite, a mirror, says
    `modernc.org/sqlite`. That one is named, unproven, and the use of the other is dropped."""
    stated = next(iter(GO_MODULE.findall(manifests.get("go.mod", ""))), "")
    wrong = [
        package
        for package in found
        if package["manager"] == "go" and _base("go", package["name"]) != _base("go", stated)
    ]
    if not stated or not wrong:
        return found
    package_claims.forget_use(candidate)
    record = reads.record("go", stated)
    row = package_claims.package_row(candidate, record, "go", stated, None)
    row["one_sided"] = True
    own = [row] if record else []
    return [*own, *(package for package in found if package not in wrong)]


def _mark_families(
    packages: list[Package], items: list[Stated], texts: tuple[dict[str, str], str, Candidate]
) -> None:
    """`one_of_several` for a package beside others of its family (`ownership.has_sibling`)."""
    manifests, readme, candidate = texts
    names = ownership.stated(manifests, readme, candidate["name"])
    for package, item in zip(packages, items, strict=True):
        if ownership.has_sibling(item, names, candidate["name"]):
            package["one_of_several"] = True


def _silent(
    candidate: Candidate,
    texts: tuple[dict[str, str], str],
    reads: Reads,
    confirmed: Mapping[str, tuple[Stated, dict[str, Any]]] = MappingProxyType({}),
) -> list[Package]:
    """A stated package called like the repository whose registry record names no repository at all
    (filepond): not confirmed, but better than no word about the name. Its dates and its use say
    nothing about the project (CLIP: a clipboard manager of 2013 has the name on PyPI). With
    packages `confirmed` in
    other registries (PdfItDown: cargo and npm, and `uv add pdfitdown`) it only adds the name; there
    a name that is confirmed elsewhere counts too (`squawk-cli` on npm and PyPI)."""
    repo = candidate["name"]
    names = {repo.rsplit("/", 1)[-1].lower(), *(item.name for item, _ in confirmed.values())}
    for item in ownership.stated(*texts, repo):
        own = {ownership.normal(item.ecosystem, name) for name in names}
        if item.ecosystem in confirmed or ownership.normal(*item[:2]) not in own:
            continue
        record = reads.record(item.ecosystem, item.name)
        if record and not _named_repositories(record):
            if package_claims.outdated(candidate, record) or package_claims.is_older(
                candidate, record
            ):
                continue  # an old package of the same name, most likely somebody else's (linkding)
            row = package_claims.package_row(candidate, record, item.ecosystem, item.name, None)
            if not denials.warns_of_copies(texts[1], item.ecosystem):
                row["one_sided"] = True
            return [row]
    return []


def _named_repositories(record: dict[str, Any]) -> list[str]:
    """The repositories in a registry record; a link to a sponsors page is none."""
    ids = [str(project["projectKey"]["id"]) for project in record.get("relatedProjects") or []]
    return [name for name in ids if not name.startswith("github.com/sponsors/")]


def _confirmed(
    candidate: Candidate, manifests: dict[str, str], readme: str, reads: Reads
) -> dict[str, tuple[Stated, dict[str, Any]]]:
    """Ecosystem → the first stated package that its registry confirms, with its record. A
    module path of the repository (Go) needs no other proof; its record is read for the warnings."""
    repo = candidate["name"]
    confirmed: dict[str, tuple[Stated, dict[str, Any]]] = {}
    unread: set[str] = set()  # the next name there may be a side package (`tool-eslint-plugin`)
    asked = candidate.get("asked_package", "").lower()
    names = ownership.stated(manifests, readme, repo)
    if asked and asked not in {item.name.lower() for item in names}:
        names += [Stated("npm", asked, "attestation"), Stated("pypi", asked, "attestation")]
    for item in sorted(names, key=lambda item: item.name.lower() != asked):
        if item.ecosystem in confirmed or item.ecosystem in unread:
            continue
        failed = len(reads.unread)
        record = reads.record(item.ecosystem, item.name)
        is_module = ownership.is_module_of(item, repo)
        origin = is_module or package_claims.names_repository(record, repo, reads)
        if item.source == "attestation" and not origin:  # react-dom: no text of react names it
            continue
        if origin is not None:
            if not origin and denials.warns_of_copies(readme, item.ecosystem):
                candidate["copy_warning"] = True  # it may be the copy that the README speaks of
                continue
            confirmed[item.ecosystem] = (item, record)
        elif _moved(item, record, repo, reads):
            confirmed[item.ecosystem] = (item, record)
            candidate["dependents"] = None  # counted for packages that still name GitHub: forks
        elif len(reads.unread) > failed:
            unread.add(item.ecosystem)
    return confirmed


def _moved(item: Stated, record: dict[str, Any], repo: str, reads: Reads) -> bool:
    """Did the project move to another forge or to another repository of its owner (inversify)?
    Then the newest version names the same `owner/name` there, or the owner's other repository,
    and an older version names this repository. A published version cannot be changed, so
    somebody who takes the owner's name on GitHub later and copies the project has no such proof."""
    if not (ownership.on_other_forge(record, repo) or ownership.of_same_owner(record, repo)):
        return False
    if _is_of_another(item, record, repo):
        return False

    def named_before() -> bool:
        older = deps_dev.earlier(item.ecosystem, item.name)
        return any(package_claims.names_repository(one, repo, reads) is not None for one in older)

    return reads.attempt(named_before, False)


def _is_of_another(item: Stated, record: dict[str, Any], repo: str) -> bool:
    """Is the package called like the other repository that its newest version names, and not like
    this one? `ultralytics` was released from ultralytics/yolov5 once and is a product of its own
    now, while `inversify` only moved into a repository called monorepo."""
    own = ownership.normal(item.ecosystem, item.name)
    main = ownership.normal(item.ecosystem, repo.rsplit("/", 1)[-1])
    others = {
        ownership.normal(item.ecosystem, name.rsplit("/", 1)[-1])
        for name in ownership.origins(record)
        if name != repo.lower()
    }
    return own != main and own in others


def _main(
    candidate: Candidate, current: list[tuple[Stated, dict[str, Any]]]
) -> tuple[Stated, dict[str, Any]]:
    """The package whose facts stand for the project: that of the known ecosystem, else the one
    released last (jellyfish: on PyPI this year, its crate three years ago)."""
    system = candidate.get("ecosystem")
    return max(
        current,
        key=lambda pair: (pair[0].ecosystem == system, str(pair[1].get("publishedAt") or "")),
    )


def _change_registry(candidate: Candidate, item: Stated) -> None:
    if (known := candidate.get("ecosystem")) == item.ecosystem:
        return
    if known:
        package_claims.forget_use(candidate)  # of a package in another registry
    candidate["ecosystem"], candidate["package"] = item.ecosystem, (item.name, None)


def _renew(candidate: Candidate, item: Stated, record: dict[str, Any]) -> None:
    """Facts of the confirmed package. Its counts are asked only if the known ones are missing or
    belong to another package of the repository (rrule: a fork's); the larger number stays."""
    known = package_claims.known_name(candidate)
    same = known and _base(item.ecosystem, known) == _base(item.ecosystem, item.name)
    if not same:
        candidate["package_license"] = ""  # another package's
    if record:
        package_claims.take_warnings(candidate, record)
        if published := record.get("publishedAt"):  # the confirmed package's date replaces
            releases.from_package(candidate, published)
    if same and candidate.get("monthly_downloads") is not None:
        return
    if (
        known
        and not same
        and _is_called_like(known, candidate) > _is_called_like(item.name, candidate)
    ):
        return  # react-day-picker: its README installs the new name, but the use is that of the old
    if not same:
        _change_registry(candidate, item)
        _count_by_name(candidate, item)
    try:
        count = _downloads(item)
    except (*errors.ERRORS, LookupError, TypeError):
        candidate["usage_unread"] = True  # "could not look" is not "not used"
        return
    if count is not None and count > (candidate.get("monthly_downloads") or 0):
        candidate["monthly_downloads"] = count
        candidate["downloads_of"] = item.name


def _is_called_like(package: str, candidate: Candidate) -> bool:
    return package.lower() == candidate["name"].rsplit("/", 1)[-1].lower()


def _base(system: str, name: str) -> str:
    """The name to compare: a Go module without its major version (`…/v8`)."""
    normal = ownership.normal(system, name)
    return re.sub(r"/v\d+$", "", normal) if system == "go" else normal


def _count_by_name(candidate: Candidate, item: Stated) -> None:
    """Downloads and dependents that ecosyste.ms has for the package itself, also if they are
    smaller: remix is not used as often as one of its parts. Without an answer the known counts
    stay, and the output names their package."""
    try:
        facts = ecosystems.facts_of(item.ecosystem, item.name)
    except errors.ERRORS:
        candidate["usage_unread"] = True
        return
    if not candidate.get("package_license"):
        candidate["package_license"] = facts.get("package_license", "")
    if not facts:
        return
    candidate["monthly_downloads"] = facts.get("monthly_downloads")
    candidate["total_downloads"] = facts.get("total_downloads")
    candidate["downloads_of"] = item.name
    candidate["dependents"] = facts.get("dependents")
    candidate["package"] = facts["package"]


def _downloads(item: Stated) -> int | None:
    """Downloads of the last month from the registry's own statistics; None if it has none
    for the package. Raises if they could not be read."""
    registry = REGISTRIES[item.ecosystem]
    if not registry.downloads:
        return None
    address, path = registry.downloads
    try:
        # any JSON: some statistics answer with a list, and `path` may start with a position in it
        data: Any = read_json(remote_search.read_https(address.format(item.name)), object)
        for key in path:
            data = data[key]
    except Unavailable as error:
        if enrich.is_not_found(error):
            return None
        raise
    return data // registry.downloads_months if isinstance(data, int) else None
