"""The last step: a row that moves up gets the facts that the rows there had already."""

from builtalready.search import last_order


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
