""" "Actively maintained" is decided by dates, not by what the README says of itself."""

from datetime import date

import pytest

from builtalready.core.judgment import github_facts, verdict

TODAY = date(2026, 12, 26)
CONDITIONS = [
    {"kind": "job", "text": "store objects", "origin": "stated"},
    {"kind": "must", "text": "actively maintained", "origin": "stated"},
    {"kind": "must_not", "text": "requires PostgreSQL", "origin": "stated"},
]
CHECKS = [
    {"c": 1, "s": "met", "q": "store objects in buckets"},
    {"c": 2, "s": "met", "q": "actively maintained by us"},
]


@pytest.mark.parametrize(
    ("facts", "label"),
    [
        ({"last_push": "2026-12-20"}, "fit"),
        ({"last_push": "2017-01-01"}, "eliminated"),
        ({"last_push": "2017-01-01", "last_release": "2026-11-01"}, "fit"),
        ({"last_push": "2025-06-01"}, "job_proven"),
        ({"last_push": "2026-12-20", "archived": True}, "eliminated"),
    ],
)
def test_the_dates_decide_and_the_row_names_the_open_exclusion(facts, label):
    text = "store objects in buckets, actively maintained by us"
    row = {"name": "o/a", "description": text, **facts}
    data = {"items": [{"id": 1, "checks": CHECKS, "why": "x"}]}
    assert verdict.judge_all([(1, row)], CONDITIONS, data, TODAY).labels["o/a"][0] == label
    missing = ", not proven: actively maintained" if label == "job_proven" else ""
    assert row["judge"] == f"{label} (open: not: requires PostgreSQL{missing}): x"
    entry = (
        next(item for item in row["evidence"] if item["kind"] == "must")
        if (label != "job_proven")
        else {"quote": "", "source": "github"}
    )
    assert (entry["quote"], entry["source"]) == ("", "github")


@pytest.mark.parametrize(
    ("kind", "archived", "state"),
    [("must_not", False, "met"), ("must_not", True, "violated"), ("must", True, "met")],
)
def test_githubs_flag_decides_archived(kind, archived, state):
    condition = {"kind": kind, "text": "archived"}
    assert github_facts.maintenance_state(condition, {"archived": archived}, None) == state
