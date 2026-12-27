"""The page of the documentation folder that names a condition."""

import json

import pytest

from builtalready.infra.net import Unavailable
from builtalready.sources import documentation_search, remote_search


@pytest.mark.parametrize(
    ("condition", "names"),
    [
        ("supports OIDC login", ["OIDC"]),
        ("Works with PostgreSQL", ["PostgreSQL"]),
        ("stores files in S3", ["S3"]),
        ("sends alerts to Matrix", ["Matrix"]),
        ("Imports recipes from a web page", []),
    ],
)
def test_only_names_are_looked_up(condition, names):
    assert documentation_search.names_in(condition) == names


@pytest.fixture(name="github")
def _github(monkeypatch):
    asked = []

    def install(paths, error=None):
        def read(path, param=None, raw=False):
            asked.append(param["q"] if param else path)
            if error:
                raise error
            return "Only OIDC providers." if raw else json.dumps({"items": paths})

        monkeypatch.setattr(remote_search, "read_github", read)
        return asked

    return install


def test_the_current_page_of_the_documentation_is_added(github):
    paths = ["release-notes/v1.md", "docs/versioned_docs/v1/a.md", "AGENTS.md", "docs/docs/a b.md"]
    asked = github([{"path": path} for path in paths])
    texts = {"o/a": "Intro."}
    documentation_search.add(texts, {"o/a": "Has SSO."}, ["supports OIDC"])
    assert texts == {"o/a": "Intro.\n\nOnly OIDC providers."}
    assert asked == [
        f'repo:o/a "OIDC" {documentation_search.PAGES}',
        "repos/o/a/contents/docs/docs/a%20b.md",
    ]


def test_nothing_is_asked_when_the_readme_names_it_and_the_number_of_searches_is_limited(github):
    asked = github([])
    documentation_search.add({}, {"o/a": "With oidc."}, ["supports OIDC"])
    assert not asked
    documentation_search.add({}, {f"o/{number}": "" for number in range(20)}, ["supports OIDC"])
    assert len(asked) == documentation_search.SEARCHES


def test_no_answer_from_github_adds_nothing(github):
    github([], Unavailable("rate limit"))
    texts = {}
    documentation_search.add(texts, {"o/a": ""}, ["supports OIDC"])
    assert not texts
