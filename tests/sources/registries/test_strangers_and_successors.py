"""A package that only shares the name says nothing about the project; one that moved on does."""

import json

import pytest

from builtalready.sources.registries import deps_dev, package_claims
from tests.factories import candidate


def _record(repo, published="2025-08-03", first="2013-01-20"):
    related = [{"projectKey": {"id": f"github.com/{repo}"}}] if repo else []
    return {"relatedProjects": related, "publishedAt": published, "firstPublishedAt": first}


@pytest.mark.parametrize(("created", "older"), [("2020-12-16", True), ("2013-06-01", False)])
def test_a_package_from_before_the_repository_is_a_strangers(created, older):
    row = candidate("openai/CLIP", created=created)
    assert package_claims.is_older(row, _record("")) is older


@pytest.mark.parametrize(
    ("before", "expected"),
    [("rholder/retrying", "groodt/retrying (pypi: retrying)"), ("other/retrying", "")],
)
def test_a_package_that_went_on_elsewhere_must_once_have_come_from_here(
    monkeypatch, before, expected
):
    row = candidate("rholder/retrying", language="Python", last_push="2021-08-15")
    monkeypatch.setattr(deps_dev, "latest", lambda *_: _record("groodt/retrying"))
    monkeypatch.setattr(deps_dev, "earlier", lambda *_: iter([_record(before)]))
    assert package_claims.continued_at(row, package_claims.Reads()) == expected


def test_only_direct_dependencies_count(monkeypatch):
    kinds = ("SELF", "DIRECT", "INDIRECT")
    graph = {"nodes": [{"relation": kind, "versionKey": {"name": kind}} for kind in kinds]}
    monkeypatch.setattr(deps_dev, "latest", lambda *_: {"versionKey": {"version": "1.0"}})
    monkeypatch.setattr(deps_dev.remote_search, "read_https", lambda _: json.dumps(graph))
    assert deps_dev.direct_dependencies("npm", "a") == ["DIRECT"]
    assert deps_dev.direct_dependencies("rubygems", "a") is None
