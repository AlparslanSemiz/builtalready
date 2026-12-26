"""One failed read of the package step hides nothing that another read has proven (no network)."""

import json

import pytest

from builtalready.core.failures import Failures, Side
from builtalready.infra.net import Http, Unavailable
from builtalready.sources import remote_search
from builtalready.sources.github import github_batch, github_files
from builtalready.sources.registries import deps_dev, homebrew, package_names

DOWN = Unavailable("HTTP 503", None, Http(503))
MISSING = Unavailable("404", None, Http(404))


def _record(repo: str, kind: str = "UNVERIFIED_METADATA") -> dict:
    related = {"projectKey": {"id": f"github.com/{repo}"}, "relationProvenance": kind}
    return {"publishedAt": "2026-12-01T10:00:00Z", "relatedProjects": [related]}


@pytest.fixture
def packages(monkeypatch):
    """`packages(manifests, records, github)`: the packages and notes of `o/a`. An answer that is
    an exception is raised; one that is missing is a 404."""

    def answer(answers, key):
        found = answers.get(key, MISSING)
        if isinstance(found, Exception):
            raise found
        return found

    def run(manifests, records, github):
        monkeypatch.setattr(github_files, "read_files", lambda *_: {"o/a": manifests})
        monkeypatch.setattr(github_batch, "prefetch_readmes", lambda _: None)
        monkeypatch.setattr(homebrew, "brew_index", lambda: ([], None))
        monkeypatch.setattr(remote_search, "read_https", lambda url: answer({}, url))
        monkeypatch.setattr(remote_search, "read_github", lambda path, **_: answer(github, path))

        def latest(system, name):
            try:
                return answer(records, f"{system}/{name}")
            except Unavailable as error:
                if error is MISSING:
                    return {}
                raise

        monkeypatch.setattr(deps_dev, "latest", latest)
        row = {"name": "o/a", "stars": 900, "license": "MIT", "language": "TypeScript"}
        notes: Failures = {}
        package_names.add([row], notes)
        names = [package["name"] for package in row.get("packages", [])]
        return names, notes.get(Side("packages", "o/a"), "")

    return run


MANIFEST = {"package.json": json.dumps({"name": "a"})}


def test_a_readme_that_cannot_be_read_does_not_hide_the_package_of_the_manifest(packages):
    assert packages(MANIFEST, {"npm/a": _record("o/a")}, {"repos/o/a/readme": DOWN}) == (
        ["a"],
        "HTTP 503",
    )


@pytest.mark.parametrize("broken", [DOWN, KeyError("versions")])
def test_an_unread_guess_does_not_hide_the_signed_package(packages, broken):
    signed = _record("o/a", "SLSA_ATTESTATION")
    others = {f"npm/{name}": broken for name in ("o", "@o/a", "a-js")}
    names, note = packages({}, {"npm/a": signed} | others, {"repos/o/a/readme": ""})
    assert names == ["a"] and note


def test_an_old_name_that_cannot_be_followed_is_a_note_not_a_no(packages):
    records, readme = {"npm/a": _record("o/before")}, {"repos/o/a/readme": ""}
    redirect = {"repos/o/before": json.dumps({"full_name": "o/a"})}
    assert packages(MANIFEST, records, readme | redirect) == (["a"], "")
    assert packages(MANIFEST, records, readme | {"repos/o/before": DOWN}) == ([], "HTTP 503")
    assert packages(MANIFEST, records, readme) == ([], "")  # no such repository: a real no
