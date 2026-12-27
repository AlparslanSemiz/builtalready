"""The packages that claim a repository, and what their registry records say (network).

Every read of the package step goes through `Reads`: what cannot be read is noted and hides nothing
that another read has found. The rules of ownership are in `core.install.ownership`; the packages
that the repository itself names are in `package_names`."""

import functools
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from builtalready.core import releases
from builtalready.core.candidate import Candidate
from builtalready.core.install import denials, ownership, package_mentions
from builtalready.core.install.ownership import Package
from builtalready.core.install.registries import OF_LANGUAGE
from builtalready.core.output_types import Manager, PackageProof
from builtalready.infra import errors
from builtalready.infra.net import Unavailable
from builtalready.sources import enrich, remote_search
from builtalready.sources.registries import deps_dev, ecosystems

LEFT_BEHIND = 365  # days
ESTABLISHED = 2 * 365  # days since its first version
ESTABLISHED_USE = 100_000  # downloads a month
BEFORE = 365  # days: `is_older`
LATE = 180  # days between the repository and its first package
COMMON: tuple[Manager, ...] = ("npm", "pypi")  # tools in any language are published there too


class Reads:
    """The reads for one candidate. A failed one gives its default and is noted in `unread`: "could
    not look" is neither "there is none" nor a reason to drop what is proven."""

    def __init__(self) -> None:
        self.unread: list[BaseException] = []

    def attempt[T](self, read: Callable[[], T], default: T) -> T:
        """What `read` gives, or the default and a note."""
        try:
            return read()
        except errors.ERRORS as error:
            self.unread.append(error)
            return default

    def record(self, system: str, name: str) -> dict[str, Any]:
        """The registry record of a package (`deps_dev.latest`); empty if there is none."""
        return self.attempt(functools.partial(deps_dev.latest, system, name), {})


def claimed(candidate: Candidate, reads: Reads) -> list[Package]:
    """The packages that claim the repository: in its own ecosystem one with a likely name
    (`ownership.likely_names`), else the most downloaded one; in the `COMMON` registries one with
    the repository's very name (Pagefind is written in Rust and installed from npm). Each counts as
    confirmed only if its origin is signed; confirmed ones first."""
    language = candidate.get("language") or ""
    system: Manager | None = candidate.get("ecosystem") or OF_LANGUAGE.get(language)
    if not system and not language:  # no code: a list or a document
        return []
    repo = candidate["name"]
    asked: list[tuple[Manager, list[str], list[str]]] = []
    if system:
        known = known_name(candidate)
        used = [*([known] if known else []), *candidate.get("top_packages", [])]
        used = [name for name in used if "internal" not in name]  # `@mui/x-internals`
        # by downloads a helper can lead (`@midwayjs/version`); `core` is the part to start with
        used.sort(key=lambda name: not name.endswith("/core"))
        asked.append((system, ownership.likely_names(system, repo), used))
    same = repo.split("/")[1].lower()
    short = same.removesuffix("-api")  # `vosk` of alphacep/vosk-api
    for common in COMMON:
        if common != system:
            asked.append(
                (common, [same, *([short] if short != same else [])], [])
            )  # keeps the type of `common`
    claims: list[tuple[Package, dict[str, Any]]] = []
    for registry, likely, used in asked:
        if claim := _claim(candidate, registry, (likely, used), reads):
            claims.append(claim)
    _warn(candidate, claims)
    found = [package for package, _ in claims]
    if found and all("outdated" in package for package in found):
        forget_use(candidate)
    # neither proven nor current: somebody's old trial, no help to anybody
    kept = [package for package in found if package["confirmed_by"] or "outdated" not in package]
    if not kept:  # unless many use it: `vosk` of vosk-api, 1.7 million downloads a month
        kept = [one for one in found if one["name"].lower() in (same, short) and _is_used(one)]
    return sorted(kept, key=lambda p: ("outdated" in p, p["confirmed_by"] is None))


def _is_used(package: Package) -> bool:
    try:
        return ownership.is_much_used(ecosystems.facts_of(package["manager"], package["name"]))
    except errors.ERRORS:
        return False


