"""The last order of a quick search: little-used repositories last inside `yes` and `part`."""

import pytest

from builtalready.core import use_order


def _row(name, match, stars, **facts):
    return {"name": name, "match": match, "stars": stars, **facts}


def _names(rows):
    return [row["name"] for row in use_order.little_used_last(rows)]


def test_little_used_rows_go_last_inside_yes_and_inside_part_and_yes_stays_before_part():
    rows = [
        _row("small-yes", "yes", 3),
        _row("old-yes", "yes", 5000, archived=True),  # neglected but used: before the small one
        _row("small-part", "part", 0),
        _row("big-part", "part", 900),
    ]
    assert _names(rows) == ["old-yes", "small-yes", "big-part", "small-part"]
    assert _names([_row("small-yes", "yes", 3), _row("big-part", "part", 900)]) == [
        "small-yes",
        "big-part",
    ]


@pytest.mark.parametrize("stars", ["?", None, use_order.STARS])
def test_unknown_or_enough_stars_are_no_penalty(stars):
    rows = [_row("first", "yes", stars), _row("used", "yes", 4000)]
    assert _names(rows) == ["first", "used"]


@pytest.mark.parametrize(
    "facts",
    [
        {"monthly_downloads": use_order.DOWNLOADS},
        {"monthly_downloads": use_order.CRATE_DOWNLOADS, "ecosystem": "cargo"},
        {"dependents": 1},
        {"awesome": 1},
        {"listed_in": 1},
        {"brew_installs": 12},
        {"packaged_in": ["brew formula"]},
        {"recipes": ["tldr"]},
    ],
)
def test_each_sign_of_use_keeps_a_row_in_place(facts):
    rows = [_row("small", "yes", 3, **facts), _row("used", "yes", 4000)]
    assert _names(rows) == ["small", "used"]


@pytest.mark.parametrize(
    "facts",
    [
        {"monthly_downloads": use_order.DOWNLOADS - 1},
        {"monthly_downloads": use_order.CRATE_DOWNLOADS, "ecosystem": "npm"},
    ],
)
def test_downloads_under_the_floor_of_their_registry_are_no_sign(facts):
    rows = [_row("small", "yes", 3, **facts), _row("used", "yes", 4000)]
    assert _names(rows) == ["used", "small"]


def test_rows_after_the_leading_helpful_ones_are_untouched():
    rows = [
        _row("small", "yes", 3),
        _row("used", "yes", 4000),
        {"name": "unasked", "stars": 900},
        _row("dead-small", "yes", 2),  # moved down after the check (dead): stays there
        _row("dead-used", "yes", 4000),
    ]
    assert _names(rows) == ["used", "small", "unasked", "dead-small", "dead-used"]
