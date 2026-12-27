"""Tools that name what the need excludes: a warning, and a place behind the others."""

from datetime import date

import pytest

from builtalready.core.selection import exclusions, use_order
from tests.factories import candidate, result

REDIS = frozenset({"redis"})


@pytest.mark.parametrize(
    ("description", "is_named"),
    [
        ("a priority job queue backed by redis", True),
        ("Works with Redis, Postgres or SQLite", True),
        ("Redis-free job queue", False),
        ("Job queue without needing Redis", False),
        ("A queue for Postgres, no Redis required", False),
        ("A Redis alternative", False),
        ("Queue for predisposed people", False),
    ],
)
def test_a_description_that_names_the_excluded_thing_is_a_warning(description, is_named):
    row = candidate(description=description)
    note = "its description names what you exclude: redis (it may be optional)"
    assert exclusions.warnings(row, REDIS) == ([note] if is_named else [])


def test_a_tool_that_names_it_stands_behind_the_others_that_do_the_job():
    """Seen in a real run: bullmq (tagged `redis`) stood first for "must not require Redis"."""
    fields = {"match": "yes", "last_push": "2026-12-01"}
    rows = [
        candidate("o/bullmq", stars=9000, topics=["redis"], **fields),
        candidate("o/pg-boss", stars=3000, **fields),
        candidate("o/tiny", stars=2, monthly_downloads=1, dependents=0, **fields),
    ]
    rows.insert(1, candidate("o/choice", stars=8000, topics=["redis", "memory"], **fields))
    today = date(2026, 12, 16)
    ordered = use_order.little_used_last(rows, today, excluded=REDIS)
    assert [row["name"] for row in ordered] == [
        "o/choice", "o/pg-boss", "o/bullmq", "o/tiny",
    ]  # fmt: skip
    assert use_order.little_used_last(rows, today)[0]["name"] == "o/bullmq"


def test_what_counts_as_excluded():
    spec = {
        "must_not": [
            {"text": "requires Redis", "origin": "stated"},
            {"text": "Docker", "origin": "assumed"},
        ]
    }
    assert exclusions.excluded(result(spec=spec)) == REDIS
    assert not exclusions.excluded(result(spec=spec, judge={"verdict": "use"}))
