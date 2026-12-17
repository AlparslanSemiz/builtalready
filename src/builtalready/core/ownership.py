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

from builtalready.core.parsing import Candidate, cell

MANIFESTS = {  # file in the root of a repository: ecosystem (deps.dev and ecosyste.ms name)
    "package.json": "npm",
    "pyproject.toml": "pypi",
    "setup.cfg": "pypi",
    "setup.py": "pypi",
    "Cargo.toml": "cargo",
    "go.mod": "go",
}
PROOF = {
    "homebrew": "Homebrew index",
    "attestation": "signed origin, may be an inner part",
    "manifest": "its own manifest",
    "readme": "its README",
}
SHOWN, STATED = 3, 6  # candidates in the table's package lines; stated names that are looked up
PYTHON = r"(?:python3?\s+-m\s+)?pip3?|pipx|uv(?:\s+(?:pip|tool))?|poetry|pdm"
COMMANDS = (  # ecosystem, command with a subcommand or a runner, the packages after it
    ("npm", r"(?:npm|pnpm|yarn|bun)\s+(?:global\s+)?(?:install|i|add|dlx|exec)"),
    ("npm", r"(?:npx|pnpx|bunx)"),
    ("pypi", rf"(?:{PYTHON})\s+(?:install|add|run)"),
    ("pypi", r"uvx"),
    ("cargo", r"cargo\s+(?:install|binstall|add)"),
)
INSTALL = re.compile(
    "|".join(rf"(?<![\w/-])(?P<c{i}>{command})\s+" for i, (_, command) in enumerate(COMMANDS))
)
ARGUMENTS = re.compile(r"[^\n`|;&#<)]*")
NAME = re.compile(r"(@[\w.-]+/)?[A-Za-z0-9][\w.-]*")
CARGO_LINE = re.compile(r"(?m)^([\w-]+)\s*=\s*(?:\"\d|\{[^}\n]*\bversion\s*=)")  # a dependency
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
}


def manifest_names(file: str, text: str) -> list[str]:
    """The package names a manifest states; a file that cannot be read states none."""
    try:
        names = READERS[file](text)
    except (ValueError, AttributeError, RecursionError, configparser.Error):
        return []
    return [name for name in names if isinstance(name, str) and name]


def readme_names(readme: str) -> Iterator[tuple[str, str]]:
    """(ecosystem, name) of the packages in the README's install commands, in order."""
    for found in INSTALL.finditer(readme):
        ecosystem = COMMANDS[int((found.lastgroup or "c0")[1:])][0]
        arguments = ARGUMENTS.match(readme, found.end())
        for word in (arguments[0] if arguments else "").split():
            name = re.split(r"[\[=>~!]|(?<=.)@", word.strip("\"'(),:"), maxsplit=1)[0]
            if NAME.fullmatch(name):  # not an option, path, address or placeholder
                yield ecosystem, name
    for line in CARGO_LINE.finditer(readme):
        yield "cargo", line[1]


def stated(manifests: dict[str, str], readme: str) -> list[Stated]:
    """The packages the repository itself names: manifests first, then the README's install
    commands and Cargo dependency lines."""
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


def likely_names(repo: str) -> list[str]:
    """Names a package of `owner/name` may have if the repository does not say it: `next` for
    vercel/next.js, `vue` for vuejs/core, `@scope/name`."""
    owner, name = repo.lower().split("/")
    names = (name, name.removesuffix(".js"), f"@{owner}/{name}", owner, owner.removesuffix("js"))
    return list(dict.fromkeys(names))


def in_order(packages: list[Package], repo: str) -> list[Package]:
    """Homebrew first, but last if its formula is called differently from the repository and from
    its package (django/django is the homepage of the formula `django-completion`). A Go module
    path is no name to compare with (`gh` is the formula of cli/cli)."""
    names = {str(p["name"]).lower() for p in packages if p["manager"] not in ("brew", "go")}
    main = {repo.split("/")[1].lower(), *names}

    def is_side(package: Package) -> bool:
        return bool(names) and package["manager"] == "brew" and package["name"] not in main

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
            f"{package['name']} ({package['manager']}, "
            + (PROOF.get(package["confirmed_by"]) or "NOT confirmed")
            + ")"
            for package in candidate.get("packages", [])
        ]
        rows += [f"- {cell(candidate['name'])}: {cell(' · '.join(names))}"] if names else []
    return ["", "Packages:", *rows] if rows else []
