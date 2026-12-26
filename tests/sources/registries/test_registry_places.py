"""What a new package registry needs besides its record in `core.install.registries`.

A name that is added to `output_types.Manager` fails here until its record is complete and the
documents name it. If a part does not exist for it, say so in `WITHOUT`, with the reason."""

from pathlib import Path
from typing import get_args

import pytest

from builtalready.core import output_types
from builtalready.core.install import ownership, package_mentions
from builtalready.core.install.registries import REGISTRIES
from builtalready.sources.registries import registry_records

DOCS = Path(__file__).parents[3]
ORDINARY = "a dependency line is ordinary JSON, YAML or text"
WITHOUT = {
    "commands": {
        "go": "`go install` takes an address, not a name",
        "maven": "no install command",
        "hex": "mix.exs only",
    },
    "valued": dict.fromkeys(("go", "maven", "hex"), "no install command is read"),
    "declared": dict.fromkeys(("npm", "pypi", "go", "packagist", "nuget", "pub"), ORDINARY),
    "page": {"go": "the page has the address of the repository"},
    "manifests": {
        "rubygems": "the file name contains the name: *.gemspec",
        "nuget": "the file name contains the name: *.csproj",
        "maven": "pom.xml has the names of its parents and plugins too",
    },
    "languages": {},
    "downloads": dict.fromkeys(
        ("go", "rubygems", "packagist", "nuget", "maven", "hex"),
        "ecosyste.ms has them, or nobody counts by month",
    ),
}
README = {  # an install command: the name that is read from it
    "npm": ("npm install --save-dev @scope/foo@2", "@scope/foo"),
    "pypi": ("pip install 'Foo.bar[extra]>=1.2'", "Foo.bar"),
    "cargo": ("cargo install --locked foo-bar", "foo-bar"),
    "rubygems": ("gem install foo_bar", "foo_bar"),
    "packagist": ("composer require vendor/foo", "vendor/foo"),
    "nuget": ("dotnet add package Foo.Bar", "Foo.Bar"),
    "pub": ("dart pub add dev:foo_bar", "foo_bar"),
}
# registries asked by the package's name (their own statistics or record): name in SECURITY.md
ASKED = {
    "npm": "npm",
    "pypi": "pypistats.org",
    "cargo": "crates.io",
    "packagist": "Packagist",
    "hex": "hex.pm",
    "pub": "pub.dev",
}
FIRST = {"npm", "pypi", "cargo", "go", "rubygems", "nuget", "packagist", "maven"}


DEPS_DEV = {"npm", "pypi", "cargo", "go", "rubygems", "nuget", "maven"}  # all that it knows


def test_a_registry_that_deps_dev_does_not_know_has_its_own_reader():
    """Without one every package of it would look like a package that does not exist."""
    assert set(REGISTRIES) - DEPS_DEV == set(registry_records.READERS)


def test_every_registry_has_a_record():
    assert set(REGISTRIES) == set(get_args(output_types.Manager)) - set(ownership.HOMEBREW)


@pytest.mark.parametrize("part", WITHOUT)
def test_a_record_is_complete_or_the_reason_is_written_down(part):
    without = {name for name, registry in REGISTRIES.items() if not getattr(registry, part)}
    assert without == set(WITHOUT[part])


def test_an_install_command_of_every_registry_gives_the_name():
    assert set(README) == {name for name, registry in REGISTRIES.items() if registry.commands}
    for name, (command, package) in README.items():
        assert list(package_mentions.readme_names(f"```\n{command}\n```")) == [(name, package)]


def test_a_later_registry_takes_no_place_from_the_first_ones():
    """`ownership.stated` looks up a limited number of names; the exams measured these."""
    assert {name for name, registry in REGISTRIES.items() if not registry.own_share} == FIRST


def test_the_documents_name_every_registry():
    packages = (DOCS / "docs" / "json-output.md").read_text(encoding="utf-8")
    managers = packages.split("`manager` is the ecosystem:")[1].split("(Homebrew)")[0]
    assert not [name for name in REGISTRIES if f"`{name}`" not in managers]


def test_the_security_page_names_every_registry_that_is_asked():
    """Nobody may get the names of packages without standing there."""
    asked = {name for name, registry in REGISTRIES.items() if registry.downloads}
    assert set(ASKED) == asked | set(registry_records.READERS)
    page = (DOCS / "SECURITY.md").read_text(encoding="utf-8").splitlines()
    row = next(line for line in page if "names of candidate repositories and packages" in line)
    assert not [name for name in ASKED.values() if name not in row.split("|")[1]]
