"""The package names that a text states (pure; used by `ownership`): manifests and README.

Anybody can publish a free name and point it at a well-known repository, so a README pattern may
only match text in which the project names a package to install: an install command, a dependency
line in the registry's own syntax (`{:jason, "~> 1.4"}` is the line `mix.exs` takes), a link to the
package's registry page or its version badge. A name there is the project's own package, or one
that is already published by another project and points elsewhere; a stranger can win only with
a name that the README shows but nobody has published, which every install command shares. Keys
that are not packages (`sdk: ^3.5.0` under `environment:`) are never read (`hex_pub`)."""

import configparser
import json
import re
import tomllib
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from builtalready.core.install import hex_pub, install_options
from builtalready.core.output_types import Manager

PYTHON = r"(?:python3?\s+-m\s+)?pip3?|pipx|uv(?:\s+(?:pip|tool))?|poetry|pdm"
# ecosystem, command with a subcommand or a runner, the packages after it
COMMANDS: tuple[tuple[Manager, str], ...] = (
    ("npm", r"(?:npm|pnpm|yarn|bun)\s+(?:global\s+)?(?:install|i|add|dlx|exec)"),
    ("npm", r"(?:npx|pnpx|bunx)"),
    ("pypi", rf"(?:{PYTHON})\s+(?:install|add|run)"),
    ("pypi", r"uvx"),
    ("cargo", r"cargo\s+(?:install|binstall|add)"),
    ("rubygems", r"(?:gem\s+install|bundle\s+add)"),
    ("packagist", r"composer\s+(?:global\s+)?(?:require|create-project)"),
    ("nuget", r"(?:dotnet\s+(?:add\s+(?:\S+\s+)?package|tool\s+install)|Install-Package)"),
    ("pub", r"(?:flutter|dart)\s+pub\s+add"),
)
INSTALL = re.compile(
    "|".join(rf"(?<![\w/-])(?P<c{i}>{command})[ \t]+" for i, (_, command) in enumerate(COMMANDS))
)
ARGUMENTS = re.compile(r"[^\n`|;&#<)]*")
NAME = re.compile(r"(@[\w.-]+/)?[A-Za-z0-9][\w.-]*")
# a dependency in a project file that the README shows
DECLARED: tuple[tuple[Manager, re.Pattern[str]], ...] = (
    ("cargo", re.compile(r"(?m)^([\w-]+)\s*=\s*(?:\"\d|\{[^}\n]*\bversion\s*=)")),
    ("rubygems", re.compile(r"(?m)^\s*gem\s+[\"']([\w.-]+)[\"']")),
    ("maven", re.compile(r"<groupId>([\w.-]+)</groupId>\s*<artifactId>([\w.-]+)</artifactId>")),
    ("maven", re.compile(r"(?:implementation|api|classpath)[\s(]+[\"']([\w.-]+):([\w.-]+)[:\"']")),
    ("hex", re.compile(r"\{:(\w+),\s*\"[~>=<\s]*\d")),  # {:jason, "~> 1.4"}
)
VENDOR_NAME = re.compile(r"[A-Za-z0-9][\w.-]*/[\w.-]+")
# a link to the package's page or its version badge
PAGES: tuple[tuple[Manager, re.Pattern[str]], ...] = (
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
    ("hex", re.compile(r"(?:hex\.pm/packages|shields\.io/hexpm/v)/(\w+)")),
    (
        "pub",
        re.compile(r"(?:pub\.dev/packages|pub\.dartlang\.org/packages|shields\.io/pub/v)/(\w+)"),
    ),
)
BADGE_END = re.compile(r"(?:\.svg|\.png|\.json)$")
SETUP_PY_NAME = re.compile(r"\bname\s*=\s*[\"']([\w.-]+)[\"']")
GO_MODULE = re.compile(r"(?m)^module\s+(\S+)")
PUB_ARGUMENT = re.compile(r"(?:dev:|override:)?(\w+)(?::\S*)?")  # dev:name, name:^1.2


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


class Manifest(NamedTuple):
    """A project file: whose packages it names, and how the names are read from its text."""

    ecosystem: Manager
    names: Callable[[str], list[Any]]


MANIFESTS = {  # file in the root of a repository, in the order in which their names count
    "package.json": Manifest("npm", _npm_names),
    "pyproject.toml": Manifest("pypi", _toml_names),
    "setup.cfg": Manifest("pypi", _cfg_names),
    "setup.py": Manifest("pypi", SETUP_PY_NAME.findall),
    "Cargo.toml": Manifest("cargo", _toml_names),
    "go.mod": Manifest("go", GO_MODULE.findall),
    "composer.json": Manifest("packagist", lambda text: [json.loads(text).get("name")]),
    "mix.exs": Manifest("hex", hex_pub.mix_names),
    "pubspec.yaml": Manifest("pub", hex_pub.pub_names),
}


def manifest_names(file: str, text: str) -> list[str]:
    """The package names a manifest states; a file that cannot be read states none."""
    try:
        names = MANIFESTS[file].names(text)
    except (ValueError, AttributeError, RecursionError, configparser.Error):
        return []
    return [name for name in names if isinstance(name, str) and name]


def _argument_name(ecosystem: str, word: str) -> str | None:
    """The package name in one word after an install command; None for an option, path, address
    or placeholder."""
    if ecosystem == "pub":
        found = PUB_ARGUMENT.fullmatch(word.strip("\"'(),"))
        return found[1] if found else None
    name = re.split(r"[\[=>~!]|(?<=.)@", word.strip("\"'(),:"), maxsplit=1)[0]
    valid = VENDOR_NAME if ecosystem == "packagist" else NAME
    return name if valid.fullmatch(name) else None


def install_commands(readme: str) -> Iterator[tuple[Manager, str]]:
    """(ecosystem, arguments) of the install commands; the next command ends the arguments."""
    found = list(INSTALL.finditer(readme))
    ends = [*(after.start() for after in found[1:]), len(readme)]
    for command, end in zip(found, ends, strict=False):
        arguments = ARGUMENTS.match(readme[command.end() : end])
        ecosystem = COMMANDS[int((command.lastgroup or "c0")[1:])][0]
        yield ecosystem, arguments[0] if arguments else ""


def readme_names(readme: str) -> Iterator[tuple[Manager, str]]:
    """(ecosystem, name) of the packages in the README: install commands first, then dependency
    lines, then links to a registry page."""
    for ecosystem, arguments in install_commands(readme):
        for word in install_options.arguments(ecosystem, arguments.split()):
            if name := _argument_name(ecosystem, word):
                yield ecosystem, name
    for ecosystem, line in (*DECLARED, *PAGES):
        for found in line.finditer(readme):
            name = BADGE_END.sub("", ":".join(found.groups()))
            if not name.endswith("-bom"):  # a list of versions, not a library
                yield ecosystem, name
    for name in hex_pub.pub_dependencies(readme):
        yield "pub", name


def npm_links(readme: str) -> Iterator[str]:
    """The npm packages whose registry page or version badge the README links to."""
    return (BADGE_END.sub("", name) for name in dict(PAGES)["npm"].findall(readme))
