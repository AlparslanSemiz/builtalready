"""Which package installs a repository, and does it really belong to it? (pure; the reads are in
`sources.registries.package_names`)

A package may name any repository as its source, so a copycat can point to a popular one, and the
most downloaded package of a large repository is often an inner part of it. So the repository
speaks first: its manifests, then the install commands in its README. A stated name counts as
confirmed when its registry points back to the repository. A name the repository does not state is
confirmed only by a signed origin; the Homebrew index is reviewed by its maintainers.

Which names a text states at all is in `package_mentions`."""

import re
from collections.abc import Mapping
from datetime import date
from typing import Any, Literal, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.install import images, npm_scopes, package_mentions
from builtalready.core.install.registries import REGISTRIES
from builtalready.core.output_types import Manager, Package, PackageProof
from builtalready.core.releases import as_date
from builtalready.core.safe_text import cell, free_text
from builtalready.core.texts.readme_text import without_comments

HOMEBREW: tuple[Manager, ...] = ("brew", "brew --cask")
PROOF: dict[PackageProof | None, str] = {
    "homebrew": "Homebrew index",
    "attestation": "signed origin",
    "manifest": "its own manifest",
    "readme": "its README",
    "established": "its own name, used for years",
}
README_MAX = 300_000  # characters: longer ones are lists or hostile
PART_DOWNLOADS = 10_000  # a month, for `main_part`
NEW_SIGNED = "new package"  # the same for a signed one of a project that is not established
NEW_PACKAGE = "unsigned package"  # the warning of `young` starts so
# scripts can make downloads, and a few repositories dependents: both are asked for
MUCH = {"monthly_downloads": 10_000, "total_downloads": 100_000}
MUCH_DEPENDED_ON = 20
FAMILY = 4  # characters of a repository name that can tie packages together
YOUNG = 90  # days
KNOWN_STARS, KNOWN_USES = 100, 20_000  # of a project that others know; uses are downloads a month
SHOWN = 3  # candidates in the table's package lines
STATED = 10  # stated names that are looked up


class Stated(NamedTuple):
    """A package name that a repository states, and where (a key of `PROOF`)."""

    ecosystem: Manager
    name: str
    source: Literal["manifest", "readme", "attestation"]  # the last: only a signed origin


def normal(ecosystem: str, name: str) -> str:
    """The name as its registry compares it (PyPI: `-`, `_` and `.` are the same)."""
    registry = REGISTRIES.get(ecosystem)  # Homebrew is none
    return registry.normal(name) if registry else name.lower()


def stated(manifests: dict[str, str], readme: str, repo: str) -> list[Stated]:
    """The packages the repository itself names: its manifests first, then its README, where the
    name of the repository goes first within its ecosystem (`_main_first`), also before another
    name in a manifest (`_before_parts`). Each package once, and
    not too many (`_capped`)."""
    readme = without_comments(readme[:README_MAX]).replace("%40", "@").replace("%2F", "/")
    commands = (arguments for _, arguments in package_mentions.install_commands(readme))
    parts = npm_scopes.listed_parts(package_mentions.npm_links(readme), commands, repo)
    names = [
        Stated(manifest.ecosystem, name, "manifest")
        for file, manifest in package_mentions.MANIFESTS.items()
        for name in package_mentions.manifest_names(file, manifests.get(file, ""))
    ]
    in_readme = [
        Stated(ecosystem, name, "readme")
        for ecosystem, name in package_mentions.readme_names(readme)
        if name not in parts
    ]
    in_readme = _badge_first(in_readme, set(package_mentions.npm_links(readme)))
    names = _before_parts(names, in_readme, repo) + _main_first(in_readme, repo)
    first: dict[tuple[str, str], Stated] = {}
    for item in names:
        first.setdefault((item.ecosystem, normal(item.ecosystem, item.name)), item)
    return _capped(list(first.values()))


def _before_parts(manifest: list[Stated], in_readme: list[Stated], repo: str) -> list[Stated]:
    """A repository of several packages may hold the manifest of a part at its root (`docling-slim`
    in docling), while its README says `pip install docling`: then that name stands first. The name
    in the manifest has to say that it is a part: `acmewidget` in acme/widget is the package itself,
    and `widget` may be a stranger's."""
    main = repo.rsplit("/", 1)[-1]
    names: list[Stated] = []
    for item in manifest:
        own = (item.ecosystem, normal(item.ecosystem, main))
        if own[1] in re.split(r"[-_./@]+", normal(item.ecosystem, item.name)):
            names += [said for said in in_readme if own == (said.ecosystem, normal(*said[:2]))]
        names.append(item)
    stated_there = {(item.ecosystem, normal(item.ecosystem, item.name)) for item in manifest}
    return [
        item
        for item in names
        if item.source == "manifest"
        or (item.ecosystem, normal(item.ecosystem, item.name)) not in stated_there
    ]


