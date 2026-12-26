"""Small tool score: freshness is relative to the freeze date and gentle (no penalty up to one
year, half at three years, none without a date); quality comes only from the file's fields; an
archived candidate or one not pushed for 3+ years stays behind even with zero weights; stars only
break ties."""

from datetime import date

import pytest

from builtalready.core.selection import small_tool_score
from tests import factories

FROZEN = date(2026, 10, 22)


def _candidate(name, push="2026-09-01", **extra):
    """A candidate row; `extra`: stars, archived, license, topics, description."""
    description = extra.get("description", "split pdf pages fast")
    catalog = {
        "last_push": push,
        "stars": extra.get("stars", 60),
        "archived": extra.get("archived", False),
        "license": extra.get("license", "MIT"),
    }
    topics = list(extra.get("topics", ("pdf",)))
    return {
        "name": name,
        "text": f"{name} {description}",
        "description": description,
        "topics": topics,
        "catalog": catalog,
    }


def test_freshness_is_gentle_and_relative_to_the_freeze_date():
    freshness = small_tool_score.freshness
    # over a year old today, but not at the freeze date
    assert freshness(_candidate("a", "2025-11-01"), FROZEN) == 1.0
    assert round(freshness(_candidate("a", "2024-10-22"), FROZEN), 2) == 0.75
    # not dropped, only behind
    assert freshness(_candidate("a", "2019-01-01"), FROZEN) == small_tool_score.OLD
    assert freshness(_candidate("a", "?"), FROZEN) == 1.0  # no date: no made-up penalty


def test_quality_uses_only_the_file_fields():
    assert small_tool_score.quality(_candidate("a")) == 1.0
    missing = _candidate("a", license="none", topics=(), description="x", archived=True)
    assert small_tool_score.quality(missing) == 0.0
    assert small_tool_score.quality(_candidate("a", license="none")) == 0.75


def test_archived_and_old_stay_behind_even_with_zero_weights(monkeypatch):
    monkeypatch.setattr(small_tool_score, "WEIGHT", {"rank": 0.5, "quality": 0.0, "freshness": 0.0})
    groups = [{"pdf"}]
    candidates = [
        _candidate("old", "2020-01-01"),
        _candidate("archived", archived=True),
        _candidate("good"),
    ]
    ranked = small_tool_score.rank_all(candidates, groups, FROZEN)
    assert [a["name"] for a in ranked] == ["good", "old", "archived"]


def test_stars_only_break_ties_quality_and_freshness_win(monkeypatch):
    groups = [{"pdf"}]
    stale = _candidate("stale", "2022-06-01", stars=9000, license="none", topics=())
    fresh = _candidate("fresh", stars=10)
    ranked = small_tool_score.rank_all([stale, fresh], groups, FROZEN)
    assert [a["name"] for a in ranked] == ["fresh", "stale"]
    equal = [_candidate("few", stars=10), _candidate("many", stars=500)]
    monkeypatch.setitem(small_tool_score.WEIGHT, "rank", 0.0)  # without rank, scores are equal
    assert small_tool_score.rank_all(equal, groups, FROZEN)[0]["name"] == "many"
    scores = [small_tool_score.score(a, 1, groups, FROZEN) for a in equal]
    assert scores[0] == scores[1]  # stars are not part of the score


@pytest.mark.parametrize(("description", "share"), [("split pdf pages", 0.5), ("split pdf", 0.25)])
def test_a_description_counts_from_three_words_on(description, share):
    assert small_tool_score.quality(factories.candidate(description=description)) == share
