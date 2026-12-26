"""What a new source needs besides its entry in `data/sources.toml` (docs/architecture.md)."""

import tomllib
from pathlib import Path

import pytest

from builtalready.infra.net import Unavailable
from builtalready.search import one_query
from tests.conftest import SOURCES
from tests.fake_web import FOUND
from tests.search.test_source_failures import FAILING

ROOT = Path(__file__).parents[2]
GENERAL = {
    source["scanner"]
    for source in tomllib.loads(
        (ROOT / "src/builtalready/data/sources.toml").read_text(encoding="utf-8")
    )["sources"]
    if source["area"] == "general"
}
GETS_THE_QUERY = {  # scanner: the name in the privacy texts
    "github-search": "GitHub",
    "hn": "Hacker News",
    "npm": "npm",
    "crates": "crates.io",
}
WITHOUT_THE_QUERY = {
    "brew": "a downloaded index is searched here",
    "catalog": "a local file",
    "awesome": "whole lists are read and searched here",
    "ecosystems": "gets names of candidates",
    "depsdev": "gets names of candidates",
}


def test_every_scanner_is_tried_in_the_tests():
    """It stands in the small test list, finds a tool, and is made to fail by itself."""
    tried = {source["scanner"]: source["name"] for source in SOURCES["sources"][: len(GENERAL)]}
    assert set(tried) == GENERAL
    searched = {tried[kind] for kind in GENERAL - {"catalog", "ecosystems", "depsdev"}}
    assert set(FOUND) == searched and set(FAILING) == searched


def test_the_privacy_texts_name_everybody_who_gets_the_query():
    assert set(GETS_THE_QUERY) | set(WITHOUT_THE_QUERY) == GENERAL
    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8").splitlines()
    row = next(line for line in security if "the query or search terms made from it" in line)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    sentence = readme.split("Your query goes to ")[1].split("if you use a model")[0]
    assert not [name for name in GETS_THE_QUERY.values() if name not in row.split("|")[1]]
    assert not [name for name in GETS_THE_QUERY.values() if name not in sentence]


def test_a_scanner_without_code_is_named():
    source = {"name": "x", "scanner": "x-search", "url": "https://x.example"}
    with pytest.raises(Unavailable, match="unknown scanner: x-search"):
        one_query.search_source(source, "a need", {})
