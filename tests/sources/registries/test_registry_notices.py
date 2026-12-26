"""What a registry says about a package is told as what it is."""

import json

import pytest

from builtalready.core.install import brew_search, ownership
from builtalready.search import own_registry_match
from builtalready.sources import remote_search
from builtalready.sources.registries import ecosystems, package_names
from tests import factories


@pytest.mark.parametrize(
    ("title", "advisories", "status"),
    [
        ("`structopt` is in maintenance mode", [], "unmaintained"),
        ("Out-of-bounds read in structopt", ["RUSTSEC-2022-0104"], None),
    ],
)
def test_a_notice_of_no_maintenance_is_no_vulnerability(monkeypatch, title, advisories, status):
    row = factories.candidate("o/a", advisories=["RUSTSEC-2022-0104"])
    monkeypatch.setattr(package_names, "_registered", lambda *_: ([], []))
    monkeypatch.setattr(remote_search, "read_https", lambda _: json.dumps({"title": title}))
    package_names._checked(row, {})  # pyright: ignore[reportPrivateUsage]
    assert (row["advisories"], row.get("package_status")) == (advisories, status)


@pytest.mark.parametrize(
    ("package", "shown"),
    [("MIT OR Apache-2.0", "MIT OR Apache-2.0"), ("MIT AND Apache-2.0", ""), ("MIT OR ISC", "")],
)
def test_a_choice_of_licenses_is_shown_whole(package, shown):
    proven = [{"manager": "cargo", "name": "a", "confirmed_by": "manifest"}]
    row = factories.candidate("o/a", license="Apache-2.0", package_license=package, packages=proven)
    assert own_registry_match._package_license(row) == shown  # pyright: ignore[reportPrivateUsage]


def test_a_formula_without_a_repository_has_its_package_and_its_deprecation():
    entry = {"name": "dupseek", "desc": "finds duplicates", "homepage": "https://x.example"}
    old = {**entry, "deprecated": True}
    records = brew_search.brew_records([old], [], {}, lambda _: None)
    row = brew_search.brew_candidate(records[0], 1)
    assert row["packages"][0]["name"] == "dupseek" and row["package_status"] == "deprecated"


def test_a_program_learns_that_a_package_may_be_one_part():
    part = {"manager": "npm", "name": "@mui/x-license", "confirmed_by": "attestation"}
    whole = {"manager": "npm", "name": "a", "confirmed_by": "manifest"}
    marked = ownership.mark_parts([part, whole], "o/a")
    assert [package.get("one_of_several") for package in marked] == [True, None]


def test_the_total_of_the_crate_replaces_the_month_of_another_crate(monkeypatch):
    row = factories.candidate("o/a", stars=5, monthly_downloads=943)
    monkeypatch.setattr(ecosystems, "_package_facts", lambda _: {"total_downloads": 1_000_000})
    monkeypatch.setattr(ecosystems, "_awesome_count", lambda _: None)
    ecosystems.add_package_facts([row], {})
    assert (row["monthly_downloads"], row["total_downloads"]) == (None, 1_000_000)


def test_the_use_is_that_of_the_package_called_like_the_repository(monkeypatch):
    """react-day-picker: the README installs `@daypicker/react`, which hardly anybody uses yet."""
    row = factories.candidate(
        "o/picker", package=("picker", "9.0.0"), monthly_downloads=900, dependents=60
    )
    monkeypatch.setattr(ecosystems, "facts_of", lambda *_: pytest.fail("not asked"))
    item = ownership.Stated("npm", "@new/picker-react", "readme")
    package_names._renew(row, item, {})  # pyright: ignore[reportPrivateUsage]
    assert (row["monthly_downloads"], row["dependents"]) == (900, 60)


@pytest.mark.parametrize("package", [{"confirmed_by": None}, {"outdated": "2023-10-15"}])
def test_the_license_of_a_strange_or_old_package_is_not_the_tools(package):
    listed = [{"manager": "go", "name": "a", "confirmed_by": "manifest", **package}]
    row = factories.candidate(
        "o/a", license="NOASSERTION", package_license="MPL-2.0", packages=listed
    )
    assert not own_registry_match._package_license(row)  # pyright: ignore[reportPrivateUsage]
