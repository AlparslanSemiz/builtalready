"""The last step: a row that moves up gets the live read and the facts that the rows there had
already."""

from builtalready.infra import disk_cache
from builtalready.search import last_order
from builtalready.sources import enrich
from builtalready.sources.github import github_batch
from tests import factories
from tests.fake_gh import fake_gh


def _row(name, stars):
    return {
        "name": name,
        "url": f"https://github.com/{name}",
        "stars": stars,
        "match": "yes",
        "sources": [],
    }


def test_a_row_that_the_little_used_ones_let_up_gets_its_scorecard_and_packages(monkeypatch):
    asked: dict[str, list[str]] = {}

    def score_all(rows, *_a):
        asked["scorecard"] = [row["name"] for row in rows]

    def add(rows, _unavailable):
        asked["packages"] = [row["name"] for row in rows]

    monkeypatch.setattr(last_order.deps_dev, "score_all", score_all)
    monkeypatch.setattr(last_order.package_names, "add", add)
    monkeypatch.setattr(last_order.enrich, "was_read", lambda _name: True)
    little_used = [_row(f"o/small{i}", 1) for i in range(40)]
    result = {"candidates": [*little_used, _row("o/popular", 9000)], "unavailable": {}}
    last_order.apply(result, depsdev=True)
    assert result["candidates"][0]["name"] == "o/popular"
    assert asked == {"scorecard": ["o/popular"], "packages": ["o/popular"]}
    asked.clear()
    last_order.apply({"candidates": [*little_used, _row("o/popular", 9000)]}, depsdev=False)
    assert asked == {}


def test_a_row_the_last_order_moves_up_from_beyond_the_live_read_is_read_then(
    tmp_path, monkeypatch
):
    """Read only that row, in one request; one that GitHub has not leaves the first ten."""
    monkeypatch.setitem(github_batch.PERSISTENT, "dir", tmp_path)
    call = []
    fake_gh(monkeypatch, {"o/gone": None}, call, {"o/gone": ("NOT_FOUND",)})
    rows = [
        factories.candidate(f"o/r{i}", sources=["hn"], stars=5, match="yes")
        for i in range(enrich.REFRESHED)
    ]
    result = {
        "candidates": [
            *rows,
            factories.candidate("o/gone", sources=["catalog"], stars=300, match="yes"),
        ]
    }
    with disk_cache.run_scope():
        last_order.apply(result, depsdev=False)
    assert len(call) == 1 and '"r0"' not in call[0] and '"gone"' in call[0]
    assert [c["name"] for c in result["candidates"]] == [c["name"] for c in rows]
    assert result["not_found"] == ["o/gone"]


def test_a_joined_formula_does_not_make_the_same_rows_be_asked_again(monkeypatch):
    asked, joins = [], []

    def one_row(rows, _built):
        joins.append(len(rows))
        return rows[:-1] if len(joins) == 1 else rows

    monkeypatch.setattr(last_order.brew_search, "one_row", one_row)
    monkeypatch.setattr(last_order.enrich, "was_read", lambda _name: True)
    monkeypatch.setattr(last_order.deps_dev, "score_all", lambda *_: None)
    monkeypatch.setattr(
        last_order.package_names, "add", lambda rows, _: asked.extend(row["name"] for row in rows)
    )
    rows = [*(_row(f"o/small{i}", 1) for i in range(60)), _row("o/popular", 9000)]
    last_order.apply({"candidates": rows, "unavailable": {}}, depsdev=True)
    assert len(joins) == 2 and asked == ["o/popular"]


def test_a_row_whose_live_stars_are_few_goes_behind_the_used_ones(monkeypatch):
    """The catalog said 300 stars; read live there are 3."""

    def refresh(result, names, first):
        for row in result["candidates"]:
            if row["name"] in names:
                row["stars"] = 3

    monkeypatch.setattr(last_order.enrich, "refresh", refresh)
    monkeypatch.setattr(last_order.enrich, "was_read", lambda name: name != "o/stale")
    small = [_row(f"o/small{i}", 5) for i in range(30)]
    result = {"candidates": [*small, _row("o/stale", 300), _row("o/used", 9000)]}
    last_order.apply(result, depsdev=False)
    assert result["candidates"][0]["name"] == "o/used"
