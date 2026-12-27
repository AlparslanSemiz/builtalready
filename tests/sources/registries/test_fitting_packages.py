"""The package for the framework in the need, instead of the core of the project."""

import pytest

from builtalready.sources.registries import fitting_packages, package_claims
from tests.factories import candidate


@pytest.mark.parametrize(
    ("need", "expected"),
    [
        ("carousel component for React", ["react"]),
        ("image plugin for Vite, without React", ["vite"]),
        ("upload widget for Vue.js", ["vue"]),
        ("a solid carousel", []),
        ("carousel for Solid", ["solid"]),
        ("reactive streams", []),
    ],
)
def test_the_frameworks_of_a_need(need, expected):
    assert fitting_packages.frameworks(need) == expected


def _row(repo, name, **fields):
    package = {"manager": "npm", "name": name, "confirmed_by": "readme", "signed": False}
    return candidate(repo, packages=[package], **fields)


def _registry(monkeypatch, repo, readme, *names):
    record = {"relatedProjects": [{"projectKey": {"id": f"github.com/{repo}"}}]}
    monkeypatch.setattr(
        package_claims.deps_dev, "latest", lambda _s, name: record if name in names else {}
    )
    monkeypatch.setattr(package_claims, "readme_of", lambda _repo: readme)
    monkeypatch.setattr(package_claims, "_in_workspace", lambda *_: False)
    facts = {"monthly_downloads": 7, "dependents": 3, "package": ("x", "1")}
    monkeypatch.setattr(fitting_packages.ecosystems, "facts_of", lambda *_: facts)


@pytest.mark.parametrize(
    ("repo", "core", "asked"),
    [
        ("o/embla-carousel", "embla-carousel", ("carousel for React", "embla-carousel-react")),
        ("o/query", "@tanstack/query-core", ("cache for React", "@tanstack/react-query")),
        ("o/xstate", "xstate", ("state machine for Vue", "@xstate/vue")),
        ("o/imagetools", "imagetools-core", ("Vite plugin for images", "vite-imagetools")),
    ],
)
def test_the_package_of_the_framework_goes_first(monkeypatch, repo, core, asked):
    need, fitting = asked
    _registry(monkeypatch, repo, f"npm install {fitting}", fitting)
    row = _row(repo, core)
    fitting_packages.choose([row], need)
    assert [one["name"] for one in row["packages"]] == [fitting, core]
    assert row["packages"][0]["confirmed_by"] == "readme"


def test_a_package_that_the_repository_does_not_name_is_not_taken(monkeypatch):
    _registry(monkeypatch, "o/carousel", "npm install carousel", "carousel-react")
    row = _row("o/carousel", "carousel")
    fitting_packages.choose([row], "carousel for React")
    assert [one["name"] for one in row["packages"]] == ["carousel"]


def test_a_package_that_already_fits_stays(monkeypatch):
    monkeypatch.setattr(package_claims, "sibling", lambda *_: pytest.fail("asked"))
    fitting_packages.choose([_row("o/react-slick", "react-slick")], "carousel for React")


def test_a_part_left_behind_gives_way_to_the_new_package_with_its_use(monkeypatch):
    _registry(monkeypatch, "o/kit", "npm install @kit/react", "@kit/react")
    row = _row("o/kit", "@kit/core")
    row["packages"][0]["outdated"] = "2024-12-05"
    fitting_packages.choose([row], "drag and drop for React")
    assert row["packages"][0]["name"] == "@kit/react"
    assert (row["monthly_downloads"], row["downloads_of"]) == (7, "@kit/react")


def test_without_a_need_the_adapters_are_listed_behind_the_core(monkeypatch):
    readme = "npm install @tanstack/react-query or @tanstack/vue-query"
    _registry(monkeypatch, "o/query", readme, "@tanstack/react-query", "@tanstack/vue-query")
    row = _row("o/query", "@tanstack/query-core")
    row["packages"][0]["one_of_several"] = True
    fitting_packages.add_adapters(row)
    names = [one["name"] for one in row["packages"]]
    assert names == ["@tanstack/query-core", "@tanstack/react-query", "@tanstack/vue-query"]
    assert all(one["one_of_several"] for one in row["packages"])
