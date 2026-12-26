"""Several ranked lists become one by reciprocal rank fusion (pure)."""

from builtalready.core import candidate_rows
from builtalready.core.selection import ranking


def test_fuse_uses_rrf_k10_keeps_original_order_on_ties_and_marks_model_sources():
    a, b, c = ({"name": x, "sources": ["hn"]} for x in ("o/A", "o/b", "o/c"))
    extra = [{"name": "O/C", "sources": ["npm"]}, {"name": "o/d", "sources": ["npm"]}]
    rank = ranking.fuse([a, b, c], [extra], [{"name": "o/d", "sources": []}])
    # original has half a vote: d 1/12 + 1/11, c 0.5/13 + 1/11, A 0.5/11, b 0.5/12 (lower-cased)
    assert [x["name"] for x in rank] == ["o/d", "o/c", "o/A", "o/b"]
    assert c["sources"] == ["hn", "model-query"] and a["sources"] == ["hn"]
    assert rank[0] is extra[1] and extra[1]["sources"] == ["npm", "model-query", "model-name"]
    assert ranking.fuse([b, a], [], []) == [b, a]  # no model share: same order
    filler = [{"name": f"d/{i}", "sources": []} for i in range(11)]
    y = {"name": "o/y", "sources": []}
    rank = ranking.fuse([], [[a, *filler, y], [*filler[::-1], y]], [])
    # k = 10: a single 1st (1/11) beats a 13th and a 12th (1/23 + 1/22); with k = 60 it would not
    assert rank.index(a) < rank.index(y)
    rank = ranking.fuse([a, *filler, y], [[*filler[::-1], y]], [])
    assert rank.index(y) < rank.index(
        a
    )  # the original's 1st has half a vote: 0.5/11 < 0.5/23 + 1/22


def test_rrf_order_of_name_lists_and_fuse_merges_recipes_without_changing_order():
    assert ranking.rrf_order([["a", "b", "c"], ["c", "d"], ["c"]]) == ["c", "a", "b", "d"]
    assert ranking.rrf_order([["x", "y"], ["y", "x"]]) == ["x", "y"]  # ties: first seen
    assert ranking.rrf_order([["x", "y"], ["y", "x"]], [0.5]) == ["y", "x"]  # half a vote
    original = [
        {"name": "o/a", "sources": []},
        {"name": "o/b", "sources": [], "recipes": ["debian"]},
    ]
    lower = [
        {"name": "O/B", "sources": [], "recipes": ["awesome", "debian"]},
        {"name": "o/a", "sources": []},
    ]
    rank = ranking.fuse(original, [lower], [])
    # half vote: b 0.5/12 + 1/11 > a 0.5/11 + 1/12; the row comes from the first (original) list
    assert [x["name"] for x in rank] == ["o/b", "o/a"] and rank[0] is original[1]
    assert rank[0]["recipes"] == ["debian", "awesome"] and "recipes" not in rank[1]


def test_fuse_fills_question_mark_cells_from_later_lists_without_changing_order():
    """The candidate comes first from the original list (from brew, no metrics) and the name
    guess comes filled from the catalog; the table shows the known value, not '?'. The order comes
    from RRF only."""
    brew = candidate_rows.empty_candidate("o/a", "https://github.com/o/a") | {
        "stars": "?",
        "license": "?",
    }
    catalog = candidate_rows.empty_candidate("o/a", "https://github.com/o/a") | {
        "stars": 900,
        "license": "MIT",
    }
    catalog |= {"description": "JSON Schema CLI", "last_push": None}
    other = [
        candidate_rows.empty_candidate(f"o/b{i}", f"https://github.com/o/b{i}") for i in range(2)
    ]
    original = [other[0], brew, other[1]]
    result = ranking.fuse(original, [[other[1]]], [catalog])
    rank = ranking.rrf_order(
        [["o/b0", "o/a", "o/b1"], ["o/b1"], ["o/a"]], [ranking.ORIGINAL_WEIGHT]
    )
    assert [a["name"] for a in result] == rank
    filled = next(a for a in result if a["name"] == "o/a")
    assert filled is brew and (filled["stars"], filled["license"]) == (900, "MIT")
    assert filled["description"] == "JSON Schema CLI" and filled["last_push"] == "?"
