"""Table, list, JSON and exit code must say the same about an incomplete result."""

from builtalready.core import result


def test_the_reasons_stored_by_the_search_stay_when_rows_are_filtered_later():
    found = result.Result(
        query="q",
        registry_matches=[],
        sources_checked=[],
        candidates=[],
        unavailable={"hn": "HTTP 503"},
        not_applicable={},
        model="",
    )
    assert result.reasons_of(found) == ["hn unavailable"]  # nothing stored yet: judged now
    found["incomplete_reasons"] = []
    assert result.reasons_of(found) == []