def _warn(candidate: Candidate, claims: list[tuple[Package, dict[str, Any]]]) -> None:
    """The warnings of the proven package; those of an unproven one only if there is no other: a
    stranger's package that points to the repository must not speak for it."""
    current = [claim for claim in claims if "outdated" not in claim[0]]
    proven = [claim for claim in current if claim[0]["confirmed_by"]]
    for _, record in proven or current:
        if not candidate.get("advisories"):
            take_warnings(candidate, record)


def _claim(
    candidate: Candidate, system: Manager, names: tuple[list[str], list[str]], reads: Reads
) -> tuple[Package, dict[str, Any]] | None:
    """With its record, the best of the packages with these `names` (likely ones, then the most used
    ones, which need a signed origin) whose record in this registry names the repository: a current
    one before one that the project left behind, then one with a signed origin, then in the order of
    the names (npm's `hey-api` is an empty trial of hey-api/hey-api, `@hey-api/openapi-ts` the
    signed package). A scoped npm package that the README names is proven from both sides, and goes
    before a stranger's package with the repository's name (`background-removal-js`; the README says
    `@imgly/background-removal`). An npm package counts as confirmed too if its own manifest in the
    repository has the name (`_in_workspace`)."""
    likely, used = names
    claims: list[tuple[Package, dict[str, Any]]] = []
    for name in dict.fromkeys([*likely, *used]):
        record = reads.record(system, name)
        if (signed := names_repository(record, candidate["name"], reads)) is not None:
            proof: PackageProof | None = "attestation" if signed else None
            if not signed and _is_named_in_readme(candidate["name"], name, reads):
                proof = "readme"
            is_part = "/" in name and claims  # `@orval/core` beside `orval`
            if not proof and not is_part and _is_established(candidate, name, record):
                proof = "established"
            if not proof and name not in likely:
                continue  # some package of the repository (`@hasura/dc-api-types`), not the tool
            claims.append((package_row(candidate, record, system, name, proof), record))
    if not claims:
        return None
    package, record = min(
        claims, key=lambda claim: ("outdated" in claim[0], claim[0]["confirmed_by"] is None)
    )
    if "outdated" in package:
        return package, record
    package["confirmed_by"] = _proof(candidate, package, reads)
    return package, record


def sibling(candidate: Candidate, name: str, reads: Reads) -> Package | None:
    """Another npm package of the repository, if both sides name each other: its record names the
    repository, and the README, the repository's own manifest or a signed origin names it."""
    record = reads.record("npm", name)
    signed = names_repository(record, candidate["name"], reads) if record else None
    if signed is None or outdated(candidate, record):
        return None
    readme = reads.attempt(functools.partial(readme_of, candidate["name"]), "")
    places = re.finditer(rf"(?<![\w/@.-]){re.escape(name)}(?![\w/-])", readme)
    said = any(not denials.is_denied(readme, *place.span()) for place in places)
    proof: PackageProof | None = "attestation" if signed else "readme" if said else None
    package = package_row(candidate, record, "npm", name, proof)
    package["confirmed_by"] = _proof(candidate, package, reads)
    return package if package["confirmed_by"] else None


def _proof(candidate: Candidate, package: Package, reads: Reads) -> PackageProof | None:
    """What still proves the package after a look at the README and at its age."""
    if package["confirmed_by"] == "attestation":
        return "attestation"
    readme = reads.attempt(functools.partial(readme_of, candidate["name"]), "")
    if denials.warns_of_copies(readme, package["manager"]):
        candidate["copy_warning"] = True
        return None
    if _came_late(candidate, package.get("first_published", "")):
        return None  # its own manifest names a name that was free until lately
    if package["confirmed_by"]:
        return package["confirmed_by"]
    proven = functools.partial(_in_workspace, candidate["name"], package)
    return "manifest" if reads.attempt(proven, False) else None


def _is_named_in_readme(repo: str, package: str, reads: Reads) -> bool:
    """Does the README name this scoped package? Another name could be any word of the text."""
    if not package.startswith("@"):
        return False
    readme = reads.attempt(functools.partial(readme_of, repo), "")
    places = re.finditer(rf"(?<![\w/@.-]){re.escape(package)}(?![\w/-])", readme)
    return any(not denials.is_denied(readme, *place.span()) for place in places)


