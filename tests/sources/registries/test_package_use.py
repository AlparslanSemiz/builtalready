"""`much_used` rests on the counts of the package itself."""

import pytest

from builtalready.core.view import render
from builtalready.sources.registries import package_use
from tests.factories import candidate


def _package(manager, name, **fields):
    return {"manager": manager, "name": name, "confirmed_by": "manifest", "signed": False} | fields


def test_the_counts_of_the_crate_do_not_speak_for_the_name_on_pypi(monkeypatch):
    asked = []
    monkeypatch.setattr(
        package_use.ecosystems, "facts_of", lambda *key: asked.append(key) or {"dependents": 1}
    )
    row = candidate(
        "o/widget",
        ecosystem="cargo",
        package=("widget", "1"),
        monthly_downloads=5_000_000,
        dependents=400,
        packages=[_package("pypi", "widget"), _package("cargo", "widget")],
    )
    package_use.note([row])
    assert asked == [("pypi", "widget")]
    assert [package["much_used"] for package in row["packages"]] == [False, True]


def test_no_answer_and_a_signed_package_get_no_mark(monkeypatch):
    def fail(*_):
        raise OSError("down")

    monkeypatch.setattr(package_use.ecosystems, "facts_of", fail)
    row = candidate("o/a", packages=[_package("npm", "a"), _package("npm", "b", signed=True)])
    package_use.note([row])
    assert not any("much_used" in package for package in row["packages"])


def _jiter(**fields):
    packages = [_package("pypi", "jiter"), _package("cargo", "jiter")]
    counted = {"ecosystem": "cargo", "package": ("jiter", "1"), "monthly_downloads": 2_096_669}
    return candidate("pydantic/jiter", packages=packages, **counted, **fields)


def test_the_use_is_that_of_the_package_that_is_installed(monkeypatch):
    facts = {"monthly_downloads": 469_315_017, "dependents": 9, "package": ("jiter", "1")}
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: facts)
    row = _jiter()
    package_use.count_installed([row])
    assert render.usage(row) == "469,315,017/month · 9 dependents"


def test_a_count_that_stays_says_whose_it_is(monkeypatch):
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: {})
    row = _jiter()
    package_use.count_installed([row])
    assert render.usage(row).endswith("(counted for cargo jiter)")


def test_a_package_without_a_repository_gets_the_facts_of_its_registry(monkeypatch):
    facts = {"package_license": "MIT", "last_release": "2026-12-09"}
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: facts)
    row = candidate("kit", ecosystem="npm", license="?", last_release="?")
    row["url"] = "https://www.npmjs.com/package/kit"
    package_use.add_registry_facts([row])
    assert (row["license"], row["last_release"], row["only_package"]) == ("MIT", "2026-12-09", True)


def test_a_side_package_does_not_speak_for_the_project(monkeypatch):
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: {})
    side = {"ecosystem": "npm", "package": ("filepond-empty-folders", "1"), "dependents": 0}
    own = _package("npm", "filepond", confirmed_by=None)
    row = candidate("pqina/filepond", packages=[own], last_release="2022-09-22", **side)
    package_use.count_installed([row])
    assert (render.usage(row), row["last_release"]) == ("?", "?")


def test_a_go_module_keeps_the_count_of_its_most_used_major_version(monkeypatch):
    """cenkalti/backoff: 67,625 repositories use v4, 324 the new v7."""
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: pytest.fail("asked again"))
    package = {"manager": "go", "name": "github.com/o/a/v7", "confirmed_by": "manifest"}
    row = candidate("o/a", dependents=67_625, ecosystem="go", packages=[package])
    row["package"] = ("github.com/o/a/v4", "4.3.0")
    package_use.count_installed([row])
    assert row["dependents"] == 67_625
    assert render.usage(row) == "67,625 dependents (of github.com/o/a/v4)"


def test_the_release_of_a_side_package_is_not_that_of_the_project(monkeypatch):
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: {})
    counted = {"ecosystem": "npm", "package": ("@openstatus/react", "0.0.3")}
    row = candidate(
        "openstatusHQ/openstatus",
        last_release="2023-11-24",
        dependents=3,
        github_release="?",
        **counted,
    )
    package_use.count_installed([row])
    assert row["last_release"] == "?"


def test_githubs_release_stays_if_the_project_still_writes_them(monkeypatch):
    """rustfs/rustfs: a crate of a stranger with its name took the date away."""
    monkeypatch.setattr(package_use.ecosystems, "facts_of", lambda *_: {})
    row = candidate("rustfs/rustfs", packages=[_package("cargo", "rustfs", confirmed_by=None)])
    row |= {"ecosystem": "cargo", "package": ("rustfs-utils", "1"), "github_release": "2026-12-18"}
    package_use.count_installed([row | {"last_push": "2026-12-27"}])
    dates = [package_use._recent("2026-12-18", day) for day in ("2026-12-27", "2030-01-01")]
    assert dates == ["2026-12-18", "?"]
