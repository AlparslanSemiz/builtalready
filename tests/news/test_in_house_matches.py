"""Which in-house parts a new repository is reported for."""

from builtalready.news import rules

DICTIONARY = {"filler": [], "languages": {}, "synonyms": {}}


def _repository(name: str, description: str):
    return rules.candidate({"nameWithOwner": name, "description": description})


def _parts(*in_house):
    found = [_repository("a/logcut", "fast log parser and viewer")]
    return [hit["in_house"] for hit in rules.relevant_to(found, in_house, DICTIONARY)]


def test_a_repository_that_fits_two_parts_is_reported_for_both():
    parser = {"name": "our-parser", "queries": ["log parser"]}
    viewer = {"name": "our-viewer", "queries": ["log viewer"]}
    assert _parts(parser, viewer) == ["our-parser", "our-viewer"]


def test_two_queries_of_one_part_report_a_repository_once():
    assert _parts({"name": "ours", "queries": ["log parser", "log viewer"]}) == ["ours"]