def _capped(found: list[Stated]) -> list[Stated]:
    """At most `STATED` of the registries with a share of their own (`Registry.own_share`) and
    `STATED` of the others, in their order."""
    own = [item for item in found if REGISTRIES[item.ecosystem].own_share][:STATED]
    others = [item for item in found if not REGISTRIES[item.ecosystem].own_share][:STATED]
    kept = set(own + others)
    return [item for item in found if item in kept]


def _badge_first(names: list[Stated], linked: set[str]) -> list[Stated]:
    """The one npm package that the README links to or shows the version of goes before the other
    ones of its scope: t3-env has the badge of `env-core` and shows how to install `env-nuxt`."""
    main = next(iter(linked)) if len(linked) == 1 else ""
    if not main.startswith("@"):
        return names
    scope = main.split("/")[0]
    if not all(item.name.startswith(f"{scope}/") for item in names if item.ecosystem == "npm"):
        return names
    return sorted(names, key=lambda item: (item.ecosystem == "npm", item.name != main))


def _main_first(names: list[Stated], repo: str) -> list[Stated]:
    """A name equal to the repository's takes the place of the first name of its ecosystem; every
    other name keeps its order (a README may name a side package first: `cronet_http` before
    `http` in dart-lang/http)."""
    groups: dict[str, list[Stated]] = {}
    for item in names:
        groups.setdefault(item.ecosystem, []).append(item)
    main = repo.rsplit("/", 1)[-1]

    def is_side(item: Stated) -> bool:
        own = REGISTRIES[item.ecosystem].own_part(item.name)
        return normal(item.ecosystem, own) != normal(item.ecosystem, main)

    places = {ecosystem: iter(sorted(items, key=is_side)) for ecosystem, items in groups.items()}
    return [next(places[item.ecosystem]) for item in names]


def likely_names(ecosystem: str, repo: str) -> list[str]:
    """Names a package of `owner/name` may have if the repository does not say it: `next` for
    vercel/next.js, `vue` for vuejs/core, `@scope/name`; Hex and pub.dev names use `_`."""
    owner, name = repo.lower().split("/")
    names = REGISTRIES[ecosystem].likely(owner, name)
    short = name.removesuffix("-api")  # `vosk` of alphacep/vosk-api
    return [*names, short] if short != name and ecosystem in ("npm", "pypi", "cargo") else names


def is_module_of(item: Stated, repo: str) -> bool:
    """Is this a Go module path inside the repository? Then the path itself is the proof."""
    path, root = item.name.lower(), f"github.com/{repo}".lower()
    return item.ecosystem == "go" and (path == root or path.startswith(f"{root}/"))


def in_order(packages: list[Package], repo: str) -> list[Package]:
    """Homebrew first, but last if its formula is called differently from the repository and from
    its package (django/django is the homepage of the formula `django-completion`). A Go module
    path is no name to compare with (`gh` is the formula of cli/cli)."""
    names = {str(p["name"]).lower() for p in packages if p["manager"] not in (*HOMEBREW, "go")}
    main = {repo.split("/")[1].lower(), *names}

    def is_side(package: Package) -> bool:
        is_brew = package["manager"] in HOMEBREW
        return bool(names) and is_brew and str(package["name"]).lower() not in main

    return sorted(packages, key=is_side)


MAJOR = re.compile(r"/v\d+$")  # of a Go module path


def is_same_package(manager: str, one: str, other: str) -> bool:
    """Do both names mean one package? Go gives each major version a path of its own, and the
    newest one has few users yet."""
    names = [normal(manager, name) for name in (one, other)]
    if manager == "go":
        names = [MAJOR.sub("", name) for name in names]
    return names[0] == names[1]


def is_other_name(formula: str, repo: str) -> bool:
    """Does the formula have nothing of the repository's or its owner's name? `mmctl` is the client
    of mattermost/mattermost, not the server. (`gh` of cli/cli is one too: a hint, no proof.)"""
    name = re.sub(r"[^a-z0-9]", "", formula.lower())
    parts = [re.sub(r"[^a-z0-9]", "", part) for part in repo.lower().split("/")]
    return not any(part and (part in name or name in part) for part in parts)


