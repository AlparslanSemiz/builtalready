"""Which package installs a repository, and does it really belong to it? (pure; the reads are in
`sources.registries.package_names`)

A package may name any repository as its source, so a copycat can point to a popular one, and the
most downloaded package of a large repository is often an inner part of it. So the repository
speaks first: its manifests, then the install commands in its README. A stated name counts as
confirmed when its registry points back to the repository. A name the repository does not state is
confirmed only by a signed origin; the Homebrew index is reviewed by its maintainers.

Which names a text states at all is in `package_mentions`."""

import re
from typing import Any, Literal, NamedTuple

from builtalready.core.candidate import Candidate
from builtalready.core.install import images, npm_scopes, package_mentions
from builtalready.core.output_types import Manager, Package, PackageProof
from builtalready.core.safe_text import cell, free_text
from builtalready.core.texts.readme_text import without_comments

# file in the root of a repository: ecosystem (deps.dev and ecosyste.ms name)
MANIFESTS: dict[str, Manager] = {
    "package.json": "npm",
    "pyproject.toml": "pypi",
    "setup.cfg": "pypi",
    "setup.py": "pypi",
    "Cargo.toml": "cargo",
    "go.mod": "go",
    "composer.json": "packagist",
    "mix.exs": "hex",
    "pubspec.yaml": "pub",
}
HOMEBREW: tuple[Manager, ...] = ("brew", "brew --cask")
PROOF: dict[PackageProof | None, str] = {
    "homebrew": "Homebrew index",
    "attestation": "signed origin, may be an inner part",
    "manifest": "its own manifest",
    "readme": "its README",
}
SHOWN = 3  # candidates in the table's package lines
STATED = 10  # stated names that are looked up
OWN_SHARE = ("hex", "pub")  # added later: their names never take a place of another ecosystem's


class Stated(NamedTuple):
    """A package name that a repository states, and where (a key of `PROOF`)."""

    ecosystem: Manager
    name: str
    source: Literal["manifest", "readme"]


def normal(ecosystem: str, name: str) -> str:
    """The name as its registry compares it (PyPI: `-`, `_` and `.` are the same)."""
    return re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "pypi" else name.lower()


def stated(manifests: dict[str, str], readme: str, repo: str) -> list[Stated]:
    """The packages the repository itself names: its manifests first, then its README, where the
    name of the repository goes first within its ecosystem (`_main_first`). Each package once, and
    not too many (`_capped`)."""
    readme = without_comments(readme)
    commands = (arguments for _, arguments in package_mentions.install_commands(readme))
    parts = npm_scopes.listed_parts(package_mentions.npm_links(readme), commands, repo)
    names = [
        Stated(MANIFESTS[file], name, "manifest")
        for file in MANIFESTS
        for name in package_mentions.manifest_names(file, manifests.get(file, ""))
    ]
    in_readme = [
        Stated(ecosystem, name, "readme")
        for ecosystem, name in package_mentions.readme_names(readme)
        if name not in parts
    ]
    names += _main_first(in_readme, repo)
    first: dict[tuple[str, str], Stated] = {}
    for item in names:
        first.setdefault((item.ecosystem, normal(item.ecosystem, item.name)), item)
    return _capped(list(first.values()))


def _capped(found: list[Stated]) -> list[Stated]:
    """At most `STATED` of Hex and pub.dev and `STATED` of the other ecosystems, in their order."""
    own = [item for item in found if item.ecosystem in OWN_SHARE][:STATED]
    others = [item for item in found if item.ecosystem not in OWN_SHARE][:STATED]
    kept = set(own + others)
    return [item for item in found if item in kept]


def _main_first(names: list[Stated], repo: str) -> list[Stated]:
    """A name equal to the repository's takes the place of the first name of its ecosystem; every
    other name keeps its order (a README may name a side package first: `cronet_http` before
    `http` in dart-lang/http)."""
    groups: dict[str, list[Stated]] = {}
    for item in names:
        groups.setdefault(item.ecosystem, []).append(item)
    main = repo.rsplit("/", 1)[-1]

    def is_side(item: Stated) -> bool:
        return normal(item.ecosystem, item.name) != normal(item.ecosystem, main)

    places = {ecosystem: iter(sorted(items, key=is_side)) for ecosystem, items in groups.items()}
    return [next(places[item.ecosystem]) for item in names]


def likely_names(ecosystem: str, repo: str) -> list[str]:
    """Names a package of `owner/name` may have if the repository does not say it: `next` for
    vercel/next.js, `vue` for vuejs/core, `@scope/name`; Hex and pub.dev names use `_`."""
    if ecosystem == "packagist":
        return [repo.lower()]
    owner, name = repo.lower().split("/")
    if ecosystem in ("hex", "pub"):
        return [re.sub(r"[-.]", "_", name)]
    names = (name, name.removesuffix(".js"), f"@{owner}/{name}", owner, owner.removesuffix("js"))
    return list(dict.fromkeys(names))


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
    return found


def on_other_forge(record: dict[str, Any], repo: str) -> bool:
    """Does the version record name the same `owner/name` on GitLab or Bitbucket? No proof alone:
    anybody can take that owner's name on GitHub (`package_names._moved` asks for the proof)."""
    ids = {
        str((project.get("projectKey") or {}).get("id", "")).lower()
        for project in record.get("relatedProjects") or []
    }
    return not ids.isdisjoint(f"{host}/{repo.lower()}" for host in ("gitlab.com", "bitbucket.org"))


def names(candidate: Candidate) -> list[str]:
    """The package names and container images of a candidate, each with its proof (Markdown)."""
    return [
        f"{free_text(package['name'])} ({package['manager']}, "
        + (PROOF.get(package["confirmed_by"]) or "NOT confirmed")
        + ")"
        for package in candidate.get("packages", [])
    ] + images.labels(candidate)


def lines(candidates: list[Candidate]) -> list[str]:
    """The table lines with the package names and container images of the first candidates."""
    rows = [
        f"- {cell(candidate['name'])}: {' · '.join(found)}"
        for candidate in candidates[:SHOWN]
        if (found := names(candidate))
    ]
    return ["", "Packages:", *rows] if rows else []
