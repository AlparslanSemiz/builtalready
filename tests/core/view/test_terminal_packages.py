"""The packages in the list for a terminal."""

from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.view import terminal


def test_every_listed_candidate_shows_the_package_that_was_read_for_it():
    candidates = [
        empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}")
        | {"packages": [{"manager": "npm", "name": f"pkg-{i}", "confirmed_by": "manifest"}]}
        for i in range(10)
    ]
    result = {"query": "x", "registry_matches": [], "candidates": candidates}
    result |= {"sources_checked": [], "unavailable": {}, "neighbors": [], "model": ""}
    text = terminal.view(result, [], terminal.Screen(100))
    assert [i for i in range(10) if f"pkg-{i} (npm, its own manifest)" in text] == [*range(10)]
