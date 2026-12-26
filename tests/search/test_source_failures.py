"""One source that fails alone: it is named as unavailable, and what the others found stays."""

import pytest

from builtalready.core.failures import source_of
from builtalready.search import pipeline
from tests.fake_web import FOUND, NEED

FAILING = {  # source: a piece of the only addresses it reads
    "github-search": "/search/repositories",
    "hn": "hn.algolia.com",
    "npm": "registry.npmjs.org/-/v1/search",
    "crates.io": "crates.io/api/",
    "homebrew": "formulae.brew.sh",
    "awesome": "/repos/example/awesome/readme",
}


@pytest.mark.usefixtures("fixed_sources")
@pytest.mark.parametrize("source", FAILING)
def test_a_source_that_fails_alone_takes_only_its_own_candidates(web, source):
    web.down = (FAILING[source],)
    result = pipeline.scan(NEED)
    failed = [source_of(failure) for failure in result["unavailable"]]
    assert failed == [source]
    assert source not in result["sources_checked"]
    names = {candidate["name"] for candidate in result["candidates"]}
    assert names == set(FOUND.values()) - {FOUND[source]}
    assert result["incomplete"] is (source == "github-search")


@pytest.mark.usefixtures("fixed_sources")
@pytest.mark.parametrize(
    ("down", "note"),
    [("packages.ecosyste.ms", "ecosyste.ms"), ("api.deps.dev", "deps.dev")],
)
def test_a_failing_fact_service_keeps_every_candidate_and_leaves_a_note(web, down, note):
    web.down = (down,)
    result = pipeline.scan(NEED)
    assert {candidate["name"] for candidate in result["candidates"]} == set(FOUND.values())
    assert note in map(source_of, result["unavailable"]), result["unavailable"]
    assert not result["incomplete"]
