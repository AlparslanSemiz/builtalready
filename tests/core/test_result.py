"""What several queries of one search leave in the shared result."""

from typing import Any

from builtalready.core.failures import Failures
from builtalready.core.result import incomplete_reasons, merge_notes
from tests import factories


def _found(unavailable: Failures, not_found: list[str]) -> Any:
    return {"candidates": [], "unavailable": unavailable, "not_found": not_found}


def test_the_first_note_of_a_source_wins_and_missing_repositories_add_up():
    result = _found({"hn": "HTTP 502"}, ["o/b"])
    merge_notes(result, [_found({"hn": "timeout", "npm": "timeout"}, ["o/a", "o/b"])])
    assert result["unavailable"] == {"hn": "HTTP 502", "npm": "timeout"}
    assert result["not_found"] == ["o/a", "o/b"]


def test_the_judge_gap_is_named_next_to_another_reason():
    found = factories.result(factories.candidate("o/a"), unavailable={"github-search": "502"})
    judge: Any = {"verdict": "use", "coverage": {"judged": 20, "pool": 25}}
    found["judge"] = judge
    assert incomplete_reasons(found) == ["github-search unavailable", "judge 20/25"]