def _in_workspace(repo: str, package: Package) -> bool:
    """Does `packages/<name>/package.json` of the repository have this npm name? A repository of
    several packages often has only a private manifest at its root (orval). The folder has the name
    without its scope, or with it (`packages/@uppy/react`)."""
    if package["manager"] != "npm":
        return False
    name = package["name"]
    for folder in dict.fromkeys((name.rsplit("/", 1)[-1], name)):
        try:
            text = remote_search.read_github(
                f"repos/{repo}/contents/packages/{folder}/package.json", raw=True
            )
        except Unavailable as error:
            if enrich.is_not_found(error):
                continue
            raise
        if name in package_mentions.manifest_names("package.json", text):
            return True
    return False


def known_name(candidate: Candidate) -> str | None:
    """The name of the package that the candidate already has facts of, if any."""
    return (candidate.get("package") or (None,))[0]


def readme_of(repo: str) -> str:
    """The README; empty if the repository has none."""
    try:
        return remote_search.read_github(f"repos/{repo}/readme", raw=True)
    except Unavailable as error:
        if enrich.is_not_found(error):
            return ""
        raise


def names_repository(record: dict[str, Any], repo: str, reads: Reads) -> bool | None:
    """Is the repository the signed origin of the version (None: the record does not name it)? An
    old name of the repository counts, if GitHub redirects it."""
    origins = ownership.origins(record)
    if (signed := origins.get(repo.lower())) is not None:
        owner = repo.lower().split("/")[0]
        strange = any(
            proven and not other.startswith(f"{owner}/") for other, proven in origins.items()
        )
        return None if strange and not signed else signed  # built and signed by somebody else
    parts = set(repo.lower().split("/"))
    for other, is_signed in origins.items():
        if parts & set(other.split("/")):
            today = reads.attempt(functools.partial(enrich.current_name, other), other)
            if today.lower() == repo.lower():
                return is_signed
    return None


def outdated(candidate: Candidate, record: dict[str, Any]) -> str:
    """The date of the package's last release if GitHub's latest one is more than `LEFT_BEHIND`
    days newer, else empty (uptime-kuma: a test version of 2023 on npm, releases as images)."""
    published = releases.as_date(str(record.get("publishedAt") or "")[:10])
    released = releases.as_date(candidate.get("github_release"))
    if not published or not released or (released - published).days <= LEFT_BEHIND:
        return ""
    return published.isoformat()


def is_older(candidate: Candidate, record: dict[str, Any]) -> bool:
    """Was the package there more than `BEFORE` days before the repository? Then somebody else has
    the name; a project that moved to GitHub is named in the record of its package."""
    first = releases.as_date(str(record.get("firstPublishedAt") or "")[:10])
    created = releases.as_date(candidate.get("created"))
    return bool(first and created and (created - first).days > BEFORE)


def continued_at(candidate: Candidate, reads: Reads) -> str:
    """Where a project without updates went on, else empty: the package of its name was once
    released from here and its newest version names another repository: one of the same name if this
    one stands still (rholder/retrying -> groodt/retrying), or another one of the same owner
    (primevue -> primevue-nextchapter)."""
    system = OF_LANGUAGE.get(str(candidate.get("language")))
    repo = candidate["name"].lower()
    own = repo.rsplit("/", 1)[-1]
    record = reads.record(system, own) if system else {}
    pushed = releases.as_date(candidate.get("last_push"))
    published = releases.as_date(str(record.get("publishedAt") or "")[:10]) if record else None
    if not system or not pushed or not published:
        return ""
    stands_still, owner = published > pushed, repo.split("/")[0]
    others = [
        name
        for name in ownership.origins(record)
        if name.startswith(f"{owner}/") or (stands_still and name.rsplit("/", 1)[-1] == own)
    ]
    if len(others) != 1 or others[0] == repo:
        return ""

    def was_here() -> bool:
        older = deps_dev.earlier(system, own)
        return any(repo in ownership.origins(one) for one in older)

    return f"{others[0]} ({system}: {own})" if reads.attempt(was_here, False) else ""


