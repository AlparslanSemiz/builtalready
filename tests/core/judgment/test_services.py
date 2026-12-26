"""A compose file that starts what the need excludes."""

import pytest

from builtalready.core.judgment import judging, services

CONDITIONS = [
    {"kind": "job", "text": "analytics", "origin": "stated"},
    {"kind": "must_not", "text": "requires ClickHouse", "origin": "stated"},
]


@pytest.mark.parametrize(
    ("exclusion", "text", "image"),
    [
        ("requires ClickHouse", "  db:\n    image: clickhouse/clickhouse-server:24", "clickhouse/"),
        ("needs PostgreSQL", "    image: 'postgres:16'", "postgres:16"),
        ("requires Docker", "image: docker.io/o/app:1", ""),  # the registry's host
        ("requires a separate server", "image: clickhouse/clickhouse-server", ""),
        ("requires Redis", "  # image: redis\n  image: valkey/valkey", ""),
    ],
)
def test_only_an_image_called_like_the_excluded_thing_counts(exclusion, text, image):
    found = services.image_of(exclusion, [text])
    assert found.startswith(image) if image else found == ""


def test_a_tool_that_starts_it_is_no_fit_and_is_not_eliminated():
    states = {1: "met", 2: "unknown"}
    assert judging.label(CONDITIONS, states)[0] == "fit"
    proofs = services.suspect(CONDITIONS, states, ["image: clickhouse/clickhouse-server"])
    assert judging.label(CONDITIONS, states)[0] == "job_proven"
    assert proofs[0]["condition"] == "not: requires ClickHouse"


def test_a_settled_exclusion_stays_as_it_is():
    states = {1: "met", 2: "met"}  # "ClickHouse is optional", says the README
    assert not services.suspect(CONDITIONS, states, ["image: clickhouse/clickhouse-server"])
    assert states[2] == "met"