SHORT_REPOSITORY = re.compile(r"(?:github:)?([\w.-]+/[\w.-]+)")
HOMEPAGE = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+/[\w.-]+?)(?:\.git|#readme)?/?")


def origins(record: dict[str, Any]) -> dict[str, bool]:
    """GitHub repositories (lower case) a deps.dev version record names → is the origin signed?"""
    found: dict[str, bool] = {}
    for project in record.get("relatedProjects") or []:
        address = str((project.get("projectKey") or {}).get("id", "")).lower()
        if address.startswith("github.com/"):
            kind = str(project.get("relationProvenance", ""))
            signed = kind == "GO_ORIGIN" or kind.endswith("_ATTESTATION")
            repo = address.removeprefix("github.com/")
            found[repo] = found.get(repo, False) or signed
    # what deps.dev does not resolve: npm's short form (`addyosmani/critical`), and a homepage that
    # is the repository (the gem html-proofer names no source)
    forms = {"SOURCE_REPO": SHORT_REPOSITORY, "HOMEPAGE": HOMEPAGE}
    for link in record.get("links") or []:
        form = forms.get(str(link.get("label")))
        if form and (match := form.fullmatch(str(link.get("url") or ""))):
            found.setdefault(match[1].lower(), False)
    return found


def of_same_owner(record: dict[str, Any], repo: str) -> bool:
    """Does the version record name another GitHub repository of the same owner?"""
    owner = repo.lower().split("/", maxsplit=1)[0]
    return any(other.split("/", maxsplit=1)[0] == owner for other in origins(record))


def on_other_forge(record: dict[str, Any], repo: str) -> bool:
    """Does the version record name the same `owner/name` on GitLab or Bitbucket? No proof alone:
    anybody can take that owner's name on GitHub (`package_names._moved` asks for the proof)."""
    ids = {
        str((project.get("projectKey") or {}).get("id", "")).lower()
        for project in record.get("relatedProjects") or []
    }
    return not ids.isdisjoint(f"{host}/{repo.lower()}" for host in ("gitlab.com", "bitbucket.org"))


def _proof(package: Package) -> str:
    """What confirms the name, with a caution if it may be one part of several: another name than
    the repository's, stated only by an example of the README (`@zag-js/toggle-group` in
    chakra-ui/zag) or only by the signed origin."""
    proof = PROOF.get(package["confirmed_by"]) or (
        "named by the project, its registry page does not point back"
        if package.get("one_sided")
        else "NOT confirmed"
    )
    if package.get("signed") is False and package["confirmed_by"] not in (None, "homebrew"):
        proof += ", unsigned"
    is_part = package.get("one_of_several")  # `mark_parts`
    return f"{proof}, may be one of several" if is_part else proof


def _is_part(package: Package, repo: str) -> bool:
    name = str(package["name"])
    last, main = (part.rsplit("/", 1)[-1].rsplit(":", 1)[-1].lower() for part in (name, repo))
    has_owner = {"npm": name.startswith("@"), "maven": True, "packagist": True}
    is_scoped = has_owner.get(package["manager"], False)
    unsure = package["confirmed_by"] == "attestation" or (
        package["confirmed_by"] == "readme" and is_scoped
    )
    return unsure and last != main


def is_much_used(counts: Mapping[str, object]) -> bool:
    """Do these counts of one package show a use that no copy under a free name has?"""
    known = [(counts.get(field), least) for field, least in MUCH.items()]
    dependents = counts.get("dependents")
    return (
        isinstance(dependents, int)
        and dependents >= MUCH_DEPENDED_ON
        and any(isinstance(number, int) and number >= least for number, least in known)
    )


def has_sibling(item: Stated, names: list[Stated], repo: str) -> bool:
    """Does the README name another package of the same family (`imagetools-core` and
    `vite-imagetools` in the repository imagetools), and is neither called like the repository?
    Then nothing says which one is meant."""
    main = normal(item.ecosystem, repo.rsplit("/", 1)[-1])
    own = normal(item.ecosystem, item.name)
    if item.source != "readme" or own == main or len(main) < FAMILY:
        return False
    family = {normal(*other[:2]) for other in names if other.ecosystem == item.ecosystem}
    return main in own and main not in family and any(main in other for other in family - {own})


def is_called_main(name: str, readme: str) -> bool:
    """Does the README say which package to take? "`@daypicker/react` is the preferred package"."""
    said = (
        rf"(?<![\w@/-])[`*\"]*{re.escape(name)}[`*\"]*\s+is\s+(?:now\s+)?the\s+"
        r"(?:preferred|main|recommended|official|primary)\s+(?:npm\s+)?package\b"
    )
    return re.search(said, readme, re.IGNORECASE) is not None


def prefer_asked(candidate: Candidate) -> None:
    """The proven package that `check` was asked for stands first and is no part among several: its
    use and its command are the answer."""
    asked, packages = candidate.get("asked_package", "").lower(), candidate.get("packages") or []
    for package in packages:
        is_asked = package["name"].lower() == asked and "outdated" not in package
        if is_asked and package["confirmed_by"]:
            package.pop("one_of_several", None)
            candidate["main_package"] = package["name"]
            candidate["packages"] = [package, *(one for one in packages if one is not package)]
            return


def mark_parts(packages: list[Package], repo: str) -> list[Package]:
    """The packages; one that may be a part of several says so also to a program."""
    main = repo.rsplit("/", 1)[-1].lower()
    for package in packages:
        if _is_part(package, repo):
            package["one_of_several"] = True
    if any(package.get("one_of_several") for package in packages):
        # an example of the README beside another part: `mcp-server-git` in the repository servers
        for package in packages:
            name = package["name"].lower()
            if package["confirmed_by"] == "readme" and main not in name:
                package["one_of_several"] = True
    return packages


def young(candidate: Candidate, today: date) -> list[str]:
    """A warning for each package that was first published less than `YOUNG` days ago: anybody can
    take a free name, and a copy is young when it is still up. A signature proves only which
    repository built it, and a hostile one signs too: a signed package gets no warning if its
    project is established."""
    found, is_known = [], _is_established(candidate, today)
    for package in candidate.get("packages") or []:
        first = as_date(package.get("first_published"))
        if not first or (days := (today - first).days) >= YOUNG:
            continue
        signed = package.get("signed")
        if not (signed and is_known):
            label = NEW_SIGNED if signed else NEW_PACKAGE
            name = f"{package['name']} ({package['manager']})"
            found.append(f"{label} {name} was first published {days} days ago")
    return found


def _is_established(candidate: Candidate, today: date) -> bool:
    """Is the project older than a trap, and known? Or do many use it already?"""
    created, stars = as_date(candidate.get("created")), candidate.get("stars")
    is_old = created is not None and (today - created).days >= YOUNG
    is_known = isinstance(stars, int) and stars >= KNOWN_STARS
    return (is_old and is_known) or (candidate.get("monthly_downloads") or 0) >= KNOWN_USES


def installed(candidate: Mapping[str, Any]) -> Package | None:
    """The proven package that a reader installs: the first one that is no formula (a formula has
    no counts of this kind); None if it is open which one that is."""
    packages = [one for one in candidate.get("packages") or [] if "outdated" not in one]
    packages = packages or candidate.get("packages") or []  # an outdated one is used too
    others = [one for one in packages if not one["manager"].startswith("brew")]
    if not others:
        return None
    same = [one for one in others if one["name"].lower() == packages[0]["name"].lower()]
    first = next((one for one in same if one["confirmed_by"]), others[0])  # as `view.brief` does
    return first if first["confirmed_by"] and not first.get("one_of_several") else None


def main_part(candidate: Candidate) -> list[Package]:
    """The much used package that carries the name of a repository of several packages, if nothing
    else is known: `@dnd-kit/core`, `@atlaskit/pragmatic-drag-and-drop`. Not confirmed."""
    system, repo = candidate.get("ecosystem"), candidate["name"].rsplit("/", 1)[-1].lower()
    if system != "npm" or (candidate.get("monthly_downloads") or 0) < PART_DOWNLOADS:
        return []
    for wanted in (f"@{repo}/core", f"/{repo}"):
        for name in candidate.get("top_packages") or []:
            if name.startswith("@") and name.lower().endswith(wanted):
                part: Package = {"manager": "npm", "name": name, "confirmed_by": None}
                part["one_of_several"] = True
                return [part]
    return []


def plain_names(candidate: Candidate) -> list[str]:
    """`names` for a reader who only wants to know whether the package is the project's own; what
    proves it is for the table."""
    rows = names(candidate)
    doubtful = {
        f"{free_text(package['name'])} ({package['manager']}, "
        for package in candidate.get("packages", [])
        if package.get("signed") is False and not package.get("much_used")
    }
    for proof in PROOF.values():
        rows = [row.replace(f", {proof}", ", confirmed") for row in rows]
    return [
        row.replace(", unsigned", ", unsigned and little used")
        if any(row.startswith(start) for start in doubtful)
        else row.replace(", unsigned", "")
        for row in rows
    ]


def names(candidate: Candidate) -> list[str]:
    """The package names and container images of a candidate, each with its proof (Markdown);
    an outdated one comes last."""
    packages = candidate.get("packages", [])
    current = [_named(package) for package in packages if "outdated" not in package]
    left = [_named(package) for package in packages if "outdated" in package]
    return current + images.labels(candidate) + left


def _named(package: Package) -> str:
    old = f", OUTDATED: last release {package['outdated']}" if "outdated" in package else ""
    return f"{free_text(package['name'])} ({package['manager']}, {_proof(package)}{old})"


def lines(candidates: list[Candidate]) -> list[str]:
    """The table lines with the package names and container images of the first candidates."""
    rows = [
        f"- {cell(candidate['name'])}: {' · '.join(found)}"
        for candidate in candidates[:SHOWN]
        if (found := names(candidate))
    ]
    return ["", "Packages:", *rows] if rows else []
