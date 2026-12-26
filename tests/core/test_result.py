"""What several queries of one search leave in the shared result."""

from typing import Any

from builtalready.core.result import merge_notes


def _found(unavailable: dict[str, str], not_found: list[str]) -> Any:
    return {"candidates": [], "unavailable": unavailable, "not_found": not_found}


def test_the_first_note_of_a_source_wins_and_missing_repositories_add_up():
    result = _found({"hn": "HTTP 502"}, ["o/b"])
    merge_notes(result, [_found({"hn": "timeout", "npm": "timeout"}, ["o/a", "o/b"])])
    assert result["unavailable"] == {"hn": "HTTP 502", "npm": "timeout"}
    assert result["not_found"] == ["o/a", "o/b"]
