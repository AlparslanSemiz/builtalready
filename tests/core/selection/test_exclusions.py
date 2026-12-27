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
    note = "its description names what you exclude: redis (nobody checked whether it is required)"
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


@pytest.mark.parametrize(
    ("readme", "expected"),
    [
        ("## Prerequisites\n\n- Docker\n- Node", {"docker": "needed"}),
        ("**Requirements**\n- Docker Compose must be installed", {"docker": "needed"}),
        ("Docker must be installed first.", {"docker": "needed"}),
        ("This tool requires Docker.", {"docker": "needed"}),
        ("## Requirements\n- Docker or Podman", {}),
        ("Docker is optional.", {"docker": "optional"}),
        ("The tests require Docker.", {}),
        ("If you use Docker you need Docker Compose.", {}),
        ("## Install\n`docker run x`", {}),
        ("It does not require Docker.", {}),
        ("requires docker-machine", {}),
    ],
)
def test_the_readme_says_whether_it_needs_what_is_excluded(readme, expected):
    assert exclusions.in_readme(readme, frozenset({"docker"})) == expected


def test_a_needed_service_counts_against_the_tool_and_an_optional_one_does_not():
    docker = frozenset({"docker"})
    needed = candidate("o/a", readme_exclusions={"docker": "needed"})
    assert exclusions.counts_against(needed, docker)
    assert "asks for what you exclude: docker" in exclusions.warnings(needed, docker)[0]
    free = candidate("o/a", topics=["docker"], readme_exclusions={"docker": "optional"})
    assert not exclusions.warnings(free, docker)
    # another store is a choice only between stores
    assert exclusions.counts_against(candidate("o/a", topics=["docker", "sqlite"]), docker)


def test_one_of_several_backends_does_not_push_a_tool_back():
    row = candidate("pubkey/rxdb", topics=["couchdb", "firebase", "postgres", "sqlite"])
    names = frozenset({"firebase"})
    assert exclusions.warnings(row, names) and not exclusions.counts_against(row, names)


def test_the_fork_of_the_excluded_tool_is_no_offender():
    """hello-pangea/dnd names react-beautiful-dnd in its topics because it replaces it."""
    names = frozenset({"react-beautiful-dnd"})
    fork = candidate("hello-pangea/dnd", topics=["forked", "react-beautiful-dnd"])
    assert exclusions.warnings(fork, names) == []
    user = candidate("o/board", topics=["react-beautiful-dnd"])
    assert exclusions.warnings(user, names)
    heir = candidate("o/x", description="Drop-in replacement for react-beautiful-dnd")
    assert exclusions.warnings(heir, names) == []


def test_headings_and_commands_tell_whether_docker_is_needed():
    names = frozenset({"docker"})
    run = "## Install\n\n```\ndocker run -d o/a\n```\n"
    assert exclusions.in_readme(run, names) == {"docker": "needed"}
    assert exclusions.in_readme(run + "### 💪🏻 Non-Docker\n", names) == {"docker": "optional"}
    assert exclusions.in_readme(run + "### Run without Docker\n", names) == {"docker": "optional"}
    assert exclusions.in_readme(run + "```\npip install a\n```\n", names) == {}


def test_a_container_for_the_tests_or_one_way_of_many_is_no_need():
    names, run = frozenset({"docker"}), "```\ndocker compose up\n```\n"
    assert exclusions.in_readme("## Contributing\n" + run, names) == {}
    assert exclusions.in_readme("## Quick start\n```\nnpx n8n\n```\n" + run, names) == {}
    assert exclusions.in_readme("## Quick start\n" + run, names) == {"docker": "needed"}


def test_a_description_that_denies_the_thing_once_does_not_name_it():
    text = "The fastest cgo-free SQLite driver. On most workloads it beats the cgo driver too."
    row = candidate("o/a", description=text)
    assert exclusions.warnings(row, frozenset({"cgo"})) == []
    row = candidate("o/a", description="A SQLite driver that uses cgo")
    assert exclusions.warnings(row, frozenset({"cgo"}))
