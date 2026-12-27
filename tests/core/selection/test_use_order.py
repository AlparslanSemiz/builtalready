"""The last order of a quick search: little-used repositories last inside `yes` and `part`."""

from datetime import date

import pytest

from builtalready.core.selection import use_order
from tests.factories import candidate

TODAY = date(2026, 12, 18)


def _row(name, match, stars, **facts):
    return {"name": name, "match": match, "stars": stars, **facts}


def _names(rows):
    return [row["name"] for row in use_order.little_used_last(rows, TODAY)]


def test_little_used_rows_go_last_inside_yes_and_inside_part_and_yes_stays_before_part():
    rows = [
        _row("small-yes", "yes", 3),
        _row("old-yes", "yes", 5000, last_push="2020-01-01"),  # neglected, used: before the small
        _row("small-part", "part", 0),
        _row("big-part", "part", 900),
    ]
    assert _names(rows) == ["old-yes", "small-yes", "big-part", "small-part"]
    assert _names([_row("small-yes", "yes", 3), _row("big-part", "part", 900)]) == [
        "small-yes",
        "big-part",
    ]


def test_a_well_known_tool_does_not_fall_behind_small_ones_after_the_first_three():
    small = [_row(f"small{number}", "yes", 70) for number in range(5)]
    known, part = _row("known", "yes", 36_000), _row("part", "part", 90_000)
    ordered = _names([*small, known, part])
    assert ordered == ["small0", "small1", "small2", "known", "small3", "small4", "part"]


def test_a_tool_of_another_language_goes_last_unless_its_registry_has_it():
    npm = [{"manager": "npm", "name": "backoff", "confirmed_by": "manifest"}]
    pypi = [{"manager": "pypi", "name": "polars", "confirmed_by": "manifest"}]
    rows = [
        _row("audio-editor", "part", 4000, language="C++"),
        _row("npm", "part", 4000, language="TypeScript", packages=npm),
        _row("polars", "part", 4000, language="Rust", packages=pypi),
        _row("unknown", "part", 4000, language=""),
        _row("own", "part", 4000, language="Python"),
        _row("other-yes", "yes", 4000, language="C++"),
    ]
    ordered = [r["name"] for r in use_order.little_used_last(rows, TODAY, "python")]
    assert ordered == ["other-yes", "polars", "unknown", "own", "audio-editor", "npm"]
    crate = _row("cronnext", "yes", 4000, language="", ecosystem="cargo")
    assert use_order.is_other_language(crate, "typescript")  # no repository says its language
    typed = [_row("ts", "yes", 4000, language="TypeScript"), _row("js", "yes", 900)]
    assert use_order.little_used_last(typed, TODAY, "javascript")[0]["name"] == "ts"
    assert _names(rows)[1:] == [row["name"] for row in rows[:-1]]  # no language in the need


@pytest.mark.parametrize("stars", ["?", None, use_order.STARS])
def test_unknown_or_enough_stars_are_no_penalty(stars):
    rows = [_row("first", "yes", stars), _row("used", "yes", 4000)]
    assert _names(rows) == ["first", "used"]


@pytest.mark.parametrize(
    "facts",
    [
        {"monthly_downloads": use_order.DOWNLOADS},
        {"monthly_downloads": use_order.CRATE_DOWNLOADS, "ecosystem": "cargo"},
        {"dependents": use_order.DEPENDENTS},
        {"awesome": 1},
        {"listed_in": 1},
        {"brew_installs": 12},
        {"packaged_in": ["brew formula"]},
        {"recipes": ["tldr"]},
        {"packages": [{"manager": "brew", "name": "tool", "confirmed_by": "homebrew"}]},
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
        {"dependents": use_order.DEPENDENTS - 1},  # seen first with 0 stars: its own packages
    ],
)
def test_downloads_and_dependents_under_their_floor_are_no_sign(facts):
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


def test_a_true_or_false_is_not_a_number():
    assert not use_order.is_little_used({"stars": False})
    assert use_order.is_little_used({"stars": 10, "dependents": True})


def test_a_dead_row_keeps_the_place_that_the_demotion_gave_it():
    live_yes = [_row(f"yes{n}", "yes", 500) for n in range(5)]
    parts = [_row(f"part{n}", "part", 500) for n in range(6)]
    archived = _row("archived-yes", "yes", 500, archived=True)
    rows = [*live_yes, *parts[:5], archived, parts[5]]  # as `ranking.demote_dead` left them
    assert _names(rows) == [row["name"] for row in rows]
    small = _row("small-yes", "yes", 3)
    rows = [small, *live_yes[1:], *parts[:5], archived, parts[5]]
    assert _names(rows)[4:6] == ["small-yes", "part0"] and _names(rows)[10] == "archived-yes"


def test_one_homebrew_install_is_already_a_sign_of_use():
    assert not use_order.is_little_used(_row("o/a", "yes", 3, brew_installs=1))
    assert use_order.is_little_used(_row("o/a", "yes", 3, brew_installs=0))


def test_a_small_repository_with_the_name_of_a_known_one_goes_after_the_others():
    rows = [
        _row("x/search", "yes", 421),
        _row("known/search", "yes", 60_000),
        _row("o/other", "yes", 500),
    ]
    assert _names(rows) == ["known/search", "o/other", "x/search"]


def test_a_package_with_a_million_downloads_passes_the_hardly_used_ones():
    rows = [candidate(f"o/a{i}", match="yes", stars=60) for i in range(5)]
    rows.append(candidate("o/known", match="yes", stars=900, monthly_downloads=2_500_000))
    names = [row["name"] for row in use_order.little_used_last(rows, date(2026, 12, 27))]
    assert names.index("o/known") == use_order.KEPT


def test_a_package_without_a_repository_and_without_use_is_little_used():
    row = candidate("@o/plugin", stars="?", package=("@o/plugin", "1.0"), monthly_downloads=40)
    assert use_order.is_little_used(row)
    assert not use_order.is_little_used(row | {"monthly_downloads": 90_000})
    assert not use_order.is_little_used(candidate("forge/tool", stars="?"))
