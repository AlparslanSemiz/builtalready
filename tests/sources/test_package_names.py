"""The package of a candidate: the repository names it, the registry confirms it (no network)."""

import json
from datetime import date

import pytest

from builtalready.core import packages, verdict
from builtalready.infra.net import Http, Unavailable
from builtalready.sources import github_batch, homebrew, package_names, remote_search

DEPS = "https://api.deps.dev/v3/systems"


def _candidate(**extra):
    return {"name": "o/a", "stars": 900, "last_release": "?", "license": "MIT"} | extra


def _registry(origins, kind="UNVERIFIED_METADATA", advisories=()):
    """deps.dev answers for packages: {"npm/a": "o/a"} (version 1.0.0 of each)."""
    pages = {}
    for key, repo in origins.items():
        system, name = key.split("/", 1)
        base = f"{DEPS}/{system}/packages/{name.replace('@', '%40').replace('/', '%2F')}"
        version = {"versionKey": {"version": "1.0.0"}, "isDefault": True}
        pages[base] = {"versions": [version]}
        pages[f"{base}/versions/1.0.0"] = {
            "publishedAt": "2026-12-01T10:00:00Z",
            "advisoryKeys": [{"id": entry} for entry in advisories],
            "relatedProjects": [
                {"projectKey": {"id": f"github.com/{repo}"}, "relationProvenance": kind}
            ],
        }
    return pages


@pytest.fixture
def world(monkeypatch):
    """`world(manifests, readme, pages)`: what GitHub and the registries answer."""

    def install(manifests, readme, pages, brew=()):
        def read(url):
            if url not in pages:
                raise Unavailable("404", None, Http(404))
            return json.dumps(pages[url])

        monkeypatch.setattr(remote_search, "read_https", read)
        monkeypatch.setattr(remote_search, "read_github", lambda *_, **__: readme)
        monkeypatch.setattr(github_batch, "read_files", lambda *_: {"o/a": manifests})
        monkeypatch.setattr(homebrew, "brew_index", lambda: (list(brew), None))

    return install


def _run(candidate):
    notes: dict[str, str] = {}
    package_names.add([candidate], notes)
    return candidate.get("packages"), notes


def test_the_repository_names_the_package_not_the_most_downloaded_part(world):
    world({}, "pip install tool", _registry({"pypi/tool": "o/a", "cargo/tool_part": "o/a"}))
    one = _candidate(package=("tool_part", "1.0.0"), ecosystem="cargo")
    assert _run(one) == ([{"manager": "pypi", "name": "tool", "confirmed_by": "readme"}], {})
    assert one["last_release"] == "2026-12-01"


def test_a_package_in_the_readme_that_belongs_to_another_repository_is_not_the_tool(world):
    world({}, "npm install react @o/a", _registry({"npm/react": "f/react", "npm/@o/a": "o/a"}))
    assert _run(_candidate())[0] == [{"manager": "npm", "name": "@o/a", "confirmed_by": "readme"}]


def test_a_package_that_only_claims_the_repository_stays_unconfirmed(world):
    world({}, "Build it from source.", _registry({"npm/a": "o/a"}))
    one = _candidate(package=("a", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": None}]


def test_a_signed_origin_confirms_a_package_the_repository_does_not_name(world):
    world({}, "", _registry({"npm/a": "o/a"}, "SLSA_ATTESTATION"))
    one = _candidate(package=("a", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "a", "confirmed_by": "attestation"}]


def test_the_package_with_the_name_of_the_repository_goes_before_its_most_downloaded_part(world):
    world(
        {},
        "",
        _registry({"npm/next": "o/next.js", "npm/@next/env": "o/next.js"}, "SLSA_ATTESTATION"),
    )
    one = _candidate(name="o/next.js", package=("@next/env", "1.0.0"), ecosystem="npm")
    assert _run(one)[0] == [{"manager": "npm", "name": "next", "confirmed_by": "attestation"}]


def test_the_newest_stable_version_is_read_when_the_default_is_a_preview(world):
    pages = _registry({"pypi/a": "o/a"})
    base = f"{DEPS}/pypi/packages/a"
    pages[base]["versions"] = [
        {"versionKey": {"version": "0.9"}, "publishedAt": "2025-01-01"},
        {"versionKey": {"version": "1.0.0"}, "publishedAt": "2026-01-01"},
        {"versionKey": {"version": "2.0.0.dev6"}, "publishedAt": "2026-06-01", "isDefault": True},
    ]
    world({"pyproject.toml": '[project]\nname = "a"'}, "", pages)
    assert _run(_candidate())[0] == [{"manager": "pypi", "name": "a", "confirmed_by": "manifest"}]


def test_homebrew_gives_its_most_installed_formula(world):
    brew = [["a", "", "O/A", 9, "formula"], ["a@1", "", "o/a", 1, "formula"]]
    world({}, "", {}, brew)
    assert _run(_candidate())[0] == [{"manager": "brew", "name": "a", "confirmed_by": "homebrew"}]


def test_missing_downloads_come_from_the_registry_itself(world):
    npm = package_names.DOWNLOADS["npm"][0].format("a")
    world(
        {"package.json": '{"name": "a"}'},
        "",
        _registry({"npm/a": "o/a"}) | {npm: {"downloads": 5000}},
    )
    one = _candidate(dependents=7)
    _run(one)
    assert (one["monthly_downloads"], one["usage"]) == (5000, "5,000/month · 7 dependents")


def test_a_failing_registry_is_a_note_not_an_error(world, monkeypatch):
    world({"package.json": '{"name": "a"}'}, "", {})

    def down(_url):
        raise Unavailable("HTTP 503", None, Http(503))

    monkeypatch.setattr(remote_search, "read_https", down)
    assert _run(_candidate()) == (None, {"packages/o/a": "HTTP 503"})


def test_known_vulnerabilities_of_the_confirmed_package_are_a_risk_and_a_quality_note(world):
    world({"package.json": '{"name": "a"}'}, "", _registry({"npm/a": "o/a"}, advisories=["GHSA-1"]))
    one = _candidate()
    _run(one)
    assert one["advisories"] == ["GHSA-1"]
    assert packages.advisory_note(one) == ["1 known vulnerability in the latest release"]
    assert packages.advisory_note(_candidate()) == []
    risks = verdict.risks(one, date(2026, 12, 17), "Needs care. It requires Redis.")
    assert risks == ["1 known vulnerability in the latest release", "needs Redis"]
