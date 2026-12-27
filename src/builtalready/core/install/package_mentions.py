"""The package names that a text states (pure; used by `ownership`): manifests and README.

Anybody can publish a free name and point it at a well-known repository, so a README pattern may
only match text in which the project names a package to install: an install command, a dependency
line in the registry's own syntax (`{:jason, "~> 1.4"}` is the line `mix.exs` takes), a link to the
package's registry page or its version badge. A name there is the project's own package, or one
that is already published by another project and points elsewhere; a stranger can win only with
a name that the README shows but nobody has published, which every install command shares. Keys
that are not packages (`sdk: ^3.5.0` under `environment:`) are never read (`hex_pub`).

The patterns of each registry are in `registries`."""

import configparser
import re
from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from builtalready.core.install import denials, install_options
from builtalready.core.install.registries import REGISTRIES, Registry
from builtalready.core.output_types import Manager

COMMANDS = [
    (registry, command) for registry in REGISTRIES.values() for command in registry.commands
]
INSTALL = re.compile(
    "|".join(rf"(?<![\w/-])(?P<c{i}>{command})[ \t]+" for i, (_, command) in enumerate(COMMANDS))
)
RUN_ONCE = re.compile(r"npx|pnpx|bunx|uvx|\w+\s+(?:dlx|exec|run)\b|uv\s+tool\s+run\b")
ARGUMENTS = re.compile(r"[^\n`|;&#<)]*")
BADGE_END = re.compile(r"(?:\.svg|\.png|\.json)$")


class Manifest(NamedTuple):
    """A project file: whose packages it names, and how the names are read from its text."""

    ecosystem: Manager
    names: Callable[[str], list[Any]]


MANIFESTS = {  # file in the root of a repository, in the order in which their names count
    file: Manifest(registry.name, names)
    for registry in REGISTRIES.values()
    for file, names in registry.manifests
}


def manifest_names(file: str, text: str) -> list[str]:
    """The package names a manifest states; a file that cannot be read states none."""
    try:
        names = MANIFESTS[file].names(text)
    except (ValueError, AttributeError, RecursionError, configparser.Error):
        return []
    return [name for name in names if isinstance(name, str) and name]


def install_commands(readme: str) -> Iterator[tuple[Registry, str]]:
    """(registry, arguments) of the install commands."""
    return ((registry, arguments) for _, registry, arguments in _commands(readme))


def _commands(readme: str) -> Iterator[tuple[tuple[int, int], Registry, str]]:
    """The place, registry and arguments of the install commands; the next command ends the
    arguments."""
    found = list(INSTALL.finditer(readme))
    ends = [*(after.start() for after in found[1:]), len(readme)]
    for command, end in zip(found, ends, strict=False):
        arguments = ARGUMENTS.match(readme[command.end() : end])
        registry, _ = COMMANDS[int((command.lastgroup or "c0")[1:])]
        text = arguments[0] if arguments else ""
        yield (command.start(), command.end() + len(text)), registry, text


def readme_names(readme: str) -> Iterator[tuple[Manager, str]]:
    """(ecosystem, name) of the packages in the README: install commands first, those that only run
    a package once after the others (`npx @bull-board/cli` stands before `npm install
    @bull-board/api`), then dependency lines, then links to a registry page."""
    ran_once = []
    for (start, end), registry, arguments in _commands(readme):
        for word in install_options.arguments(registry, arguments.split()):
            if not (name := registry.argument(word)) or denials.is_denied(readme, start, end):
                continue
            if RUN_ONCE.match(readme, start):  # what follows the name are its own arguments
                ran_once.append((registry.name, name))
                break
            yield registry.name, name
    yield from ran_once
    registries = REGISTRIES.values()
    declared = [(registry, line) for registry in registries for line in registry.declared]
    pages = [(registry, registry.page) for registry in registries if registry.page]
    for registry, pattern in declared + pages:
        for found in pattern.finditer(readme):
            name = BADGE_END.sub("", ":".join(found.groups()))
            is_list = name.endswith("-bom")  # a list of versions, not a library
            if not is_list and not denials.is_denied(readme, *found.span()):
                yield registry.name, name
    for registry in registries:
        for name in registry.block(readme) if registry.block else ():
            yield registry.name, name


def npm_links(readme: str) -> Iterator[str]:
    """The npm packages whose registry page or version badge the README links to."""
    page = REGISTRIES["npm"].page
    return (BADGE_END.sub("", name) for name in (page.findall(readme) if page else ()))
