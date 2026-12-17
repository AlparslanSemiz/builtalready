"""Which package installs a repository, and does it really belong to it? (pure; the reads are in
`sources.package_names`)

A package may name any repository as its source, so a copycat can point to a popular one, and the
most downloaded package of a large repository is often an inner part of it. So the repository
speaks first: its manifests, then the install commands in its README. A stated name counts as
confirmed when its registry points back to the repository. A name the repository does not state is
confirmed only by a signed origin; the Homebrew index is reviewed by its maintainers."""

import configparser
import json
import re
import tomllib
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from builtalready.core.parsing import Candidate, cell, free_text

MANIFESTS = {  # file in the root of a repository: ecosystem (deps.dev and ecosyste.ms name)
    "package.json": "npm",
    "pyproject.toml": "pypi",
    "setup.cfg": "pypi",
    "setup.py": "pypi",
    "Cargo.toml": "cargo",
    "go.mod": "go",
    "composer.json": "packagist",
}
HOMEBREW = ("brew", "brew --cask")
PROOF = {
    "homebrew": "Homebrew index",
    "attestation": "signed origin, may be an inner part",
    "manifest": "its own manifest",
    "readme": "its README",
}
SHOWN, STATED = 3, 10  # candidates in the table's package lines; stated names that are looked up
PYTHON = r"(?:python3?\s+-m\s+)?pip3?|pipx|uv(?:\s+(?:pip|tool))?|poetry|pdm"
COMMANDS = (  # ecosystem, command with a subcommand or a runner, the packages after it
    ("npm", r"(?:npm|pnpm|yarn|bun)\s+(?:global\s+)?(?:install|i|add|dlx|exec)"),
    ("npm", r"(?:npx|pnpx|bunx)"),
    ("pypi", rf"(?:{PYTHON})\s+(?:install|add|run)"),
    ("pypi", r"uvx"),
    ("cargo", r"cargo\s+(?:install|binstall|add)"),
    ("rubygems", r"(?:gem\s+install|bundle\s+add)"),
    ("packagist", r"composer\s+(?:global\s+)?(?:require|create-project)"),
    ("nuget", r"(?:dotnet\s+(?:add\s+(?:\S+\s+)?package|tool\s+install)|Install-Package)"),
)
INSTALL = re.compile(
    "|".join(rf"(?<![\w/-])(?P<c{i}>{command})\s+" for i, (_, command) in enumerate(COMMANDS))
)
ARGUMENTS = re.compile(r"[^\n`|;&#<)]*")
NAME = re.compile(r"(@[\w.-]+/)?[A-Za-z0-9][\w.-]*")
DECLARED = (  # a dependency in a project file that the README shows
    ("cargo", re.compile(r"(?m)^([\w-]+)\s*=\s*(?:\"\d|\{[^}\n]*\bversion\s*=)")),
    ("rubygems", re.compile(r"(?m)^\s*gem\s+[\"']([\w.-]+)[\"']")),
    ("maven", re.compile(r"<groupId>([\w.-]+)</groupId>\s*<artifactId>([\w.-]+)</artifactId>")),
    ("maven", re.compile(r"(?:implementation|api|classpath)[\s(]+[\"']([\w.-]+):([\w.-]+)[:\"']")),
)
VENDOR_NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
PAGES = (  # a link to the package's page or its version badge
    ("npm", re.compile(r"(?:npmjs\.com/package|shields\.io/npm/v)/((?:@[\w.-]+/)?[\w.-]+)")),
    ("pypi", re.compile(r"(?:pypi\.org/(?:project|p)|shields\.io/pypi/v)/([\w.-]+)")),
    ("cargo", re.compile(r"(?:crates\.io/crates|shields\.io/crates/v)/([\w-]+)")),
    ("rubygems", re.compile(r"(?:rubygems\.org/gems|shields\.io/gem/v|fury\.io/rb)/([\w.-]+)")),
    ("nuget", re.compile(r"(?:nuget\.org/packages|shields\.io/nuget/v(?:pre)?)/([\w.-]+)", re.I)),
    (
        "packagist",
        re.compile(r"(?:packagist\.org/packages|shields\.io/packagist/v)/([\w.-]+/[\w.-]+)"),
    ),
    ("maven", re.compile(r"(?:/artifact|shields\.io/maven-central/v)/([\w.-]+)/([\w.-]+)")),
)
BADGE_END = re.compile(r"(?:\.svg|\.png|\.json)$")
SETUP_PY_NAME = re.compile(r"\bname\s*=\s*[\"']([\w.-]+)[\"']")
GO_MODULE = re.compile(r"(?m)^module\s+(\S+)")