def package_row(  # noqa: PLR0913, PLR0917
    candidate: Candidate,
    record: dict[str, Any],
    system: Manager,
    name: str,
    proof: PackageProof | None,
) -> Package:
    """One entry of `packages`, marked `outdated` if the project has left the package behind. An
    unsigned package that appeared long after the repository is not confirmed (`_came_late`)."""
    package: Package = {"manager": system, "name": name, "confirmed_by": proof}
    if system != "go":
        named = ownership.origins(record).get(candidate["name"].lower(), False)
        package["signed"] = named or proof == "attestation"
        if first := str(record.get("firstPublishedAt") or "")[:10]:
            package["first_published"] = first
        if not package["signed"] and _came_late(candidate, first):
            package["confirmed_by"] = None
    if day := outdated(candidate, record):
        package["outdated"] = day
    return package


def _is_established(candidate: Candidate, name: str, record: dict[str, Any]) -> bool:
    """Is it the package of the repository's own name (`swiper`, `@dnd-kit/core`), at least
    `ESTABLISHED` days old, and is it, or another one of its npm scope, the repository's most used
    package with `ESTABLISHED_USE`? A copy is not used by so many for so long."""
    repo = candidate["name"].rsplit("/", 1)[-1].lower()
    known = known_name(candidate) or ""
    if name.lower() not in (repo, f"@{repo}/core", f"@{repo}/{repo}"):
        return False
    is_same = known == name or (
        "/" in name and known.split("/")[0] == name.split("/", maxsplit=1)[0]
    )
    first = releases.as_date(str(record.get("firstPublishedAt") or "")[:10])
    is_old = first is not None and (datetime.now(UTC).date() - first).days >= ESTABLISHED
    return is_same and is_old and (candidate.get("monthly_downloads") or 0) >= ESTABLISHED_USE


def _came_late(candidate: Candidate, first_published: str) -> bool:
    """Was the package first published less than `ownership.YOUNG` days ago, for a repository that
    had none for `LATE` days? A project can start to publish so late, but somebody who takes the
    free name of a known project looks the same, and no wording of its README has to say so."""
    published = releases.as_date(first_published)
    created = releases.as_date(candidate.get("created"))
    if not published or not created:
        return False
    is_young = (datetime.now(UTC).date() - published).days < ownership.YOUNG
    return is_young and (published - created).days > LATE


def forget_use(candidate: Candidate) -> None:
    """The numbers of a package that the project has left say nothing about the project."""
    candidate["monthly_downloads"] = candidate["dependents"] = None
    candidate["total_downloads"] = None  # the only count of crates.io


def add_advisories(candidate: Candidate, record: dict[str, Any]) -> None:
    """The known vulnerabilities of one more package of the project: each package that the output
    names can be the one that is installed."""
    found = [entry["id"] for entry in record.get("advisoryKeys") or []]
    if not found:
        return
    version = record.get("versionKey") or {}
    system = str(version.get("system") or "").lower()
    parts = (system, version.get("name"), version.get("version"))
    place = " ".join(str(part) for part in parts if part)
    candidate["advisories"] = list(dict.fromkeys([*candidate.get("advisories", []), *found]))
    places = [candidate.get("advisories_of"), place]
    candidate["advisories_of"] = " and ".join(name for name in places if name)


UPGRADE = re.compile(
    r"\bth(?:is|at) version\b.{0,60}\b(?:upgrade|update) to v?(\d+\.[\w.-]*\w)", re.I | re.S
)


def take_warnings(candidate: Candidate, record: dict[str, Any]) -> None:
    """Ids of the known vulnerabilities in this version (deps.dev, from OSV), whether the registry
    has retired the version or discontinued the package (`status`), and its license."""
    if not candidate.get("package_license"):
        licenses = [name for name in record.get("licenses") or [] if name != "non-standard"]
        # several are found in several files; that is no choice between them (openbao)
        candidate["package_license"] = licenses[0] if len(licenses) == 1 else ""
    candidate["advisories"], candidate["advisories_of"] = [], ""
    add_advisories(candidate, record)
    if status := record.get("status"):
        candidate["package_status"] = status
    elif record.get("isDeprecated"):  # npm `request`: "has been deprecated"
        # node-zugferd: "This version has been deprecated. Please upgrade to 1.0.0-beta.1"
        if newer := UPGRADE.search(str(record.get("deprecatedReason") or "")):
            candidate["newer_version"] = newer[1]
        else:
            candidate["package_status"] = "withdrawn"
