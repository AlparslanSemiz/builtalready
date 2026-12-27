"""The packages in the list for a terminal."""

from builtalready.core.candidate_rows import empty_candidate
from builtalready.core.view import terminal

PLAIN = terminal.Screen(100)


def test_the_first_candidates_show_their_package_and_the_later_ones_are_short():
    candidates = [
        empty_candidate(f"o/a{i}", f"https://github.com/o/a{i}")
        | {"packages": [{"manager": "npm", "name": f"pkg-{i}", "confirmed_by": "manifest"}]}
        for i in range(10)
    ]
    result = {"query": "x", "registry_matches": [], "candidates": candidates}
    result |= {"sources_checked": [], "unavailable": {}, "neighbors": [], "model": ""}
    text = terminal.view(result, [], PLAIN)
    assert [i for i in range(10) if f"pkg-{i} (npm, its own manifest)" in text] == [
        *range(terminal.IN_FULL)
    ]
    everything = terminal.view(result | {"candidates": candidates * 2}, [], PLAIN, everything=True)
    assert "pkg-9 (npm" in everything