Package = dict[str, str | None]  # manager, name, confirmed_by


class Stated(NamedTuple):
    """A package name that a repository states, and where (a key of `PROOF`)."""

    ecosystem: str
    name: str
    source: str


def normal(ecosystem: str, name: str) -> str:
    """The name as its registry compares it (PyPI: `-`, `_` and `.` are the same)."""
    return re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "pypi" else name.lower()


def _toml_names(text: str) -> list[Any]:
    data = tomllib.loads(text)
    tables = (data.get("project"), (data.get("tool") or {}).get("poetry"), data.get("package"))
    return [table.get("name") for table in tables if isinstance(table, dict)]


def _cfg_names(text: str) -> list[Any]:
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(text)
    return [config.get("metadata", "name", fallback=None)]


def _npm_names(text: str) -> list[Any]:
    data = json.loads(text)
    return [] if data.get("private") else [data.get("name")]  # private: never published


READERS: dict[str, Callable[[str], list[Any]]] = {
    "package.json": _npm_names,
    "pyproject.toml": _toml_names,
    "Cargo.toml": _toml_names,
    "setup.cfg": _cfg_names,
    "setup.py": SETUP_PY_NAME.findall,
    "go.mod": GO_MODULE.findall,
    "composer.json": lambda text: [json.loads(text).get("name")],
}


def manifest_names(file: str, text: str) -> list[str]:
    """The package names a manifest states; a file that cannot be read states none."""
    try:
        names = READERS[file](text)
    except (ValueError, AttributeError, RecursionError, configparser.Error):
        return []
    return [name for name in names if isinstance(name, str) and name]


def readme_names(readme: str) -> Iterator[tuple[str, str]]:
    """(ecosystem, name) of the packages in the README: install commands first, then dependency
    lines, then links to a registry page."""
    for found in INSTALL.finditer(readme):
        ecosystem = COMMANDS[int((found.lastgroup or "c0")[1:])][0]
        arguments = ARGUMENTS.match(readme, found.end())
        for word in (arguments[0] if arguments else "").split():
            name = re.split(r"[\[=>~!]|(?<=.)@", word.strip("\"'(),:"), maxsplit=1)[0]
            valid = VENDOR_NAME if ecosystem == "packagist" else NAME
            if valid.fullmatch(name):  # not an option, path, address or placeholder
                yield ecosystem, name
    for ecosystem, line in (*DECLARED, *PAGES):
        for found in line.finditer(readme):
            name = BADGE_END.sub("", ":".join(found.groups()))
            if not name.endswith("-bom"):  # a list of versions, not a library
                yield ecosystem, name


def stated(manifests: dict[str, str], readme: str) -> list[Stated]:
    """The packages the repository itself names: its manifests first, then its README."""
    names = [
        Stated(MANIFESTS[file], name, "manifest")
        for file in MANIFESTS
        for name in manifest_names(file, manifests.get(file, ""))
    ]
    names += [Stated(ecosystem, name, "readme") for ecosystem, name in readme_names(readme)]
    first: dict[tuple[str, str], Stated] = {}
    for item in names:
        first.setdefault((item.ecosystem, normal(item.ecosystem, item.name)), item)
    return list(first.values())[:STATED]


def likely_names(ecosystem: str, repo: str) -> list[str]:
    """Names a package of `owner/name` may have if the repository does not say it: `next` for
    vercel/next.js, `vue` for vuejs/core, `@scope/name`."""
    if ecosystem == "packagist":
        return [repo.lower()]
    owner, name = repo.lower().split("/")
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


def lines(candidates: list[Candidate]) -> list[str]:
    """The table lines with the package names of the first candidates."""
    rows = []
    for candidate in candidates[:SHOWN]:
        names = [
            f"{free_text(package['name'])} ({package['manager']}, "
            + (PROOF.get(package["confirmed_by"]) or "NOT confirmed")
            + ")"
            for package in candidate.get("packages", [])
        ]
        rows += [f"- {cell(candidate['name'])}: {' · '.join(names)}"] if names else []
    return ["", "Packages:", *rows] if rows else []
