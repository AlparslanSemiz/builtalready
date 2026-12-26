"""Several sources count the use of a tool; what one of them knows must not get lost."""

import json

import pytest

from builtalready.core.failures import Side
from builtalready.core.texts import package_records
from builtalready.core.view import json_view, render
from builtalready.infra.net import Unavailable
from builtalready.sources import remote_search
from builtalready.sources.registries import ecosystems
from tests.factories import result

FOUND = {
    "package": {"name": "a", "links": {"repository": "https://github.com/o/a"}},
    "downloads": {"monthly": 20_000},
}


def _npm_row():
    row = package_records.npm_candidate(FOUND, lambda _address: "o/a")
    row["stars"], row["language"] = 100, "JavaScript"
    return row


def test_downloads_from_the_search_of_a_registry_are_shown():
    row = _npm_row()
    assert render.metric(row, "usage") == "20,000/month · ? dependents"
    shown = json_view.build(result(row))["candidates"][0]
    assert shown["usage"] == "20,000/month · ? dependents" and shown["monthly_downloads"] == 20_000


def test_a_record_without_downloads_does_not_take_away_known_ones(monkeypatch):
    record = {"name": "a", "dependent_repos_count": 7, "downloads": None}
    monkeypatch.setattr(remote_search, "fetch", lambda _address: json.dumps([record]))
    row = _npm_row() | {"awesome": 1}
    ecosystems.add_package_facts([row], unavailable := {})
    assert not unavailable
    assert render.metric(row, "usage") == "20,000/month · 7 dependents"


def test_the_list_count_stays_when_the_package_cannot_be_read(monkeypatch):
    def fetch(address):
        if "packages.ecosyste.ms" in address:
            raise Unavailable("HTTP Error 500")
        return json.dumps({"categories": ["a", "b"]})

    monkeypatch.setattr(remote_search, "fetch", fetch)
    row = _npm_row()
    ecosystems.add_package_facts([row], unavailable := {})
    assert row["awesome"] == 2 and list(unavailable) == [Side("ecosyste.ms", row["name"])]
    assert row["usage_unread"]
    monkeypatch.setattr(remote_search, "fetch", lambda _address: "[]")
    ecosystems.add_package_facts([row], {})  # asked again: there is no package
    assert not row["usage_unread"]


@pytest.mark.parametrize(
    ("language", "measure"),
    [("Go", "dependent_repos_count"), ("Java", "dependent_repos_count"), ("Python", "downloads")],
)
def test_the_most_used_package_is_asked_for_by_a_count_that_the_registry_has(
    monkeypatch, language, measure
):
    """Go and Maven publish no downloads: sorted by them, bbolt showed `…/internal/common` with 0
    dependents instead of 124,846."""
    asked = []
    monkeypatch.setattr(remote_search, "fetch", lambda address: asked.append(address) or "[]")
    ecosystems.add_package_facts([_npm_row() | {"language": language, "awesome": 1}], {})
    assert [f"&sort={measure}&" in address for address in asked] == [True]
