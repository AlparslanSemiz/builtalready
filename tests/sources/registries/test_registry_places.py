"""Every package registry is known in every place that needs it.

A name that is added to `output_types.Manager` fails here in each place where it is still missing.
If a place does not apply to it, say so in `NOT_THERE`, with the reason."""

from typing import get_args

import pytest

from builtalready.core import output_types
from builtalready.core.install import install_options, ownership, package_mentions
from builtalready.sources.registries import ecosystems, package_names, registry_records

REGISTRIES = {name for name in get_args(output_types.Manager) if name not in ownership.HOMEBREW}
PLACES = {
    "package_mentions.COMMANDS (the install command)": {
        name for name, _ in package_mentions.COMMANDS
    },
    "package_mentions.DECLARED (a dependency line)": {
        name for name, _ in package_mentions.DECLARED
    },
    "package_mentions.PAGES (a link to its page, a badge)": {
        name for name, _ in package_mentions.PAGES
    },
    "package_mentions.MANIFESTS (the project file)": {
        manifest.ecosystem for manifest in package_mentions.MANIFESTS.values()
    },
    "install_options.VALUED (options that take a value)": set(install_options.VALUED),
    "ecosystems.SYSTEMS (the language of a repository)": set(ecosystems.SYSTEMS.values()),
    "package_names.DOWNLOADS (its own download counts)": set(package_names.DOWNLOADS),
    "registry_records.READERS (its own record of a package)": set(registry_records.READERS),
}
NOT_THERE = {
    "COMMANDS": {
        "go": "`go install` takes an address, not a name",
        "maven": "no install command",
        "hex": "mix.exs only",
    },
    "DECLARED": {
        **dict.fromkeys(
            ("npm", "pypi", "go", "packagist", "nuget"), "names are ordinary JSON or text"
        ),
        "pub": "`name: ^1.2` is any YAML line",
    },
    "PAGES": {"go": "the page has the address of the repository"},
    "MANIFESTS": {
        "rubygems": "the file name contains the name: *.gemspec",
        "nuget": "the file name contains the name: *.csproj",
        "maven": "pom.xml has the names of its parents and plugins too",
    },
    "VALUED": dict.fromkeys(("go", "maven", "hex"), "no install command is read"),
    "SYSTEMS": {},
    "DOWNLOADS": dict.fromkeys(
        ("cargo", "go", "rubygems", "packagist", "nuget", "maven", "hex"),
        "ecosyste.ms has them, or nobody counts by month",
    ),
    "READERS": dict.fromkeys(
        ("npm", "pypi", "cargo", "go", "rubygems", "nuget", "maven"), "deps.dev knows it"
    ),
}


@pytest.mark.parametrize("place", PLACES)
def test_a_registry_is_in_every_place_or_the_reason_is_written_down(place):
    reasons = set(NOT_THERE[place.split(".")[1].split()[0]])
    assert not (missing := REGISTRIES - PLACES[place] - reasons), f"{missing} not in {place}"
    assert not (stale := reasons & PLACES[place]), f"{stale} is in {place}: remove the reason"
